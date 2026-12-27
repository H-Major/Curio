"""MU-04 / MU-08. Use only generated libraries, upload streams and fake parsers."""

import asyncio
import errno
import json
import os
import shutil
import time
from contextlib import ExitStack, contextmanager, nullcontext
from types import SimpleNamespace

import httpx
import pytest
from account_client import API, LOCAL, application, browser, call, initialize
from account_data import BLOB, sample_id, seed
from leased_client import accounts
from test_identity_api import ok

import catalog
import contracts
import drafts
import lifecycle
import project_export
from attachments import MAX_FILE_BYTES, ToolEnv
from db import Fault, Settings, uid
from identity.core import Identity
from identity.security import RateLimit, token
from listeners import Entry
from maintenance import Backups
from owned_library import prepare_library
from reader_broker import AuthorizedBlob, ReaderBroker
from workspaces import capacity, paths
from workspaces.capacity import Capacity
from workspaces.registry import Registry


@pytest.fixture
async def server(tmp_path):
    auth = Identity(Settings(data=tmp_path), time.time, False)
    paths.users(tmp_path, create=True)
    registry = Registry(auth)
    workspaces = []
    limits = Capacity(auth)

    async def enroll(*, populated=False):
        user = uid()
        home = paths.directory(tmp_path / "users" / user, create=True)
        path = home / "learning.sqlite3"
        prepare_library(path, user)
        if populated:
            seed(path)
            prepare_library(path,user)
        workspace = await registry._open(user)
        workspaces.append(workspace)
        return workspace

    try:
        yield limits, enroll
    finally:
        for workspace in workspaces:
            await workspace.close()
        assert all(not counts for counts in limits.active.values())
        assert not limits.reserved


def scope(method, path, size=None):
    return {
        "type": "http",
        "method": method,
        "path": "/api/v1/" + path,
        "headers": [] if size is None else [(b"content-length", str(size).encode())],
    }


@contextmanager
def denied(status=404, code="NOT_FOUND"):
    with pytest.raises(Fault) as info:
        yield
    assert (info.value.status, info.value.code) == (status, code)


async def project(workspace):
    return await workspace.db.read(
        lambda d: d.value("select id from projects where state='active'")
    )


@pytest.mark.parametrize(
    ("kind", "per_user", "total"),
    [
        ("upload", 2, 8),
        ("archive", 1, 2),
        ("ocr", 1, 2),
    ],
)
async def test_slot_limits_and_release(server, kind, per_user, total):
    limits, _ = server
    with ExitStack() as occupied:
        for i in range(total):
            user = str(i // per_user)
            occupied.enter_context(limits.slot(user, kind))
            if (i + 1) % per_user == 0:
                with pytest.raises(RateLimit) as failure, limits.slot(user, kind):
                    pytest.fail("user limit exceeded")
                assert failure.value.retry_after >= 1
        with pytest.raises(RateLimit), limits.slot("next", kind):
            pytest.fail("global limit exceeded")
    with limits.slot("next", kind):
        assert limits.active[kind].total() == 1


async def test_guard_parent_chains_and_hidden_attachment_membership(server):
    _, enroll = server
    a, b = await enroll(populated=True), await enroll()
    for group, label in (
        ("projects", "archive"),
        ("trees", "tree"),
        ("branches", "root"),
        ("messages", "user"),
        ("requests", "regenerate"),
        ("runs", "run"),
        ("versions", "assistant-v1"),
        ("drafts", "draft"),
    ):
        path = f"/api/v1/{group}/{sample_id(label)}"
        await a.db.read(catalog.workspace_guard(path, "GET", a.library_id, owned=True))
        with denied():
            await b.db.read(
                catalog.workspace_guard(path, "GET", b.library_id, owned=True)
            )
        with denied():
            await a.db.read(
                catalog.workspace_guard(
                    path + "-absent", "GET", a.library_id, owned=True
                )
            )
    with denied(409, "LIBRARY_CHANGED"):
        await a.db.read(
            catalog.workspace_guard(
                f"/api/v1/branches/{sample_id('root')}/sync",
                "GET",
                b.library_id,
                owned=True,
            )
        )
    with denied():
        await a.db.read(
            catalog.workspace_guard(
                f"/api/v1/drafts/{sample_id('locked')}/uploads/{sample_id('upload')}",
                "DELETE",
                a.library_id,
                owned=True,
            )
        )
    with denied():
        await a.db.read(
            catalog.workspace_guard(
                "/api/v1/catalog-operations/absent/undo",
                "POST",
                a.library_id,
                owned=True,
            )
        )

    root, draft, attachment = map(sample_id, ("root", "draft", "available-file"))
    meta = await a.db.read(
        lambda d: drafts.authorize_content(d, root, attachment, draft_id=draft)
    )
    assert meta["size_bytes"] == len(BLOB)
    for key in ("draft_id", "version_id", "fork_version_id"):
        with denied():
            await a.db.read(
                lambda d, key=key: drafts.authorize_content(
                    d, root, attachment,
                    draft_id=uid() if key == "draft_id" else None,
                    version_id=uid() if key == "version_id" else None,
                    fork_version_id=uid() if key == "fork_version_id" else None,
                )
            )
    with denied():
        await a.db.read(lambda d: drafts.authorize_content(d, root, attachment))
    with denied():
        await a.db.read(
            lambda d: drafts.authorize_content(
                d,
                sample_id("second-root"),
                attachment,
                draft_id=draft,
            )
        )
    with denied():
        await a.db.call(
            drafts.patch_draft, draft, {"focus_attachment_ids": [attachment, uid()]}, 1
        )
    saved = await a.db.read(drafts.get_draft, draft)
    assert saved["draft_revision"] == 1 and saved["focus_attachment_ids"] == [
        attachment
    ]

    targets = {
        "draft_id": draft,
        "attachment_ids": [attachment],
        "focus_attachment_ids": [attachment],
    }

    def validate(d, **change):
        drafts.check_targets(d, "questions", root, targets | change, replay=False)

    await a.db.read(validate)
    for field, value in (
        ("draft_id", uid()),
        ("tip_version_id", uid()),
        ("attachment_ids", [attachment, uid()]),
        ("focus_attachment_ids", [attachment, uid()]),
    ):
        with denied():
            await a.db.read(
                lambda d, field=field, value=value: validate(d, **{field: value})
            )
    with denied():
        await a.db.read(
            lambda d: drafts.check_targets(
                d,
                "regenerate",
                sample_id("user"),
                {"answer_version_id": uid()},
                replay=False,
            )
        )
    await a.db.read(
        lambda d: drafts.check_targets(
            d,
            "regenerate",
            sample_id("user"),
            {"answer_version_id": sample_id("assistant-v1")},
            replay=False,
        )
    )


async def test_batch_ownership_checked_before_receipts_or_writes(server):
    _, enroll = server
    a, b = await enroll(populated=True), await enroll()
    local, other = await project(a), await project(b)
    before = await a.db.read(catalog.listing)
    key = uid()
    for source, dest in ((local, other), (other, local), (sample_id("archive"), local)):
        move = contracts.MoveTree(source_project_id=source, target_project_id=dest)
        with denied():
            await a.db.call(
                catalog.execute, None, key, "move_tree", sample_id("tree"), move
            )
    order = contracts.ProjectOrder(project_ids=[local, other])
    with denied():
        await a.db.call(catalog.execute, None, key, "project_order", None, order)
    with denied():
        await a.db.call(
            catalog.execute,
            None,
            key,
            "create_tree",
            None,
            contracts.CreateTreeRequest(project_id=other, title="blocked", harness_id="fake"),
        )
    after = await a.db.read(catalog.listing)
    for field in ("projects", "catalog_revision", "operations"):
        assert after[field] == before[field]
    assert not await a.db.read(
        lambda d: d.value("select 1 from catalog_commands where key=?", key)
    )


@pytest.mark.parametrize("kind", ["tree", "project"])
async def test_overquota_delete_undo(tmp_path, monkeypatch, kind):
    async with accounts(tmp_path, demo=True) as (user, visitor):
        tree, branch = await user.tree()
        project = user.project
        if kind == "project":
            directory = await user.get("/projects")
            await user.request(
                "POST",
                "/projects",
                {"title": "second"},
                status=201,
                headers={
                    "idempotency-key": uid(),
                    "x-catalog-revision": str(directory["catalog_revision"]),
                },
            )
            impact = await user.get(
                f"/projects/{project}/impact?action=archive_project"
            )
            await user.request(
                "POST",
                f"/projects/{project}/archive",
                headers={
                    "idempotency-key": uid(),
                    "x-impact-digest": impact["impact_digest"],
                },
            )

        limits = user.app.state.gateway.capacity
        if kind == "tree":
            limits.cfg.user_storage_bytes = 1
        else:
            limits.cfg.disk_reserve_bytes = shutil.disk_usage(tmp_path).total
        await user.request("POST", "/backups", status=507)
        path = f"/trees/{tree}" if kind == "tree" else f"/projects/{project}"
        impact = await user.get(path + "/impact?action=delete_" + kind)
        headers = {"idempotency-key": uid(), "x-impact-digest": impact["impact_digest"]}
        if kind == "tree":
            headers["if-match"] = str(impact["tree_revision"])
        deleted = await user.request("DELETE", path, status=202, headers=headers)
        operation = deleted["operation"]
        undo = f"/catalog-operations/{operation['id']}/undo"
        key = {"idempotency-key": uid()}
        await visitor.request("POST", undo, headers=key, status=404)
        await user.request(
            "POST", undo, {"data": "x" * capacity.JSON_LIMIT}, headers=key, status=413
        )
        with monkeypatch.context() as clock:
            clock.setattr(lifecycle, "now", lambda: operation["expires_at"])
            await user.request("POST", undo, headers=key, status=410)
        restored = await user.request("POST", undo, headers=key, content=b"")
        assert restored["operation"]["state"] == "undone"
        assert not restored["replayed"]
        replay = await user.request("POST", undo, headers=key)
        assert (
            replay["replayed"]
            and replay["catalog_revision"] == restored["catalog_revision"]
        )
        await user.request("POST", undo, headers={"idempotency-key": uid()}, status=409)
        if kind == "tree":
            assert (await user.get(path))["root_branch_id"] == branch
        else:
            archived = await user.get("/projects?state=archived")
            assert [p["id"] for p in archived["projects"]] == [project]
        assert not limits.reserved


async def test_overquota_reads_export_delete_and_stop_available(server, monkeypatch):
    limits, enroll = server
    a, b = await enroll(populated=True), await enroll()
    p = await project(a)
    limits.cfg.user_storage_bytes = 1
    for read in (
        scope("GET", "trees"),
        scope("DELETE", "drafts/x"),
        scope("POST", "runs/x/cancel"),
        scope("POST", "requests/x/cancel"),
    ):
        async with limits.request(read, a):
            assert not limits.reserved
    for write in (
        scope("POST", "runs/x/retry"),
        scope("PUT", "projects/order", 6),
        scope("POST", "backups"),
        scope("PATCH", "settings"),
    ):
        with denied(507, "STORAGE_LIMIT"):
            async with limits.request(write, a):
                pytest.fail("write admitted over quota")
    folder = paths.directory(a.cfg.data / "exports", create=True)
    destination = folder / "export.json"
    request = scope("GET", f"projects/{p}/export")
    with denied():
        async with limits.request(request, b):
            pytest.fail("foreign project")
    async with limits.request(request, a):
        with denied(503, "WORKSPACE_UNAVAILABLE"):
            await asyncio.to_thread(
                project_export.export, a.cfg.path, p, destination, b.owner
            )
        await asyncio.to_thread(
            project_export.export, a.cfg.path, p, destination, a.owner
        )
        assert json.loads(destination.read_bytes())["project"]["id"] == p
        assert limits.reserved[a.owner] >= destination.stat().st_size
        destination.unlink()
    monkeypatch.setattr(
        capacity.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=limits.cfg.disk_reserve_bytes),
    )
    with denied(507, "STORAGE_LIMIT"):
        async with limits.request(request, a):
            await asyncio.to_thread(
                project_export.export, a.cfg.path, p, destination, a.owner
            )
    assert not destination.exists()


async def test_verify_backup_before_quota_or_swap(server):
    limits, enroll = server
    a, b = await enroll(), await enroll()
    backups = Backups(a.cfg, a.store, authorize=nullcontext)
    async with limits.request(scope("POST", "backups"), a):
        backup = await asyncio.to_thread(backups.create)
        assert (
            limits.reserved[a.owner]
            >= (backups.folder / backup["id"] / "learning.sqlite3").stat().st_size
        )
    req = scope("POST", f"backups/{backup['id']}/restore")
    async with limits.request(req, a):
        assert limits.reserved[a.owner] > 0
    limits.cfg.user_storage_bytes = 1
    with denied(507, "STORAGE_LIMIT"):
        async with limits.request(req, a):
            pytest.fail("own restore admitted over quota")
    for _ in range(2):
        with denied():
            async with limits.request(req, b):
                pytest.fail("foreign backup")
        if not (b.cfg.data / "backups").exists():
            paths.directory(b.cfg.data / "backups", create=True)
            shutil.copytree(
                backups.folder / backup["id"], b.cfg.data / "backups" / backup["id"]
            )


async def test_simultaneous_reservations_global_floor_and_recovery(server, monkeypatch):
    limits, enroll = server
    a, b = await enroll(), await enroll()
    assert limits.cfg.disk_reserve_bytes == 2 * 1024**3
    assert limits.cfg.user_storage_bytes == 10 * 1024**3
    amount = capacity.JSON_LIMIT + capacity.SQL_MARGIN
    target = scope("POST", "trees")
    free = limits.cfg.disk_reserve_bytes + amount
    monkeypatch.setattr(
        capacity.shutil, "disk_usage", lambda _: SimpleNamespace(free=free)
    )
    admitted = asyncio.Event()

    async def hold():
        async with limits.request(target, a):
            admitted.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(hold())
    await asyncio.wait_for(admitted.wait(), timeout=3)
    assert limits.reserved[a.owner] == amount
    with denied(507, "STORAGE_LIMIT"):
        async with limits.request(target, b):
            pytest.fail("global reserve exceeded")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with limits.request(target, b):
        assert not limits.reserved[a.owner]
    free *= 2
    limits.cfg.user_storage_bytes = capacity.usage(a.cfg.data).total + amount
    async with limits.request(target, a):
        with denied(507, "STORAGE_LIMIT"):
            async with limits.request(target, a):
                pytest.fail("personal reserve exceeded")
        async with limits.request(target, b):
            assert limits.reserved.total() == 2 * amount


async def reserve(workspace, draft_id, size):
    up = uid()
    await workspace.db.call(
        drafts.reserve_upload, draft_id, up, "item.txt", size, ["txt"]
    )
    return up, f"drafts/{draft_id}/uploads/{up}/content"


async def test_upload_rechecks_owner_and_size_and_cleans_aborted_streams(
    server, monkeypatch
):
    limits, enroll = server
    a, b = await enroll(populated=True), await enroll()
    draft = sample_id("draft")
    up, route = await reserve(a, draft, 6)
    for workspace, attempt in (
        (b, route),
        (a, route.replace(draft, sample_id("locked"))),
        (a, route.replace(up, uid())),
    ):
        with denied():
            async with limits.request(scope("PUT", attempt), workspace):
                pytest.fail("unknown upload reserve")
    with denied(422, "SIZE_MISMATCH"):
        async with limits.request(scope("PUT", route, 5), a):
            pytest.fail("smuggled Content-Length")
    async with limits.request(scope("PUT", route), a):
        await a.db.call(drafts.delete_upload, draft, up)
        await a.db.call(drafts.reserve_upload, draft, up, "larger.txt", 12, ["txt"])
        with denied(409, "UPLOAD_CONFLICT"):
            await a.db.call(drafts.begin_upload_content, draft, up, ["txt"])
        with denied(409, "UPLOAD_CONFLICT"):
            async with limits.request(scope("PUT", route), a):
                pytest.fail("reused upload ID still has an active transfer")

    async def stream(wait):
        yield b"sample"
        if wait:
            await asyncio.Event().wait()
        yield b"sample"

    async with limits.request(scope("PUT", route), a):
        a.cfg.upload_timeout = 0.02
        with denied(409, "UPLOAD_INTERRUPTED"):
            await a.store.stream_to_temp(stream(True), 12, asyncio.Event())
        assert not list(a.store.tmp_dir.iterdir())
        a.cfg.upload_timeout = 2
        with monkeypatch.context() as fault:

            def fail(_):
                raise OSError(errno.ENOSPC, "full")

            fault.setattr(os, "fsync", fail)
            with denied(507, "STORAGE_LIMIT"):
                await a.store.stream_to_temp(stream(False), 12, asyncio.Event())
        assert not list(a.store.tmp_dir.iterdir())
        temporary, _, length = await a.store.stream_to_temp(
            stream(False), 12, asyncio.Event()
        )
        try:
            # A boundary write still fits while the active temp file already
            # accounts for the entire incoming attachment on this volume.
            with monkeypatch.context() as snapshot:
                used = capacity.usage(a.cfg.data).total - length
                charge = 4 + capacity.SQL_MARGIN
                snapshot.setattr(
                    limits.cfg,
                    "user_storage_bytes",
                    used + limits.reserved[a.owner] + charge,
                )
                async with limits.request(scope("PATCH", "settings", 4), a):
                    assert (
                        limits.reserved[a.owner]
                        == charge + length + capacity.SQL_MARGIN
                    )
        finally:
            a.store.release_temp(temporary)

    # Crash left a partial file that no in-memory reservation may own.
    orphan = a.store.tmp_dir / "unclaimed.part"
    orphan.write_bytes(b"interrupted")
    await a.store.startup_sweep(a.db)
    assert not orphan.exists()
    outsider = b.store.objects_dir / uid()
    outsider.write_bytes(b"unrelated")
    link = a.store.objects_dir / uid()
    os.link(outsider, link)
    with denied(503, "WORKSPACE_UNAVAILABLE"):
        a.store.verify_or_quarantine(link.name, "bad digest")
    assert outsider.read_bytes() == b"unrelated"
    link.unlink()


async def test_reader_charges_shared_slots_only_after_grant_check(server, monkeypatch):
    limits, enroll = server
    a, b = await enroll(), await enroll()
    broker = ReaderBroker(a.store, ToolEnv.detect(a.cfg), capacity=limits)
    other = ReaderBroker(b.store, ToolEnv.detect(b.cfg), capacity=limits)
    item = AuthorizedBlob(uid(), uid(), "synthetic", "pdf", "available")
    token = broker.register_run(uid(), uid(), 1, [item])
    arg = {"attachment_id": item.attachment_id, "ocr": True}

    async def read(*_):
        assert limits.active["ocr"][a.owner] == 1
        return {"ok": True}

    monkeypatch.setattr(broker, "_read", read)
    with limits.slot(a.owner, "ocr"):
        assert (await broker.invoke(token, arg))["error_code"] == "RATE_LIMITED"
        assert (await other.invoke(token, arg))["error_code"] == "PERMISSION_DENIED"
    assert await broker.invoke(token, arg) == {"ok": True}
    broker.revoke_all()
    assert (await broker.invoke(token, arg))["error_code"] == "PERMISSION_DENIED"
    await broker.close()
    await other.close()


def test_ten_distinct_100_mib_uploads_in_one_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys" / "vault.key"))
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    with browser(app) as client:
        view = initialize(client, codes[0], token())
        limits = app.state.gateway.capacity
        owner = view["user"]["id"]
        home = paths.home(tmp_path / "state", owner)
        info = ok(call(client, view, "GET", "/projects"))
        headers = {"X-Library-Id": info["library_id"]}
        pid = info["projects"][0]["id"]
        tree = ok(
            call(
                client,
                view,
                "POST",
                "/trees",
                {"project_id": pid, "title": "容量测试", "harness_id":"fake"},
                **headers,
                **{
                    "Idempotency-Key": uid(),
                    "X-Catalog-Revision": str(info["catalog_revision"]),
                },
            ),
            201,
        )
        branch = tree["root_branch"]["id"]
        record = ok(
            call(
                client,
                view,
                "POST",
                f"/branches/{branch}/drafts",
                {"kind": "question"},
                **headers,
            ),
            201,
        )
        draft = record["draft_id"]
        urls = [f"/drafts/{draft}/uploads/{uid()}" for _ in range(10)]
        size = 100 * 1024**2
        assert size == MAX_FILE_BYTES
        for url in urls:
            ok(
                call(
                    client,
                    view,
                    "PUT",
                    url,
                    {"name": "item.txt", "size_bytes": size},
                    **headers,
                ),
                201,
            )

        async def transfer():
            transport = httpx.ASGITransport(
                app=Entry(app, "local"), client=("127.0.0.1", 40000)
            )
            stream_headers = {
                **headers,
                "X-Session-Id": view["session"]["id"],
                "X-CSRF-Token": view["csrf_token"],
                "Origin": LOCAL,
                "Content-Type": "application/octet-stream",
                "Cookie": "; ".join(f"{k}={v}" for k, v in client.cookies.items()),
            }
            async with httpx.AsyncClient(
                base_url=LOCAL, transport=transport, headers=stream_headers
            ) as http:
                ready = [asyncio.Event(), asyncio.Event()]
                release = asyncio.Event()

                async def upload(n, expected=200):
                    sent = 0

                    async def stream():
                        nonlocal sent
                        assert expected == 200, "read unauthorized or over-limit body"
                        assert limits.reserved[owner] >= size
                        if n < 2:
                            ready[n].set()
                            await release.wait()
                        block = str(n).encode() * 1024**2
                        for _ in range(100):
                            sent += len(block)
                            yield block

                    response = await http.put(
                        API + urls[n] + "/content", content=stream()
                    )
                    data = ok(response, expected)
                    if expected == 200:
                        assert sent == size and data["state"] == "ready"
                    else:
                        assert sent == 0
                        assert data["code"] == (
                            "RATE_LIMITED" if expected == 429 else "STORAGE_LIMIT"
                        )
                        if expected == 429:
                            assert int(response.headers["retry-after"]) > 0

                # A strict personal quota must reject even without Content-Length.
                with monkeypatch.context() as smaller:
                    smaller.setattr(limits.cfg, "user_storage_bytes", size - 1)
                    await upload(0, 507)
                async with asyncio.TaskGroup() as group:
                    group.create_task(upload(0))
                    group.create_task(upload(1))
                    async with asyncio.timeout(10):
                        await asyncio.gather(*[event.wait() for event in ready])
                    assert limits.reserved[owner] >= size * 2
                    await upload(2, 429)
                    release.set()
                for i in range(2, 10, 2):
                    await asyncio.gather(upload(i), upload(i + 1))
                assert not limits.reserved and not limits.active["upload"]

        assert client.portal is not None
        client.portal.call(transfer)
        assert not list((home / "attachments" / ".tmp").iterdir())
        assert capacity.usage(home).objects == 10 * size
        detail = ok(call(client, view, "GET", f"/drafts/{draft}", **headers))
        assert len(detail["uploads"]) == 10
        assert all(upload["state"] == "ready" for upload in detail["uploads"])
        extra = call(
            client,
            view,
            "PUT",
            f"/drafts/{draft}/uploads/{uid()}",
            {"name": "extra.txt", "size_bytes": 1},
            **headers,
        )
        assert ok(extra, 422)["code"] == "TOO_MANY_FILES"
        with monkeypatch.context() as smaller:
            smaller.setattr(limits.cfg, "user_storage_bytes", size)
            assert (
                ok(call(client, view, "GET", f"/projects/{pid}/export", **headers))[
                    "project"
                ]["id"]
                == pid
            )
            ok(
                call(
                    client,
                    view,
                    "DELETE",
                    f"/drafts/{draft}",
                    **headers,
                    **{"If-Match": str(detail["draft_revision"])},
                ),
                204,
            )
        assert capacity.usage(home).objects == 0


def test_blank_branch_and_draft_before_any_harness_is_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr("account_programs.inventory.locations", lambda h: ())
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys" / "vault.key"))
    codes = []
    app = application(
        tmp_path,
        display_setup=codes.append,
        settings=Settings(data=tmp_path / "state", provider="registered"),
    )
    with browser(app) as client:
        view = initialize(client, codes[0], token())
        info = ok(call(client, view, "GET", "/projects"))
        headers = {"X-Library-Id": info["library_id"]}
        pid = info["projects"][0]["id"]
        tree = ok(
            call(
                client,
                view,
                "POST",
                "/trees",
                {"project_id": pid, "title": "新建会话", "reuse_blank": True, "harness_id":None},
                **headers,
                **{
                    "Idempotency-Key": uid(),
                    "X-Catalog-Revision": str(info["catalog_revision"]),
                },
            ),
            201,
        )
        branch = tree["root_branch"]["id"]
        assert tree["root_branch"]["harness_id"] is None
        record = ok(
            call(
                client,
                view,
                "POST",
                f"/branches/{branch}/drafts",
                {"kind": "question"},
                **headers,
            ),
            201,
        )
        result = call(
            client,
            view,
            "POST",
            f"/branches/{branch}/questions",
            {"question": "尚未授权", "tip_version_id": None},
            **headers,
            **{"Idempotency-Key": uid()},
        )
        assert ok(result, 422)["code"] == "HARNESS_REQUIRED"
        assert ok(call(client, view, "GET", "/drafts/" + record["draft_id"])) == record


async def test_task_holds_output_budget_after_http_release(server, monkeypatch):
    limits, enroll = server
    a = await enroll()
    with denied(507, "STORAGE_LIMIT"):
        limits.output(a.cfg)
    async with limits.request(scope("POST", "branches/x/questions", 42), a):
        ticket = limits.output(a.cfg)
        other = limits.output(a.cfg)
    assert not limits.reserved
    try:
        # No recursive scans in provider callbacks or fragment replacement.
        monkeypatch.setattr(capacity, "usage", lambda *_: pytest.fail("rescanned"))
        chunk = capacity.SQL_MARGIN
        limits.cfg.user_storage_bytes = ticket.ledger.baseline + 2 * chunk
        ticket.consume("树" * 5000)
        assert ticket.size == 15000 and limits.reserved[a.owner] == chunk
        ticket.consume("x", replace=True)
        assert ticket.size == 1 and limits.reserved[a.owner] == chunk
        other.consume("y")
        assert limits.reserved[a.owner] == 2 * chunk
        with denied(507, "STORAGE_LIMIT"):
            ticket.consume("z" * chunk)
        assert ticket.size == 1
    finally:
        ticket.close()
        ticket.close()
        other.close()
    with denied(403, "PERMISSION_DENIED"):
        ticket.consume("late")


async def test_parallel_admission_coalesces_measurement(server, monkeypatch):
    limits, enroll = server
    a, b = await enroll(), await enroll()
    start = asyncio.Event()
    loop = asyncio.get_running_loop()
    calls = []
    real_usage = capacity.usage

    def observe(home, prepaid):
        calls.append(home)
        return real_usage(home, prepaid)

    monkeypatch.setattr(capacity, "usage", observe)

    async def writer(workspace):
        await start.wait()
        async with limits.request(scope("PATCH", "settings", 4), workspace):
            await asyncio.sleep(0)

    tasks = [loop.create_task(writer(user)) for user in [a, b] * 4]
    start.set()
    await asyncio.gather(*tasks)
    assert sorted(calls) == sorted([a.cfg.data, b.cfg.data])

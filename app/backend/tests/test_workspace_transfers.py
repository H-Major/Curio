"""Destructive races use only synthetic sites. Synchronize at actual I/O boundaries."""

import asyncio
import threading

import pytest
from account_client import API
from leased_client import accounts

import owned_backups
from attachments import STREAM_CHUNK_BYTES
from db import uid
from listeners import Entry


async def direct_get(actor, url, send):
    request = actor.client.build_request("GET", API + url, headers=actor.headers)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": request.url.path,
        "root_path": "",
        "query_string": request.url.query,
        "headers": [(k.lower(), v) for k, v in request.headers.raw],
        "client": ("127.0.0.1", 40000),
        "server": ("localhost", 8000),
        "extensions": {"http.response.pathsend": {}},
    }
    once = True

    async def receive():
        nonlocal once
        if once:
            once = False
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    await Entry(actor.app, actor.view["entry"])(scope, receive, send)


async def test_close_during_upload_and_stream_interrupts_only_member(tmp_path):
    async with accounts(tmp_path, demo=True) as (admin, a):
        _, branch = await a.tree()
        draft = await a.draft(branch)
        data = b"f" * (3 * STREAM_CHUNK_BYTES)
        _, attachment = await a.upload(draft, data)
        path = f"/branches/{branch}/attachments/{attachment}/content?draft_id={draft}"
        target = await a.reserve(draft, 512)
        handle = a.workspace
        entered, reading = asyncio.Event(), asyncio.Event()
        block = asyncio.Event()

        async def partial():
            yield b"x" * 256
            entered.set()
            await block.wait()
            yield b"x" * 256

        headers, chunks = [], []

        async def slow(message):
            if message["type"] == "http.response.start":
                headers.append(message)
            else:
                assert message["type"] == "http.response.body"
                chunks.append(message["body"])
                reading.set()
                await block.wait()

        upload = asyncio.create_task(
            a.send(
                "PUT",
                target + "/content",
                content=partial(),
                headers={"content-type": "application/octet-stream"},
            )
        )
        stream = asyncio.create_task(direct_get(a, path, slow))
        try:
            async with asyncio.timeout(6):
                await asyncio.gather(entered.wait(), reading.wait())
                await admin.device.demo(False)
                result = await upload
                with pytest.raises(RuntimeError, match="Delivery interrupted"):
                    await stream
        finally:
            block.set()
            await asyncio.gather(stream, upload, return_exceptions=True)
        assert result.status_code == 401 and result.json()["code"] == "SESSION_INVALID"
        assert len(headers) == 1 and headers[0]["status"] == 200
        assert chunks == [data[:STREAM_CHUNK_BYTES]]
        assert (
            not handle.store.active_upload_count()
            and not handle.store.leases.active_total()
        )
        assert not list(handle.store.tmp_dir.iterdir())
        assert (
            await handle.db.read(
                lambda d: d.get("draft_uploads", target.split("/")[-1])["state"]
            )
            == "failed"
        )
        assert not a.app.state.gateway.transfers
        assert not a.app.state.gateway.capacity.reserved
        assert (await admin.get("/projects"))["library_id"] == admin.library
        await admin.device.demo(True)
        assert (await a.send("GET", path)).status_code == 401


async def test_send_headers_revocation_releases_lease_and_export(tmp_path):
    async with accounts(tmp_path, members=1) as (admin, actor):
        _, branch = await actor.tree()
        draft = await actor.draft(branch)
        _, attachment = await actor.upload(draft, b"unread")
        content = (
            f"/branches/{branch}/attachments/{attachment}/content?draft_id={draft}"
        )
        entered = asyncio.Event()
        messages = []

        async def intercept(message):
            messages.append(message["type"])
            if len(messages) == 2:
                entered.set()
            await asyncio.Event().wait()

        calls = [
            asyncio.create_task(direct_get(actor, url, intercept))
            for url in (content, f"/projects/{actor.project}/export")
        ]
        try:
            async with asyncio.timeout(6):
                await entered.wait()
                assert (await actor.device.send("/auth/logout")).status_code == 204
                for task in calls:
                    with pytest.raises(RuntimeError, match="Delivery interrupted"):
                        await task
            assert messages == ["http.response.start", "http.response.start"]
        finally:
            for task in calls:
                task.cancel()
            await asyncio.gather(*calls, return_exceptions=True)
        assert not actor.workspace.store.leases.active_total()
        assert not list((actor.workspace.cfg.data / "exports").iterdir())
        assert not actor.app.state.gateway.capacity.reserved
        await admin.get("/projects")


async def test_restore_replaces_only_target_and_other_user_answers(
    tmp_path, monkeypatch
):
    async with accounts(tmp_path, demo=True) as (a, b):
        _, branch = await a.tree()
        _, other = await b.tree()
        backup = await a.request("POST", "/backups")
        await a.patch_settings({"search_enabled": False})
        after = await a.tree("removed-by-restore")
        before = await a.get(f"/branches/{branch}/sync")
        assert before["kind"] == "reset"
        old = a.library
        entered = asyncio.Event()
        loop = asyncio.get_running_loop()
        release = threading.Event()
        original = owned_backups.OwnedBackups._stage

        def hold(*args):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(15)
            return original(*args)

        monkeypatch.setattr(owned_backups.OwnedBackups, "_stage", hold)
        restore = asyncio.create_task(
            a.send("POST", f"/backups/{backup['id']}/restore", {"confirm": True})
        )
        try:
            async with asyncio.timeout(6):
                await entered.wait()
                assert (await a.get("/projects", status=409))[
                    "code"
                ] == "LIBRARY_CHANGED"
                run = await b.submit(other, "still-available")
                await b.wait_jobs()
                assert (await b.get("/runs/" + run["run_id"]))["status"] == "completed"
                assert not restore.done()
        finally:
            release.set()
        response = await restore
        assert response.status_code == 200, response.text
        await a.get("/settings", status=409)
        await a.open()
        assert a.library != old and (await a.get("/settings"))["search_enabled"]
        await a.get("/trees/" + after[0], status=404)
        assert (
            await a.get(
                f"/branches/{branch}/sync", headers={"x-branch-base": before["token"]}
            )
        )["kind"] == "reset"
        assert (await b.get("/projects"))["library_id"] == b.library
        assert (await b.get("/runs/" + run["run_id"]))["status"] == "completed"
        audit = await a.get("/admin/audit")
        assert {"backup.restore", "backup.create"} <= {
            x["event"] for x in audit["items"]
        }


@pytest.mark.parametrize("restore", [False, True])
async def test_commit_rechecks_device_before_publishing(tmp_path, monkeypatch, restore):
    async with accounts(tmp_path, members=1) as (admin, a):
        _, branch = await a.tree()
        backup = await a.request("POST", "/backups")
        _, changed = await a.tree("preserved")
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        release = threading.Event()
        method = "_swap" if restore else "publish"
        original = getattr(owned_backups.OwnedBackups, method)

        def hold(*args):
            loop.call_soon_threadsafe(done.set)
            assert release.wait(12)
            return original(*args)

        monkeypatch.setattr(owned_backups.OwnedBackups, method, hold)
        task = asyncio.create_task(
            a.send("POST", f"/backups/{backup['id']}/restore", {"confirm": True})
            if restore
            else a.send("POST", "/backups")
        )
        try:
            async with asyncio.timeout(6):
                await done.wait()
                assert (await a.device.send("/auth/logout")).status_code == 204
                await admin.get("/projects", status=409 if restore else 200)
        finally:
            release.set()
        response = await task
        assert response.status_code == 401, response.text
        assert (
            await a.workspace.db.read(
                lambda d: d.value("select library_id from catalog_state")
            )
        ) == a.library
        assert (
            await a.workspace.db.read(
                lambda d: d.value(
                    "select count(*) from branches where id in (?,?)", branch, changed
                )
            )
            == 2
        )
        assert [p.name for p in (a.workspace.cfg.data / "backups").iterdir()] == [
            backup["id"]
        ]
        assert not (a.workspace.cfg.data / ".restore-journal.json").exists()
        assert not a.app.state.gateway.capacity.reserved


async def test_failed_security_audit_blocks_activation_and_backup(tmp_path):
    async with accounts(tmp_path, members=0) as (admin,):
        page = await admin.get("/connection/fake")
        db = admin.app.state.identity.db
        db.execute("""CREATE TEMP TRIGGER stop_m3 BEFORE INSERT ON audit_events
        WHEN NEW.event IN ('personal.disable','backup.create')
        BEGIN SELECT RAISE(ABORT,'test-only'); END""")
        error = await admin.request(
            "PATCH",
            "/connection/fake/activation",
            {"enabled": False},
            headers={"if-match": '"1"'},
            status=503,
        )
        assert error["code"] == "SERVICE_UNAVAILABLE"
        assert await admin.get("/connection/fake") == page
        rejected = await admin.send("POST", "/backups")
        assert rejected.status_code == 503
        assert "test-only" not in rejected.text
        assert await admin.get("/backups") == []
        assert not admin.app.state.identity.store.gate.locked()


async def test_delete_rechecks_parent_chain_after_other_tab_archives_project(tmp_path):
    async with accounts(tmp_path, members=0) as (a,):
        _, branch = await a.tree()
        draft = await a.draft(branch)
        path, attachment = await a.upload(draft, b"do not lose")
        directory = await a.get("/projects")
        await a.request(
            "POST",
            "/projects",
            {"title": "second"},
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(directory["catalog_revision"]),
            },
        )
        entered = asyncio.Event()
        release = asyncio.Event()

        async def hold_delete():
            entered.set()
            await release.wait()
            yield b""

        task = asyncio.create_task(a.send("DELETE", path, content=hold_delete()))
        try:
            async with asyncio.timeout(4):
                await entered.wait()
                view = await a.get(
                    f"/projects/{a.project}/impact?action=archive_project"
                )
                result = await a.request(
                    "POST",
                    f"/projects/{a.project}/archive",
                    headers={
                        "idempotency-key": uid(),
                        "x-impact-digest": view["impact_digest"],
                    },
                )
        finally:
            release.set()
        error = await task
        assert error.status_code == 409 and error.json()["code"] == "PROJECT_ARCHIVED"
        await a.request(
            "POST",
            f"/catalog-operations/{result['operation']['id']}/undo",
            headers={"idempotency-key": uid()},
        )
        content = (
            f"/branches/{branch}/attachments/{attachment}/content?draft_id={draft}"
        )
        assert (await a.send("GET", content)).content == b"do not lose"
        await a.request("DELETE", path, status=204)
        await a.get(content, status=404)
        await a.request(
            "DELETE",
            "/drafts/" + draft,
            status=204,
            headers={
                "if-match": str((await a.get("/drafts/" + draft))["draft_revision"])
            },
        )


async def test_private_lock_wait_never_blocks_other_accounts_or_revocation(
    tmp_path, monkeypatch
):
    from db import current_principal
    from workspaces.authorization import AccessLock

    async with accounts(tmp_path, demo=True) as (b, a):
        locked = a.workspace.db.lock
        starts = [asyncio.Event(), asyncio.Event()]
        waiting = list(starts)
        acquire = AccessLock.acquire

        async def track(self):
            if self is locked and current_principal.get() and waiting:
                waiting.pop().set()
            return await acquire(self)

        monkeypatch.setattr(AccessLock, "acquire", track)
        async with locked:
            queued = [
                asyncio.create_task(a.send("GET", "/projects")),
                asyncio.create_task(
                    a.send("PATCH", "/settings", {"search_enabled": False},headers={"if-match":'"2"'})
                ),
            ]
            async with asyncio.timeout(5):
                await asyncio.gather(*(start.wait() for start in starts))
                await b.patch_settings({"search_enabled": False})
                assert not (await b.get("/settings"))["search_enabled"]
                await b.device.demo(False)
                assert all(not task.done() for task in queued)
        results = await asyncio.gather(*queued)
        assert all(r.status_code == 401 for r in results)


async def test_repeated_cancel_holds_lease_until_worker_has_cleaned_up(
    tmp_path, monkeypatch
):
    async with accounts(tmp_path, members=0) as (a,):
        handle = a.workspace
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        release = threading.Event()
        original = owned_backups.OwnedBackups.publish

        def block(*args):
            loop.call_soon_threadsafe(started.set)
            assert release.wait(10)
            return original(*args)

        monkeypatch.setattr(owned_backups.OwnedBackups, "publish", block)
        request = asyncio.create_task(a.send("POST", "/backups"))
        budget = a.app.state.gateway.capacity
        try:
            async with asyncio.timeout(5):
                await started.wait()
                for _ in range(3):
                    request.cancel()
                    await asyncio.sleep(0)
                    assert not request.done()
                    assert (
                        budget.reserved[a.id] > 0
                        and budget.active["archive"][a.id] == 1
                    )
                    assert handle.busy()
                    assert not await a.app.state.workspaces.registry.retire(a.id)
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert not budget.reserved and not budget.active["archive"]
        assert len(await a.get("/backups")) == 1
        assert not list((handle.cfg.data / "backups").glob(".stage-*"))


async def test_access_expiring_inside_sql_rolls_back_before_commit(
    tmp_path, monkeypatch
):
    from test_identity_api import Clock

    from identity.core import ACCESS_LIFETIME
    from maintenance import preferences
    from workspaces import personal

    clock = Clock()
    async with accounts(tmp_path, members=0, clock=clock) as (a,):

        def expire(d, patch=None):
            current = preferences(d, patch)
            if patch:
                clock.value += ACCESS_LIFETIME
            return current

        monkeypatch.setattr(personal, "preferences", expire)
        denied = await a.request(
            "PATCH", "/settings", {"search_enabled": False}, headers={"if-match": '"2"'}, status=401
        )
        assert denied["code"] == "ACCESS_EXPIRED"
        assert (await a.workspace.db.read(preferences))["search_enabled"]


async def test_idempotent_global_enable_does_not_change_execution_authority(
    tmp_path, monkeypatch
):
    async with accounts(tmp_path, members=1) as (admin, a):
        _, branch = await a.tree()
        generating = asyncio.Event()
        release = asyncio.Event()
        original = a.jobs.providers["fake"].generate

        async def block(*args, **kwargs):
            generating.set()
            await release.wait()
            return await original(*args, **kwargs)

        monkeypatch.setattr(a.jobs.providers["fake"], "generate", block)
        run = await a.submit(branch, "same policy")
        try:
            async with asyncio.timeout(4):
                await generating.wait()
                policy = await admin.get("/admin/policy")
                unchanged = await admin.request(
                    "PATCH",
                    "/admin/harnesses/fake",
                    {"enabled": True},
                    headers={"if-match": f'"{policy["revision"]}"'},
                )
                assert unchanged == policy
        finally:
            release.set()
        await a.wait_jobs()
        assert (await a.get("/runs/" + run["run_id"]))["status"] == "completed"

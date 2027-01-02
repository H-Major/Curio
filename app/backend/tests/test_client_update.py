"""AC-53. Exercise the HTTP boundary and release selection without contacting GitHub."""

import asyncio
import json
import sys
import tarfile
import time
import zipfile
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from account_client import application, browser, call, initialize, login
from test_demo import configured
from test_identity_api import denied, ok

import app_paths
import client_update
from client_update import GitHub, formats, network, releases
from client_update.formats import copy_extras, swap
from client_update.handoff import Busy, Handoff
from identity.security import token
from isolation import proxy
from isolation.proxy import _system_proxy

ROOT = "/admin/client-update"
META = {"version": "0.4.9", "target": "windows-x64", "format": "inno"}


def release(meta, version="0.4.10"):
    url = releases.download_url({"version": version}, meta)
    return {
        "id": 7,
        "tag_name": "v" + version,
        "prerelease": False,
        "draft": False,
        "published_at": "2026-12-30T00:00:00Z",
        "assets": [
            {
                "name": url.split("/")[-1],
                "size": 5,
                "state": "uploaded",
                "id": 90,
                "browser_download_url": url,
            }
        ],
    }


def test_all_installation_types_and_duplicate_assets():
    for target, fmt in releases.PACKAGES:
        meta = META | {"format": fmt, "target": target}
        item = release(meta)
        assert releases.asset(item, meta)["format"] == fmt
        item["assets"] *= 2
        assert releases.asset(item, meta) is None


@pytest.mark.parametrize(
    "target,folder,other",
    [
        ("linux-arm64", "linux-arm64", "linux-x64"),
        ("linux-x64", "linux-x86_64", "linux-arm64"),
        ("windows-arm64", "windows-arm64", "windows-x64"),
        ("windows-x64", "windows-x64", "windows-arm64"),
    ],
)
def test_archive_matches_installed_architecture(tmp_path, monkeypatch, target, folder, other):
    windows = target.startswith("windows-")
    fmt = "portable-zip" if windows else "tar-gz"
    meta = {"format": fmt, "target": target, "distribution": "github-release"}
    version = "1.2.3"
    base = f"Curio-{version}-{folder}"
    suffix = "-portable.zip" if windows else ".tar.gz"
    assert releases.download_url({"version": version}, meta).endswith(f"/{base}{suffix}")
    entry, stage = tmp_path / "installed", tmp_path / "staged"
    entry.mkdir()
    marker = "curio-package.json"
    (entry / marker).write_text(json.dumps(meta | {"version": "1.2.2"}))
    (entry / "curio-files.json").write_text(json.dumps([marker, "curio-files.json"]))
    (entry / "notes").write_text("keep")
    asset = tmp_path / "download"
    op = {"format": fmt, "to_version": version}

    def prepare(candidate):
        (tmp_path / marker).write_text(json.dumps(candidate | {"version": version}))
        if windows:
            with zipfile.ZipFile(asset, "w") as bundle:
                bundle.write(tmp_path / marker, arcname=f"{base}/{marker}")
        else:
            with tarfile.open(asset, "w:gz") as archive:
                archive.add(tmp_path / marker, arcname=f"{base}/{marker}")
        formats.stage_files(op, entry, asset, stage, {})

    with pytest.raises(ValueError):
        prepare(meta | {"target": other})
    monkeypatch.setattr(formats.subprocess, "check_output", lambda *a, **kw: version.encode())
    prepare(meta)
    assert (stage / "notes").read_text() == "keep"


@pytest.mark.asyncio
async def test_anonymous_latest_rate_limit_and_resume():
    source = GitHub(META)
    current = release(META)
    count = 0

    def respond(request):
        nonlocal count
        assert "Authorization" not in request.headers
        if request.url.host == "api.github.com":
            count += 1
            if count > 4:
                return httpx.Response(403, headers={"Retry-After": "60"})
            return httpx.Response(200, json=current)
        if request.url.path.endswith("/latest"):
            return httpx.Response(
                302, headers={"location": releases.PUBLIC + "/tag/v0.4.10"}
            )
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": "5"})
        assert request.headers["range"] == "bytes=2-"
        return httpx.Response(
            206, headers={"content-range": "bytes 2-4/5"}, content=b"rio"
        )

    await source.client.aclose()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        source.client = client
        for field in ("draft", "prerelease"):
            current[field] = True
            with pytest.raises(ValueError):
                await source.latest()
            current[field] = False
        current = release(META, "0.4.9")
        assert (await source.latest())[0] == "current"
        current = release(META)
        _, original, _ = await source.latest()
        _, fallback, _ = await source.latest()
        assert original["candidate_id"] == fallback["candidate_id"]
        assert (await source.latest())[1] == fallback
        assert count == 5
        assert [c async for c in source.chunks(fallback, 2)] == [2, b"rio"]


@pytest.mark.asyncio
async def test_windows_update_uses_live_proxy_and_resumes_directly(tmp_path, monkeypatch):
    cdn = "release-assets.githubusercontent.com"
    address = "http://127.0.0.1:7890"
    prefix = b"x" * (256 * 1024)
    suffix = b"rio"
    total = len(prefix) + len(suffix)
    registry = {
        "ProxyEnable": 0,
        "ProxyServer": "http=127.0.0.1:7891;https=127.0.0.1:7890",
        "ProxyOverride": "*.lan",
    }
    monkeypatch.setattr(network, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(proxy, "sys", SimpleNamespace(platform="win32"))
    # Use the real registry reader with the synthetic key below.
    monkeypatch.setattr(proxy, "_system_proxy", _system_proxy)
    monkeypatch.setitem(
        sys.modules,
        "winreg",
        SimpleNamespace(
            HKEY_CURRENT_USER=object(),
            OpenKey=lambda *_: nullcontext(registry),
            QueryValueEx=lambda values, name: (values[name], None),
        ),
    )
    monkeypatch.setattr(proxy, "getproxies_environment", lambda: {"no": "localhost"})

    requests = []
    closed = []
    fail_head = False

    class InterruptedBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield prefix
            raise httpx.ReadError("proxy disconnected")

    async def respond(request, route):
        host = request.url.host
        byte_range = request.headers.get("range")
        requests.append((request.method, host, route, byte_range))
        if host == "github.com":
            return httpx.Response(
                302,
                headers={"location": f"https://{cdn}/asset"},
                stream=httpx.ByteStream(b""),
            )
        assert host == cdn
        if request.method == "HEAD":
            if route and fail_head:
                raise httpx.ProxyError("CONNECT failed")
            return httpx.Response(
                200,
                headers={"content-length": str(total)},
                stream=httpx.ByteStream(b""),
            )
        if route:
            assert byte_range is None
            return httpx.Response(200, stream=InterruptedBody())
        assert byte_range == f"bytes={len(prefix)}-"
        return httpx.Response(
            206,
            headers={"content-range": f"bytes {len(prefix)}-{total - 1}/{total}"},
            stream=httpx.ByteStream(suffix),
        )

    async def direct(_transport, request):
        return await respond(request, None)

    def proxied(*, proxy):
        async def close():
            closed.append(proxy)

        return SimpleNamespace(
            handle_async_request=lambda request: respond(request, proxy),
            aclose=close,
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", direct)
    monkeypatch.setattr(network, "AsyncHTTPTransport", proxied)
    source = GitHub(META)
    try:
        candidate_id, _ = await source.inspect_asset("0.4.10")
        assert requests[-2:] == [
            ("HEAD", "github.com", None, None),
            ("HEAD", cdn, None, None),
        ]

        registry["ProxyEnable"] = 1
        registry["ProxyOverride"] = "github.com"
        assert await source.inspect_asset("0.4.10") == (candidate_id, total)
        assert requests[-2:] == [
            ("HEAD", "github.com", None, None),
            ("HEAD", cdn, address, None),
        ]

        fail_head = True
        assert await source.inspect_asset("0.4.10") == (candidate_id, total)
        assert requests[-3:] == [
            ("HEAD", cdn, address, None),
            ("HEAD", "github.com", None, None),
            ("HEAD", cdn, None, None),
        ]

        registry["ProxyOverride"] = ""
        updates = client_update.Updates.__new__(client_update.Updates)
        updates.folder = tmp_path
        updates.meta = META
        updates.source = source
        updates.changed = lambda: None
        updates.transfer = None
        updates.s = {
            "candidate": {
                "candidate_id": candidate_id,
                "size_bytes": total,
                "version": "0.4.10",
            },
            "error": None,
        }
        updates.download("auto")
        await asyncio.wait_for(updates.transfer, timeout=5)
        assert updates.asset_path.read_bytes() == prefix + suffix
        assert requests[-4:] == [
            ("GET", "github.com", address, None),
            ("GET", cdn, address, None),
            ("GET", "github.com", None, f"bytes={len(prefix)}-"),
            ("GET", cdn, None, f"bytes={len(prefix)}-"),
        ]
        assert closed == [address] * 4
    finally:
        await source.client.aclose()


def test_self_hosted_has_no_updater(tmp_path):
    app = application(tmp_path)
    with browser(app) as local:
        view = initialize(local, token())
        assert "host.update" not in view["permissions"]
        denied(call(local, view, "POST", ROOT + "/check"), 404, "NOT_FOUND")
        assert app.state.identity.updater is None


def test_local_download_consent_and_replay(tmp_path, monkeypatch):
    session = SimpleNamespace(id="abc", opening="none", port=8000, https=True)
    target = releases.asset(release(META), META)

    async def published(self):
        return True

    checks = []
    now = time.time()
    monkeypatch.setattr(
        client_update, "time", SimpleNamespace(time=lambda: now, monotonic=time.monotonic)
    )

    async def latest(self, etag=None):
        checks.append(now)
        if len(checks) == 2:
            raise httpx.ConnectError("offline")
        return "available", target, None

    async def chunks(self, candidate, start, *, direct=False):
        yield start
        yield b"Curio"[start:]

    async def handoff(self, path, who):
        self.fail("UPDATE_UNAVAILABLE", "中断")

    install = tmp_path / "app"
    install.mkdir()
    (install / "curio-package.json").touch()
    monkeypatch.setattr(app_paths, "app_root", lambda: install)
    monkeypatch.setattr(app_paths, "packaged", lambda: True)
    monkeypatch.setattr(app_paths, "default_data_root", lambda: tmp_path / "user")
    monkeypatch.setattr(
        client_update, "eligible", lambda session: (META, tmp_path / "app")
    )
    # Simulate restarting with a recently checked installation on the old schedule.
    restore = client_update.Updates.restore

    def restart(service):
        restore(service)
        service.s.update(checked=now - 30, next=now + 3600)

    monkeypatch.setattr(client_update.Updates, "restore", restart)
    monkeypatch.setattr(GitHub, "published", published)
    monkeypatch.setattr(GitHub, "latest", latest)
    monkeypatch.setattr(GitHub, "chunks", chunks)
    monkeypatch.setattr(client_update.Updates, "handoff", handoff)
    with configured(
        tmp_path, monkeypatch, release_session=session, request_shutdown=lambda: None
    ) as (app, _, password):
        with_device = browser(app)
        with_device.portal = app.state.portal
        owner = login(with_device, "admin@example.org", password)
        assert "host.update" in owner["permissions"]

        def act(path="", method="GET", body=None, **headers):
            return call(with_device, owner, method, ROOT + path, body, **headers)

        remote = browser(app, "public")
        remote.portal = app.state.portal
        other = login(remote, "admin@example.org", password)
        assert "host.update" not in other["permissions"]
        denied(call(remote, other, "GET", ROOT), 403, "PERMISSION_DENIED")
        denied(act("/check", "POST", {"url": "other"}), 422, "VALIDATION_ERROR")
        state = ok(act())
        assert (
            state["phase"] == "ready"
            and state["auto_download"]
            and state["auto_install"]
        )
        assert checks == [now]
        assert state["next_check_at"] == client_update.stamp(now + 6 * 3600)
        automatic = {"automatic": True}
        now += 599
        assert not ok(act("/check", "POST", automatic), 202)["checking"]
        now += 1
        assert ok(act("/check", "POST", automatic), 202)["checking"]
        delayed = ok(act("/check", "POST", automatic), 202)
        assert not delayed["checking"] and delayed["check_error"]["code"] == "UPDATE_NETWORK"
        assert len(checks) == 2
        assert ok(act("/check", "POST", {}), 202)["checking"]
        assert (
            ok(
                act(
                    method="PATCH",
                    body={"settings_revision": 0, "auto_download": False},
                )
            )["phase"]
            == "ready"
        )
        denied(
            act(method="PATCH", body={"settings_revision": 0, "auto_download": True}),
            409,
            "STATE_CONFLICT",
        )
        chosen = {"candidate_id": target["candidate_id"]}
        assert ok(act("/download", "POST", chosen))["phase"] == "ready"
        claim = chosen | {"action": "claim"}
        lease = ok(act("/notice", "POST", claim))
        assert lease["lease_id"] and not ok(act("/notice", "POST", claim))["lease_id"]
        ok(
            act(
                "/notice",
                "POST",
                chosen | {"action": "shown", "lease_id": lease["lease_id"]},
            )
        )
        service = app.state.identity.updater

        def busy(who):
            raise Busy("title", "branch")

        with monkeypatch.context() as m:
            m.setattr(service, "check_activity", busy)
            response = act("/prepare", "POST", chosen)
            denied(response, 409, "UPDATE_BUSY")
            assert response.json()["details"] == {
                "reasons": ["title"],
                "branch_id": "branch",
            }

        def confirm():
            return chosen | {
                "confirmation_id": ok(act("/prepare", "POST", chosen))[
                    "confirmation_id"
                ]
            }

        auto = chosen | {"automatic": True}
        token = ok(act("/prepare", "POST", auto))["confirmation_id"]
        disabled = ok(
            act(method="PATCH", body={"settings_revision": 1, "auto_install": False})
        )
        assert not disabled["auto_install"] and not disabled["auto_download"]
        assert not client_update.read(service.state_path)["auto_install"]
        denied(act("/prepare", "POST", auto), 409, "STATE_CONFLICT")
        denied(
            act(
                "/install",
                "POST",
                chosen | {"confirmation_id": token},
                **{"Idempotency-Key": str(uuid4())},
            ),
            409,
            "CONFIRMATION_EXPIRED",
        )

        data = confirm()
        ok(act("/prepare/cancel", "POST", {"confirmation_id": data["confirmation_id"]}))
        key = str(uuid4())
        headers = {"Idempotency-Key": key}
        denied(act("/install", "POST", data, **headers), 409, "CONFIRMATION_EXPIRED")

        async def stalled_check(_etag=None):
            await asyncio.Future()

        with monkeypatch.context() as m:
            m.setattr(service.source, "latest", stalled_check)
            assert ok(act("/check", "POST", {}), 202)["checking"]
            checker = service.checker
            data = confirm()
            assert ok(act())["checking"]
            denied(act("/install", "POST", data), 428, "PRECONDITION_REQUIRED")
            assert ok(act("/install", "POST", data, **headers), 202)["operation_id"] == key
            assert not ok(act())["checking"]
            assert checker.cancelled()

        assert ok(act("/operations/" + key))["status"] == "failed"
        assert ok(act("/install", "POST", data, **headers))["status"] == "failed"
        denied(act("/install", "POST", confirm(), **headers), 409, "KEY_CONFLICT")


def test_portable_extra_files_survive_and_rollback(tmp_path):
    before, after, backup = [tmp_path / n for n in ("Curio", "new", "old")]
    for tree in (before, after):
        tree.mkdir()
        (tree / "curio-files.json").write_text(
            '["curio-files.json","curio-package.json"]'
        )
        (tree / "curio-package.json").write_text(tree.name)
    (before / "notes").write_text("keep")
    copy_extras(before, after)
    swap(after, before, backup)
    assert (before / "notes").read_text() == "keep"
    swap(backup, before, after)
    assert (before / "curio-package.json").read_text() == "Curio"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("platform", "outcome", "opening", "options", "reopen"),
    [
        ("darwin", "succeeded", "auto", {}, True),
        ("win32", "succeeded", "none", {}, True),
        ("win32", "succeeded", "none", {"open_desktop": True}, True),
        ("darwin", "succeeded", "none", {"open_desktop": False}, False),
        ("win32", "succeeded", "browser", {}, False),
        ("darwin", "rolled_back", "auto", {}, False),
        ("linux", "succeeded", "auto", {}, False),
    ],
)
async def test_verified_update_takes_over_desktop_opening(
    tmp_path, monkeypatch, platform, outcome, opening, options, reopen
):
    monkeypatch.setattr(client_update, "sys", SimpleNamespace(platform=platform))
    service = client_update.Updates.__new__(client_update.Updates)
    service.folder = tmp_path
    service.session = SimpleNamespace(opening="none")
    service.restarting = service.guard = True
    service.op = {
        "operation_id": str(uuid4()),
        "status": "starting",
        "stage": "committed",
        "outcome": outcome,
        "opening": opening,
        **options,
    }

    async def schedule():
        pass

    monkeypatch.setattr(service, "run", schedule)
    assert service.verified() is reopen
    await service.timer
    journal = client_update.read(service.operation_path(service.op["operation_id"]))
    assert journal["status"] == outcome and journal["stage"] == "serving"
    # Detached workers from old versions still read this field to decide if
    # they should invoke the launcher again.
    assert journal["opening"] == ("none" if reopen else opening)
    assert not service.restarting and not service.guard
    assert not service.verified()


@pytest.mark.asyncio
async def test_install_drains_requests_and_rechecks_tasks(tmp_path, monkeypatch):
    service = Handoff()
    service.folder = tmp_path
    who = SimpleNamespace(user_id="owner")
    jobs = SimpleNamespace(
        owner_id=who.user_id,
        pending={},
        jobs={},
        runs={},
        preparing={},
        title_tasks={},
        followups=SimpleNamespace(busy=False),
        broker=SimpleNamespace(active_reader_count=lambda: 0),
    )
    runtime = SimpleNamespace(
        jobs=jobs,
        development=SimpleNamespace(busy=lambda: False),
        gateway=SimpleNamespace(tasks=SimpleNamespace(busy=lambda jobs: False)),
        requests=[SimpleNamespace(template="/branches/{id}")],
    )
    future = asyncio.get_running_loop().create_future()
    future.set_result(
        SimpleNamespace(
            restoring=False,
            app=SimpleNamespace(state=SimpleNamespace(runtime=runtime)),
            store=SimpleNamespace(
                active_upload_count=lambda: 0,
                leases=SimpleNamespace(active_total=lambda: 0),
            ),
        )
    )
    service.workspaces = SimpleNamespace(
        tasks={},
        registry=SimpleNamespace(
            closing=False, blocked=False, slots={"one": SimpleNamespace(future=future)}
        ),
    )
    wait = asyncio.create_task(service.idle(who))
    await asyncio.sleep(0)
    assert not wait.done()
    runtime.requests.clear()
    await wait

    runtime.requests.append(SimpleNamespace(template="/settings"))
    asyncio.get_running_loop().call_soon(jobs.title_tasks.update, {"branch": object()})
    with pytest.raises(Busy) as failure:
        await service.idle(who)
    assert failure.value.details == {"reasons": ["title"], "branch_id": "branch"}
    jobs.pending["run"] = ({"branch_id": "private"}, None)
    with pytest.raises(Busy) as failure:
        await service.idle(SimpleNamespace(user_id="other"))
    assert failure.value.details == {"reasons": ["approval"]}
    jobs.pending.clear()
    jobs.title_tasks.clear()
    monkeypatch.setattr("client_update.handoff.REQUEST_WAIT_SECONDS", 0)
    with pytest.raises(Busy) as failure:
        await service.idle(who)
    assert failure.value.details == {"reasons": ["request"]}


@pytest.mark.asyncio
async def test_relay_hint_wakes_official_check():
    from remote.supervisor import Supervisor

    service = object.__new__(client_update.Updates)
    service.leader = service.enabled = True
    service.op = service.checker = service.last_hint = None
    service.hint_after = 0
    service.meta = META
    service.s = dict(checked=time.time(), candidate=None, check_error=None)
    service.trigger = lambda: setattr(service, "checker", True)
    owner = SimpleNamespace(
        auth=SimpleNamespace(updater=service),
        agent=object(),
        config=SimpleNamespace(enabled=True),
        stopping=False,
    )

    async def notify(version):
        event = {"type": "release.available", "data": {"version": version}}
        await Supervisor.handle(owner, owner.agent, "ipc.event", {"event": event})

    for version in (None, "invalid", "0.4.9", "0.4.8"):
        await notify(version)
    assert not service.checker
    service.s.update(check_error={"code": "UPDATE_RATE_LIMITED"}, next=time.time() + 120)
    await notify("0.4.10")
    assert not service.checker
    service.s["check_error"] = None
    service.check_hint()
    assert service.checker and not service.candidate
    service.checker = None
    service.hint_after = 0
    await notify("0.4.10")
    assert not service.checker
    await notify("0.4.11")
    assert service.checker

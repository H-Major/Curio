"""MU-07. Real ledger, scheduler and encrypted stores around a bounded test driver."""

import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from leased_client import accounts
from personal_driver import enable_driver
from test_isolation_platform import recorded as recorded  # noqa: PLC0414 - shared fixture
from test_realtime import Pipe

from account_programs import Program, approved, qualification
from account_programs.qualification import LINUX_X64
from db import Fault, uid
from identity.common import Revocation
from identity.core import authenticated
from isolation import egress, opencode
from isolation.opencode import device, runtime
from opencode.efforts import DEFAULT_LEVELS
from personal_credentials import Connection, Model, Profile, VaultError
from personal_credentials.safe import decode, encode
from workspaces.meters import Meters
from workspaces.provider import Binding, selection
from workspaces.tasks import Target


@pytest.mark.usefixtures("recorded")
async def test_opencode_native_levels_matching_fallback_keep_provider_settings(
    tmp_path,
):
    program = Program("opencode", tmp_path / "opencode", version="2.6.3")
    profile = Profile(
        alias="test", kind="provider", provider="deepseek", purpose="api_key"
    )
    ctx = SimpleNamespace(profile=profile, program=program)

    async def call(_):
        base = {
            "providerID": profile.provider,
            "enabled": True,
            "type": "chat",
            "capabilities": {"input": ["text"], "output": ["text"], "tools": True},
        }
        variants = [{"id": v} for v in DEFAULT_LEVELS if v != "default"]
        return [dict(base, id="native", variants=variants), dict(base, id="generated")]

    native, fallback = await runtime.models(SimpleNamespace(call=call), ctx)
    assert native.efforts == fallback.efforts
    assert native.read_search_available and fallback.read_search_available
    for item in (native, fallback):
        restored = Model.model_validate(item.model_dump())
        plan = runtime.plan(ctx, model=restored)
        config = decode(plan.files[plan.env["OPENCODE_CONFIG"]])
        assert ("providers" in config) == (item == fallback)


@pytest.mark.parametrize("name", list(LINUX_X64))
def test_only_exact_program_combinations_on_qualified_platforms(name, tmp_path, monkeypatch):
    version, artifact, runtime, acp_version, adapter = LINUX_X64[name]
    entry = Program(
        name,
        tmp_path / "binary",
        version=version,
        artifact_digest=artifact,
        node=tmp_path / "node" if runtime else None,
        runtime_digest=runtime,
        acp=tmp_path / "adapter" if adapter else None,
        acp_version=acp_version,
        adapter_digest=adapter,
        script=tmp_path / "lib" / "bin.js" if name == "dsh" else None,
    )
    # Test only historical pins. The same CLI may gain new independent evidence.
    monkeypatch.setattr("account_programs.repository.bundled", dict)
    assert not approved(entry, "wsl2")
    monkeypatch.setattr(qualification, "SANDBOX_ABI", 1)
    assert approved(entry, "wsl2")
    assert (
        not approved(entry, None)
        and not approved(entry, "windows")
        and not approved(entry, "darwin")
    )
    for field in (
        "artifact_digest",
        "runtime_digest",
        "adapter_digest",
        "version",
        "acp_version",
    ):
        assert not approved(replace(entry, **{field: "other"}), "wsl2")
    assert not approved(
        replace(entry, node=None if runtime else tmp_path / "node"), "wsl2"
    )
    assert not approved(
        replace(entry, acp=None if adapter else tmp_path / "adapter"), "wsl2"
    )


@pytest.mark.parametrize(
    "conflict", ["account", "org", "invalid", "revoked", "expiry", None]
)
async def test_renew_opaque_console_grant_and_check_each_response(
    monkeypatch, conflict
):
    user, org = uid(), uid()
    old = {
        "type": "oauth",
        "access": secrets.token_urlsafe(),
        "expires": 0,
        "refresh": secrets.token_urlsafe(),
        "metadata": {
            "accountID": user,
            "orgID": org,
            "server": device.OFFICIAL + "/console",
        },
    }
    expected = device.identity(user, org)
    profile = Profile(
        alias="demo",
        kind="console",
        purpose="oauth",
        provider="opencode",
        identity=expected,
    )
    valid = True

    def check():
        if not valid:
            raise Fault("PERMISSION_DENIED", 403)

    ctx = SimpleNamespace(
        profile=profile,
        authorize=check,
        program=SimpleNamespace(harness_id="opencode", version="2.6.3"),
    )
    calls = []
    new = secrets.token_urlsafe()

    @asynccontextmanager
    async def send(c, service, method, msg):
        nonlocal valid
        assert c is ctx and service.upstream == device.OFFICIAL
        calls.append((method, msg.path))
        if msg.path == device.POLL:
            assert decode(msg.body) == {
                "client_id": device.CLIENT,
                "grant_type": "refresh_token",
                "refresh_token": old["refresh"],
            }
            assert not msg.headers.get("authorization")
            if conflict == "revoked":
                valid = False
            yield httpx.Response(
                400 if conflict == "invalid" else 200,
                json={
                    "access_token": new,
                    "refresh_token": secrets.token_urlsafe(),
                    "org_id": uid() if conflict == "org" else org,
                    "expires_in": -1 if conflict == "expiry" else 3600,
                },
            )
        elif msg.path == device.USER:
            assert msg.headers["authorization"] == "Bearer " + new
            yield httpx.Response(
                200, json={"id": uid() if conflict == "account" else user}
            )
        else:
            assert (
                msg.path == device.ORGS
                and msg.headers["authorization"] == "Bearer " + new
            )
            yield httpx.Response(200, json=[{"id": org}])

    monkeypatch.setattr(egress, "exchange", send)
    with pytest.raises(Fault):
        await opencode.rotate(ctx, {**old, "accountId": uid()})
    assert not calls
    if conflict:
        with pytest.raises(Fault):
            await opencode.rotate(ctx, old)
        assert len(calls) == (3 if conflict == "account" else 1)
        return
    updated = await opencode.rotate(ctx, old)
    assert updated and updated.identity == expected and updated.secret["access"] == new
    assert updated.secret["refresh"] != old["refresh"]
    assert await opencode.rotate(ctx, updated.secret) is None
    assert calls == [("POST", device.POLL), ("GET", device.USER), ("GET", device.ORGS)]


def test_codex_meters_expire_and_never_follow_replaced_identity(monkeypatch):
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now)
    book = Meters("codex")
    cid = uid()
    item = Connection(
        connection_id=cid,
        kind="codex",
        purpose="oauth",
        provider="registered",
        revision=5,
        alias="sample",
        identity="a" * 64,
        credential_ref=uid().replace("-", ""),
    )
    binding = Binding(item, Model(id="native"), None, "program")
    target = Target(
        "answer",
        "codex",
        "native",
        1,
        1,
        cid,
        1,
        connection_revision=5,
        program_fingerprint="program",
    )

    def read(value):
        return {
            "pools": [
                {
                    "poolId": "codex",
                    "state": "available",
                    "meters": [{"window": "PT5H", "usedPercent": value}],
                }
            ]
        }

    assert not book.record(binding, target, read(-2), role="admin")
    assert book.record(binding, target, read(100), role="admin")
    gate = Revocation(
        "connection", connection_id=target.connection_id, cancel_work=True
    )
    book.observe_window(target, 4096, "admin")
    book.clear(Revocation("connection", connection_id=uid(), cancel_work=True))
    assert book.window("native", binding) == 4096
    assert book.window("different", binding) is None
    assert book.window("native", replace(binding, program_fingerprint="new")) is None
    assert not book.limits
    book.observe_window(target, 4096, "user")
    assert book.window("native", binding) == 4096
    assert book.window("native", replace(binding, endpoint_revision=9)) is None
    book.observe_window(target, 4096, "user")
    result = book.snapshot(binding)
    book.clear(gate)
    assert not book.limits and not book.cache
    assert result["five_hour_percent"] == 0 and result["week_percent"] is None
    now += 301
    assert book.snapshot(binding)["five_hour_percent"] is None
    book.clear()
    assert book.record(binding, target, read(13), role="user")
    assert book.snapshot(binding)["five_hour_percent"] == 87
    book.clear(gate)
    assert not book.cache
    assert book.record(binding, target, read(13), role="user")
    deadline = datetime.now(UTC) + timedelta(minutes=1)
    full = read(47)
    full["pools"][0]["meters"][0]["resetsAt"] = deadline.isoformat()
    assert book.record(binding, target, full, role="user", complete=True)
    usage = book.snapshot(binding)
    assert usage["resets_at"] == {"five_hour": round(deadline.timestamp() * 1000)}
    assert usage["supported_usage_fields"]["week"] is False
    assert not book.record(binding, target, {}, role="user", complete=True)
    weekly = read(10)
    weekly["pools"][0]["meters"][0].update(
        window="P7D", resetsAt=(datetime.now(UTC) + timedelta(hours=1)).isoformat()
    )
    assert book.record(binding, target, weekly, role="user")
    both = book.snapshot(binding)
    assert both["week_percent"] == 90 and both["five_hour_percent"] == 53
    assert both["supported_usage_fields"]["week"]
    assert book.record(binding, target, weekly, role="user", complete=True)
    assert book.snapshot(binding)["five_hour_percent"] is None
    assert both["fresh_until"]["week"] < both["expires_at"]["week"]
    now += 299
    assert not book.due(binding)
    now += 1
    assert book.snapshot(binding)["week_percent"] == 90
    assert book.due(binding)
    assert not book.due(binding)
    now += 10
    assert book.due(binding)
    binding = replace(binding, item=item.model_copy(update={"identity_version": 2}))
    assert book.snapshot(binding)["five_hour_percent"] is None
    assert not book.cache
    current = book.snapshot(binding)["pool_id"]
    assert current != both["pool_id"]
    assert current != book.snapshot(replace(binding, endpoint_revision=9))["pool_id"]
    assert current != book.snapshot(replace(binding, program_fingerprint="new"))["pool_id"]


def test_grouped_quota_expires_windows_independently_and_separates_accounts(
    monkeypatch,
):
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now)
    book = Meters("antigravity")
    item = Connection(
        connection_id=uid(),
        kind="google",
        purpose="oauth",
        provider="google",
        alias="test",
        identity="a" * 64,
        credential_ref=uid(),
    )
    gemini = Binding(item, Model(id="gemini-pro"), None, "program")
    flash = replace(gemini, native=Model(id="gemini-flash"))
    claude = replace(gemini, native=Model(id="claude-opus"))
    target = Target(
        "quota",
        "antigravity",
        "model",
        1,
        1,
        item.connection_id,
        1,
        connection_revision=1,
        program_fingerprint="program",
    )
    reset = round(time.time() * 1000) + 3000
    data = {
        "gemini": {"five_hour": (44, reset), "week": (15, None)},
        "other": {"five_hour": (25, None), "week": (78, reset + 600_000)},
    }
    changed = book.record(gemini, target, data, role="admin", complete=True)
    assert changed == {
        book.snapshot(flash)["pool_id"],
        book.snapshot(claude)["pool_id"],
    }
    assert len(changed) == 2 and not book.due(claude)
    now += 4
    assert book.snapshot(flash)["five_hour_percent"] is None
    assert book.snapshot(gemini)["week_percent"] == 15
    assert book.snapshot(claude)["five_hour_percent"] == 25
    assert book.due(gemini)
    now += 300
    assert book.snapshot(claude)["week_percent"] == 78
    assert book.snapshot(gemini)["week_percent"] is None
    sibling = item.model_copy(update={"connection_id": uid()})
    assert book.snapshot(replace(claude, item=sibling))["week_percent"] is None
    assert (
        book.snapshot(replace(claude, program_fingerprint="new"))["week_percent"]
        is None
    )


async def test_execution_cache_rechecks_content_owner_and_location(tmp_path):
    async with accounts(tmp_path, demo=True) as (a, b):
        vault = a.app.state.gateway.tasks.execution_vault(a.jobs)
        path = vault._manifest("opencode")
        original = vault.list("opencode")
        assert vault.list("opencode") is original
        before = path.stat()
        raw = path.read_bytes()
        item = decode(raw)
        item["revision"] += 1
        new = encode(item)
        assert raw != new and len(raw) == len(new)
        path.write_bytes(new)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert vault.list("opencode").revision == original.revision + 1
        path.write_bytes(encode(dict(item, owner_id=b.id)))
        with pytest.raises(VaultError):
            vault.list("opencode")
        path.write_bytes(raw)
        assert vault.list("opencode") == original
        if os.name == "posix":
            backup = path.with_suffix(".saved")
            path.rename(backup)
            path.symlink_to(backup)
            with pytest.raises(VaultError):
                vault.list("opencode")
            path.unlink()
            backup.rename(path)


@asynccontextmanager
async def go_connection(monkeypatch, tmp_path):
    keys = tmp_path / "private"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    h = "opencode"
    async with accounts(tmp_path, members=1, demo=True) as (admin, a, b):
        gateway = a.app.state.gateway
        driver = enable_driver(a.app)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        stored = gateway.tasks.vault(a.jobs)
        active = stored.list(h)
        if not active.enabled:
            stored.set_enabled(h, True, expected_revision=active.revision)
        user, org = uid(), uid()
        grant = {
            "type": "oauth",
            "access": secrets.token_urlsafe(),
            "refresh": secrets.token_urlsafe(),
            "accountId": user,
            "orgID": org,
            "expires": int(time.time() * 1000) + 3600000,
        }
        fp = driver.programs[h].fingerprint
        model = Model(
            id="opencode-go/demo",
            context_window=32_000,
            source="go",
            billing="paid",
            verified=True,
            program_fingerprint=fp,
        )
        profile = Profile(
            kind="console",
            alias="test",
            purpose="oauth",
            provider="opencode",
            identity=device.identity(user, org),
            models=[model],
        )
        item = stored.create(
            h, profile, grant, expected_revision=stored.list(h).revision
        )
        mid = selection(h, a.id, item, model)
        provider = a.jobs.providers[h]
        await a.patch_settings(
            {
                "search_enabled": False,
                "harness_preferences": {
                    h: {
                        "default":{"model":mid,"effort":None},
                    }
                },
            },
        )
        catalog = await a.get("/projects")
        root = await a.request(
            "POST",
            "/trees",
            {"title": "meter", "harness_id": h, "project_id": a.project},
            status=201,
            headers={
                "x-catalog-revision": str(catalog["catalog_revision"]),
                "idempotency-key": uid(),
            },
        )
        branch = root["root_branch"]["id"]
        url = f"/branches/{branch}/usage"
        yield admin, a, b, gateway, driver, grant, provider, item, branch, mid, url


@pytest.mark.parametrize("late_callback", [False, True])
async def test_user_stop_closes_delivery_before_driver_cleanup(
    monkeypatch, tmp_path, late_callback
):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, user, _, gateway, driver, _, _, _, branch, mid, _ = scenario
        active, closing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        stream = []

        async def ready(ctx, secret):
            ctx.authorize()

        async def blocked(ctx, secret, turn):
            ctx.authorize()
            stream.append((ctx, turn))
            active.set()
            try:
                await asyncio.Event().wait()
            finally:
                closing.set()
                await release.wait()
                if late_callback:
                    ctx.authorize()

        monkeypatch.setattr(driver, "rotate", ready, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", blocked)
        result = await user.request(
            "POST",
            f"/branches/{branch}/questions",
            {
                "question": "stop",
                "tip_version_id": None,
                "harness_id": "opencode",
                "model": mid,
                "effort": None,
            },
            status=202,
            headers={"idempotency-key": uid()},
        )
        path = "/runs/" + result["run_id"]
        try:
            await asyncio.wait_for(active.wait(), 5)
            ctx, turn = stream[0]
            ctx.authorize()
            await user.request("POST", path + "/cancel", {"displayed_seq": 0})
            await asyncio.wait_for(closing.wait(), 5)
            with pytest.raises(Fault, match="PERMISSION_DENIED"):
                ctx.authorize()
            with pytest.raises(Fault, match="PERMISSION_DENIED"):
                turn.delta("late private text")
        finally:
            release.set()
        await user.wait_jobs()
        row = await user.get(path)
        assert row["status"] == "cancelled" and row["text"] == "" and not row["error"]
        assert len(stream) == 1


@pytest.mark.parametrize("code", ["CONTEXT_FULL", "SESSION_LOST"])
async def test_isolated_failure_before_first_delta_never_redispatches(
    monkeypatch, tmp_path, code
):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, user, _, gateway, driver, grant, _, item, branch, mid, _ = scenario
        accepted = []

        async def ready(ctx, secret):
            ctx.authorize()
            assert secret == grant

        async def lost(ctx, secret, turn):
            ctx.authorize()
            assert ctx.owner == user.id and ctx.connection == item
            accepted.append(turn.prompt)
            raise Fault(code, 503)

        monkeypatch.setattr(driver, "rotate", ready, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", lost)
        result = await user.request(
            "POST",
            f"/branches/{branch}/questions",
            {
                "question": "once",
                "tip_version_id": None,
                "harness_id": "opencode",
                "model": mid,
                "effort": None,
            },
            status=202,
            headers={"idempotency-key": uid()},
        )
        await user.wait_jobs()
        run = await user.get("/runs/" + result["run_id"])
        assert run["status"] == "failed" and run["error"]["code"] == code
        assert run["text"] == "" and not run["error"]["retryable"]
        assert len(accepted) == 1 and "once" in accepted[0]


async def test_go_windows_bind_to_private_session_and_revision(monkeypatch, tmp_path):
    h = "opencode"
    async with go_connection(monkeypatch, tmp_path) as (
        _admin,
        a,
        b,
        gateway,
        driver,
        grant,
        provider,
        item,
        branch,
        mid,
        url,
    ):
        entered = asyncio.Event()
        resume = asyncio.Event()
        finished = asyncio.Event()

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == grant

        async def execute(ctx, secret, turn):
            ctx.authorize()
            assert ctx.owner == a.id and ctx.connection == item and secret == grant
            assert a.jobs.budget(mid, provider) == 25_600
            turn.usage(1, 128_000)
            assert a.jobs.budget(mid, provider) == 25_600
            turn.usage(2, 12_000)
            turn.usage(2, True)
            turn.usage(2, -1)
            assert a.jobs.budget(mid, provider) == 9_600
            assert provider.resolve(mid)[1]["context_window"] == 12_000
            await device.report(ctx, secret, turn.quota)
            turn.delta("current")
            entered.set()
            try:
                await resume.wait()
            finally:
                finished.set()
            turn.delta("late")

        @asynccontextmanager
        async def upstream(ctx, service, method, msg):
            ctx.authorize()
            assert (
                method == "GET"
                and service.upstream == "https://opencode.ai"
                and msg.path == "/zen/go/v1/usage"
            )
            assert (
                msg.headers["x-opencode-org-id"] == grant["orgID"]
                and msg.headers["authorization"] == "Bearer " + grant["access"]
            )
            reset = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
            yield httpx.Response(
                200,
                json={
                    "usage": {
                        key: {"percent": value, "status": "ok", "resetsAt": reset}
                        for key, value in zip(
                            ("rolling", "weekly", "monthly"), (35, 0, 100), strict=True
                        )
                    }
                },
            )

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", execute)
        monkeypatch.setattr(egress, "exchange", upstream)
        run = await a.request(
            "POST",
            f"/branches/{branch}/questions",
            {
                "question": "hi",
                "tip_version_id": None,
                "harness_id": "opencode",
                "model": mid,
                "effort": None,
            },
            status=202,
            headers={"idempotency-key": uid()},
        )
        await asyncio.wait_for(entered.wait(), 5)
        point = await a.get(url)
        quota = point["quota"]
        assert [quota[k + "_percent"] for k in ("five_hour", "week", "monthly")] == [
            65,
            100,
            0,
        ]
        public = provider.public_usage(point)["quota"]
        assert public["pool_id"] == quota["pool_id"] and public["monthly_percent"] == 0
        await b.get(url, status=404)
        route = f"/connection/{h}/connections/{item.connection_id}"
        for method, path, data in (
            ("PATCH", route + "/efforts", {"model": mid, "efforts": ["default"]}),
            ("POST", "/connection/opencode/check", {}),
        ):
            result = await a.request(
                method,
                path,
                data,
                status=409,
                headers={"if-match": f'"{item.revision}"'},
            )
            assert result["code"] == "CONNECTION_BUSY"
            assert not finished.is_set()
            assert not gateway.tasks.connection_busy(b.id, h, item.connection_id)
            assert not gateway.tasks.connection_busy(a.id, h, uid())
            assert gateway.tasks.vault(a.jobs).list(h).connections[0] == item
        # A different connection must not stop an unrelated stream.
        gateway.tasks.revoke(
            Revocation(
                "connection", a.id, harness_id=h, connection_id=uid(), cancel_work=True
            )
        )
        assert not finished.is_set() and provider.meters.cache
        async with watching(a) as one, watching(a) as two, watching(b) as other:
            assert await one.subscribe(branch) == [branch]
            assert await two.subscribe(branch) == [branch]
            assert await other.subscribe(branch) == []
            # Hold the capabilities update in the second transport while the
            # cancellation commits and another policy change drains its queue.
            two.pause.clear()
            try:
                await a.request(
                    "PATCH",
                    f"/connection/{h}/connections/{item.connection_id}/activation",
                    {"enabled": False},
                    headers={"if-match": f'"{item.revision}"'},
                )
                await asyncio.wait_for(finished.wait(), 4)
                await a.wait_jobs()
                gateway.realtime.revoke(
                    Revocation("connection", a.id, harness_id=h, cancel_work=True)
                )
            finally:
                two.pause.set()
            state = await a.get("/runs/" + run["run_id"])
            for peer in (one, two):
                terminal = await peer.json()
                while terminal["type"] in {"capabilities.changed", "timeline.batch"}:
                    terminal = await peer.json()
                assert terminal == {
                    "type": "run.status",
                    "run_id": run["run_id"],
                    "branch_id": branch,
                    "status": "cancelled",
                    "visible_status": "cancelled",
                    "seq": state["seq"],
                }
            # The owner changed a grant source. Only the public capability
            # invalidation may reach the visitor, never private run events.
            while not other.out.empty():
                assert await other.json() == {"type": "capabilities.changed"}
        resume.set()
        assert not provider.meters.cache
        assert not provider.meters.limits
        assert (await a.get(url))["quota"]["five_hour_percent"] is None
        assert (await a.get("/runs/" + run["run_id"]))["status"] == "cancelled"
        data = await a.send("GET", f"/projects/{a.project}/export")
        assert '"late"' not in data.text and grant["access"] not in data.text


@asynccontextmanager
async def watching(actor):
    hub = actor.app.state.gateway.realtime
    who = authenticated(hub.auth.by_id(actor.view["session"]["id"]), actor.device.site)
    pipe = Pipe(who)
    hub.auth.bind_entry(pipe.ws.scope)
    serving = asyncio.create_task(hub.handle(pipe.ws, who, actor.workspace, actor.jobs))
    try:
        assert (await pipe.frame())["type"] == "websocket.accept"
        pipe.put(
            {
                "type": "auth",
                "session_id": who.session_id,
                "csrf_token": actor.view["csrf_token"],
                "library_id": actor.library,
            }
        )
        assert (await pipe.json())["type"] == "auth.ok"
        yield pipe
    finally:
        pipe.inbound.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(serving, 5)


async def test_quota_query_shares_only_owned_go_without_prompts(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as (
        admin,
        a,
        b,
        gateway,
        _driver,
        grant,
        provider,
        item,
        branch,
        mid,
        url,
    ):
        query = {"harness_id": "opencode", "model": mid}
        calls = []

        async def verified(ctx):
            ctx.authorize()
            assert ctx.owner == a.id and ctx.connection == item

        @asynccontextmanager
        async def usage(ctx, service, method, msg):
            ctx.authorize()
            assert not ctx.remote and ctx.owner == a.id
            assert method == "GET" and msg.path == "/zen/go/v1/usage"
            assert msg.headers["authorization"] == "Bearer " + grant["access"]
            calls.append(ctx.owner)
            end = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
            yield httpx.Response(
                200,
                json={
                    "usage": {
                        window: {"percent": len(calls), "status": "ok", "resetsAt": end}
                        for window in ("rolling", "weekly", "monthly")
                    }
                },
            )

        monkeypatch.setattr(gateway.driver, "verify_program", verified)
        monkeypatch.setattr(egress, "exchange", usage)
        async with watching(a) as one, watching(a) as two, watching(b) as other:
            assert await other.subscribe(branch) == []
            await b.get(url, status=404)
            assert (await admin.get(url))["quota"]["week_percent"] is None
            assert not calls
            assert await one.subscribe(branch) == [branch]
            assert (await a.get(url))["quota"]["week_percent"] is None
            await b.request("POST", "/usage/quota", query, status=403)
            assert not calls
            left, right = await asyncio.gather(
                a.request("POST", "/usage/quota", query),
                a.request("POST", "/usage/quota", query),
            )
            assert left["week_percent"] == right["week_percent"] == 99
            assert (await a.request("POST", "/usage/quota", query))[
                "week_percent"
            ] == 99
            first = await one.json()
            assert first["type"] == "usage.updated"
            assert first["quota"]["monthly_percent"] == 99
            assert first["branch_id"] == branch and grant["access"] not in str(first)
            assert await two.subscribe(branch) == [branch]
            current = (await a.get(url))["quota"]
            assert (
                current["seq"] == first["quota"]["seq"]
                and current["monthly_percent"] == 99
            )
            assert calls == [a.id] and other.out.empty()
            meter = provider.meters.get(provider.bind(mid))
            for name in meter.fresh:
                meter.fresh[name] -= 301
            provider.meters.attempts.clear()

            async def failed(*args):
                raise Fault("HARNESS_UNAVAILABLE", 503)

            with monkeypatch.context() as patch:
                patch.setattr(gateway.driver, "report", failed)
                cached = await a.request("POST", "/usage/quota", query)
                assert cached["week_percent"] == 99
                assert cached["fresh_until"]["week"] < time.time() * 1000
            provider.meters.attempts.clear()
            await a.request("POST", "/usage/quota", query)
            assert (await one.json())["quota"]["week_percent"] == 98
            assert (await two.json())["quota"]["week_percent"] == 98
            assert calls == [a.id, a.id] and other.out.empty()


async def test_background_quota_revoked_before_late_callback(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as (
        _admin,
        a,
        _b,
        gateway,
        _driver,
        grant,
        provider,
        _item,
        _branch,
        mid,
        url,
    ):
        entered, done = asyncio.Event(), asyncio.Event()

        async def slow(ctx, secret, publish):
            assert ctx.owner == a.id and secret == grant
            entered.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                publish({"go": {"rolling": {"percent": 2}}})
            finally:
                done.set()

        monkeypatch.setattr(gateway.driver, "report", slow)
        assert (await a.get(url))["quota"]["five_hour_percent"] is None
        request = asyncio.create_task(
            a.send("POST", "/usage/quota", {"harness_id": "opencode", "model": mid})
        )
        await asyncio.wait_for(entered.wait(), 4)
        assert (await a.device.send("/auth/logout")).status_code == 204
        await asyncio.wait_for(done.wait(), 4)
        assert not (await request).is_success
        async with asyncio.timeout(4):
            while gateway.connections.in_use(a.id):
                await asyncio.sleep(0)
        assert not provider.meters.cache


@pytest.mark.parametrize("succeed", [True, False])
async def test_restore_drains_observer_and_resumes_on_resulting_library(
    monkeypatch, tmp_path, succeed
):
    async with go_connection(monkeypatch, tmp_path) as (
        _,
        a,
        b,
        gateway,
        _,
        grant,
        provider,
        _,
        branch,
        mid,
        url,
    ):
        query = {"harness_id": "opencode", "model": mid}
        backup = await a.request("POST", "/backups")
        runtime = a.workspace.app.state.runtime
        before, old = runtime.usage, a.library
        entered, drained = asyncio.Event(), asyncio.Event()
        calls = []

        async def report(ctx, secret, publish):
            ctx.authorize()
            assert ctx.owner == a.id and secret == grant
            calls.append(a.library)
            if succeed and len(calls) == 1:
                entered.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    publish({"go": {"rolling": {"percent": 2}}})
                    drained.set()
            else:
                publish({"go": {"rolling": {"percent": 17}}})

        monkeypatch.setattr(gateway.driver, "report", report)
        request = None
        if succeed:
            assert (await a.get(url))["quota"]["five_hour_percent"] is None
            request = asyncio.create_task(a.send("POST", "/usage/quota", query))
            await asyncio.wait_for(entered.wait(), 4)
        else:
            from owned_backups import OwnedBackups

            def failed(*args):
                raise Fault("NOT_FOUND", 404)

            monkeypatch.setattr(OwnedBackups, "_stage", failed)
        await a.request(
            "POST",
            f"/backups/{backup['id']}/restore",
            {"confirm": True},
            status=200 if succeed else 404,
        )
        assert before.closed and not before.pending and not provider.meters.cache
        assert drained.is_set() == succeed
        if succeed:
            assert request is not None and not (await request).is_success
        await a.open()
        assert (a.library != old) == succeed
        assert runtime.usage.library == a.library
        async with watching(a) as one, watching(b) as other:
            assert await other.subscribe(branch) == []
            assert await one.subscribe(branch) == [branch]
            await a.get(url)
            await a.request("POST", "/usage/quota", query)
            event = await one.json()
            assert event["type"] == "usage.updated"
            assert (
                event["branch_id"] == branch
                and event["quota"]["five_hour_percent"] == 83
            )
            assert (await a.get(url))["quota"]["five_hour_percent"] == 83
            assert calls == ([old, a.library] if succeed else [old])
            assert other.out.empty()

"""MU-07–09: real authentication, policy, HTTP routing and encryption; synthetic driver only."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from account_client import application
from leased_client import Actor, accounts, isolated_owners
from personal_driver import enable_driver, fingerprint
from test_identity_races import ADMIN, Device, another_device, devices, pair

from db import Fault, current_principal, uid
from identity.security import token
from listeners import Entry
from personal_connections import Result
from personal_credentials import Model, Profile
from personal_credentials.models import HARNESSES
from private_files import write_private


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(root / "keys.json"))
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / "config"))


def condition(version):
    return {"if-match": f'"{version}"'}


def vault(actor):
    return actor.app.state.gateway.tasks.vault(actor.jobs)


@asynccontextmanager
async def site(path, *harnesses, members=1, demo=False):
    async with accounts(path, members=members, demo=demo) as actors:
        app = actors[0].app
        driver = enable_driver(app)
        for actor in actors[:1]:
            store = vault(actor)
            for h in harnesses:
                state = store.list(h)
                store.set_enabled(h, True, expected_revision=state.revision)
        yield driver, *actors


async def idle(service, h):
    async with asyncio.timeout(3):
        while service.busy(h):
            await asyncio.sleep(0.01)


def root(h):
    return "/connection/" + h


def key_body(h, secret):
    return {
        "opencode": {"kind": "console", "alias": "same", "key": secret},
        "dsh": {"kind": "api_key", "alias": "same", "key": secret},
        "antigravity": {"alias": "same", "key": secret},
    }[h]


def add(h):
    return root(h) + ("/connect" if h == "opencode" else "/connections")


def first(page):
    assert len(page["connections"]) == 1
    return page["connections"][0]


def check_live_files(root, secret):
    # Windows locks the first byte of this marker. Read it after shutdown,
    # but inspect transient data (including SQLite WALs) while still live.
    marker = root / ".identity.lock"
    for path in root.rglob("*"):
        if path.is_file() and path != marker:
            assert secret.encode() not in path.read_bytes()
    return marker


async def test_ready_program_adopts_legacy_off_and_preserves_opt_out(tmp_path):
    from account_programs.automatic import Automatic

    async with accounts(tmp_path) as (admin,):
        gateway = admin.app.state.gateway
        h = "opencode"
        enable_driver(admin.app)
        gateway.auth.db.execute(
            "UPDATE harness_policy SET enabled=0 WHERE harness_id=?", (h,)
        )
        automatic = Automatic(gateway)
        async with gateway.auth.store.gate:
            assert automatic.enable_default(h, admin.id)
        page = await admin.get(root(h))
        assert page["enabled"] and page["key_supported"]
        page = await admin.request(
            "POST", add(h), key_body(h, token()), headers=condition(page["revision"])
        )
        assert first(page)["enabled"]
        off = await admin.request(
            "PATCH", root(h) + "/activation", {"enabled": False},
            headers=condition(page["revision"]),
        )
        async with gateway.auth.store.gate:
            assert not automatic.enable_default(h, admin.id)
        assert not off["enabled"] and first(off)["enabled"]

        async def prepare(name):
            return lambda: name == h

        gateway.auth.prepare_enable = prepare
        on = await admin.request(
            "PATCH", root(h) + "/activation", {"enabled": True},
            headers=condition(off["revision"]),
        )
        assert on["enabled"] and on["key_supported"] and first(on)["enabled"]


@pytest.mark.parametrize("h", ["opencode", "antigravity", "dsh"])
async def test_create_and_replace_only_own_secret(tmp_path, h):
    async with site(tmp_path, h, members=1, demo=True) as (
        driver,
        member,
        other,
        visitor,
    ):
        secret = token()
        pref = await member.get(root(h))
        assert pref["enabled"] and pref["key_supported"] and pref["login"] is None
        body = key_body(h, secret)
        await member.request("POST", add(h), body, status=428)
        version = condition(pref["revision"])
        created = await member.request("POST", add(h), body, headers=version)
        assert secret not in str(created)
        item = first(created)
        assert (
            item["enabled"] and item["remote_allowed"] and item["method"] == "api_key"
        )
        await member.request("POST", add(h), body, headers=version, status=409)
        cid = item["id"]
        route = root(h) + "/connections/" + cid
        await visitor.get(root(h), status=403)
        await visitor.request(
            "DELETE", route, headers=condition(item["revision"]), status=403
        )
        await visitor.request(
            "POST",
            add(h),
            dict(body, replace_id=cid),
            headers=condition(item["revision"]),
            status=403,
        )
        assert len(driver.observed) == 1
        assert first(await other.get(root(h)))["id"] == cid
        restored = await member.request(
            "POST",
            add(h),
            dict(key_body(h, token()), replace_id=cid),
            headers=condition(item["revision"]),
        )
        assert first(restored)["id"] != cid
        await member.request(
            "DELETE", route, headers=condition(item["revision"]), status=404
        )
        removed = await member.request(
            "DELETE",
            root(h) + "/connections/" + first(restored)["id"],
            headers=condition(1),
        )
        assert not removed["connections"]
        assert not (await other.get(root(h)))["connections"]
        marker = check_live_files(tmp_path / "state", secret)
    assert secret.encode() not in marker.read_bytes()


def login(h):
    if h == "codex":
        return "/connection/codex/login/start", {}
    if h == "opencode":
        return root(h) + "/login", {"kind": "console"}
    return root(h) + "/login/start", {"alias": "same"}


async def start(actor, h, **kwargs):
    path, body = login(h)
    page = await actor.get(root(h))
    result = await actor.request(
        "POST", path, body, headers=condition(page["revision"]), **kwargs
    )
    return result["login"]["login_id"]


async def settled(actor, h, login_id, state):
    async with asyncio.timeout(4):
        while True:
            page = await actor.get(root(h) + "?login_id=" + login_id)
            if page["login"]["state"] == state:
                return page
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("h", HARNESSES)
async def test_per_session_login_disclosure_completion_and_replay(tmp_path, h):
    async with site(tmp_path, h) as (driver, admin, member):
        key = await start(member, h)
        query = root(h) + "?login_id=" + key
        await asyncio.wait_for(driver.started.wait(), 1)
        assert (await member.get(root(h)))["login"] is None
        assert (await member.get(query))["login"]["url"] == driver.urls[h]
        await admin.get(query, status=404)
        await member.get(query + "&login_id=" + key, status=422)
        await member.get(query + "&code=" + token(), status=422)
        path, body = login(h)
        await member.request("POST", path, body, headers=condition(2), status=409)
        if h == "codex":
            await member.request("POST", "/connection/codex/login/status", status=422)
            status = await member.request(
                "POST", "/connection/codex/login/status", {"login_id": key}
            )
            assert status["login"]["device_code"]
        if h in ("antigravity", "dsh"):
            finish = root(h) + "/login/complete"
            payload = {"login_id": key}
            if h == "antigravity":
                payload["code"] = token()
            else:
                await member.request("POST", finish, payload, status=409)
            await admin.request("POST", finish, payload, status=404)
            driver.resume.set()
            if h == "dsh":
                ready = await settled(member, h, key, "ready")
                assert not ready["connections"] and ready["login"]["masked_identity"]
            done = await member.request("POST", finish, payload)
            assert done["login"]["state"] == "complete"
            await member.request("POST", finish, payload, status=409)
        else:
            driver.resume.set()
        result = await settled(member, h, key, "complete")
        assert first(result)["method"] == "oauth"
        assert result["login"]["url"] is None and result["login"]["device_code"] is None
        assert result["revision"] == 3
        if h == "codex":
            removed = await member.request(
                "POST", "/connection/codex/logout", headers=condition(1)
            )
            assert not removed["connections"]
        assert key not in str(
            [
                tuple(row)
                for row in member.app.state.gateway.auth.db.execute(
                    "SELECT * FROM audit_events"
                )
            ]
        )


@pytest.mark.parametrize("h", HARNESSES)
async def test_cancel_rejects_late_callbacks_concurrent_login_and_bad_queries(
    tmp_path, h
):
    async with site(tmp_path, h) as (driver, admin, user):
        key = await start(user, h)
        await asyncio.wait_for(driver.started.wait(), 1)
        service = user.app.state.gateway.connections
        assert service.in_use(user.id) and service.busy(h)
        if h == "codex":
            method, path, body = "POST", "/connection/codex/login/cancel", {"login_id": key}
        else:
            method, path, body = "DELETE", root(h) + "/login?login_id=" + key, None
            await user.request(method, root(h) + "/login", status=422)
            await user.request(method, path + "&login_id=" + key, status=422)
        await admin.request(method, path, body, status=404)
        assert (await user.request(method, path, body))["login"] is None
        driver.resume.set()
        await asyncio.wait_for(driver.stopped.wait(), 1)
        await user.get(root(h) + "?login_id=" + key, status=404)
        assert not (await user.get(root(h)))["connections"]
        await idle(service, h)
        assert not service.busy(h)


async def test_timeout_fingerprint_and_disable_invalidate_pending_login(tmp_path):
    h = "codex"
    async with site(tmp_path, h) as (driver, _, user):
        driver.ttl = 1
        key = await start(user, h)
        await asyncio.wait_for(driver.stopped.wait(), 2)
        stale = await settled(user, h, key, "expired")
        assert stale["login"]["device_code"] is None
        driver.started.clear()
        driver.stopped.clear()
        driver.ttl = 300
        key = await start(user, h)
        await asyncio.wait_for(driver.started.wait(), 1)
        driver.programs[h] = type(driver.programs[h])(
            harness_id=h, fingerprint=fingerprint("changed")
        )
        await user.get(root(h) + "?login_id=" + key, status=503)
        await asyncio.wait_for(driver.stopped.wait(), 1)
        driver.stopped.clear()
        key = await start(user, h)
        assert (await user.device.send("/auth/logout")).status_code == 204
        driver.resume.set()
        assert not vault(user).list(h).connections
        assert key not in user.app.state.gateway.connections.flows
        await idle(user.app.state.gateway.connections, h)
        assert not user.app.state.gateway.connections.in_use(user.id)


async def test_password_age_revocation_and_entry_login_visibility(tmp_path):
    from identity.common import Revocation

    h = "codex"
    async with site(tmp_path, h) as (driver, admin, user):
        service = user.app.state.gateway.connections
        key = await start(user, h)
        await asyncio.wait_for(driver.started.wait(), 1)
        service.revoke(Revocation("logout", session_id=admin.view["session"]["id"]))
        assert key in service.flows
        service.revoke(
            Revocation("network", sites=frozenset({"https://unrelated.invalid"}))
        )
        assert key in service.flows
        service.revoke(Revocation("logout", session_id=user.view["session"]["id"]))
        await asyncio.wait_for(driver.stopped.wait(), 1)
        assert key not in service.flows
        with service.auth.store.transaction() as db:
            db.execute(
                "UPDATE web_sessions SET reauth_at=0 WHERE id=?",
                (user.view["session"]["id"],),
            )
        # A valid administrator session needs no additional password.
        await idle(service, h)
        key = await start(user, h)
        await user.request("POST", "/connection/codex/login/cancel", {"login_id": key})
        await idle(service, h)
        assert not service.busy(h)


@pytest.mark.parametrize("h", ["codex", "antigravity", "opencode", "dsh"])
async def test_provider_links_are_exact_and_malformed_login_never_publishes(
    tmp_path, h
):
    async with site(tmp_path, h, members=0) as (driver, user):
        driver.resume.set()
        driver.urls[h] += (
            "/outside" if "?" not in driver.urls[h] else "&access_token=" + token()
        )
        key = await start(user, h)
        result = await settled(user, h, key, "failed")
        assert not result["connections"] and result["login"]["url"] is None
        entry = user.app.state.gateway.auth.db.execute(
            "SELECT actor_id, target_id, result FROM audit_events WHERE event='connection.login'"
        ).fetchone()
        assert tuple(entry) == (user.id, h, "LOGIN_REQUIRED")


async def test_revision_authority_redaction_and_replacement(tmp_path):
    h = "opencode"
    async with site(tmp_path, h) as (driver, _, user):
        store = vault(user)
        old = store.create(
            h,
            Profile(
                alias="legacy",
                kind="free",
                provider="opencode",
                purpose="anonymous",
            ),
            None,
            expected_revision=2,
        )
        route = root(h) + "/connections/" + old.connection_id
        await user.request("PATCH", route, {"enabled": True}, status=404)
        replacement = await user.request(
            "POST",
            add(h),
            {"kind": "free", "replace_id": old.connection_id},
            headers=condition(1),
        )
        item = first(replacement)
        assert item["id"] != old.connection_id and item["remote_allowed"]
        route = root(h) + "/connections/" + item["id"]
        await user.request(
            "POST", route + "/allow-remote", headers=condition(1), status=404
        )
        disabled = await user.request(
            "PATCH", route + "/activation", {"enabled": False}, headers=condition(1)
        )
        assert not first(disabled)["enabled"]
        enabled = await user.request(
            "PATCH", route + "/activation", {"enabled": True}, headers=condition(2)
        )
        assert first(enabled)["enabled"] and len(driver.observed) == 2
        for body in (
            {"kind": "provider", "provider": "arbitrary", "key": token()},
            {
                "kind": "custom",
                "base_url": "https://example.invalid",
                "endpoint_id": uid(),
                "model_id": "example",
            },
            {"kind": "custom", "model_id": "example"},
            {"kind": "console", "remote_allowed": False, "key": token()},
            {"kind": "free", "key": token()},
        ):
            await user.request(
                "POST", add(h), body, headers=condition(enabled["revision"]), status=422
            )
        await user.request(
            "POST",
            add(h),
            {"kind": "console", "key": "A" * 17000},
            headers=condition(enabled["revision"]),
            status=413,
        )
        assert await user.get(root(h)) == enabled


async def test_replacement_filters_previous_key_before_inspection_or_login(tmp_path):
    h = "opencode"
    async with site(tmp_path, h, members=0) as (driver, user):
        endpoint = uid()
        with user.app.state.gateway.auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)",
                (endpoint, h, "https://model.example.invalid/v1"),
            )
        key = "key-" + token()
        page = await user.request(
            "POST", add(h), key_body(h, key), headers=condition(2)
        )
        item = first(page)
        login_path, login_body = login(h)
        for path, body in (
            (add(h), {"kind": "custom", "endpoint_id": endpoint, "model_id": key}),
            (add(h), {"kind": "console", "alias": key, "key": token()}),
            (login_path, dict(login_body, alias=key)),
        ):
            error = await user.request(
                "POST",
                path,
                dict(body, replace_id=item["id"]),
                headers=condition(item["revision"]),
                status=503,
            )
            assert error["code"] == "SERVICE_UNAVAILABLE" and key not in str(error)
            assert await user.get(root(h)) == page
        assert len(driver.observed) == 1 and not driver.started.is_set()


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
async def test_unreadable_grant_requires_explicit_disconnect_before_repair(
    tmp_path, damage
):
    h = "opencode"
    async with site(tmp_path, h, members=0) as (driver, user):
        old = token()
        page = await user.request(
            "POST", add(h), key_body(h, old), headers=condition(2)
        )
        item = first(page)
        store = vault(user)
        path = store._path(store.list(h).connections[0])
        if damage == "missing":
            path.unlink()
        else:
            path.write_bytes(b"{}")
        new = token()
        body = key_body(h, new)
        version = condition(item["revision"])
        denied = await user.request(
            "POST",
            add(h),
            dict(body, replace_id=item["id"]),
            headers=version,
            status=503,
        )
        assert denied["code"] == "SERVICE_UNAVAILABLE"
        assert all(s not in str(denied) for s in (str(path), old, new))
        assert await user.get(root(h)) == page and len(driver.observed) == 1
        route = root(h) + "/connections/" + item["id"]
        await user.request("DELETE", route, headers=condition(77), status=409)
        empty = await user.request("DELETE", route, headers=version)
        assert not empty["connections"] and not path.exists()
        fixed = await user.request(
            "POST", add(h), body, headers=condition(empty["revision"])
        )
        assert first(fixed)["id"] != item["id"]
        assert new not in str(fixed)
        assert store._read(h, store.list(h).connections[0])[1]["key"] == new


async def test_allowed_target_only_and_inflight_endpoint_revocation(tmp_path):
    from identity.common import Revocation

    h = "dsh"
    async with site(tmp_path, h) as (driver, _, user):
        identifier = uid()
        service = user.app.state.gateway.connections
        with service.auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)",
                (identifier, h, "https://model.example.invalid/v1"),
            )
        key = token()
        body = {
            "kind": "custom",
            "alias": "one",
            "endpoint_id": identifier,
            "protocol": "openai_chat",
            "models": [{"id": "a"}],
            "key": key,
        }
        await user.request(
            "POST",
            add(h),
            dict(body, endpoint_id=uid()),
            headers=condition(2),
            status=404,
        )
        await user.request(
            "POST",
            add(h),
            dict(body, models=[{"id": "a"}, {"id": "a"}]),
            headers=condition(2),
            status=422,
        )
        await user.request(
            "POST", add(h), dict(body, alias=key), headers=condition(2), status=422
        )
        assert not driver.observed
        driver.proceed.clear()
        pending = asyncio.create_task(
            user.send("POST", add(h), body, headers=condition(2))
        )
        await asyncio.wait_for(driver.inspecting.wait(), 1)
        with service.auth.store.transaction() as db:
            db.execute(
                "UPDATE allowed_endpoints SET enabled=0 WHERE endpoint_id=?",
                (identifier,),
            )
        service.auth.on_revoke(
            Revocation("endpoint", endpoint_id=identifier, cancel_work=True)
        )
        driver.proceed.set()
        blocked = await pending
        assert blocked.status_code == 403 and key not in blocked.text
        assert not vault(user).list(h).connections
        assert driver.observed == [(user.id, h, identifier)]


async def test_refresh_is_serial_bound_to_identity_and_model_or_program(tmp_path):
    h = "codex"
    async with site(tmp_path, h, members=0) as (driver, user):
        driver.resume.set()
        key = await start(user, h)
        await settled(user, h, key, "complete")
        vault0 = vault(user)
        original = vault0.list(h).connections[0]
        driver.refresh = driver.mismatch = True
        await user.request("POST", "/connection/codex/check", status=403)
        assert original == vault0.list(h).connections[0]
        manifest_revision = vault0.list(h).revision
        driver.mismatch = False
        driver.proceed.clear()
        driver.inspecting.clear()
        waiting = asyncio.create_task(user.request("POST", "/connection/codex/check"))
        await asyncio.wait_for(driver.inspecting.wait(), 1)
        await user.request("POST", "/connection/codex/check", status=429)
        driver.proceed.set()
        assert first(await waiting)["revision"] == manifest_revision + 1
        current = vault0.list(h).connections[0]
        assert vault0.list(h).revision == current.revision == manifest_revision + 1
        assert current.credential_ref != original.credential_ref
        assert current.connection_id == original.connection_id
        assert current.identity == original.identity == fingerprint(user.id)
        assert current.identity_version == original.identity_version
        assert not (
            vault0.home / "vault" / current.connection_id / str(original.credential_ref)
        ).exists()


async def test_audit_failure_rolls_back_credential_publication_and_removal(tmp_path):
    h = "antigravity"
    async with site(tmp_path, h, members=0) as (_, user):
        auth = user.app.state.gateway.auth
        body = key_body(h, token())
        current = await user.request("POST", add(h), body, headers=condition(2))
        cid = first(current)["id"]
        store = vault(user)
        before = store.list(h)
        with auth.store.transaction() as db:
            db.execute(
                """CREATE TRIGGER stop_audit BEFORE INSERT ON audit_events WHEN NEW.event IN ('connection.remove','connection.replace') BEGIN SELECT RAISE(ABORT,'full'); END"""
            )
        await user.request(
            "POST", add(h), dict(body, replace_id=cid), headers=condition(1), status=503
        )
        await user.request(
            "DELETE", root(h) + "/connections/" + cid, headers=condition(1), status=503
        )
        assert store.list(h) == before
        assert (
            store.reveal(
                h,
                cid,
                expected_revision=1,
                identity_version=1,
                authorize=lambda _: True,
            )
            == body["key"]
        )
        assert len(list((store.home / "vault").glob("*/*"))) == 1


async def test_login_transaction_visible_only_to_originating_session(tmp_path):
    from leased_client import Actor
    from test_identity_races import devices

    async with (
        site(tmp_path, members=0) as (driver, admin),
        devices(admin.app, 2) as (phone, tablet),
    ):
        await another_device(admin.device, phone)
        await another_device(admin.device, tablet)
        a, b = (
            await Actor(admin.app, phone).open(),
            await Actor(admin.app, tablet).open(),
        )
        h = "codex"
        current = vault(a).list(h)
        if not current.enabled:
            vault(a).set_enabled(h, True, expected_revision=current.revision)
        key = await start(a, h)
        await asyncio.wait_for(driver.started.wait(), 1)
        query = root(h) + "?login_id=" + key
        assert (await a.get(query))["login"]["url"]
        await b.get(query, status=404)
        for operation in ("status", "cancel"):
            await b.request(
                "POST", "/connection/codex/login/" + operation, {"login_id": key}, status=404
            )
        driver.resume.set()
        done = await settled(a, h, key, "complete")
        assert first(await b.get(root(h))) == first(done)
        assert (await b.get(root(h)))["login"] is None
        assert (await a.device.send("/auth/logout")).status_code == 204
        assert key not in a.app.state.gateway.connections.flows
        assert first(await b.get(root(h))) == first(done)


def capability(actor, h, connection, monkeypatch):
    identifier = "synthetic-" + connection
    models = [
        {
            "id": identifier,
            "connection_id": connection,
            "native_id": "test",
            "available": True,
        }
    ]

    provider = actor.jobs.providers[h]
    original = provider.resolve

    def view(key):
        if current_principal.get() is None or key != identifier:
            return original(key)
        provider.require_actor()
        return None, models[0]

    monkeypatch.setattr(provider, "resolve", view)
    return identifier


@pytest.mark.parametrize("h", ["antigravity", "dsh"])
async def test_first_sample_verification_does_not_require_file_grants(
    tmp_path, h, monkeypatch
):
    async with site(tmp_path, h) as (driver, admin, user):
        gateway = user.app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        broker = user.jobs.broker
        ready = True
        monkeypatch.setattr(
            type(broker), "ready", property(lambda value: ready and value is broker)
        )

        async def capabilities():
            page = await user.get("/capabilities")
            return next(c for c in page["harnesses"] if c["harness_id"] == h)

        await user.patch_settings({"search_enabled": False})
        page = await user.request(
            "POST", add(h), key_body(h, token()), headers=condition(2)
        )
        item = first(page)
        assert page["reader_ready"] and not item["verified"]
        assert (await admin.get(root(h)))["reader_ready"]
        caps = await capabilities()
        (model,) = caps["models"]
        assert caps["files"]["enabled"] and "txt" in caps["files"]["extensions"]
        assert caps["files"]["reader_ready"]
        assert "files" not in model and "tool_evidence" not in model
        path = root(h) + "/models/verify"
        body = {"model": model["id"], "confirmed": True, "read": True, "search": False}
        version = condition(item["revision"])

        ready = False
        assert not (await user.get(root(h)))["reader_ready"]
        unavailable = await user.request(
            "POST", path, body, headers=version, status=422
        )
        assert unavailable["code"] == "FILE_READER_UNAVAILABLE"
        assert not driver.verifications
        ready = True
        assert (await user.get(root(h)))["reader_ready"]
        result = await user.request("POST", path, body, headers=version)
        assert result["read"] and not result["search"]
        assert driver.verifications == [(user.id, h, "test", True, False)]
        verified = await capabilities()
        assert verified["files"]["reader_ready"]
        assert "tool_evidence" not in verified["models"][0]
        paused = await user.request(
            "PATCH",
            root(h) + "/activation",
            {"enabled": False},
            headers=condition((await user.get(root(h)))["revision"]),
        )
        assert not paused["reader_ready"]


@pytest.mark.parametrize("h", ["antigravity", "dsh"])
async def test_verify_only_confirmed_own_active_model_and_forget_program(
    tmp_path, h, monkeypatch
):
    async with site(tmp_path, h, members=0, demo=True) as (driver, user, visitor):
        created = await user.request(
            "POST", add(h), key_body(h, token()), headers=condition(2)
        )
        cid = first(created)["id"]
        model = capability(user, h, cid, monkeypatch)
        operation = root(h) + "/models/verify"
        body = {"model": model, "confirmed": True, "search": True, "read": False}
        await visitor.request("POST", operation, body, headers=condition(1), status=403)
        await user.request(
            "POST",
            operation,
            dict(body, confirmed=False),
            headers=condition(1),
            status=422,
        )
        await user.request("POST", operation, body, headers=condition(2), status=409)
        await user.patch_settings({"search_enabled": False})
        await user.request("POST", operation, body, headers=condition(1), status=409)
        assert not driver.verifications
        await user.patch_settings({"search_enabled": True})
        result = await user.request("POST", operation, body, headers=condition(1))
        assert result == {
            "text": True,
            "read": False,
            "search": True,
            "read_search": False,
        }
        assert driver.verifications == [(user.id, h, "test", False, True)]
        item = first(await user.get(root(h)))
        assert item["revision"] == 1 and item["verified"]
        assert not vault(user).list(h).connections[0].models
        driver.programs[h] = type(driver.programs[h])(
            harness_id=h, fingerprint=fingerprint("other")
        )
        assert not first(await user.get(root(h)))["verified"]
        activation = root(h) + "/connections/" + cid
        await user.request(
            "PATCH", activation, {"enabled": False}, headers=condition(1)
        )
        await user.request("POST", operation, body, headers=condition(2), status=403)
        assert len(driver.verifications) == 1


async def test_opencode_revisions_efforts_and_reset(tmp_path, monkeypatch):
    h = "opencode"
    async with site(tmp_path, h, members=0) as (_, user):
        created = await user.request(
            "POST", add(h), key_body(h, token()), headers=condition(2)
        )
        cid = first(created)["id"]
        model = capability(user, h, cid, monkeypatch)
        operation = root(h) + "/connections/" + cid + "/efforts"
        body = {"model": model, "efforts": ["default", "low"]}
        for invalid in (["high"], ["default", "default"], [], ["default", "\x00"]):
            await user.request(
                "PATCH",
                operation,
                dict(body, efforts=invalid),
                headers=condition(1),
                status=422,
            )
        await user.request(
            "PATCH",
            operation,
            dict(body, model="other"),
            headers=condition(1),
            status=404,
        )
        changed = await user.request("PATCH", operation, body, headers=condition(1))
        assert first(changed)["models"][0]["efforts"] == ["default", "low"]
        await user.request("PATCH", operation, body, headers=condition(1), status=409)
        updated = await user.request(
            "PATCH", operation, dict(body, efforts=None), headers=condition(2)
        )
        assert first(updated)["models"][0]["efforts"] == ["default", "high"]
        assert not vault(user).list(h).connections[0].effort_overrides


@pytest.mark.parametrize("h", ["dsh", "opencode"])
async def test_direct_custom_address_is_owned_by_connection(tmp_path, h):
    async with site(tmp_path, h, members=0) as (_, user):
        url = "https://synthetic.example.invalid/v1"
        body = {"kind": "custom", "alias": "custom", "base_url": url, "key": token()}
        if h == "dsh":
            body.update(protocol="openai_chat", models=[{"id": "test"}])
        else:
            body.update(model_id="test")
        await user.request(
            "POST",
            add(h),
            dict(body, endpoint_id=uid()),
            headers=condition(2),
            status=422,
        )
        created = await user.request("POST", add(h), body, headers=condition(2))
        assert first(created)["base_url"] == url
        assert body["key"] not in str(created)
        assert not first(await user.get(root(h)))["pending_approval"]
        assert not user.app.state.gateway.auth.db.execute(
            "SELECT 1 FROM allowed_endpoints WHERE base_url=?", (url,)
        ).fetchone()
        item = vault(user).list(h).connections[0]
        assert item.direct_endpoint and item.base_url == url


async def test_custom_destination_is_immutable_and_rechecked_before_reactivation(
    tmp_path,
):
    h = "dsh"
    async with site(tmp_path, h, members=0) as (driver, user):
        target = uid()
        url = "https://synthetic.example.invalid/v1"
        auth = user.app.state.gateway.auth
        with auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)", (target, h, url)
            )
        body = {
            "kind": "custom",
            "alias": "custom",
            "endpoint_id": target,
            "protocol": "openai_chat",
            "models": [{"id": "test"}],
            "key": token(),
        }
        created = await user.request("POST", add(h), body, headers=condition(2))
        item = first(created)
        assert url not in str(created) and item["endpoint_id"] == target
        path = add(h) + "/" + item["id"]
        await user.request(
            "PATCH", path, {"endpoint_id": uid()}, headers=condition(1), status=422
        )
        changed = await user.request(
            "PATCH",
            path,
            {"alias": "new", "models": [{"id": "new"}]},
            headers=condition(1),
        )
        assert first(changed)["models"][0]["id"] == "new"
        await user.request("PATCH", path, {"enabled": False}, headers=condition(2))
        with auth.store.transaction() as db:
            db.execute(
                "UPDATE allowed_endpoints SET base_url=? WHERE endpoint_id=?",
                (url + "/new", target),
            )
        assert first(await user.get(root(h)))["pending_approval"]
        await user.request(
            "PATCH", path, {"enabled": True}, headers=condition(3), status=403
        )
        assert len(driver.observed) == 1
        with auth.store.transaction() as db:
            db.execute("UPDATE harness_policy SET enabled=0 WHERE harness_id=?", (h,))
        blocked = await user.get(root(h))
        assert blocked["reason"] == "PERSONAL_DISABLED" and not blocked["key_supported"]
        await user.request("POST", root(h) + "/check", status=403)
        assert not (await user.request("DELETE", path, headers=condition(3)))[
            "connections"
        ]


async def test_dsh_v1_uses_bound_credential_without_refresh_exchange(
    tmp_path, monkeypatch
):
    from db import Fault
    from personal_connections import Operation

    h = "dsh"
    async with site(tmp_path, h, members=0) as (driver, actor):
        service = actor.app.state.gateway.connections
        store = vault(actor)
        grant = {
            "kind": "grant",
            "payload": {
                "version": 1,
                "issuer": "https://platform.deepseek.com",
                "token": token(),
            },
        }
        profile = Profile(
            alias="dsh",
            kind="account",
            provider="deepseek-account",
            purpose="oauth",
            identity=fingerprint(actor.id),
            models=[Model(id="test")],
        )
        prior = store.create(
            h, profile, grant, expected_revision=store.list(h).revision
        )
        ctx = Operation(
            actor.id, h, driver.programs[h], prior, prior, False, lambda: None
        )

        async def forbidden(*args):
            pytest.fail("the opaque v1 credential has no exchange endpoint")

        monkeypatch.setattr(driver, "rotate", forbidden, raising=False)
        current, actual = await service.execution(store, ctx, uid())
        assert actual == grant and current.connection == prior
        current.authorize()
        assert store.list(h).connections == [prior]
        store.edit(
            h, prior.connection_id, alias="changed", expected_revision=prior.revision
        )
        with pytest.raises(Fault):
            current.authorize()
        with pytest.raises(Fault):
            await service.execution(store, ctx, uid())


async def test_automatic_rotation_serializes_same_grant_and_invalidates_old_snapshot(
    tmp_path, monkeypatch
):
    from db import Fault
    from personal_connections import Operation

    h = "codex"
    async with site(tmp_path, h, members=0) as (driver, actor):
        driver.resume.set()
        await settled(actor, h, await start(actor, h), "complete")
        service = actor.app.state.gateway.connections
        await idle(service, h)
        store = vault(actor)
        manifest = store.list(h)
        prior = manifest.connections[0]
        ctx = Operation(
            actor.id, h, driver.programs[h], prior, prior, False, lambda: None
        )
        rotating = asyncio.Event()
        resume = asyncio.Event()
        replaced = {"access_token": token()}
        exchanges = []

        async def rotate(current, secret):
            current.authorize()
            if current.connection.revision > prior.revision:
                assert secret == replaced
                return None
            exchanges.append(True)
            rotating.set()
            await resume.wait()
            return Result(prior.identity, replaced)

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        first = asyncio.create_task(service.execution(store, ctx, uid()))
        await asyncio.wait_for(rotating.wait(), 1)
        second = asyncio.create_task(service.execution(store, ctx, uid()))
        await actor.request("POST", "/connection/codex/check", status=429)
        resume.set()
        tasks = await asyncio.gather(first, second)
        after = store.list(h).connections[0]
        assert exchanges == [True]
        assert (
            after.revision == manifest.revision + 1
            and after.execution_revision == prior.revision
        )
        assert store.list(h).revision == after.revision
        assert after.credential_ref != prior.credential_ref
        for current, secret in tasks:
            assert current.connection == after and secret == replaced
            current.authorize()
        changed = store.edit(
            h, prior.connection_id, alias="renamed", expected_revision=after.revision
        )
        assert changed.execution_revision == changed.revision
        with pytest.raises(Fault):
            tasks[0][0].authorize()
        with pytest.raises(Fault):
            await service.execution(store, ctx, uid())


@pytest.mark.parametrize("problem", ["account", "stale", "audit", "models"])
async def test_rotation_refuses_identity_change_stale_authority_and_failed_audit(
    tmp_path, monkeypatch, problem
):
    from db import Fault
    from personal_connections import Operation

    h = "codex"
    async with site(tmp_path, h, members=0) as (driver, actor):
        driver.resume.set()
        await settled(actor, h, await start(actor, h), "complete")
        service = actor.app.state.gateway.connections
        await idle(service, h)
        store = vault(actor)
        prior = store.list(h).connections[0]
        ctx = Operation(
            actor.id, h, driver.programs[h], prior, prior, False, lambda: None
        )
        new = {"access_token": token()}

        async def rotate(current, secret):
            current.authorize()
            if problem == "stale":
                store.edit(
                    h,
                    prior.connection_id,
                    enabled=False,
                    expected_revision=prior.revision,
                )
            return Result(
                fingerprint("other") if problem == "account" else prior.identity,
                new,
                models=[] if problem == "models" else None,
            )

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        if problem == "audit":
            with service.auth.store.transaction() as db:
                db.execute("""CREATE TRIGGER refuse BEFORE INSERT ON audit_events
                    WHEN NEW.event='connection.rotate' BEGIN SELECT RAISE(ABORT,'full'); END""")
        with pytest.raises(Fault):
            await service.execution(store, ctx, uid())
        current = store.list(h).connections[0]
        if problem != "audit":
            row = service.auth.db.execute(
                "SELECT actor_id, target_id, result FROM audit_events WHERE event='connection.rotate'"
            ).fetchone()
            assert tuple(row) == (actor.id, h, "LOGIN_REQUIRED")
        assert current.credential_ref == prior.credential_ref
        assert current.enabled == (problem != "stale")
        assert store._read(h, current)[1] != new
        assert len(list((store.home / "vault").glob("*/*"))) == 1


async def test_owner_logins_are_serialized_per_program_across_devices(tmp_path):
    async with site(tmp_path, *HARNESSES) as (driver, admin, phone):
        service = admin.app.state.gateway.connections
        pending = await asyncio.gather(*(start(phone, h) for h in HARNESSES))
        assert (
            len(set(pending))
            == sum(flow.pending for flow in service.flows.values())
            == len(HARNESSES)
        )
        path, body = login("codex")
        blocked = await admin.request(
            "POST", path, body, headers=condition(2), status=409
        )
        assert blocked["code"] == "LOGIN_BUSY"
        await phone.request(
            "POST",
            "/connection/codex/login/cancel",
            {"login_id": pending[HARNESSES.index("codex")]},
        )
        replacement = await start(admin, "codex")
        assert replacement not in pending
        assert (await phone.device.send("/auth/logout")).status_code == 204
        assert set(service.flows) == {replacement}
        driver.resume.set()
        await settled(admin, "codex", replacement, "complete")


async def test_unqualified_login_does_not_block_an_independent_gemini_recheck(
    tmp_path, monkeypatch
):
    h = "antigravity"
    async with site(tmp_path, h, members=0) as (driver, actor):
        store = vault(actor)
        paused = store.create(
            h,
            Profile(
                alias="legacy",
                kind="google",
                provider="google",
                purpose="oauth",
                identity=fingerprint(uid()),
            ),
            {"access_token": token()},
            expected_revision=2,
        )
        supports = driver.supports
        monkeypatch.setattr(
            driver,
            "supports",
            lambda h, p, profile=None: (
                supports(h, p, profile) and (not profile or profile.kind != "google")
            ),
        )
        page = await actor.request(
            "POST", add(h), key_body(h, token()), headers=condition(3)
        )
        assert len(page["connections"]) == 2
        driver.observed.clear()
        result = await actor.request("POST", root(h) + "/check")
        by_id = {item["id"]: item for item in result["connections"]}
        assert by_id[paused.connection_id]["error"] == "HARNESS_UNAVAILABLE"
        assert by_id[paused.connection_id]["revision"] == paused.revision
        assert driver.observed == [(actor.id, h, None)]


async def test_codex_key_replacement_and_stale_logout(tmp_path):
    h = "codex"
    path = add(h)
    async with site(tmp_path, h, members=0, demo=True) as (driver, user, visitor):
        initial = await user.get(root(h))
        assert initial["key_supported"] and initial["login_supported"]
        key = token()
        data = {"key": key, "alias": "official"}
        new = condition(initial["revision"])
        await user.request("POST", path, data, status=428)
        for extra in (
            {"endpoint_id": uid()},
            {"provider": "other"},
            {"base_url": "https://other.invalid"},
            {"login_id": token()},
            {"key": "with space"},
            {"alias": key},
        ):
            invalid = await user.request(
                "POST", path, data | extra, headers=new, status=422
            )
            assert key not in str(invalid)
        assert not driver.observed
        created = await user.request("POST", path, data, headers=new)
        assert key not in str(created)
        old = first(created)
        store = vault(user)
        profile = store.list(h).connections[0]
        assert profile.provider == "openai" and profile.purpose == "api_key"
        assert store._read(h, profile)[1] == {"OPENAI_API_KEY": key}
        assert not profile.identity and not profile.endpoint_id and not profile.base_url
        replacement = {"alias": "next", "key": token(), "replace_id": old["id"]}
        headers = condition(old["revision"])
        await visitor.request("POST", path, replacement, headers=headers, status=403)
        for url, body in ((path, data), login(h)):
            await user.request(
                "POST", url, body, headers=new, status=409
            )
        assert len(driver.observed) == 1 and not driver.started.is_set()
        swapped = await user.request("POST", path, replacement, headers=headers)
        newer = first(swapped)
        assert newer["id"] != old["id"] and newer["revision"] > old["revision"]
        await user.request("POST", "/connection/codex/logout", headers=headers, status=409)
        assert await user.get(root(h)) == swapped
        assert not store._path(profile).exists()
        released = await user.request(
            "POST", "/connection/codex/logout", headers=condition(newer["revision"])
        )
        assert not released["connections"]
        revived = first(
            await user.request(
                "POST", path, data, headers=condition(released["revision"])
            )
        )
        assert revived["revision"] > newer["revision"]
        await user.request(
            "POST",
            "/connection/codex/logout",
            headers=condition(newer["revision"]),
            status=409,
        )
        driver.resume.set()
        flow = await user.request(
            "POST",
            "/connection/codex/login/start",
            {"replace_id": revived["id"]},
            headers=condition(revived["revision"]),
        )
        signed = first(await settled(user, h, flow["login"]["login_id"], "complete"))
        assert signed["method"] == "oauth" and signed["revision"] > revived["revision"]
        await user.request(
            "POST",
            "/connection/codex/logout",
            headers=condition(revived["revision"]),
            status=409,
        )
        marker = check_live_files(tmp_path / "state", key)
    assert key.encode() not in marker.read_bytes()


async def test_codex_key_revalidates_session_before_publication(tmp_path):
    h = "codex"
    async with site(tmp_path, h) as (driver, admin, user):
        driver.proceed.clear()
        version = condition((await user.get(root(h)))["revision"])
        body = {"alias": "personal", "key": token()}
        pending = asyncio.create_task(
            user.request("POST", add(h), body, headers=version, status=401)
        )
        await asyncio.wait_for(driver.inspecting.wait(), 2)
        await user.request("POST", add(h), body, headers=version, status=429)
        await admin.request(
            "DELETE", "/auth/sessions/" + user.view["session"]["id"], status=204
        )
        driver.proceed.set()
        assert (await pending)["code"] == "SESSION_INVALID"
        denied = await user.request("POST", add(h), body, headers=version, status=401)
        assert denied["code"] == "SESSION_INVALID"
        assert len(driver.observed) == 1 and not vault(user).list(h).connections


async def test_reapprove_legacy_opencode_custom_preserves_only_same_target_choices(
    tmp_path, monkeypatch
):
    from personal_credentials import Connection

    h = "opencode"
    async with site(tmp_path, h) as (driver, _, user):
        auth = user.app.state.gateway.auth
        store = vault(user)
        old_url = "https://model.example.invalid/v1"
        first_target, other_target = uid(), uid()
        with auth.store.transaction() as db:
            db.executemany(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)",
                [
                    (first_target, h, old_url),
                    (other_target, h, "https://other.example.invalid/v1"),
                ],
            )
        previous = Connection(
            connection_id=uid(),
            credential_ref=uid(),
            provider="ct-custom",
            kind="custom",
            purpose="api_key",
            enabled=False,
            base_url=old_url,
            alias="previous",
            protocol="openai_chat",
            models=[Model(id="one"), Model(id="two")],
            imported_efforts={
                "ct-custom/one": {
                    "variants": {"medium": {"body": {"reasoning_effort": "medium"}}}
                }
            },
            effort_overrides={"ct-custom/two": ["default", "high"]},
        )
        old_key = token()
        store._seal(h, previous, {"type": "key", "key": old_key})
        store._commit(store.list(h), items=[previous])
        secret = token()
        observed = []

        async def inspect(ctx, value):
            ctx.authorize()
            assert value == {"type": "api", "key": secret}
            assert all(
                not m.verified and not m.program_fingerprint for m in ctx.profile.models
            )
            observed.append([m.id for m in ctx.profile.models])
            return Result(
                models=[
                    Model(id="ct-custom/" + m.id, source="custom", billing="provider")
                    for m in reversed(ctx.profile.models)
                    if len(observed) != 1 or m.id == "one"
                ]
            )

        monkeypatch.setattr(driver, "inspect", inspect)
        body = {
            "key": secret,
            "kind": "custom",
            "endpoint_id": first_target,
            "model_id": "one",
            "replace_id": previous.connection_id,
        }
        # Reject a partial catalog, leaving the full encrypted source recoverable.
        await user.request(
            "POST", add(h), body, headers=condition(previous.revision), status=503
        )
        assert store._read(h, previous)[1] == {"type": "key", "key": old_key}
        for index, (endpoint, name) in enumerate(
            (
                (first_target, "one"),
                (first_target, "one"),
                (first_target, "three"),
                (other_target, "three"),
            )
        ):
            updated = await user.request(
                "POST",
                add(h),
                body
                | {
                    "replace_id": previous.connection_id,
                    "endpoint_id": endpoint,
                    "model_id": name,
                },
                headers=condition(previous.revision),
            )
            current = store.list(h).connections[0]
            assert (
                current.connection_id != previous.connection_id
                and current.endpoint_id == endpoint
            )
            assert current.enabled and first(updated)["remote_allowed"]
            assert not store._path(previous).exists()
            assert store._read(h, current)[1] == {"type": "api", "key": secret}
            assert all(k not in str(updated) for k in (secret, old_key, old_url))
            # Round-tripping an inspected model must not add another provider prefix.
            assert [m["id"] for m in first(updated)["models"]] == (
                ["one", "two"] if index < 2 else ["three"]
            )
            if index < 2:
                assert [m.id for m in current.models] == [
                    "ct-custom/one",
                    "ct-custom/two",
                ]
                assert current.imported_efforts == previous.imported_efforts
                assert current.effort_overrides == previous.effort_overrides
            else:
                assert not current.imported_efforts and not current.effort_overrides
            previous = current
        assert observed == [["one", "two"]] * 3 + [["three"]] * 2


async def ask_remote(actor, h, model):
    await actor.patch_settings(
        {
            "confirm_selection": {"harness_id": h, "model": model, "effort": None},
            "search_enabled": False,
        }
    )
    catalog = await actor.get("/projects")
    tree = await actor.request(
        "POST",
        "/trees",
        {"project_id": actor.project, "title": "remote", "harness_id": h},
        status=201,
        headers={
            "idempotency-key": uid(),
            "x-catalog-revision": str(catalog["catalog_revision"]),
        },
    )
    branch = tree["root_branch"]["id"]
    accepted = await actor.request(
        "POST",
        f"/branches/{branch}/questions",
        {
            "question": "hello",
            "tip_version_id": None,
            "model": model,
            "effort": None,
            "harness_id": h,
        },
        status=202,
        headers={"idempotency-key": uid()},
    )
    await actor.wait_jobs()
    run = await actor.get("/runs/" + accepted["run_id"])
    assert run["status"] == "completed", run.get("error_code")


@asynccontextmanager
async def signed_in_devices(tmp_path, *, demo=False):
    app = application(tmp_path)
    public = "https://legacy.invalid"

    async def remote_origin(request):
        request.headers["origin"] = public

    async with (
        app.router.lifespan_context(app),
        devices(app, 2) as (owner, other),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=Entry(app, "public")),
            base_url=public,
            event_hooks={"request": [remote_origin]},
        ) as client,
    ):
        password = token()
        setup = await owner.send("/auth/setup", pair(password))
        assert setup.status_code == 201
        assert (await owner.login(ADMIN, password)).status_code == 200
        await another_device(owner, other)
        local = await Actor(app, owner).open()
        path = "/admin/network"
        await local.request(
            "PATCH",
            path,
            {"public_access_enabled": True},
            headers=condition((await local.get(path))["revision"]),
        )
        remote = Device(client)
        assert await remote.check() == "anonymous"
        credentials = (ADMIN, password)
        assert (await remote.login(*credentials)).status_code == 200
        if demo:
            await owner.demo(True)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=Entry(app, "public")),
                base_url=public,
                event_hooks={"request": [remote_origin]},
            ) as visitor:
                guest = Device(visitor)
                assert await guest.check() == "anonymous"
                await guest.enter(owner)
                yield local, await Actor(app, remote).open(), await Actor(app, guest).open()
            return
        yield (
            local,
            await Actor(app, remote).open(),
            await Actor(app, other).open(),
        )


async def test_owner_can_use_legacy_connections_on_another_device(
    tmp_path, monkeypatch
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    async with signed_in_devices(tmp_path) as (admin, remote, local):
        gateway = admin.app.state.gateway
        driver = enable_driver(admin.app)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        store = vault(local)
        calls = []

        async def generate(ctx, secret, turn):
            ctx.authorize()
            assert ctx.remote and ctx.owner == local.id and secret == key
            calls.append(ctx.harness_id)
            turn.delta("answer")

        monkeypatch.setattr(gateway.driver, "generate", generate)
        for h in HARNESSES:
            key = token()
            state = store.list(h)
            if not state.enabled:
                state = store.set_enabled(h, True, expected_revision=state.revision)
            model = Model(
                id="sample",
                source="provider",
                billing="paid",
                program_fingerprint=driver.programs[h].fingerprint,
            )
            item = store.create(
                h,
                Profile(
                    alias="legacy",
                    kind="provider",
                    provider="test",
                    purpose="api_key",
                    models=[model],
                ),
                key,
                expected_revision=state.revision,
            )
            legacy = store.list(h).model_dump()
            legacy["connections"][0]["remote_allowed"] = False
            path = store._manifest(h)
            original = write_private(path, legacy)
            entry = first(await remote.get(root(h)))
            assert entry["remote_allowed"] and entry["id"] == item.connection_id
            assert first(await admin.get(root(h)))["id"] == item.connection_id
            caps = await remote.get("/capabilities")
            view = next(c for c in caps["harnesses"] if c["harness_id"] == h)
            (choice,) = view["models"]
            await ask_remote(remote, h, choice["id"])
            assert path.read_bytes() == original
        assert calls == list(HARNESSES)


async def test_codex_browser_preference_cannot_override_entry_or_switch_sessions(
    tmp_path,
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    async with signed_in_devices(tmp_path) as (local, remote, _):
        driver = enable_driver(local.app)
        store = vault(local)
        current = store.list("codex")
        if not current.enabled:
            store.set_enabled("codex", True, expected_revision=current.revision)
        path = "/connection/codex/login/"
        assert local.id == remote.id
        with local.app.state.identity.store.transaction() as db:
            db.execute(
                "UPDATE web_sessions SET reauth_at=0 WHERE user_id=?", (local.id,)
            )
        for actor, sibling in ((remote, local), (local, remote)):
            revision = (await actor.get(root("codex")))["revision"]
            result = await actor.request(
                "POST",
                path + "start",
                {"prefer_browser": True},
                headers=condition(revision),
            )
            body = {"login_id": result["login"]["login_id"]}
            await asyncio.wait_for(driver.started.wait(), 1)
            status = (await actor.request("POST", path + "status", body))["login"]
            if actor == remote:
                assert status["url"] == driver.urls["codex"] and status["device_code"]
            else:
                assert (
                    status["url"] == driver.browser_url
                    and status["device_code"] is None
                )
            await sibling.request("POST", path + "status", body, status=404)
            await sibling.request("POST", path + "cancel", body, status=404)
            await actor.request("POST", path + "cancel", body)
            await asyncio.wait_for(driver.stopped.wait(), 1)
            driver.started.clear()
            driver.stopped.clear()




async def test_restore_requires_completion_or_cancellation_of_device_login(tmp_path):
    async with site(tmp_path, "codex") as (driver, _, member):
        backup = await member.request("POST", "/backups")
        restore = f"/backups/{backup['id']}/restore"
        key = await start(member, "codex")
        await asyncio.wait_for(driver.started.wait(), 2)
        response = await member.request("POST", restore, {"confirm": True}, status=409)
        assert response["code"] == "CONNECTION_BUSY"
        previous = member.library
        await member.request("POST", "/connection/codex/login/cancel", {"login_id": key})
        await idle(member.app.state.gateway.connections, "codex")
        await member.request("POST", restore, {"confirm": True})
        await member.open()
        assert previous != member.library
        assert not (await member.get(root("codex")))["connections"]


async def test_catalog_paging_large_reference_and_owner_scope(tmp_path, monkeypatch):
    h = "dsh"
    async with site(tmp_path, h, demo=True) as (driver, admin, user, visitor):
        gateway = user.app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        levels = [f"推理 等级/{i}" for i in range(70)]
        rows = [Model(id=f"组织/新 模型:{i}") for i in range(1200)]
        rows.append(
            Model(
                id="unlisted / 特殊",
                catalog_status="unconfirmed",
                function_tools=False,
                unavailable_tools=("read", "search"),
                efforts=levels,
                effort_labels={levels[-1]: "深入"},
            )
        )

        async def inspect(ctx, secret):
            ctx.authorize()
            return Result(models=rows)

        monkeypatch.setattr(driver, "inspect", inspect)
        headers = {"x-model-catalog": "paged"}
        created = await user.request(
            "POST", add(h), key_body(h, token()), headers=headers | condition(2)
        )
        item = first(created)
        assert len(item["models"]) == 50 and not item["catalog"]["complete"]
        assert not vault(user).list(h).connections[0].models
        caps = await user.get("/capabilities", headers=headers)
        entry = next(c for c in caps["harnesses"] if c["harness_id"] == h)
        assert len(entry["models"]) == 50 and not entry["default_model"]
        url = root(h) + "/models/query"
        query = {"view": "capabilities", "cursor": entry["catalog"]["next_cursor"]}
        result = await user.request("POST", url, query)
        assert result["models"][0]["native_id"] == rows[50].id
        assert await admin.request("POST", url, query) == result
        for actor, body in ((visitor, query), (user, dict(query, q="other"))):
            assert (await actor.request("POST", url, body, status=409))[
                "code"
            ] == "CATALOG_CHANGED"
        (candidate,) = (
            await user.request("POST", url, {"view": "capabilities", "q": "特殊"})
        )["models"]
        assert candidate["catalog_status"] == "unconfirmed"
        assert candidate["efforts"][-1] == {"value": levels[-1], "label": "深入"}
        direct = await user.request(
            "POST", url, {"view": "capabilities", "ids": [candidate["id"], "missing"]}
        )
        assert direct["models"] == [candidate] and direct["catalog"]["complete"]
        assert len(first(await user.get(root(h)))["models"]) == len(rows)

        # A selection from outside the first page must resolve through the real
        # scheduler and original credential binding. No diagnostic is necessary.
        seen = []

        async def generate(ctx, secret, turn):
            ctx.authorize()
            seen.append((turn.model.id, turn.effort, turn.search))
            assert turn.model in ctx.profile.models
            turn.delivered("search")
            turn.delta("reply")

        monkeypatch.setattr(gateway.driver, "generate", generate)
        projects = await user.get("/projects")
        tree = await user.request(
            "POST",
            "/trees",
            {"title": "large", "harness_id": h, "project_id": user.project},
            status=201,
            headers={
                "x-catalog-revision": str(projects["catalog_revision"]),
                "idempotency-key": uid(),
            },
        )
        branch = tree["root_branch"]["id"]
        result = await user.request(
            "POST",
            f"/branches/{branch}/questions",
            {
                "question": "trial",
                "tip_version_id": None,
                "harness_id": h,
                "model": candidate["id"],
                "effort": levels[-1],
            },
            status=202,
            headers={"idempotency-key": uid()},
        )
        await user.wait_jobs()
        assert (await user.get("/runs/" + result["run_id"]))["status"] == "completed"
        assert seen == [(rows[-1].id, levels[-1], True)]
        (observed,) = (
            await user.request(
                "POST", url, {"view": "capabilities", "ids": [candidate["id"]]}
            )
        )["models"]
        assert observed["catalog_status"] == "observed"
        assert not vault(user).list(h).connections[0].models

        # AC-26: an opaque ID must still match after its connection disappears.
        recover = {"view": "capabilities", "recover": candidate["id"]}
        assert not (await user.request("POST", url, recover))["models"]
        await user.request("POST", url, dict(recover, q="other"), status=422)
        native = rows[-1].id
        rows = rows[:55] + [
            Model(id=native.lower() + "x", label="Same name"),
            Model(id=native, label="Same name", efforts=levels),
        ]
        replacement = await user.request(
            "POST",
            add(h),
            dict(key_body(h, token()), replace_id=item["id"]),
            headers=condition(item["revision"]) | headers,
        )
        first_page = await user.request("POST", url, {"view": "capabilities"})
        found = await user.request("POST", url, recover)
        assert found["catalog"]["revision"] == first_page["catalog"]["revision"]
        (match,) = found["models"]
        assert match["connection_id"] == first(replacement)["id"]
        assert match["native_id"] == native and match not in first_page["models"]
        assert not (await user.request("POST", url, dict(recover, recover="gone")))[
            "models"
        ]
        assert seen == [(native, levels[-1], True)]


async def test_custom_model_changes_preserve_unloaded_rows_and_revision(tmp_path):
    h = "dsh"
    async with site(tmp_path, h, members=0) as (_, user):
        target = uid()
        with user.app.state.gateway.auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)",
                (target, h, "https://synthetic.example.invalid/v1"),
            )
        headers = {"x-model-catalog": "paged"}
        rows = [
            {"id": f"团队/模型 A:{i}+test", "context_window": 12000 + i}
            for i in range(600)
        ]
        body = {
            "kind": "custom",
            "alias": "test",
            "endpoint_id": target,
            "protocol": "openai_chat",
            "models": rows,
            "key": token(),
        }
        created = first(
            await user.request("POST", add(h), body, headers=condition(2) | headers)
        )
        assert (
            len(created["models"]) == 50 and created["models"][0]["id"] == rows[0]["id"]
        )
        path = add(h) + "/" + created["id"]
        query = root(h) + "/models/query"
        page = {"view": "connection", "connection_id": created["id"]}
        original = {**page, "cursor": created["catalog"]["next_cursor"]}
        following = await user.request("POST", query, original)
        assert following["models"][0]["id"] == rows[50]["id"]
        patch = {
            "alias": "revised",
            "model_changes": {
                "upsert": [{**rows[0], "label": "new"}],
                "remove": [rows[2]["id"]],
            },
        }
        item = first(
            await user.request("PATCH", path, patch, headers=condition(1) | headers)
        )
        assert item["models"][0]["label"] == "new"
        assert (await user.request("POST", query, original, status=409))[
            "code"
        ] == "CATALOG_CHANGED"
        await user.request(
            "PATCH", path, patch, headers=condition(1) | headers, status=409
        )
        last = await user.request("POST", query, {**page, "q": rows[-1]["id"]})
        assert last["models"][0]["context_window"] == rows[-1]["context_window"]
        stored = vault(user).list(h).connections[0]
        assert len(stored.models) == 599 and stored.models[-1].id == rows[-1]["id"]


async def test_offline_directory_restart_and_foreground_join(tmp_path, monkeypatch):
    from personal_driver import FakeDriver

    from personal_credentials import Vault

    password = token()
    h = "dsh"
    owners = {}
    async with accounts(tmp_path, password=password) as actors:
        driver = enable_driver(actors[0].app)
        driver.requires_agent = True
        driver.programs[h].version = "1.2.3"
        driver.programs[h].source = "host"
        driver.programs[h].electron = False
        gateway = actors[0].app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)

        async def initial(ctx, secret):
            ctx.authorize()
            ctx.discovery.reuse("private-model", "agent", 1)
            return Result(
                models=[
                    Model(
                        id="private-model",
                        agent="agent",
                        catalog_status="unconfirmed",
                        efforts=["deep"],
                        unavailable_tools=("search",),
                        function_tools=False,
                    )
                ]
            )

        driver.inspect = initial
        for actor in actors:
            vault(actor).set_enabled(h, True, expected_revision=1)
            page = await actor.request(
                "POST", add(h), key_body(h, token()), headers=condition(2)
            )
            owners[actor.id] = first(page)["id"]
            data = await actor.get("/capabilities", headers={"x-model-catalog": "paged"})
            preview = data["settings_previews"][h]
            assert preview["program"]["version"] == "1.2.3"
            assert next(e for e in data["harnesses"] if e["harness_id"] == h)["models"]
            assert not preview["connections"]  # Keys are managed on the dedicated page.
            assert not preview["models"]  # live models are only transmitted once
            assert (await actor.device.send("/auth/logout")).status_code == 204
        member = actors[0].id
    base = tmp_path / "state" / "model-cache"
    unchanged = base / member / h / owners[member]
    original = unchanged.read_bytes()
    assert b"private-model" not in original

    app = application(tmp_path)
    gateway = app.state.gateway
    service = gateway.connections
    driver = FakeDriver()
    driver.requires_agent = True
    service.driver = driver
    service.programs = driver.programs
    seen = []
    cached = {}
    monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
    monkeypatch.setattr(gateway.driver, "supports", driver.supports)
    driver.proceed.clear()

    async def restarted(ctx, secret):
        ctx.authorize()
        seen.append(ctx.owner)
        cached[ctx.owner] = ctx.discovery.reuse("private-model", "agent", 1)
        driver.inspecting.set()
        await driver.proceed.wait()
        return Result(models=[cached[ctx.owner], Model(id="added", agent="agent")])

    driver.inspect = restarted
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(driver.inspecting.wait(), 3)
        assert not app.state.workspaces.registry.slots
        assert cached[member] and cached[member].function_tools is False
        assert cached[member].unavailable_tools == ("search",)
        async with devices(app, 1) as (device,):
            assert (await device.login(ADMIN, password)).status_code == 200
            actor = await Actor(app, device).open()

            async def capabilities():
                data = await actor.get(
                    "/capabilities", headers={"x-model-catalog": "paged"}
                )
                return next(e for e in data["harnesses"] if e["harness_id"] == h)

            # Suspend even the normal catalog during the cold read. Only the
            # settings view may use the previous process's SQLite projection.
            with monkeypatch.context() as pending:
                provider = actor.jobs.providers[h]
                pending.setattr(provider, "capabilities", lambda **kw: {"auth_status": "unknown"})
                cold = await actor.get("/capabilities", headers={"x-model-catalog": "paged"})
                entry = next(e for e in cold["harnesses"] if e["harness_id"] == h)
                assert not entry["models"] and not entry["available"]
                preview = cold["settings_previews"][h]
                assert preview["program"]["version"] == "1.2.3"
                assert preview["models"][0]["native_id"] == "private-model"
                assert not preview["connections"]  # Keys are managed on the dedicated page.
                pending.setattr(driver.programs[h], "fingerprint", fingerprint("replacement"))
                changed = await actor.get("/capabilities", headers={"x-model-catalog": "paged"})
                assert not changed["settings_previews"][h]["models"]
            before = await capabilities()
            assert before["available"] and before["catalog_state"] == "refreshing"
            selected = before["models"][0]
            assert selected["catalog_status"] == "unconfirmed"
            # Neither negative tool metadata nor missing function declarations
            # override the configured search channel.
            assert before["search_available"] and "search_available" not in selected
            target = {"view": "capabilities", "ids": [selected["id"]], "prepare": True}
            waiting = asyncio.create_task(
                actor.request("POST", root(h) + "/models/query", target)
            )
            await asyncio.sleep(0)
            driver.proceed.set()
            assert (await waiting)["models"][0]["catalog_state"] == "ready"
            await asyncio.gather(*service.refresh.workers)
            after = await capabilities()
            assert after["catalog_state"] == "ready"
            assert {m["native_id"] for m in after["models"]} == {
                "private-model",
                "added",
            }
            assert sorted(seen) == sorted(owners)
            seen.clear()

            async def interrupted(ctx, secret):
                ctx.authorize()
                seen.append(ctx.owner)
                raise Fault("CATALOG_TRANSPORT_INTERRUPTED", 503)

            driver.inspect = interrupted
            service.refresh._schedule(tuple(owners), periodic=True)
            await asyncio.gather(*service.refresh.workers)
            stale = await capabilities()
            assert stale["catalog_state"] == "stale"
            assert [m["id"] for m in stale["models"]] == [m["id"] for m in after["models"]]
            assert sorted(seen) == sorted(owners)
            seen.clear()
            driver.inspect = restarted
            service.refresh._schedule(tuple(owners), periodic=True)
            await asyncio.gather(*service.refresh.workers)
            assert sorted(seen) == sorted(owners)
            assert unchanged.read_bytes() != original
            assert (member, h, owners[member]) not in service.refresh.failed
            for owner in owners:
                assert cached[owner]
                assert (
                    not Vault(tmp_path / "state", owner).list(h).connections[0].models
                )


async def test_boot_scopes_native_rotation_and_failed_list(tmp_path, monkeypatch):
    from personal_driver import FakeDriver

    from personal_connections import native
    from personal_connections.native_sources import Candidate
    from personal_credentials import Vault
    from personal_credentials.models import NativeConnection

    async with site(tmp_path, "dsh", "codex", members=0, demo=True) as (
        driver,
        member,
        _visitor,
    ):
        driver.resume.set()
        await settled(member, "codex", await start(member, "codex"), "complete")
        old = vault(member).list("codex").connections[0]
        await member.request(
            "POST", add("dsh"), key_body("dsh", token()), headers=condition(2)
        )
        cid = vault(member).list("dsh").connections[0].connection_id
        await member.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        admin = member

    source = Candidate(
        Profile(
            alias="local",
            kind="account",
            provider="deepseek-account",
            purpose="oauth",
        ),
        token(),
        "host",
    )

    def scan(owner, h):
        assert owner == admin.id
        return ({source.connection(owner, h).origin: source} if h == "dsh" else {}, 0)

    monkeypatch.setattr(native, "scan", scan)
    root_dir = tmp_path / "state"
    cache = root_dir / "model-cache"
    kept = cache / member.id / "dsh" / cid
    original = kept.read_bytes()
    corrupted = cache / member.id / "codex" / old.connection_id
    corrupted.write_bytes(b"damaged")

    app = application(tmp_path)
    service = app.state.gateway.connections
    driver = FakeDriver()
    driver.refresh = True
    service.driver = driver
    service.programs = driver.programs
    inspected = driver.inspect
    seen = set()

    async def inspect(ctx, secret):
        ctx.authorize()
        seen.add((ctx.owner, ctx.harness_id, isinstance(ctx.profile, NativeConnection)))
        if ctx.harness_id == "dsh" and not isinstance(ctx.profile, NativeConnection):
            assert ctx.discovery.prior
            raise TimeoutError()
        if isinstance(ctx.profile, NativeConnection):
            await ctx.discovery.identify(fingerprint(admin.id))
        else:
            assert not ctx.discovery.prior
        return await inspected(ctx, secret)

    driver.inspect = inspect

    async with app.router.lifespan_context(app):
        await asyncio.gather(*service.refresh.workers)
        assert seen == {
            (member.id, "dsh", False),
            (member.id, "codex", False),
            (admin.id, "dsh", True),
        }
        assert original == kept.read_bytes() and corrupted.read_bytes() != b"damaged"
        native_id = source.connection(
            admin.id, "dsh", fingerprint(admin.id)
        ).connection_id
        assert set(service.native.catalogs["dsh"]) == {native_id}
        index = service.directory(admin.id)
        assert index.status("dsh", native_id) == "ready"
        assert index.status("dsh", cid) == "stale"
        assert index.summary("dsh") == "stale"
        current = Vault(root_dir, member.id).list("codex").connections[0]
        assert current.revision > old.revision
        assert current.execution_revision == old.execution_revision
        assert current.identity == old.identity
        assert not app.state.workspaces.registry.slots


async def test_independent_sites_keep_separate_connection_keys(tmp_path, monkeypatch):
    """The real CLI acceptance harness uses the same independent owner fixture."""
    h = "opencode"
    async with isolated_owners(tmp_path, monkeypatch) as (admin, a, b):
        secrets = (token(), token())
        ids = []
        for actor, secret in zip((a, b), secrets, strict=True):
            enable_driver(actor.app)
            store = vault(actor)
            store.set_enabled(h, True, expected_revision=store.list(h).revision)
            result = await actor.request(
                "POST",
                add(h),
                key_body(h, secret),
                headers=condition(store.list(h).revision),
            )
            ids.append(first(result)["id"])
        assert first(await admin.get(root(h)))["id"] == ids[0] != ids[1]
        for actor, secret in zip((a, b), secrets, strict=True):
            store = vault(actor)
            (item,) = store.list(h).connections
            assert store.reveal(
                h,
                item.connection_id,
                expected_revision=item.revision,
                identity_version=item.identity_version,
                authorize=lambda current, expected=item: current == expected,
            ) == {"type": "api", "key": secret}


async def test_managed_api_key(tmp_path):
    from pydantic import SecretStr

    from personal_connections.key_catalog import PRODUCTS, connection
    from personal_connections.profiles import connect
    from personal_credentials.models import ManagedKey

    secret = token()
    for name, product in PRODUCTS.items():
        for h in product.targets:
            profile, _ = connect(None, h, connection(h, name, SecretStr(secret)))
            assert profile.purpose == "api_key"
            if profile.kind == "custom":
                assert profile.base_url == product.url and profile.models
    async with site(tmp_path, "codex", "opencode", "dsh", members=0) as (driver, owner):
        listing = await owner.get("/connection/api-keys")
        states = listing["harnesses"]

        async def apply(h, body, status=200, revision=None):
            return await owner.request(
                "POST",
                root(h) + "/api-key",
                body,
                status=status,
                headers=condition(revision or states[h]["revision"]),
            )

        new = {"provider": "openai", "key": secret}
        codex = await apply("codex", new)
        assert secret not in str(codex)
        entry = codex["entries"][0]
        assert entry["suffix"] == secret[-4:]
        assert await apply("codex", new, revision=codex["revision"]) == codex
        source = {"harness": "codex", "id": entry["id"], "revision": entry["revision"]}
        await apply("opencode", {"provider": "google", "source": source}, 422)
        linked = await apply("dsh", {"provider": "openai", "source": source})
        assert linked["entries"][0]["group"] == entry["group"]
        assert not driver.verifications
        extra = await apply(
            "codex", {**new, "key": token()}, revision=codex["revision"]
        )
        assert len(extra["entries"]) == 2 and entry in extra["entries"]
        replacement = await apply(
            "codex",
            {**new, "key": token(), "replace_id": entry["id"]},
            revision=entry["revision"],
        )
        assert replacement["entries"][0]["group"] != entry["group"]
        await apply("opencode", {"provider": "openai", "source": source}, 404)
        await apply(
            "opencode",
            {"provider": "groq", "key": secret, "base_url": "https://example.invalid"},
            422,
        )
        await apply("dsh", {"provider": "zhipuai-coding-plan", "key": secret}, 422)
        oc = await apply("opencode", {"provider": "groq", "key": secret})
        assert oc["entries"][0]["group"] != entry["group"]
        assert len(vault(owner).list("opencode").connections[0].models) == 2
        old = linked["entries"][0]
        removed = await apply(
            "dsh",
            {"provider": "openai", "remove_id": old["id"]},
            revision=old["revision"],
        )
        assert not removed["entries"]
        retired = {"ai21", "ai2-cirrascale", "perplexity-sonar"}
        assert retired.isdisjoint(p["id"] for p in listing["providers"])
        await apply(
            "dsh", {"provider": "ai21", "key": secret}, 422, removed["revision"]
        )
        prior = vault(owner).create(
            "dsh",
            Profile(
                alias="Existing AI21",
                kind="custom",
                provider="curio",
                purpose="api_key",
                direct_endpoint=True,
                endpoint_id=uid(),
                base_url="https://api.ai21.com/studio/v1",
                protocol="openai_chat",
                models=[Model(id="jamba-mini")],
                managed_key=ManagedKey(provider="ai21", group=uid(), suffix=""),
            ),
            secret,
            expected_revision=removed["revision"],
        )
        states = (await owner.get("/connection/api-keys"))["harnesses"]
        assert states["dsh"]["entries"][0]["id"] == prior.connection_id
        removed = await apply(
            "dsh",
            {"provider": "ai21", "remove_id": prior.connection_id},
            revision=prior.revision,
        )
        assert not removed["entries"]
        check_live_files(tmp_path, secret)


async def test_unified_key_sources(tmp_path, monkeypatch):
    from personal_connections import native
    from personal_connections.native_sources import Candidate

    secret = token()
    host = Candidate(
        Profile(alias="host key", kind="codex", provider="openai", purpose="api_key"),
        {"OPENAI_API_KEY": secret},
        "file",
    )

    def scan(owner, h):
        return ({host.connection(owner, h).origin: host} if h == "codex" else {}, 0)

    monkeypatch.setattr(native, "scan", scan)
    async with site(tmp_path, "opencode", "codex", "dsh", members=0) as (driver, owner):
        await owner.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        listing = await owner.request("POST", "/connection/codex/native/refresh", {})
        assert listing["items"][0]["api_key"]
        start = (await owner.get("/connection/api-keys"))["harnesses"]
        payload = {"provider": "openai", "key": secret}
        await owner.request(
            "POST",
            add("opencode"),
            {**payload, "kind": "provider"},
            headers=condition(start["opencode"]["revision"]),
        )
        states = (await owner.get("/connection/api-keys"))["harnesses"]
        assert secret not in str(states)
        local, old = [states[h]["entries"][0] for h in ("codex", "opencode")]
        assert local["shareable"] and local["origin"] and not old["origin"]
        assert local["group"] == old["group"]
        for h in ("codex", "opencode"):
            current = await owner.request(
                "POST",
                root(h) + "/api-key",
                payload,
                headers=condition(states[h]["revision"]),
            )
            assert current == states[h]
        assert not vault(owner).list("codex").connections
        await owner.request(
            "POST",
            add("opencode"),
            {**payload, "kind": "provider"},
            headers=condition(states["opencode"]["revision"]),
        )
        assert len(vault(owner).list("opencode").connections) == 1
        assert len(driver.observed) == 2
        source = {k: local[k] for k in ("id", "revision", "group")}
        request = {
            "provider": "openai",
            "source": {**source, "harness": "codex", "native": True},
        }
        headers = condition(states["dsh"]["revision"])
        host.secret = {"OPENAI_API_KEY": token()}
        await owner.request(
            "POST", "/connection/dsh/api-key", request, status=409, headers=headers
        )
        host.secret = {"OPENAI_API_KEY": secret}
        linked = await owner.request(
            "POST", "/connection/dsh/api-key", request, headers=headers
        )
        assert linked["entries"][0]["group"] == old["group"]
        await owner.request(
            "POST",
            "/connection/codex/native/refresh",
            {"origin": local["origin"], "enabled": False},
            headers=condition(local["revision"]),
        )
        disabled = (await owner.get("/connection/api-keys"))["harnesses"]["codex"][
            "entries"
        ][0]
        assert not disabled["enabled"] and not disabled["shareable"]
        assert host.secret["OPENAI_API_KEY"] == secret


async def test_custom_api_key_discovery_and_fallback(tmp_path, monkeypatch):
    from identity import policy
    from isolation import egress

    secret = token()
    calls = []
    base = "https://models.example.org"
    data = [{"id": "vendor/chat"}, {"id": "foo:bar"}, {"id": "vendor/chat"}]
    status = 200

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        ctx.authorize()
        assert method == "GET" and service.upstream == ctx.profile.base_url
        calls.append((service.upstream + msg.path, msg.headers))
        if msg.path == "/v1/models":
            yield httpx.Response(
                status,
                json={"data": data[:1], "last_id": "vendor/chat", "has_more": True},
            )
        else:
            yield httpx.Response(status, json={"data": [*data, {}, {"id": secret}]})

    async def public(host, port):
        if host == "private.example.org":
            raise Fault("ENDPOINT_NOT_PUBLIC", 422)
        assert (host, port) == ("models.example.org", 443)
        return ["93.184.216.34"]

    monkeypatch.setattr(egress, "exchange", exchange)
    monkeypatch.setattr(policy, "resolve_public", public)
    async with site(tmp_path, "opencode", "dsh", members=0) as (driver, owner):

        async def create(h, custom, expected=200, **kwargs):
            return await owner.request(
                "POST",
                root(h) + "/api-key",
                {"provider": "custom", "key": secret, "custom": custom, **kwargs},
                headers=condition(vault(owner).list(h).revision),
                status=expected,
            )

        chat = {"base_url": base + "/v1/", "protocol": "openai_chat"}
        messages = {"base_url": base, "protocol": "anthropic_messages"}
        await create("opencode", messages, 422)
        await create("codex", chat, 422)
        await create("dsh", {**chat, "base_url": "http://localhost"}, 422)
        await create("dsh", {**chat, "base_url": "https://127.0.0.1"}, 422)
        blocked = await create(
            "dsh",
            {**chat, "base_url": "https://private.example.org", "model_id": "manual"},
            422,
        )
        assert blocked["code"] == "ENDPOINT_NOT_PUBLIC"
        await create("dsh", chat, 422, provider="openai")
        await create("dsh", chat, 422, key=None)
        await create("dsh", chat, 422, replace_id=uid())
        await create(
            "dsh", chat, 422, source={"harness": "opencode", "id": uid(), "revision": 1}
        )
        assert not calls
        oc = await create("opencode", chat)
        assert secret not in str(oc)
        assert oc["entries"][0]["base_url"] == base + "/v1"
        assert await create("opencode", chat) == oc
        assert calls == [(base + "/v1/models", {"authorization": "Bearer " + secret})]
        (item,) = vault(owner).list("opencode").connections
        assert item.direct_endpoint and item.base_url == base + "/v1"
        assert [m.id for m in item.models] == ["vendor/chat", "foo:bar"]

        dsh = await create("dsh", messages)
        assert dsh["entries"][0]["group"] != oc["entries"][0]["group"]
        assert calls[-2] == (
            base + "/v1/models",
            {"x-api-key": secret, "anthropic-version": "2023-06-01"},
        )

        assert calls[-1] == (base + "/v1/models?after_id=vendor%2Fchat", calls[-2][1])
        assert len(vault(owner).list("dsh").connections[0].models) == 2
        status = 404
        failure = await create("dsh", chat, 422)
        assert failure["code"] == "CUSTOM_MODELS_UNAVAILABLE"
        assert secret not in str(failure)
        assert len(vault(owner).list("dsh").connections) == 1
        manual = await create("dsh", {**chat, "model_id": "manual"})
        assert len(calls) == 4
        assert manual["entries"][-1]["group"] == oc["entries"][0]["group"]
        assert vault(owner).list("dsh").connections[-1].models == [Model(id="manual")]
        assert not driver.verifications
        check_live_files(tmp_path, secret)

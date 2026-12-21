"""MU-07–09: real authentication, policy, HTTP routing and encryption; synthetic driver only."""

import asyncio
import json
import time
from contextlib import asynccontextmanager

import httpx
import pytest
from leased_client import Actor, accounts
from legacy_workspace import legacy_id, make_legacy
from personal_driver import enable_driver, fingerprint
from test_account_workspaces import upgrade
from test_identity_races import ADMIN, Device, devices, pair
from test_identity_races import member as register_member

from db import current_principal, uid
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
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(root / "keys.json"))
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / "config"))


def condition(version):
    return {"if-match": f'"{version}"'}


def vault(actor):
    return actor.app.state.gateway.tasks.vault(actor.jobs)


@asynccontextmanager
async def site(path, *harnesses, members=1):
    async with accounts(path, members=members) as actors:
        app = actors[0].app
        driver = enable_driver(app)
        for actor in actors:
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


@pytest.mark.parametrize("h", ["opencode", "antigravity", "dsh"])
async def test_create_and_replace_only_own_secret(tmp_path, h):
    async with site(tmp_path, h, members=2) as (driver, admin, member, other):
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
        for outsider in (admin, other):
            assert not (await outsider.get(root(h)))["connections"]
            await outsider.request(
                "DELETE", route, headers=condition(item["revision"]), status=404
            )
            await outsider.request(
                "POST",
                add(h),
                dict(body, replace_id=cid),
                headers=condition(item["revision"]),
                status=404,
            )
            await outsider.request(
                "POST",
                route + "/allow-remote",
                headers=condition(item["revision"]),
                status=404,
            )
        assert len(driver.observed) == 1
        again = await other.request(
            "POST", add(h), key_body(h, token()), headers=version
        )
        assert first(again)["id"] != cid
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
        assert await other.get(root(h)) == again
        assert not any(
            secret.encode() in p.read_bytes()
            for p in (tmp_path / "state").rglob("*")
            if p.is_file()
        )


def login(h):
    if h == "codex":
        return "/connection/login/start", {}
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
            await member.request("POST", "/connection/login/status", status=422)
            status = await member.request(
                "POST", "/connection/login/status", {"login_id": key}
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
                "POST", "/connection/logout", headers=condition(1)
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
            method, path, body = "POST", "/connection/login/cancel", {"login_id": key}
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
    async with site(tmp_path, h) as (driver, admin, user):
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
        await admin.device.gate(False)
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
        denied = await user.request(
            "POST", "/connection/login/start", headers=condition(2), status=403
        )
        assert denied["code"] == "REAUTH_REQUIRED"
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


async def test_revision_authority_redaction_and_explicit_legacy_release(tmp_path):
    h = "opencode"
    async with site(tmp_path, h) as (driver, admin, user):
        store = vault(user)
        old = store.create(
            h,
            Profile(
                alias="legacy",
                kind="free",
                provider="opencode",
                purpose="anonymous",
                remote_allowed=False,
            ),
            None,
            expected_revision=2,
        )
        route = root(h) + "/connections/" + old.connection_id
        await user.request("PATCH", route, {"enabled": True}, status=404)
        await admin.request(
            "POST", route + "/allow-remote", headers=condition(1), status=404
        )
        replacement = await user.request(
            "POST",
            add(h),
            {"kind": "free", "replace_id": old.connection_id},
            headers=condition(1),
        )
        item = first(replacement)
        assert item["id"] != old.connection_id and not item["remote_allowed"]
        route = root(h) + "/connections/" + item["id"]
        await user.request(
            "POST",
            route + "/allow-remote",
            {"lan_enabled": True},
            headers=condition(1),
            status=422,
        )
        changed = await user.request(
            "POST", route + "/allow-remote", headers=condition(1)
        )
        assert first(changed)["remote_allowed"]
        await user.request(
            "POST", route + "/allow-remote", headers=condition(1), status=409
        )
        disabled = await user.request(
            "PATCH", route + "/activation", {"enabled": False}, headers=condition(2)
        )
        assert not first(disabled)["enabled"]
        enabled = await user.request(
            "PATCH", route + "/activation", {"enabled": True}, headers=condition(3)
        )
        assert first(enabled)["enabled"] and len(driver.observed) == 2
        for body in (
            {"kind": "provider", "provider": "arbitrary", "key": token()},
            {
                "kind": "custom",
                "base_url": "https://example.invalid",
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
        await user.request("POST", "/connection/check", status=403)
        assert original == vault0.list(h).connections[0]
        driver.mismatch = False
        driver.proceed.clear()
        driver.inspecting.clear()
        waiting = asyncio.create_task(user.request("POST", "/connection/check"))
        await asyncio.wait_for(driver.inspecting.wait(), 1)
        await user.request("POST", "/connection/check", status=429)
        driver.proceed.set()
        assert first(await waiting)["revision"] == 2
        current = vault0.list(h).connections[0]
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
                remote=False,
                authorize=lambda _: True,
            )
            == body["key"]
        )
        assert len(list((store.home / "vault").glob("*/*"))) == 1


async def test_login_transaction_visible_only_to_originating_session(tmp_path):
    from leased_client import Actor
    from test_identity_races import MEMBER, devices, member

    async with (
        site(tmp_path, members=0) as (driver, admin),
        devices(admin.app, 2) as (phone, tablet),
    ):
        _, secret = await member(admin.device, phone)
        assert (await tablet.login(MEMBER, secret)).status_code == 200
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
                "POST", "/connection/login/" + operation, {"login_id": key}, status=404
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
    original = provider.capabilities

    def view():
        if current_principal.get() is None:
            return original()
        provider.actor()
        return {"models": models}

    monkeypatch.setattr(provider, "capabilities", view)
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

        await user.request("PATCH", "/settings", {"search_enabled": False})
        page = await user.request(
            "POST", add(h), key_body(h, token()), headers=condition(2)
        )
        item = first(page)
        assert page["reader_ready"] and not item["verified"]
        assert not (await admin.get(root(h)))["reader_ready"]
        caps = await capabilities()
        (model,) = caps["models"]
        assert not caps["files"]["reader_ready"]
        assert model["files"]["readable_extensions"] == []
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
        assert verified["models"][0]["files"]["readable_extensions"]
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
    async with site(tmp_path, h) as (driver, admin, user):
        created = await user.request(
            "POST", add(h), key_body(h, token()), headers=condition(2)
        )
        cid = first(created)["id"]
        model = capability(user, h, cid, monkeypatch)
        operation = root(h) + "/models/verify"
        body = {"model": model, "confirmed": True, "search": True, "read": False}
        await admin.request("POST", operation, body, headers=condition(1), status=404)
        await user.request(
            "POST",
            operation,
            dict(body, confirmed=False),
            headers=condition(1),
            status=422,
        )
        await user.request("POST", operation, body, headers=condition(2), status=409)
        await user.request("PATCH", "/settings", {"search_enabled": False})
        await user.request("POST", operation, body, headers=condition(1), status=409)
        assert not driver.verifications
        await user.request("PATCH", "/settings", {"search_enabled": True})
        result = await user.request("POST", operation, body, headers=condition(1))
        assert result == {
            "text": True,
            "read": False,
            "search": True,
            "read_search": False,
        }
        assert driver.verifications == [(user.id, h, "test", False, True)]
        item = first(await user.get(root(h)))
        assert item["revision"] == 2 and item["verified"]
        old = vault(user).list(h).connections[0].models[0]
        assert old.program_fingerprint == driver.programs[h].fingerprint
        assert old.search_available and not old.read_search_available
        driver.programs[h] = type(driver.programs[h])(
            harness_id=h, fingerprint=fingerprint("other")
        )
        assert not first(await user.get(root(h)))["verified"]
        activation = root(h) + "/connections/" + cid
        await user.request(
            "PATCH", activation, {"enabled": False}, headers=condition(2)
        )
        await user.request("POST", operation, body, headers=condition(3), status=403)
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
        for invalid in (["high"], ["default", "default"], [], ["default", "/"]):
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
        assert blocked["reason"] == "GLOBAL_DISABLED" and not blocked["key_supported"]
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
        prior = store.list(h).connections[0]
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
        await actor.request("POST", "/connection/check", status=429)
        resume.set()
        tasks = await asyncio.gather(first, second)
        after = store.list(h).connections[0]
        assert exchanges == [True]
        assert (
            after.revision == prior.revision + 1
            and after.execution_revision == prior.revision
        )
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


async def test_instance_login_budget_rejects_the_33rd_then_releases_on_cancel(tmp_path):
    async with site(tmp_path, *HARNESSES, members=8) as (driver, admin, *members):
        service = admin.app.state.gateway.connections
        pending = await asyncio.gather(
            *(start(actor, h) for actor in members for h in HARNESSES)
        )
        assert (
            len(set(pending)) == 32
            and sum(flow.pending for flow in service.flows.values()) == 32
        )
        path, body = login("codex")
        blocked = await admin.send("POST", path, body, headers=condition(2))
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
        await members[0].request(
            "POST",
            "/connection/login/cancel",
            {"login_id": pending[HARNESSES.index("codex")]},
        )
        replacement = await start(admin, "codex")
        assert replacement not in pending and len(service.flows) == 32
        await admin.device.gate(False)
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


async def test_codex_key_single_slot_replacement_and_stale_logout(tmp_path):
    h = "codex"
    path = add(h)
    async with site(tmp_path, h, members=2) as (driver, admin, user, other):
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
        for outsider in (admin, other):
            await outsider.request(
                "POST", path, replacement, headers=headers, status=404
            )
        for url, body in ((path, data), login(h)):
            await user.request(
                "POST", url, body, headers=condition(created["revision"]), status=409
            )
        assert len(driver.observed) == 1 and not driver.started.is_set()
        swapped = await user.request("POST", path, replacement, headers=headers)
        newer = first(swapped)
        assert newer["id"] != old["id"] and newer["revision"] > old["revision"]
        await user.request("POST", "/connection/logout", headers=headers, status=409)
        assert await user.get(root(h)) == swapped
        assert not store._path(profile).exists()
        released = await user.request(
            "POST", "/connection/logout", headers=condition(newer["revision"])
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
            "/connection/logout",
            headers=condition(newer["revision"]),
            status=409,
        )
        driver.resume.set()
        flow = await user.request(
            "POST",
            "/connection/login/start",
            {"replace_id": revived["id"]},
            headers=condition(revived["revision"]),
        )
        signed = first(await settled(user, h, flow["login"]["login_id"], "complete"))
        assert signed["method"] == "oauth" and signed["revision"] > revived["revision"]
        await user.request(
            "POST",
            "/connection/logout",
            headers=condition(revived["revision"]),
            status=409,
        )
        assert not any(
            key.encode() in file.read_bytes()
            for file in (tmp_path / "state").rglob("*")
            if file.is_file()
        )


async def test_codex_key_revalidates_session_before_publication(tmp_path):
    h = "codex"
    async with site(tmp_path, h) as (driver, admin, user):
        driver.proceed.clear()
        version = condition((await user.get(root(h)))["revision"])
        body = {"alias": "personal", "key": token()}
        pending = asyncio.create_task(
            user.request("POST", add(h), body, headers=version, status=403)
        )
        await asyncio.wait_for(driver.inspecting.wait(), 2)
        await user.request("POST", add(h), body, headers=version, status=429)
        auth = admin.app.state.gateway.auth
        with auth.store.transaction() as db:
            db.execute(
                "UPDATE web_sessions SET reauth_at=0 WHERE id=?",
                (user.view["session"]["id"],),
            )
        driver.proceed.set()
        assert (await pending)["code"] == "REAUTH_REQUIRED"
        denied = await user.request("POST", add(h), body, headers=version, status=403)
        assert denied["code"] == "REAUTH_REQUIRED"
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
            remote_allowed=False,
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
            assert current.enabled and not current.remote_allowed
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


def legacy_console(state):
    """Keep the legacy local provider and add a second, metered local account."""
    make_legacy(state, all_backups=False)
    write_private(
        state / "sandbox.json", {"mode": "auto", "download_source": "official"}
    )
    folder = state / "opencode-home"
    path = folder / "connections.json"
    manifest = json.loads(path.read_bytes())
    cid = uid()
    manifest["connections"].append(
        {
            "id": cid,
            "alias": "console",
            "kind": "console",
            "provider": "opencode",
            "method": "oauth",
            "enabled": True,
            "lan_enabled": False,
        }
    )
    write_private(path, manifest)
    data = folder / "profiles" / cid / "data"
    data.mkdir(parents=True, mode=0o700)
    grant = {
        "type": "oauth",
        "access": token(),
        "refresh": token(),
        "expires": int(time.time() * 1000) + 3600000,
        "accountId": uid(),
        "orgID": uid(),
    }
    write_private(data / "auth.json", {"opencode": grant})
    return cid, grant


@asynccontextmanager
async def upgraded_devices(tmp_path):
    codes = []
    app = upgrade(tmp_path, codes)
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
        setup = await owner.send(
            "/auth/setup", dict(email=ADMIN, setup_code=codes.pop(), **pair(password))
        )
        if setup.status_code == 202:
            await asyncio.gather(*list(app.state.workspaces.tasks.values()))
        else:
            assert setup.status_code == 201
        assert (await owner.login(ADMIN, password)).status_code == 200
        await owner.gate(True)
        await register_member(owner, other)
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
        assert (await remote.login(ADMIN, password)).status_code == 200
        yield (
            local,
            await Actor(app, remote).open(),
            await Actor(app, other).open(),
            password,
        )


async def opencode_options(actor):
    page = await actor.get("/capabilities")
    caps = next(c for c in page["harnesses"] if c["harness_id"] == "opencode")
    return {model["connection_id"]: model["id"] for model in caps["models"]}


async def test_codex_browser_preference_cannot_override_entry_or_switch_sessions(
    tmp_path,
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    async with upgraded_devices(tmp_path) as (local, remote, _, _):
        driver = enable_driver(local.app)
        store = vault(local)
        current = store.list("codex")
        if not current.enabled:
            store.set_enabled("codex", True, expected_revision=current.revision)
        path = "/connection/codex/login/"
        assert local.id == remote.id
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


async def test_migrated_opencode_release_is_per_connection_across_entries(
    tmp_path, monkeypatch
):
    cid, grant = legacy_console(tmp_path / "state")
    h = "opencode"
    async with upgraded_devices(tmp_path) as (local, remote, other, password):
        driver = enable_driver(local.app)
        gateway = local.app.state.gateway
        inspected, generated = [], []
        reported = asyncio.Event()

        async def inspect(ctx, secret):
            ctx.authorize()
            console = ctx.profile.kind == "console"
            assert (secret == grant) is console
            inspected.append(ctx.remote)
            return Result(
                identity=ctx.profile.identity,
                models=[
                    Model(
                        id="opencode-go/demo" if console else "deepseek/chat",
                        source="go" if console else "provider",
                        billing="paid" if console else "provider",
                        context_window=32_000,
                        verified=True,
                        program_fingerprint=driver.programs[h].fingerprint,
                    )
                ],
            )

        async def rotate(ctx, secret):
            ctx.authorize()
            assert ctx.owner == local.id and secret == grant

        async def report(ctx, secret, publish):
            ctx.authorize()
            assert ctx.owner == local.id and secret == grant
            publish({"go": {"rolling": {"percent": 25}}})
            reported.set()

        async def generate(ctx, secret, turn):
            ctx.authorize()
            assert ctx.owner == local.id and secret == grant
            generated.append(ctx.remote)
            turn.quota({"go": {"rolling": {"percent": 30}}})
            turn.delta("released")

        monkeypatch.setattr(driver, "inspect", inspect)
        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(gateway.driver, "report", report)
        monkeypatch.setattr(gateway.driver, "generate", generate)

        checked = await local.request("POST", root(h) + "/check")
        old = legacy_id("opencode")
        items = {c["id"]: c for c in checked["connections"]}
        assert set(items) == {cid, old} and all(
            not c["remote_allowed"] for c in items.values()
        )
        page = await local.request(
            "POST",
            add(h),
            {
                "kind": "provider",
                "provider": "deepseek",
                "key": token(),
                "replace_id": old,
            },
            headers=condition(items[old]["revision"]),
        )
        sibling = next(c for c in page["connections"] if c["id"] != cid)
        assert sibling["id"] != old and not sibling["remote_allowed"]
        options = await opencode_options(local)
        assert set(options) == {cid, sibling["id"]}
        model = options[cid]
        await local.request(
            "PATCH",
            "/settings",
            {
                "search_enabled": False,
                "first_use_confirmed": True,
                "harness_preferences": {
                    h: {
                        "model": model,
                        "effort": None,
                        "visible_models": {cid: [model]},
                    }
                },
            },
        )
        tree = await local.request(
            "POST",
            "/trees",
            {"title": "meter", "harness_id": h, "project_id": local.project},
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(
                    (await local.get("/projects"))["catalog_revision"]
                ),
            },
        )
        branch = tree["root_branch"]["id"]
        usage = f"/branches/{branch}/usage"
        await local.get(usage)
        await asyncio.wait_for(reported.wait(), 4)
        await idle(gateway.connections, h)
        assert (await local.get(usage))["quota"]["five_hour_percent"] == 75
        hidden = (await remote.get(usage))["quota"]
        assert (
            hidden["pool_id"] == "opencode:pending"
            and hidden["five_hour_percent"] is None
        )
        assert not await opencode_options(remote)
        await remote.request("POST", root(h) + "/check")
        await remote.request(
            "PATCH",
            root(h) + "/connections/" + sibling["id"] + "/activation",
            {"enabled": True},
            headers=condition(sibling["revision"]),
            status=403,
        )
        assert inspected == [False, False, False]
        question = {
            "question": "hi",
            "tip_version_id": None,
            "model": model,
            "effort": None,
        }
        path = f"/branches/{branch}/questions"
        denied = await remote.request(
            "POST", path, question, headers={"idempotency-key": uid()}, status=503
        )
        assert denied["code"] == "MODEL_UNAVAILABLE" and not generated
        release = root(h) + "/connections/" + cid + "/allow-remote"
        version = condition(items[cid]["revision"])
        await other.request("POST", release, headers=version, status=404)
        with gateway.auth.store.transaction() as db:
            db.execute(
                "UPDATE web_sessions SET reauth_at=0 WHERE id=?",
                (remote.view["session"]["id"],),
            )
        stale = await remote.request("POST", release, headers=version, status=403)
        assert stale["code"] == "REAUTH_REQUIRED" and not await opencode_options(remote)
        remote.view = await remote.request(
            "POST", "/auth/reauth", {"password": password}
        )
        await remote.request("POST", release, headers=version)
        assert await opencode_options(remote) == {cid: model}
        assert await opencode_options(local) == options
        assert not await opencode_options(other)
        await other.get(usage, status=404)
        run = await remote.request(
            "POST", path, question, headers={"idempotency-key": uid()}, status=202
        )
        await remote.wait_jobs()
        assert (await remote.get("/runs/" + run["run_id"]))["text"] == "released"
        assert generated == [True]
        assert (await remote.get(usage))["quota"]["five_hour_percent"] == 70


async def test_restore_requires_completion_or_cancellation_of_device_login(tmp_path):
    async with site(tmp_path, "codex") as (driver, _, member):
        backup = await member.request("POST", "/backups")
        restore = f"/backups/{backup['id']}/restore"
        key = await start(member, "codex")
        await asyncio.wait_for(driver.started.wait(), 2)
        response = await member.request("POST", restore, {"confirm": True}, status=409)
        assert response["code"] == "CONNECTION_BUSY"
        previous = member.library
        await member.request("POST", "/connection/login/cancel", {"login_id": key})
        await idle(member.app.state.gateway.connections, "codex")
        await member.request("POST", restore, {"confirm": True})
        await member.open()
        assert previous != member.library
        assert not (await member.get(root("codex")))["connections"]

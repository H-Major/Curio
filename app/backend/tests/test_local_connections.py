"""Signed-in local admin, synthetic host files and upstreams only."""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from personal_driver import enable_driver
from test_personal_connections import (
    ask_remote,
    condition,
    first,
    signed_in_devices,
    site,
    vault,
)

from db import Fault, uid
from identity.security import token
from isolation import codex, dsh
from isolation.opencode import device
from personal_connections import Result, native
from personal_connections.policy import CatalogOwner
from personal_connections.refresh import RefreshQueue
from personal_credentials import Model
from private_files import write_private


async def opencode_options(actor):
    page = await actor.get("/capabilities")
    caps = next(c for c in page["harnesses"] if c["harness_id"] == "opencode")
    return {model["connection_id"]: model["id"] for model in caps["models"]}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "GOOGLE_GEMINI_BASE_URL",
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "GEMINI_API_KEY",
        "OPENCODE_CONFIG_DIR",
        "OPENCODE_CONFIG",
        "OPENCODE_DB",
        "CODEX_HOME",
        "DSH_HOME",
    ):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    for name in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(root))
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(root / "keys.json"))
    return root


async def preview(admin, h):
    return await admin.request("POST", f"/connection/{h}/local/preview")


async def confirm(admin, h, listing, status=200):
    return await admin.request(
        "POST",
        f"/connection/{h}/local/confirm",
        {"candidate_id": listing["items"][0]["candidate_id"]},
        headers=condition(listing["revision"]),
        status=status,
    )


@pytest.fixture
async def addresses(monkeypatch):
    values = ["8.8.8.8"]

    async def dns(host, port, **_):
        assert (host, port) == ("api.example.org", 443)
        return [(None, None, None, None, (ip, port)) for ip in values]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setenv("no_proxy", "api.example.org")
    return values


async def test_custom_provider_import_without_shared_approval_requires_unchanged_source(
    tmp_path, home, addresses
):
    h = "opencode"
    directory = home / h
    directory.mkdir()
    config_path = directory / "opencode.jsonc"
    address = "https://api.example.org/v1"
    key = token()

    def configure(value):
        config = {
            "npm": "@ai-sdk/openai-compatible",
            "options": {"baseURL": address, "apiKey": value},
            "models": {"first": {}, "second": {}, "skip": {"disabled": True}},
        }
        config_path.write_text(
            "// fixture\n" + json.dumps({"provider": {"gateway": config}})
        )

    configure(key)
    # A configured inline key must never be replaced by a stored account key.
    (directory / "auth.json").write_text(
        json.dumps({"gateway": {"type": "api", "key": token()}})
    )
    async with site(tmp_path, h, members=0, demo=True) as (driver, admin, user):
        await user.request("POST", "/connection/opencode/local/preview", status=403)
        listing = await preview(admin, h)
        assert key not in str(listing) and str(home) not in str(listing)
        (row,) = listing["items"]
        assert (
            row["name"] == "gateway"
            and row["base_url"] == address
            and row["models"] == 2
        )
        await confirm(user, h, listing, 403)
        choice = {"candidate_id": row["candidate_id"]}
        headers = condition(listing["revision"])
        path = "/connection/opencode/local/target"
        addresses.clear()
        error = await admin.request("POST", path, choice, headers=headers, status=422)
        assert error["code"] == "ENDPOINT_DNS_FAILED"
        addresses.append("8.8.8.8")
        assert await admin.request("POST", path, choice, headers=headers) == {
            "intranet_token": None
        }
        policy = await admin.get("/admin/endpoints")
        configure(token())
        await confirm(admin, h, listing, 409)
        assert not driver.observed
        configure(key)
        saved = await confirm(admin, h, listing)
        item = first(saved)
        target = item["endpoint_id"]
        assert target and item["base_url"] == address
        assert await admin.get("/admin/endpoints") == policy
        assert [m["id"] for m in item["models"]] == ["first", "second"]
        assert key not in str(saved) and not vault(user).list(h).connections
        assert driver.observed == [(admin.id, h, target)]
        assert vault(admin).reveal(
            h,
            item["id"],
            expected_revision=item["revision"],
            identity_version=1,
            authorize=lambda actual: True,
        ) == {"type": "api", "key": key}
        await confirm(admin, h, listing, 409)
        assert (await preview(admin, h))["items"][0]["replace_id"] == item["id"]


async def test_intranet_import_follows_owner_across_devices(
    tmp_path, home, addresses, monkeypatch
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    h = "opencode"
    address = "https://api.example.org/v1"
    key = token()
    config = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": address, "apiKey": key},
        "models": {"demo": {}},
    }
    (home / h).mkdir()
    (home / h / "opencode.json").write_text(
        json.dumps({"provider": {"gateway": config}})
    )
    addresses[:] = ["2001:4860:4860::8888", "10.8.0.5"]
    async with signed_in_devices(tmp_path, demo=True) as (admin, remote, user):
        driver = enable_driver(admin.app)
        gateway = admin.app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        store = vault(admin)
        state = store.list(h)
        if not state.enabled:
            store.set_enabled(h, True, expected_revision=state.revision)

        entries = []

        async def inspect(ctx, secret):
            ctx.authorize()
            entries.append(ctx.remote)
            assert ctx.owner == admin.id and secret["key"] == key
            return Result(
                models=[
                    Model(
                        id="ct-custom/demo",
                        source="custom",
                        billing="provider",
                        program_fingerprint=driver.programs[h].fingerprint,
                        verified=True,
                    )
                ]
            )

        driver.inspect = inspect
        listing = await preview(admin, h)
        choice = {"candidate_id": listing["items"][0]["candidate_id"]}
        headers = condition(listing["revision"])
        root = "/connection/opencode"
        path = root + "/local/target"
        for actor in (user, remote):
            await actor.request("POST", path, choice, headers=headers, status=403)
        shared = await admin.get("/admin/endpoints")
        denied = await admin.request(
            "POST",
            "/admin/endpoints",
            {"harness_id": h, "base_url": address},
            headers=condition(shared["revision"]),
            status=422,
        )
        assert denied["code"] == "ENDPOINT_NOT_PUBLIC"
        monkeypatch.setenv("https_proxy", "http://proxy.example.org")
        monkeypatch.setenv("no_proxy", "other.example.org")
        assert (await admin.request("POST", path, choice, headers=headers, status=422))[
            "code"
        ] == "INTRANET_PROXY"
        monkeypatch.setenv("no_proxy", "api.example.org")
        proof = await admin.request("POST", path, choice, headers=headers)
        assert (
            proof["intranet_token"]
            and key not in str(proof)
            and addresses[1] not in str(proof)
        )
        await confirm(admin, h, listing, 403)
        path = root + "/local/confirm"
        await admin.request(
            "POST",
            path,
            choice | {"intranet_token": "0" * 64},
            headers=headers,
            status=422,
        )
        addresses[1] = "10.8.0.6"
        await admin.request("POST", path, choice | proof, headers=headers, status=422)
        addresses[1] = "10.8.0.5"
        saved = await admin.request("POST", path, choice | proof, headers=headers)
        item = next(c for c in saved["connections"] if c["intranet_url"] == address)
        assert item["remote_allowed"] and not item["pending_approval"]
        assert key not in str(saved) and proof["intranet_token"] not in str(saved)
        assert await admin.get("/admin/endpoints") == shared
        options = await opencode_options(admin)
        assert item["id"] in options and await opencode_options(remote) == options
        assert first(await remote.get(root)) == item
        await user.request("GET", root, status=403)
        assert item["id"] not in await opencode_options(user)
        await user.request("GET", "/connection/endpoints", status=403)
        assert address not in str(await remote.get("/connection/endpoints"))
        checked = first(await remote.request("POST", root + "/check"))
        assert entries == [False, True]

        async def generate(ctx, secret, turn):
            ctx.authorize()
            assert ctx.remote and ctx.connection.intranet_pin and secret["key"] == key
            turn.delta("answer")

        monkeypatch.setattr(gateway.driver, "generate", generate)
        await ask_remote(remote, h, options[item["id"]])
        endpoint = root + "/connections/" + item["id"]
        version = condition(checked["revision"])
        await user.request("DELETE", endpoint, headers=version, status=403)
        await remote.request("DELETE", endpoint, headers=version)
        assert item["id"] not in await opencode_options(admin)


def test_native_codex_empty_config_keeps_subscription_and_file_checks(home):
    from personal_connections import local_sources, native_sources
    from personal_credentials.safe import VaultError

    folder = home / ".codex"
    folder.mkdir(mode=0o700)
    config, auth = folder / "config.toml", folder / "auth.json"
    config.touch(mode=0o600)
    data = {
        "tokens": {
            "account_id": uid(),
            "access_token": token(),
            "refresh_token": token(),
            "id_token": token(),
        }
    }
    write_private(auth, data)
    owner = uid()
    found, failed = native_sources.scan(owner, "codex")
    assert len(found) == 1 and not failed
    (source,) = found.values()
    assert source.profile.purpose == "oauth" and source.default is None
    assert source.secret["local_access"] and not source.secret["tokens"]["refresh_token"]
    assert json.loads(auth.read_bytes()) == data

    auth.write_bytes(b"")
    with pytest.raises(VaultError):
        local_sources.codex_file(auth, 256 * 1024)


@pytest.mark.parametrize("h", ["codex", "opencode"])
async def test_subscription_access_never_rotates_host_login(
    tmp_path, home, h, monkeypatch
):
    folder = home / (".codex" if h == "codex" else "opencode")
    folder.mkdir()
    access, refresh = token(), token()
    data = (
        {
            "tokens": {
                "id_token": token(),
                "account_id": uid(),
                "access_token": access,
                "refresh_token": refresh,
            }
        }
        if h == "codex"
        else {
            "opencode": {
                "type": "oauth",
                "accountId": uid(),
                "orgID": uid(),
                "access": access,
                "refresh": refresh,
                "expires": int(time.time() * 1000) + 30000,
            }
        }
    )
    path = folder / "auth.json"
    path.write_text(json.dumps(data))

    async def catalog(ctx, secret):
        return [Model(id="example")]

    async def forbidden(*args):
        pytest.fail("unexpected token rotation")

    monkeypatch.setattr(codex, "supports", lambda *_: True)
    monkeypatch.setattr(codex, "catalog", catalog)
    monkeypatch.setattr(codex.auth, "refresh", forbidden)

    async def inspect(ctx, secret):
        ctx.authorize()
        assert access in str(secret) and refresh not in str(secret)
        if h == "codex":
            assert await codex.rotate(ctx, secret) is None
            return await codex.inspect(ctx, secret)
        else:
            assert device.verified(ctx, secret)["access"] == access
            assert await device.rotate(ctx, secret) is None
        return Result(identity=ctx.profile.identity, models=[Model(id="example")])

    async with site(tmp_path, h) as (driver, admin, _):
        driver.inspect = inspect
        listing = await preview(admin, h)
        saved = await confirm(admin, h, listing)
        assert first(saved)["method"] == "oauth"
        assert all(s not in str([listing, saved]) for s in (access, refresh))
        assert json.loads(path.read_text()) == data


async def test_environment_and_dsh_keys_stay_in_their_own_adapter(
    tmp_path, home, monkeypatch
):
    gemini, deepseek = token(), token()
    monkeypatch.setenv("GEMINI_API_KEY", gemini)
    root = home / ".dsh"
    root.mkdir()
    (root / ".credentials.yaml").write_text(
        json.dumps({"version": 1, "refs": {"DEEPSEEK_API_KEY": deepseek}})
    )
    async with site(tmp_path, "antigravity", "dsh") as (_, admin, _user):
        listing = await preview(admin, "antigravity")
        await confirm(admin, "dsh", listing, 409)
        for h, key in (("antigravity", gemini), ("dsh", deepseek)):
            saved = await confirm(admin, h, await preview(admin, h))
            assert key not in str(saved)
            assert first(saved)["method"] == "api_key"
            again = await confirm(admin, h, await preview(admin, h))
            assert first(again)["id"] == first(saved)["id"]


async def test_local_dsh_grant_checks_account_and_denies_public_admin(
    tmp_path, home, monkeypatch
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    secret = token()
    grant = {
        "kind": "grant",
        "payload": {"version": 1, "issuer": dsh.account.PLATFORM, "token": secret},
    }
    write_private(
        home / ".dsh" / ".credentials.yaml",
        {"version": 1, "records": {"deepseek-account-platform/default": grant}},
    )

    async def fetch(ctx, path, headers):
        assert headers == {"x-dsh-auth-token": secret}
        return {"id": "synthetic"} if path == dsh.account.WHO else {}

    async def catalog(ctx, secret):
        return [Model(id="example")]

    monkeypatch.setattr(dsh.account, "fetch", fetch)
    monkeypatch.setattr(dsh, "catalog", catalog)
    monkeypatch.setattr(dsh, "supports", lambda *_: True)
    async with signed_in_devices(tmp_path) as (admin, remote, _):
        driver = enable_driver(admin.app)
        driver.inspect = dsh.inspect
        store = vault(admin)
        state = store.list("dsh")
        if not state.enabled:
            store.set_enabled("dsh", True, expected_revision=state.revision)
        listing = await preview(admin, "dsh")
        assert secret not in str(listing)
        assert not (await remote.get("/connection/dsh"))["local_supported"]
        await remote.request("POST", "/connection/dsh/local/preview", status=403)
        await confirm(remote, "dsh", listing, 403)
        item = first(await confirm(admin, "dsh", listing))
        assert item["method"] == "oauth" and item["remote_allowed"]
        assert store.list("dsh").connections[0].identity
        checked = await remote.request("POST", "/connection/dsh/check")
        assert first(checked)["id"] == item["id"]


async def test_native_remote_discovery_rotation_and_revocation(
    tmp_path, home, monkeypatch
):
    write_private(
        tmp_path / "state" / "public-domains.json", {"domains": ["legacy.invalid"]}
    )
    h = "opencode"
    (home / h).mkdir()
    config = home / h / "opencode.json"
    key = token()

    def configure(key, url="http://127.0.0.1:8001/v1"):
        config.write_text(
            json.dumps(
                {
                    "model": "gateway/demo",
                    "provider": {
                        "gateway": {
                            "npm": "@ai-sdk/openai-compatible",
                            "options": {"baseURL": url, "apiKey": key},
                            "models": {"demo": {}, "second": {}},
                        }
                    },
                }
            )
        )

    configure(key)
    path = "/connection/native"
    refresh = "/connection/opencode/native/refresh"
    async with signed_in_devices(tmp_path, demo=True) as (admin, remote, user):
        driver = enable_driver(admin.app)
        gateway = admin.app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        store = vault(admin)
        store.set_enabled(h, True, expected_revision=store.list(h).revision)

        async def inspect(ctx, secret):
            ctx.authorize()
            return Result(
                models=[
                    Model(
                        id="ct-custom/" + m.id,
                        source="custom",
                        billing="provider",
                        program_fingerprint=driver.programs[h].fingerprint,
                        verified=True,
                    )
                    for m in ctx.profile.models
                ]
            )

        driver.inspect = inspect
        snapshot = f"/connection/{h}/native"
        await user.request("GET", snapshot, status=403)
        await user.request("POST", refresh, status=403)
        await remote.request("POST", refresh, status=403)
        await remote.request("PATCH", path, {"enabled": True}, headers=condition(1))
        assert (await remote.get(snapshot))["listing"] is None
        listing = await remote.request("POST", refresh)
        assert key not in str(listing) and listing["items"][0]["state"] == "ready", (
            listing
        )
        assert listing["items"][0]["alias"] == "gateway"
        # The read-only request returns the saved display even while a rescan is locked out.
        native_service = gateway.connections.native
        async with native_service.locks[h]:
            saved = await asyncio.wait_for(admin.get(snapshot), 2)
        assert saved["listing"] == listing
        paged = {"x-model-catalog": "paged"}
        caps = await remote.get("/capabilities", headers=paged)
        rows = caps["settings_previews"][h]["native"]
        assert not rows and listing["items"][0]["api_key"]
        assert key not in str(caps["settings_previews"])
        assert "settings_previews" not in await user.get("/capabilities", headers=paged)
        cid = listing["items"][0]["id"]
        assert not store.list(h).connections and not await opencode_options(user)
        caps = next(
            c
            for c in (await admin.get("/capabilities"))["harnesses"]
            if c["harness_id"] == h
        )
        assert cid in caps["default_model"] and caps["default_model"].endswith("/demo")
        origin = listing["items"][0]["origin"]
        off = await remote.request(
            "POST", refresh, {"origin": origin, "enabled": False}, headers=condition(2)
        )
        assert off["items"][0]["state"] == "off"
        assert not await opencode_options(admin)
        assert (await remote.request("POST", refresh))["items"][0]["state"] == "off"
        await remote.request(
            "POST", refresh, {"origin": origin, "enabled": True}, headers=condition(3)
        )
        rotated = token()
        configure(rotated)
        seen = []

        async def generate(ctx, secret, turn):
            ctx.authorize()
            seen.append(secret["key"])
            turn.delta("answer")

        monkeypatch.setattr(gateway.driver, "generate", generate)
        await ask_remote(remote, h, caps["default_model"])
        assert seen == [rotated]
        configure(rotated, "http://10.8.0.5:8001/v1")
        changed = await admin.request("POST", refresh)
        assert (
            changed["items"][0]["id"] != cid and changed["items"][1]["state"] == "stale"
        )
        assert (await remote.get(snapshot))["listing"] == changed
        await remote.request("PATCH", path, {"enabled": False}, headers=condition(4))
        assert (await remote.get(snapshot))["listing"] is None
        caps = await remote.get("/capabilities", headers=paged)
        assert not caps["settings_previews"][h]["native"]
        assert not caps["settings_previews"][h]["models"]
        assert not await opencode_options(admin)


async def test_agy_host_identity_is_live_and_administrator_only(
    tmp_path, home, monkeypatch
):
    from types import SimpleNamespace

    from antigravity_cli import runtime
    from db import Fault
    from isolation import antigravity
    from isolation.antigravity import google
    from personal_connections import Operation, native_sources

    marker = home / runtime.UNIFIED_SESSION
    (home / runtime.CLI_DIR).mkdir(mode=0o700, parents=True)
    for platform in ("linux", "darwin", "win32"):
        system = SimpleNamespace(platform=platform)
        monkeypatch.setattr(native_sources, "sys", system)
        monkeypatch.setattr(runtime, "sys", system)
        candidate, = native_sources.google_subscription()
        assert candidate.host_login and candidate.secret is None
        env = runtime.host_login_env(str(home))
        if platform == "win32":
            assert "USERPROFILE" not in env
        else:
            assert env["HOME"] == str(home)
    marker.touch(mode=0o600)
    assert runtime.host_login_env(str(home)) == {"USERPROFILE": str(home)}
    h = "antigravity"
    refresh = "/connection/antigravity/native/refresh"
    who = "first"
    calls = []

    async def status(ctx, secret):
        ctx.authorize()
        assert runtime.host_login_home(ctx.profile, secret) == str(home)
        calls.append(who)
        if who == "timeout":
            raise Fault("NETWORK_TIMEOUT", 503)
        identity = runtime.account_id(f"{who}@example.invalid")
        if not who or ctx.profile.identity not in (None, identity):
            raise Fault("LOGIN_REQUIRED", 403)
        return identity, None, None

    async def catalog(ctx, secret):
        ctx.authorize()
        assert secret is None
        return [Model(id="gemini-pro", billing="account", source="google")]

    monkeypatch.setattr(google, "status", status)
    monkeypatch.setattr(antigravity, "catalog", catalog)
    monkeypatch.setattr(antigravity, "supports", lambda *_: True)
    async with site(tmp_path, h, members=0, demo=True) as (driver, admin, visitor):
        gateway = admin.app.state.gateway
        service = gateway.connections
        driver.inspect = antigravity.inspect
        monkeypatch.setattr(driver, "rotate", antigravity.rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        await admin.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        await visitor.request("POST", refresh, status=403)
        assert not calls
        listing = await admin.request("POST", refresh)
        assert listing["items"][0]["state"] == "ready"
        assert "example.invalid" not in str(listing)
        assert await admin.request("POST", refresh) == listing
        assert calls == ["first", "first"]
        store = vault(admin)
        assert not store.list(h).connections
        (item,) = service.native.project(store.list(h)).connections
        assert item.host_login and not item.credential_ref and item.identity
        assert not list(gateway.demo.options(h))
        ctx = Operation(admin.id, h, driver.programs[h], item, item, False, lambda: None)
        _, secret = await service.execution(store, ctx, uid())
        assert secret is None and calls[-1] == "first" and len(calls) == 3
        who = "timeout"
        transient = await admin.request("POST", refresh)
        assert transient["items"][0]["state"] == "network_error"
        assert transient["items"][0]["id"] == item.connection_id
        assert service.native.project(store.list(h)).connections == [item]
        with pytest.raises(Fault, match="NETWORK_TIMEOUT"):
            await service.execution(store, ctx, uid())
        who = "second"
        with pytest.raises(Fault, match="LOGIN_REQUIRED"):
            await service.execution(store, ctx, uid())
        updated = await admin.request("POST", refresh)
        assert updated["items"][0]["id"] != item.connection_id
        assert updated["items"][1]["state"] == "stale"
        who = ""
        logged_out = await admin.request("POST", refresh)
        assert logged_out["items"][0]["state"] == "login_required"
        assert not service.native.project(store.list(h)).connections
        assert marker.read_bytes() == b"" and not list((home / runtime.CLI_DIR).iterdir())


async def test_native_google_subscription_is_bound_to_current_host_account(
    tmp_path, home, monkeypatch
):
    import base64

    from personal_driver import fingerprint
    from test_isolated_authority import watching

    from antigravity_cli.runtime import CLI_DIR, GOOGLE_FILES
    from db import Fault
    from isolation import antigravity
    from personal_connections import Operation
    from workspaces.provider import selection

    h = "antigravity"
    folder = home / CLI_DIR
    folder.mkdir(parents=True)
    grant, marker = (folder / name for name in GOOGLE_FILES)
    marker.touch(mode=0o600)
    grant.touch(mode=0o600)
    original = token()
    grant.write_text(original)
    refresh = "/connection/antigravity/native/refresh"
    checks = []

    async def status(ctx, files):
        ctx.authorize()
        assert not files[marker.name]
        identity = fingerprint(base64.b64decode(files[grant.name]).decode())
        checks.append(identity)
        if ctx.profile.identity and ctx.profile.identity != identity:
            raise Fault("LOGIN_REQUIRED", 403)
        return identity, None, files

    async def catalog(ctx, files):
        return [
            Model(id=name, billing="account", source="google")
            for name in ("gemini-pro", "claude-opus", "gpt-oss", "unknown")
        ]

    async with site(tmp_path, h, members=0, demo=True) as (driver, admin, user):
        service = admin.app.state.gateway.connections
        driver.inspect = antigravity.inspect
        monkeypatch.setattr(driver, "rotate", antigravity.rotate, raising=False)
        monkeypatch.setattr(antigravity, "supports", lambda *_: True)
        monkeypatch.setattr(antigravity.google, "status", status)
        monkeypatch.setattr(antigravity, "catalog", catalog)
        await admin.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        await user.request("POST", refresh, status=403)
        listing = await admin.request("POST", refresh)
        assert listing["unsupported"] == 0 and listing["items"][0]["state"] == "ready"
        assert original not in str(listing)
        assert await admin.request("POST", refresh) == listing
        assert checks == [fingerprint(original)]
        store = vault(admin)
        assert not store.list(h).connections
        assert not service.native.project(vault(user).list(h)).connections
        item = service.native.project(store.list(h)).connections[0]
        ctx = Operation(
            admin.id, h, driver.programs[h], item, item, False, lambda: None
        )
        await service.execution(store, ctx, uid())
        assert checks == [fingerprint(original)] * 2 and grant.read_text() == original
        gateway = admin.app.state.gateway
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        reports = []
        started, resume = asyncio.Event(), asyncio.Event()

        async def report(operation, secret, publish):
            operation.authorize()
            assert operation.owner == admin.id and operation.connection == item
            assert base64.b64decode(secret[grant.name]).decode() == original
            reports.append(operation.owner)
            started.set()
            await resume.wait()
            publish(
                {
                    "gemini": {"five_hour": (44, None), "week": (67, None)},
                    "other": {"five_hour": (0, None), "week": (31, None)},
                }
            )

        monkeypatch.setattr(gateway.driver, "report", report)

        def query(model):
            return admin.request(
                "POST",
                "/usage/quota",
                {
                    "harness_id": h,
                    "model": selection(h, admin.id, item, model),
                },
            )

        gemini, claude, gpt, unknown = item.models
        assert (await query(unknown))["five_hour_percent"] is None and not reports
        # A branch using the other pool must receive its own reading even
        # when the home page started the query with Gemini.
        default = {"model": selection(h, admin.id, item, claude), "effort": None}
        await admin.patch_settings({"harness_preferences": {h: {"default": default}}})
        projects = await admin.get("/projects")
        tree = await admin.request(
            "POST",
            "/trees",
            {"project_id": admin.project, "title": "quota", "harness_id": h},
            status=201,
            headers={
                "x-catalog-revision": str(projects["catalog_revision"]),
                "idempotency-key": uid(),
            },
        )
        branch = tree["root_branch"]["id"]
        async with watching(admin) as pipe:
            assert await pipe.subscribe(branch) == [branch]
            first_read = asyncio.create_task(query(gemini))
            await asyncio.wait_for(started.wait(), 3)
            second_read = asyncio.create_task(query(claude))
            await asyncio.sleep(0)
            resume.set()
            left, right = await asyncio.gather(first_read, second_read)
            event = await pipe.json()
            assert event["type"] == "usage.updated"
            assert event["quota"]["pool_id"] == right["pool_id"]
            assert event["quota"]["week_percent"] == 31
        assert left["pool_id"] != right["pool_id"]
        assert left["five_hour_percent"] == 44 and right["five_hour_percent"] == 0
        shared = await query(gpt)
        assert shared["pool_id"] == right["pool_id"] and shared["week_percent"] == 31
        assert (await query(unknown))["week_percent"] is None
        assert reports == [admin.id] and checks == [fingerprint(original)] * 3
        assert grant.read_text() == original
        grant.write_text(token())
        with pytest.raises(Fault, match="LOGIN_REQUIRED"):
            await service.execution(store, ctx, uid())
        changed = await admin.request("POST", refresh)
        assert not admin.jobs.providers[h].meters.cache
        assert changed["items"][0]["id"] != item.connection_id
        assert changed["items"][1]["state"] == "stale"
        grant.unlink()
        marker.unlink()
        await admin.request("POST", refresh)
        assert not service.native.project(store.list(h)).connections


async def test_native_helper_scope_requires_new_approval(tmp_path, home, monkeypatch):
    from test_isolation_platform import PATHS

    from isolation import process
    from isolation.platforms.contract import Target

    folder = home / ".codex"
    folder.mkdir()
    helper = folder / "helper"
    helper.write_bytes(b"fixture")
    calls = []
    secret = token()

    def configure(arg):
        (folder / "config.toml").write_text(
            'model_provider="gateway"\n[model_providers.gateway]\n'
            'base_url="https://example.org/v1"\n[model_providers.gateway.auth]\n'
            f'command="{helper.as_posix()}"\nargs=["{arg}"]\n'
        )

    async def output(self, plan, **kwargs):
        calls.append([plan.mounts[plan.command[0]], *plan.command[1:]])
        return secret.encode()

    monkeypatch.setattr(process, "trusted_file", lambda path: True)
    monkeypatch.setattr(process, "installed", lambda: True)
    monkeypatch.setattr(process, "target", lambda: Target("Example", "example-cpu", PATHS))
    monkeypatch.setattr(process.Process, "output", output)
    configure("one")
    path = "/connection/codex/native/refresh"
    async with site(tmp_path, "codex") as (_, admin, _):
        await admin.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        page = await admin.request("POST", path)
        assert page["approval"] and not calls
        body = {"approve": page["approval"]}
        ready = await admin.request("POST", path, body, headers=condition(2))
        assert ready["items"][0]["state"] == "ready" and secret not in str(ready)
        configure("two")
        changed = await admin.request("POST", path)
        assert changed["approval"] and changed["approval"] != page["approval"]
        await admin.request("POST", path, body, headers=condition(3), status=409)
        assert calls == [[helper, "one"]]


def test_local_default_prefers_subscription_without_guessing_between_accounts():
    from personal_credentials.models import NativeConnection
    from workspaces.provider import Binding, host_default

    def local(name, *, subscription=True, default=None):
        return NativeConnection(
            alias=name,
            provider="example",
            kind="example",
            purpose="oauth" if subscription else "api_key",
            identity="a" * 64 if subscription else None,
            connection_id=uid(),
            origin=name,
            source_revision="revision",
            default_model=default,
        )

    def entry(source, label):
        return label, Binding(source, Model(id=label), None, "fp")

    key = local("key", subscription=False, default="paid")
    subscription = local("subscription")
    rows = [entry(key, "paid"), entry(subscription, "first"), entry(subscription, "next")]
    assert host_default(rows, grouped=False) == "first"
    assert host_default(rows[:1], grouped=False) == "paid"
    assert host_default(rows + [entry(local("other"), "x")], grouped=False) is None
    chosen = local("configured", default="next")
    grouped = [entry(chosen, name) for name in ("provider/first", "provider/next")]
    assert host_default(grouped, grouped=True) == "provider/next"


def test_native_slots_keep_disabled_sources_across_restarts(home):
    from types import SimpleNamespace

    from personal_connections.native import Mode, Native

    service = SimpleNamespace(auth=SimpleNamespace(store=SimpleNamespace(root=home)))
    owner = uid()
    origin = "a" * 64
    native = Native(service)
    native.load()
    native._save(owner, Mode(enabled=True), {}, {origin})
    restored = Native(service)
    assert restored.active(owner) and restored.disabled == {origin}
    data = json.loads(native.path.read_text())
    del data["slot_version"]
    write_private(native.path, data)
    assert not Native(service).active(owner)


def test_native_codex_both_sources_and_exact_subscription_pair(home, monkeypatch):
    from dataclasses import replace

    from personal_connections import local_sources
    from personal_connections.native_sources import scan
    from personal_credentials import Connection
    from workspaces.provider import Binding, equivalent_subscriptions

    folder = home / ".codex"
    folder.mkdir()
    auth_file = folder / "auth.json"
    credentials = {
        "tokens": {
            "id_token": token(),
            "account_id": uid(),
            "access_token": token(),
            "refresh_token": token(),
        },
        "OPENAI_API_KEY": token(),
    }
    write_private(auth_file, credentials)
    owner = uid()
    sources, failed = scan(owner, "codex")
    assert len(sources) == 2 and not failed
    oauth, key = sorted(sources.values(), key=lambda s: s.profile.purpose, reverse=True)
    assert "tokens" not in key.secret and not oauth.secret["OPENAI_API_KEY"]
    assert not oauth.secret["tokens"]["refresh_token"]
    original = oauth.connection(owner, "codex")
    # Rename both displayed sources without changing the underlying login.
    with monkeypatch.context() as patch:
        read_sources = local_sources.codex

        def renamed(**kwargs):
            for src in read_sources(**kwargs):
                yield replace(src, profile=src.profile.model_copy(update={"alias": "新名称"}))

        patch.setattr(local_sources, "codex", renamed)
        updated, failed = scan(owner, "codex")
        assert not failed and updated.keys() == sources.keys()
        for origin, src in updated.items():
            after = src.connection(owner, "codex")
            before = sources[origin].connection(owner, "codex")
            assert after.alias == "新名称"
            assert after.connection_id == before.connection_id
            assert after.source_revision == before.source_revision
    saved = Connection(
        **oauth.profile.model_dump(),
        connection_id=uid(),
        credential_ref=uid().replace("-", ""),
    )
    model = Model(id="demo", efforts=["low"])

    def pair(other):
        return equivalent_subscriptions(
            [
                ("native", Binding(original, model, None, "fp")),
                ("stored", Binding(other, model, None, "fp")),
            ]
        )

    assert pair(saved) == {"native": "stored", "stored": "native"}
    assert not pair(saved.model_copy(update={"identity": "0" * 64}))
    assert not pair(saved.model_copy(update={"effort_overrides": {"demo": []}}))
    assert not pair(key.connection(owner, "codex"))
    credentials["tokens"] = {}
    write_private(auth_file, credentials)
    assert list(scan(owner, "codex")[0]) == [key.connection(owner, "codex").origin]


def test_codex_default_windows_profile_restricts_group_and_members(home, monkeypatch):
    from types import SimpleNamespace

    from personal_connections import windows_codex as windows
    from personal_credentials.safe import VaultError

    users = ["CodexSandboxOffline", "CodexSandboxOnline"]
    members = [{"sid": name} for name in users]
    monkeypatch.setattr(Path, "home", lambda: home)
    group = "CodexSandboxUsers"

    def lookup(_, account):
        domain, name = account.split("\\")
        return name, domain, 1 if name in users else 4

    modules = {
        "win32api": SimpleNamespace(GetComputerName=lambda: "local"),
        "win32security": SimpleNamespace(
            SidTypeUser=1, SidTypeAlias=4, LookupAccountName=lookup
        ),
        "win32net": SimpleNamespace(
            NetLocalGroupGetMembers=lambda *_: (members, len(members), 0)
        ),
    }
    monkeypatch.setattr(windows, "import_module", modules.__getitem__)
    path = home / ".codex/auth.json"
    ace = ((0, 16), 0x1200A9, group)
    windows.check_grants([ace], path)
    for grants, target in [
        ([ace], home / "other/auth.json"),
        ([ace, ace], path),
        ([((0, 0), ace[1], group)], path),
        ([(ace[0], ace[1] | 2, group)], path),
        ([(ace[0], ace[1], "unrelated")], path),
    ]:
        with pytest.raises(VaultError):
            windows.check_grants(grants, target)
    members[0] = {"sid": "another-user"}
    with pytest.raises(VaultError):
        windows.check_grants([ace], path)


def test_google_unified_session_requires_complete_current_grant(home, monkeypatch):
    import sys

    from antigravity_cli.runtime import CLI_DIR, GOOGLE_FILES, UNIFIED_SESSION
    from personal_connections.native_sources import scan

    monkeypatch.setattr(Path, "home", lambda: home)
    folder = home / CLI_DIR
    folder.mkdir(parents=True)
    owner = uid()
    grant = folder / GOOGLE_FILES[0]
    marker = home / UNIFIED_SESSION
    marker.touch(mode=0o600)
    candidates, _ = scan(owner, "antigravity")
    if sys.platform in ("win32", "linux", "darwin"):
        (candidate,) = candidates.values()
        item = candidate.connection(owner, "antigravity")
        assert item.host_login and candidate.secret is None
        assert item.needs_reauth and not item.enabled
    else:
        assert not candidates
    grant.touch(mode=0o600)
    grant.write_text(token())
    sources, failed = scan(owner, "antigravity")
    assert len(sources) == 1 and not failed
    item = next(iter(sources.values()))
    assert set(item.secret) == set(GOOGLE_FILES) and not item.secret[GOOGLE_FILES[1]]
    marker.write_text("unexpected")
    assert not scan(owner, "antigravity")[0]
    marker.unlink()
    assert not scan(owner, "antigravity")[0]


@pytest.mark.parametrize(
    "states, failed, expected",
    [
        ([], 0, "NATIVE_EMPTY"),
        ([], 1, "NATIVE_SCAN_INCOMPLETE"),
        (["network_error", "login_required"], 0, "NATIVE_UNCONFIRMED"),
        (["network_exhausted"], 0, "NATIVE_NETWORK_UNAVAILABLE"),
        (["login_required"], 0, "NATIVE_AUTH_REQUIRED"),
        (["off"], 0, "NATIVE_DISABLED"),
        (["ready", "check_failed"], 0, None),
    ],
)
def test_native_scan_outcome(states, failed, expected):
    assert native.scan_reason([Mock(state=s) for s in states], failed) == expected


@pytest.mark.parametrize(
    "case", ["recover", "last", "logout", "disabled", "denied", "exhausted", "helper"]
)
async def test_native_catalog_retry_is_scoped_to_one_unchanged_source(
    monkeypatch, case
):
    manager = native.Native(Mock())
    owner = CatalogOwner("admin", "admin", 1, "library")
    actions = Mock(who=owner)
    grant = Mock(owner=owner.user_id, h="dsh", expected=1)
    actions.grant.return_value = Mock(owner=owner.user_id, h="dsh", expected=1)
    item = Mock(origin="source", purpose="api_key")
    source = Mock(helper=("command",) if case == "helper" else ())
    current = {} if case == "logout" else {item.origin: source}
    monkeypatch.setattr(native, "scan", lambda *_: (current, 0))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    error = "LOGIN_REQUIRED" if case == "denied" else "CATALOG_TRANSPORT_INTERRUPTED"
    failures = {"exhausted": 5, "last": 4}.get(case, 1)
    inspect = AsyncMock(side_effect=[Fault(error) for _ in range(failures)] + [item])
    monkeypatch.setattr(manager, "inspect", inspect)
    guard = Mock(side_effect=Fault("PERMISSION_DENIED") if case == "disabled" else None)
    attempt = manager.inspect_for_catalog(actions, grant, source, item, guard)
    if case in {"recover", "last"}:
        assert await attempt == (actions.grant.return_value, item)
    else:
        with pytest.raises(Fault) as failure:
            await attempt
        assert failure.value.code == {
            "logout": "LOCAL_CONNECTION_CHANGED",
            "disabled": "PERMISSION_DENIED",
            "exhausted": "CATALOG_RETRIES_EXHAUSTED",
        }.get(case, error)
    assert inspect.await_count == {"recover": 2, "last": 5, "exhausted": 5}.get(case, 1)
    assert not manager.attempts


async def test_another_harness_can_finish_while_one_is_retrying():
    service = Mock(closed=False)
    service.directory.return_value.entries = {}
    refresh = RefreshQueue(service)
    started, release = asyncio.Event(), asyncio.Event()

    async def inspect(work, *_):
        if work.h == "dsh":
            started.set()
            await release.wait()

    service.native.refresh = AsyncMock(side_effect=inspect)
    refresh._add("admin", "dsh", None, Mock(h="dsh", force=False), 1, False)
    worker = refresh.draining["admin"]
    try:
        async with asyncio.timeout(2):
            await started.wait()
            refresh._add("admin", "dsh", None, Mock(h="dsh", force=False), 1, False)
            refresh._add("admin", "codex", None, Mock(h="codex", force=False), 1, False)
            assert await refresh.join("admin", "codex", None)
            assert ("admin", "dsh", None) in refresh.pending
    finally:
        release.set()
        await worker
    assert service.native.refresh.await_count == 2
    assert not refresh.pending and not refresh.wake

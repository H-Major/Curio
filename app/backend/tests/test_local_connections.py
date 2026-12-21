"""Signed-in local admin, synthetic host files and upstreams only."""

import json
import time

import pytest
from personal_driver import enable_driver
from test_personal_connections import condition, first, site, upgraded_devices, vault

from db import uid
from identity.security import token
from isolation import codex, dsh
from isolation.opencode import device
from personal_connections import Result
from personal_credentials import Model
from private_files import write_private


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
    for name in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(root))
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(root / "keys.json"))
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


async def test_custom_provider_requires_local_admin_approval_and_unchanged_source(
    tmp_path, home
):
    h = "opencode"
    directory = home / h
    directory.mkdir()
    path = directory / "opencode.jsonc"
    address = "https://api.example.org/v1"
    key = token()

    def configure(value):
        config = {
            "npm": "@ai-sdk/openai-compatible",
            "options": {"baseURL": address, "apiKey": value},
            "models": {"first": {}, "second": {}, "skip": {"disabled": True}},
        }
        path.write_text("// fixture\n" + json.dumps({"provider": {"gateway": config}}))

    configure(key)
    # A configured inline key must never be replaced by a stored account key.
    (directory / "auth.json").write_text(
        json.dumps({"gateway": {"type": "api", "key": token()}})
    )
    async with site(tmp_path, h) as (driver, admin, user):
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
        await confirm(admin, h, listing, 403)
        target = uid()
        with admin.app.state.gateway.auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)", (target, h, address)
            )
        configure(token())
        await confirm(admin, h, listing, 409)
        assert not driver.observed
        configure(key)
        saved = await confirm(admin, h, listing)
        item = first(saved)
        assert not item["remote_allowed"] and item["endpoint_id"] == target
        assert [m["id"] for m in item["models"]] == ["first", "second"]
        assert key not in str(saved) and not vault(user).list(h).connections
        assert driver.observed == [(admin.id, h, target)]
        assert vault(admin).reveal(
            h,
            item["id"],
            expected_revision=item["revision"],
            identity_version=1,
            remote=False,
            authorize=lambda actual: True,
        ) == {"type": "api", "key": key}
        await confirm(admin, h, listing, 409)
        assert (await preview(admin, h))["items"][0]["replace_id"] == item["id"]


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
    async with upgraded_devices(tmp_path) as (admin, remote, _):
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
        assert item["method"] == "oauth" and not item["remote_allowed"]
        assert store.list("dsh").connections[0].identity

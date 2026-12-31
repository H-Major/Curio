"""Synthetic user-level installations and credentials. No CLI execution or network."""

import json
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from account_programs import automatic, inventory, npm_payload
from account_programs.models import Selection
from dsh_cli.profiles import OFFICIAL
from identity.security import token
from isolation.dsh import account
from personal_connections.native_sources import scan


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "private/key.json"))
    for name in (
        "OPENCODE_CONFIG_DIR",
        "OPENCODE_CONFIG",
        "OPENCODE_DB",
        "DSH_HOME",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    for name in (
        "HOME",
        "USERPROFILE",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "ProgramFiles",
        "ProgramW6432",
    ):
        monkeypatch.setenv(name, str(tmp_path))
    return tmp_path


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows npm installation directories"
)
def test_unavailable_npm_does_not_hide_desktops(local, monkeypatch):
    from codex_programs.paths import windows_npm_dirs

    monkeypatch.setenv("PATH", str(local / "bin"))
    monkeypatch.setenv("APPDATA", "relative")
    monkeypatch.setattr("windows_files.installed_apps", lambda name: ())
    assert not list(windows_npm_dirs())
    for h, application in (("opencode", "OpenCode"), ("dsh", "DeepSeek Harness")):
        assert (h, local / "Programs" / application) in set(inventory.locations(h))
    monkeypatch.setenv("APPDATA", str(local))
    assert ("cli", local / "npm/codex.cmd") in inventory.locations("codex")


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows npm installation directories"
)
@pytest.mark.parametrize("h", ["opencode", "dsh"])
def test_npm_before_path_refresh(local, monkeypatch, h):
    from test_account_programs import native

    monkeypatch.setenv("PATH", str(local / "bin"))
    monkeypatch.setattr("windows_files.installed_apps", lambda name: ())
    modules = local / "npm/node_modules"
    if h == "opencode":
        entry = modules / "opencode-ai/bin/opencode.cjs"
        entry.parent.mkdir(parents=True)
        entry.write_text("throw Error('do not run an npm shim')")
        target = native(modules, "@opencode/cli-windows-x64/bin/opencode.exe")
    else:
        target = modules / "@deepseek-ai/dsh"
        for name in npm_payload.REQUIRED:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test")
        (target / "package.json").write_text(
            json.dumps({"name": "@deepseek-ai/dsh", "bin": {"dsh": "lib/bin.js"}})
        )
    service = SimpleNamespace(instance=local / "instance", catalog={h: None})
    candidates = list(automatic.candidates(service, h, Selection()))
    assert [row[1] for row in candidates] == [target]
    # A valid CLI on PATH takes priority over the installer fallback.
    first = native(local, f"bin/{h}.exe")
    assert next(automatic.candidates(service, h, Selection()))[1] == first


def official_sources():
    return {
        "version": 1,
        "refs": {"DEEPSEEK_API_KEY": token()},
        "records": {
            OFFICIAL: {
                "kind": "grant",
                "payload": {"version": 1, "issuer": account.PLATFORM, "token": token()},
            }
        },
    }


@pytest.mark.parametrize(
    "broken, retained", [("refs", "account"), ("records", "api_key")]
)
def test_dsh_malformed_record_group_does_not_hide_the_other(local, broken, retained):
    root = local / ".dsh"
    root.mkdir()
    doc = official_sources()
    doc[broken] = "bad"
    (root / ".credentials.yaml").write_text(json.dumps(doc))
    found, unsupported = scan("owner", "dsh")
    assert unsupported == 1
    assert [c.profile.kind for c in found.values()] == [retained]


def test_broken_dsh_store_does_not_change_environment_key_destination(
    local, monkeypatch
):
    root = local / ".dsh"
    root.mkdir()
    (root / ".credentials.yaml").write_text("invalid: [")
    monkeypatch.setenv("DEEPSEEK_API_KEY", token())
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://other.invalid")
    assert scan("owner", "dsh") == ({}, 1)
    monkeypatch.delenv("DEEPSEEK_BASE_URL")
    found, unsupported = scan("owner", "dsh")
    assert unsupported == 1
    (source,) = found.values()
    assert source.profile.provider == "deepseek-official"


def test_unusable_custom_provider_does_not_reroute_stored_key(local):
    root = local / "opencode"
    root.mkdir()
    (root / "auth.json").write_text(
        json.dumps(
            {name: {"type": "api", "key": token()} for name in ("google", "deepseek")}
        )
    )
    (root / "opencode.json").write_text(
        json.dumps(
            {"provider": {"google": {"options": {"baseURL": "https://other.invalid"}}}}
        )
    )
    found, failed = scan("owner", "opencode")
    assert failed == 1
    (source,) = found.values()
    assert source.profile.provider == "deepseek"


async def test_dsh_refresh_rechecks_same_identity_and_off_state(local, monkeypatch):
    from test_personal_connections import condition, site

    from personal_connections.native import Native
    from personal_credentials import Model

    root = local / ".dsh"
    root.mkdir()
    (root / "cordis.patch.yml").write_text("broken: [")
    user = "test"

    def renew():
        doc = official_sources()
        del doc["refs"]
        (root / ".credentials.yaml").write_text(json.dumps(doc))

    async def fetch(ctx, path, headers):
        return {"id": user} if path == account.WHO else {}

    async def inspect(ctx, secret):
        result = await account.identity(ctx, secret, login=True)
        return replace(result, models=[Model(id="example")])

    renew()
    monkeypatch.setattr(account, "fetch", fetch)
    refresh = "/connection/dsh/native/refresh"
    async with site(local / "site", "dsh", members=0) as (driver, admin):
        driver.inspect = inspect
        await admin.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        listing = await admin.request("POST", refresh)
        assert listing["unsupported"] == 1
        (first,) = listing["items"]
        assert first["state"] == "ready"
        renew()
        assert (await admin.request("POST", refresh))["items"][0]["id"] == first["id"]
        user = "changed"
        renew()
        new, stale = (await admin.request("POST", refresh))["items"]
        assert new["id"] != first["id"] and new["state"] == "ready"
        assert stale["id"] == first["id"] and stale["state"] == "stale"
        await admin.request(
            "POST",
            refresh,
            {"origin": new["origin"], "enabled": False},
            headers=condition(2),
        )
        renew()
        assert (await admin.request("POST", refresh))["items"][0]["state"] == "off"
        restored = Native(admin.app.state.gateway.connections)
        assert restored.active(admin.id)
        assert new["origin"] in restored.disabled and not restored.catalogs


def test_console_switch_and_same_account_renewal(local):
    root = local / "opencode"
    root.mkdir()
    (root / "opencode.json").write_text(json.dumps({"model": "opencode/mock"}))
    path = root / "opencode.db"
    expiry = int(time.time() * 1000) + 180_000

    def record(user):
        return json.dumps(
            {
                "type": "oauth",
                "access": token(),
                "refresh": token(),
                "expires": expiry,
                "accountId": user,
                "orgID": "test",
            }
        )

    def snapshot():
        found, failed = scan("owner", "opencode")
        assert not failed and len(found) == 2
        chosen = [c for c in found.values() if c.default == "mock"]
        assert len(chosen) == 1
        source = chosen[0]
        assert "refresh" not in source.secret
        return source.connection("owner", "opencode")

    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute(
            "create table credential (id primary key, integration_id, active, time_updated, value)"
        )
        for n in (0, 1):
            db.execute(
                "insert into credential values (?, 'opencode', ?, 1, ?)",
                (n, n, record(f"user-{n}")),
            )
        initial = snapshot()
        db.execute(
            "update credential set value=?,time_updated=2 where id=1",
            (record("user-1"),),
        )
        assert snapshot().connection_id == initial.connection_id
        db.execute("update credential set active=1-active")
        second = snapshot()
        assert second.connection_id != initial.connection_id


def test_native_custom_catalog_keeps_confirmed_models_in_host_order():
    from db import Fault
    from personal_connections.driver import Result
    from personal_connections.native_sources import Candidate
    from personal_connections.profiles import checked_result
    from personal_credentials import Model, Profile

    profile = Profile(
        alias="Synthetic provider",
        kind="custom",
        provider="curio",
        purpose="api_key",
        base_url="https://models.example.org",
        protocol="openai_chat",
        models=[Model(id=name) for name in ("first", "unlisted", "third")],
    )
    native = Candidate(profile, token(), "fixture").connection("owner", "dsh")
    partial = Result(models=[Model(id="third"), Model(id="first")])
    result = checked_result(partial, native)
    assert [row.id for row in result.models or []] == ["first", "third"]
    with pytest.raises(Fault, match="MODEL_UNAVAILABLE"):
        checked_result(partial, profile)
    with pytest.raises(Fault, match="MODEL_UNAVAILABLE"):
        checked_result(Result(models=[Model(id="first"), Model(id="unknown")]), native)

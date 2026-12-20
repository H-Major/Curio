import sys
import time
from ipaddress import IPv4Address

import pytest
from fastapi.testclient import TestClient
from workspace_client import build

import login
from codex import CodexAcpProvider
from db import Settings
from providers import capabilities

pytestmark = pytest.mark.usefixtures("verified_programs")


def test_login_local_only_and_single_process(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "cli"))
    provider = CodexAcpProvider()

    async def check(prefs):
        provider.caps = capabilities({}, None, None, "unauthenticated")
        return provider.caps

    monkeypatch.setattr(provider, "check", check)
    origin = "http://127.0.0.1:5173"
    app = build(
        Settings(data=tmp_path, lan_addresses=[IPv4Address("192.168.1.10")]), provider
    )
    calls = []

    def command(selection):
        assert selection.valid()
        calls.append(1)
        return [
            sys.executable,
            "-u",
            "-c",
            (
                "import os, pathlib; pathlib.Path(os.environ['CODEX_HOME'], 'started').touch(); "
                "import time; print('https://invalid.test/'); "
                "print('https://auth.openai.com/oauth/authorize?test=1'); time.sleep(10)"
            ),
        ]

    monkeypatch.setattr(login, "login_command", command)
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        url = "/api/v1/connection/login/"
        assert client.post(url + "start").status_code == 403
        client.get("/api/v1/settings").raise_for_status()
        for headers in (
            {"origin": "http://192.168.1.10:5173"},
            {"x-curio-remote": "1"},
        ):
            for action in ("start", "status", "cancel"):
                assert client.post(url + action, headers=headers).status_code == 403
        assert not calls
        for _ in range(2):
            assert client.post(url + "start").json()["state"] == "pending"
        result = {}
        for _ in range(100):
            result = client.post(url + "status").json()
            if result["url"]:
                break
            time.sleep(0.01)
        assert len(calls) == 1
        assert (tmp_path / "codex-login/started").exists()
        assert not (tmp_path / "cli").exists()
        assert result["url"] == "https://auth.openai.com/oauth/authorize?test=1"
        assert result["code"] is None
        assert client.post(url + "cancel").json() == {
            "state": "idle",
            "url": None,
            "code": None,
        }


def test_logout_local_only_busy_failure_and_success(tmp_path, monkeypatch):
    provider = CodexAcpProvider()

    async def check(prefs):
        provider.caps = capabilities({"demo": ["low"]}, "demo", "low")
        return provider.caps

    monkeypatch.setattr(provider, "check", check)
    cli = tmp_path / "cli"
    cli.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(cli))
    original = cli / "auth.json"
    original.write_text('{"account":"original"}')
    (cli / "config.toml").write_text("private")
    copy = tmp_path / "codex-login/auth.json"
    origin = "http://127.0.0.1:5173"
    app = build(Settings(data=tmp_path), provider)
    url = "/api/v1/connection/logout"
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        assert client.post(url).status_code == 403
        client.get("/api/v1/settings").raise_for_status()
        assert client.post(url, headers={"x-curio-remote": "1"}).status_code == 403
        # First-time startup must never import existing host CLI credentials
        assert copy.parent.is_dir()
        assert not copy.exists()
        assert not (copy.parent / "config.toml").exists()
        copy.write_text('{"account":"app"}')
        jobs = app.state.jobs
        jobs.title_tasks["busy"] = True
        assert client.post(url).status_code == 409
        jobs.title_tasks.clear()
        assert not copy.samefile(original)
        original.write_text('{"account":"other"}')
        login.initialize_credentials(copy.parent)
        assert copy.read_text() == '{"account":"app"}'
        copy.unlink()
        copy.mkdir()
        assert client.post(url).json()["code"] == "LOGOUT_FAILED"
        assert provider.caps["auth_status"] == "authenticated"
        copy.rmdir()
        copy.write_text('{"account":"app"}')
        jobs.sessions.live["test"] = "stale"
        assert client.post(url).json()["auth_status"] == "unauthenticated"
        assert not jobs.sessions.live
        assert client.get("/api/v1/capabilities").json()["models"] == []
        assert client.post(url).status_code == 200
        assert not copy.exists()
    login.initialize_credentials(copy.parent)
    assert not copy.exists()
    assert original.read_text() == '{"account":"other"}'


def test_first_start_never_imports_cli_credentials(tmp_path, monkeypatch):
    cli = tmp_path / ".codex"
    cli.mkdir()
    (cli / "auth.json").write_text('{"account":"existing"}')
    monkeypatch.setenv("CODEX_HOME", str(cli))
    home = tmp_path / "app"
    login.initialize_credentials(home)
    assert home.is_dir()
    assert not (home / "auth.json").exists()

    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(login.Path, "home", lambda: tmp_path)
    home2 = tmp_path / "app2"
    login.initialize_credentials(home2)
    assert not (home2 / "auth.json").exists()
    (cli / "auth.json").write_text('{"account":"later"}')
    login.initialize_credentials(home2)
    assert not (home2 / "auth.json").exists()


def test_reuse_host_credentials_directly_and_persists(tmp_path, monkeypatch):
    cli = tmp_path / "cli"
    cli.mkdir()
    host_auth = cli / "auth.json"
    host_auth.write_text('{"tokens":{"refresh_token":"rt-1"}}')
    monkeypatch.setenv("CODEX_HOME", str(cli))
    data_dir = tmp_path / "data"
    origin = "http://127.0.0.1:5173"

    def make_provider():
        p = CodexAcpProvider()

        async def check(prefs):
            if p.auth_file.is_file() and "rt-1" in p.auth_file.read_text():
                p.caps = capabilities({"demo": ["low"]}, "demo", "low")
            else:
                p.caps = capabilities({}, None, None, "unauthenticated", "disconnected")
            p.caps["supports_logout"] = True
            return p.caps

        monkeypatch.setattr(p, "check", check)
        return p

    p1 = make_provider()
    with TestClient(
        build(Settings(data=data_dir, lan_addresses=[IPv4Address("192.168.1.10")]), p1),
        base_url=origin,
        headers={"origin": origin},
    ) as client:
        caps = client.get("/api/v1/capabilities").raise_for_status().json()
        assert caps["auth_status"] == "unauthenticated"
        assert caps["auth_mode"] == "app"
        assert caps["host_login_available"] is True
        assert not (data_dir / "codex-login/auth.json").exists()

        # Remote clients cannot trigger host credential reuse
        assert (
            client.post(
                "/api/v1/connection/reuse",
                headers={"origin": "http://192.168.1.10:5173"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/connection/reuse", headers={"x-curio-remote": "1"}
            ).status_code
            == 403
        )

        # Local reuse uses host auth.json directly without copying into codex-login/
        reused = client.post("/api/v1/connection/reuse").raise_for_status().json()
        assert reused["auth_status"] == "authenticated"
        assert reused["auth_mode"] == "reuse"
        assert p1.auth_file.resolve() == host_auth.resolve()
        assert not (data_dir / "codex-login/auth.json").exists()

    # Restart preserves reuse mode directly against host_auth
    p2 = make_provider()
    with TestClient(
        build(Settings(data=data_dir), p2),
        base_url=origin,
        headers={"origin": origin},
    ) as restarted:
        caps2 = restarted.get("/api/v1/capabilities").raise_for_status().json()
        assert caps2["auth_status"] == "authenticated"
        assert caps2["auth_mode"] == "reuse"
        assert p2.auth_file.resolve() == host_auth.resolve()
        assert not (data_dir / "codex-login/auth.json").exists()

        # Logout disconnects CurioTree without deleting host CLI auth.json
        logged_out = (
            restarted.post("/api/v1/connection/logout").raise_for_status().json()
        )
        assert logged_out["auth_status"] == "unauthenticated"
        assert logged_out["auth_mode"] == "app"
        assert logged_out["host_login_available"] is True
        assert host_auth.is_file()
        assert p2.auth_file.resolve() == (data_dir / "codex-login/auth.json").resolve()


def test_reuse_rejected_when_host_token_invalid_until_updated(tmp_path, monkeypatch):
    cli = tmp_path / "cli"
    cli.mkdir()
    host_auth = cli / "auth.json"
    host_auth.write_text('{"tokens":{"refresh_token":"stale-token"}}')
    monkeypatch.setenv("CODEX_HOME", str(cli))
    data_dir = tmp_path / "data"
    origin = "http://127.0.0.1:5173"

    provider = CodexAcpProvider()

    async def check(prefs):
        if (
            provider.auth_file.is_file()
            and "fresh-token" in provider.auth_file.read_text()
        ):
            provider.caps = capabilities({"demo": ["low"]}, "demo", "low")
        else:
            provider.caps = capabilities(
                {}, None, None, "unauthenticated", "disconnected"
            )
        provider.caps["supports_logout"] = True
        return provider.caps

    monkeypatch.setattr(provider, "check", check)
    with TestClient(
        build(Settings(data=data_dir), provider),
        base_url=origin,
        headers={"origin": origin},
    ) as client:
        # Expired/invalid host token must already report host_login_available=False before prompting
        caps = client.get("/api/v1/capabilities").raise_for_status().json()
        assert caps["auth_status"] == "unauthenticated"
        assert caps["host_login_available"] is False
        res = client.post("/api/v1/connection/reuse").raise_for_status().json()
        assert res["auth_status"] == "unauthenticated"
        assert res["auth_mode"] == "app"
        assert res["host_login_available"] is False
        assert (
            provider.auth_file.resolve()
            == (data_dir / "codex-login/auth.json").resolve()
        )

        # Once host CLI updates its auth.json, host_login_available becomes True again
        host_auth.write_text('{"tokens":{"refresh_token":"fresh-token-2"}}')
        assert client.get("/api/v1/capabilities").json()["host_login_available"] is True
        ok = client.post("/api/v1/connection/reuse").raise_for_status().json()
        assert ok["auth_status"] == "authenticated"
        assert ok["auth_mode"] == "reuse"


def test_device_auth_fallback_and_ansi_parsing(tmp_path, monkeypatch):
    provider = CodexAcpProvider()

    async def check(prefs):
        provider.caps = capabilities({}, None, None, "unauthenticated")
        return provider.caps

    monkeypatch.setattr(provider, "check", check)

    def port_blocked_cmd(selection):
        assert selection.valid()
        return [
            sys.executable,
            "-u",
            "-c",
            (
                "import sys; sys.stderr.write('Error logging in: Port 127.0.0.1:1457 is already in use\\n'); "
                "sys.exit(1)"
            ),
        ]

    def device_cmd(selection):
        assert selection.valid()
        return [
            sys.executable,
            "-u",
            "-c",
            (
                "import time; print('1. Open this link'); "
                "print('   \\x1b[94mhttps://auth.openai.com/codex/device\\x1b[0m'); "
                "print('   \\x1b[94m37HP-61IC0\\x1b[0m'); time.sleep(10)"
            ),
        ]

    monkeypatch.setattr(login, "login_command", port_blocked_cmd)
    monkeypatch.setattr(login, "device_login_command", device_cmd)
    origin = "http://127.0.0.1:5173"
    app = build(Settings(data=tmp_path), provider)
    with TestClient(app, base_url=origin, headers={"origin": origin}) as client:
        client.get("/api/v1/settings").raise_for_status()
        assert (
            client.post("/api/v1/connection/login/start").json()["state"] == "pending"
        )
        result = {}
        for _ in range(100):
            result = client.post("/api/v1/connection/login/status").json()
            if result.get("url") and result.get("code"):
                break
            time.sleep(0.02)
        assert result["url"] == "https://auth.openai.com/codex/device"
        assert result["code"] == "37HP-61IC0"
        assert client.post("/api/v1/connection/login/cancel").json() == {
            "state": "idle",
            "url": None,
            "code": None,
        }

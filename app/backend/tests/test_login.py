import sys
import time
from ipaddress import IPv4Address

from fastapi.testclient import TestClient

import login
from api import build
from codex import CodexAcpProvider
from db import Settings
from providers import capabilities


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

    def command():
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
        assert client.post(url + "cancel").json() == {"state": "idle", "url": None}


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
        jobs = app.state.jobs
        jobs.title_tasks["busy"] = True
        assert client.post(url).status_code == 409
        jobs.title_tasks.clear()
        assert copy.read_bytes() == original.read_bytes()
        assert not copy.samefile(original)
        assert not (copy.parent / "config.toml").exists()
        original.write_text('{"account":"other"}')
        login.initialize_credentials(copy.parent)
        assert copy.read_text() == '{"account":"original"}'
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


def test_empty_first_start_never_imports_later(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(login.Path, "home", lambda: tmp_path)
    home = tmp_path / "app"
    login.initialize_credentials(home)
    cli = tmp_path / ".codex"
    cli.mkdir()
    (cli / "auth.json").write_text('{"account":"later"}')
    login.initialize_credentials(home)
    assert not (home / "auth.json").exists()

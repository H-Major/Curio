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
    provider = CodexAcpProvider()

    async def check(prefs):
        provider.caps = capabilities({}, None, None, "unauthenticated")
        return provider.caps

    monkeypatch.setattr(provider, "check", check)
    origin = "http://127.0.0.1:5173"
    app = build(Settings(data=tmp_path, lan_addresses=[IPv4Address("192.168.1.10")]), provider)
    calls = []

    def command():
        calls.append(1)
        return [
            sys.executable,
            "-u",
            "-c",
            ("import time; print('https://invalid.test/'); "
            "print('https://auth.openai.com/oauth/authorize?test=1'); time.sleep(10)"),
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
        assert result["url"] == "https://auth.openai.com/oauth/authorize?test=1"
        assert client.post(url + "cancel").json() == {"state": "idle", "url": None}

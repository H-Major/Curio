"""Opt-in full-stack launcher check. Requires the frontend's locked dependencies."""

import os
import socket
import subprocess
import sys

import httpx
import pytest
from test_listeners import issue
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
from websockets.typing import Origin

from db import ROOT
from listeners import LocalTLS
from main import read_state

PLATFORM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
SCRIPTS = ROOT.parents[1] / "scripts" / PLATFORM


def command(name: str) -> list[str]:
    if PLATFORM == "windows":
        return ["powershell.exe", "-NoProfile", "-File", str(SCRIPTS / (name + ".ps1"))]
    suffix = ".command" if PLATFORM == "macos" and name == "open-curiotree" else ".sh"
    return [str(SCRIPTS / (name + suffix))]


def test_launcher_smoke(tmp_path, unused_tcp_port_factory, monkeypatch):
    for key in os.environ.copy():
        if key.startswith("CURIOTREE_"):
            monkeypatch.delenv(key)
    data = tmp_path / "private"
    port = unused_tcp_port_factory()
    upstream = unused_tcp_port_factory()
    settings = {
        **issue(tmp_path),
        "CURIOTREE_DATA": str(data),
        "CURIOTREE_PROVIDER": "fake",
        "CURIOTREE_PORT": str(port),
        "CURIOTREE_TUNNEL_PORT": str(upstream),
        "CURIOTREE_NO_OPEN": "1",
    }
    for name, path in settings.items():
        monkeypatch.setenv(name, path)
    tls = LocalTLS.load()
    run = data / ".launcher"
    try:
        subprocess.run(command("open-curiotree"), timeout=300, check=True)
        state = read_state(run)
        assert state["port"] == port and state["tunnel_port"] == upstream
        subprocess.run(command("dev"), timeout=10, check=True)
        assert state == read_state(run)
        assert tls.ready(port)
        site = f"https://localhost:{port}"
        subprocess.run(
            [sys.executable, "src/smoke.py", "--port", str(port)],
            cwd=ROOT,
            timeout=30,
            check=True,
        )
        with httpx.Client(verify=tls.client, trust_env=False) as client:
            shell = client.get(site)
            assert shell.status_code == 200 and "CurioTree" in shell.text
            assert not shell.cookies
            assert client.get(site + "/api/v1/settings").status_code == 401
            assert client.get(site + "/@vite/client").status_code == 404
            assert (
                client.get(
                    f"http://127.0.0.1:{upstream}/api/v1/health/ready",
                    headers={"Host": f"localhost:{port}"},
                ).status_code
                == 403
            )
        with (
            pytest.raises(InvalidStatus) as failure,
            connect(
                f"wss://localhost:{port}/api/v1/ws",
                origin=Origin(site),
                ssl=tls.client,
                proxy=None,
            ),
        ):
            pytest.fail("Anonymous WebSocket accepted")
        assert failure.value.response.status_code == 403
    finally:
        subprocess.run(command("stop"), timeout=60, check=True)
    assert not read_state(run)
    for candidate in (port, upstream):
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", candidate)) != 0

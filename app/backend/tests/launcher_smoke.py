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
    suffix = ".command" if PLATFORM == "macos" and name == "open-curio" else ".sh"
    return [str(SCRIPTS / (name + suffix))]


def test_launcher_smoke(tmp_path, unused_tcp_port_factory, monkeypatch):
    for key in os.environ.copy():
        if key.startswith("CURIO_"):
            monkeypatch.delenv(key)
    data = tmp_path / "private"
    port = unused_tcp_port_factory()
    upstream = unused_tcp_port_factory()
    settings = {
        **issue(tmp_path),
        "CURIO_HTTPS": "on",
        "CURIO_DATA": str(data),
        "CURIO_PROVIDER": "fake",
        "CURIO_PORT": str(port),
        "CURIO_TUNNEL_PORT": str(upstream),
        "CURIO_NO_OPEN": "1",
    }
    for name, path in settings.items():
        monkeypatch.setenv(name, path)
    tls = LocalTLS.load()
    run = data / ".launcher"
    try:
        subprocess.run(command("open-curio"), timeout=300, check=True)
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
            assert shell.status_code == 200 and "Curio" in shell.text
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


def development(name):
    return [
        *command(name),
        "-Mode" if PLATFORM == "windows" else "--mode",
        "development",
    ]


@pytest.mark.parametrize("with_tunnel", [False, True])
def test_development_launcher(
    tmp_path, unused_tcp_port_factory, monkeypatch, with_tunnel
):
    from listeners import DEVELOPMENT_HOST, LoopbackTransport

    for key in os.environ.copy():
        if key.startswith("CURIO_"):
            monkeypatch.delenv(key)
    port = unused_tcp_port_factory()
    tunnel = unused_tcp_port_factory()
    data = tmp_path / "shared"
    run = data / ".launcher"
    if with_tunnel:
        monkeypatch.setenv("CURIO_HTTPS", "on")
        for name, path in issue(tmp_path, names=(DEVELOPMENT_HOST,)).items():
            monkeypatch.setenv(name.replace("_TLS_", "_DEV_TLS_"), path)
    monkeypatch.setenv("CURIO_DATA", str(data))
    monkeypatch.setenv("CURIO_NO_OPEN", "1")
    monkeypatch.setenv("CURIO_DEV_PORT", str(port))
    monkeypatch.setenv("CURIO_TUNNEL_PORT", str(tunnel))
    monkeypatch.setenv("CURIO_PROVIDER", "fake")
    tls = LocalTLS.load("development") if with_tunnel else None
    silent = "-Silent" if PLATFORM == "windows" else "--silent"
    try:
        subprocess.run([*development("dev"), silent], timeout=90, check=True)
        state = read_state(run)
        assert (
            state["mode"] == "development" and state["port"] == port and state["ready"]
        )
        assert state["tunnel_port"] == (tunnel if with_tunnel else None)
        if with_tunnel:
            with httpx.Client(
                trust_env=False, base_url=f"http://127.0.0.1:{tunnel}"
            ) as upstream:
                for host in (f"{DEVELOPMENT_HOST}:{port}", "chat.example.org"):
                    assert upstream.get("/", headers={"Host": host}).status_code == 403
        subprocess.run(development("dev"), check=True, timeout=20)
        for name in ("stop", "dev"):
            conflict = subprocess.run(command(name), timeout=20, check=False)
            assert conflict.returncode != 0
        assert state == read_state(run) and not (run / "stop.json").exists()
        subprocess.run(
            [sys.executable, "src/smoke.py", "--mode", "development"],
            cwd=ROOT,
            timeout=20,
            check=True,
        )
        scheme = "https" if with_tunnel else "http"
        site = f"{scheme}://{DEVELOPMENT_HOST}:{port}"
        with httpx.Client(
            transport=LoopbackTransport(verify=tls.client if tls else None),
            trust_env=False,
            base_url=site,
        ) as client:
            assert "/__dev/@vite/client" in client.get("/login").text
            assert client.get("/__dev/src/main.ts").status_code == 200
            assert client.get("/__dev/.env").status_code == 404
            assert client.get("/api/v1/settings").status_code == 401
            assert (
                client.get("/", headers={"Origin": "https://localhost"}).status_code
                == 403
            )
    finally:
        subprocess.run(development("stop"), timeout=60, check=True)
    assert not read_state(run)
    for candidate in (port, tunnel):
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", candidate)) != 0


async def test_internal_vite_rejects_direct_http_and_ws(unused_tcp_port):
    import ssl

    from websockets.asyncio.client import connect as ws_connect
    from websockets.exceptions import WebSocketException
    from websockets.typing import Subprotocol

    from development_supervisor import vite
    from main import node_environment

    async with vite(unused_tcp_port, node_environment(), https=True) as (_, upstream):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cadata=upstream["cert"])
        host = f"127.0.0.1:{upstream['port']}"
        async with httpx.AsyncClient(
            base_url="https://" + host, verify=tls, trust_env=False
        ) as client:
            assert (await client.get("/__dev/index.html")).status_code == 403
            proof = {"X-Curio-Upstream": upstream["secret"]}
            assert (
                await client.get("/__dev/index.html", headers=proof)
            ).status_code == 200
            assert (await client.get("/__dev/.env", headers=proof)).status_code == 403
            assert (await client.get("/api/v1/ws", headers=proof)).status_code == 403
        with pytest.raises((WebSocketException, OSError)):
            async with ws_connect(
                f"wss://{host}/__dev/hmr",
                origin=Origin("https://" + host),
                subprotocols=[Subprotocol("vite-ping")],
                ssl=tls,
                proxy=None,
                open_timeout=5,
            ):
                pytest.fail("Unauthenticated upstream socket was accepted")

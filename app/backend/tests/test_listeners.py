"""M0. Real loopback HTTP(S) and WS(S), temporary certificates, no trust changes."""

import asyncio
import json
import os
import socket
import sys
from contextlib import ExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Request, Response, WebSocket
from websockets.asyncio.client import connect
from websockets.typing import Origin

from listeners import LaunchError, LocalTLS, bind, serve
from main import control_directory, control_lock, read_state, stop
from private_files import write_private


def issue(directory: Path, *, names=("localhost",), expired=False):
    """Create a test-only CA and leaf. Persist only the server key."""
    ca = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Fixture")])
    builder = (
        x509.CertificateBuilder()
        .issuer_name(issuer)
        .not_valid_before(now - timedelta(days=2))
        .serial_number(x509.random_serial_number())
    )
    root = (
        builder.subject_name(issuer)
        .public_key(ca.public_key())
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(ca, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .issuer_name(issuer)
        .subject_name(
            x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
        )
        .not_valid_before(now - timedelta(days=2))
        .not_valid_after(now + timedelta(days=-1 if expired else 1))
        .serial_number(x509.random_serial_number())
        .public_key(key.public_key())
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name) for name in names]),
            critical=False,
        )
        .sign(ca, hashes.SHA256())
    )
    for file, cert in (("ca", root), ("cert", leaf)):
        (directory / file).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (directory / "key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (directory / "key").chmod(0o600)
    return {
        f"CURIO_TLS_{file.upper()}": str(directory / file)
        for file in ("cert", "ca", "key")
    }


@pytest.fixture
def tls(tmp_path, monkeypatch):
    for name, path in issue(tmp_path).items():
        monkeypatch.setenv(name, path)
    return LocalTLS.load()


@pytest.mark.parametrize(
    "case", ["missing", "wrong-name", "extra-name", "untrusted", "expired", "wrong-key"]
)
def test_invalid_tls_never_starts(tls, tmp_path, monkeypatch, case):
    if case == "missing":
        monkeypatch.delenv("CURIO_TLS_CERT")
    elif case == "untrusted":
        monkeypatch.delenv("CURIO_TLS_CA")
    elif case == "expired":
        issue(tmp_path, expired=True)
    elif case == "wrong-key":
        (tmp_path / "key").write_bytes((tmp_path / "cert").read_bytes())
    else:
        issue(
            tmp_path,
            names=("other.invalid",)
            if case == "wrong-name"
            else ("localhost", "other.invalid"),
        )
    with pytest.raises(LaunchError) as exc:
        LocalTLS.load()
    assert str(tmp_path) not in str(exc.value)


def test_control_files_are_private_and_not_pid_based(tmp_path, monkeypatch):
    monkeypatch.delenv("CURIO_DATA", raising=False)
    with pytest.raises(LaunchError):
        control_directory(tmp_path)
    monkeypatch.setenv("CURIO_DATA", str(tmp_path))
    with pytest.raises(LaunchError):
        control_directory(Path("relative"))
    run = control_directory(tmp_path)
    if sys.platform != "win32":
        assert run.stat().st_mode & 0o077 == 0
    with control_lock(run) as acquired, control_lock(run) as duplicate:
        assert acquired and not duplicate
    write_private(run / "runtime.json", {"pid": os.getpid(), "port": 12345})
    assert read_state(run)["port"] == 12345
    stop(run)
    assert not (run / "stop.json").exists()


def test_tls_rejects_shared_private_key(tls, tmp_path):
    key = tmp_path / "key"
    if sys.platform == "win32":
        os.link(key, tmp_path / "alias")
    else:
        key.chmod(0o644)
    with pytest.raises(LaunchError):
        LocalTLS.load()


def test_restart_keeps_the_same_origin(unused_tcp_port):
    with bind(unused_tcp_port) as server:
        if sys.platform != "win32":
            # Exercise POSIX TIME_WAIT after an active close.
            with socket.create_connection(server.getsockname()) as client:
                server.accept()[0].close()
                assert not client.recv(1)
        else:
            assert server.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE)
    with bind(unused_tcp_port) as new:
        assert new.getsockname() == ("127.0.0.1", unused_tcp_port)


async def test_accept_skips_only_disconnected_clients(monkeypatch):
    import select
    from unittest.mock import Mock

    from listeners import accept_windows

    dropped = OSError("connection dropped")
    dropped.winerror = 64
    listener, client = Mock(), Mock()
    address = ("127.0.0.1", 12345)
    listener.accept.side_effect = [dropped, (client, address), PermissionError()]
    monkeypatch.setattr(select, "select", lambda sockets, *_: (sockets, [], []))
    assert await accept_windows(listener) == (client, address)
    client.setblocking.assert_called_once_with(False)
    with pytest.raises(PermissionError):
        await accept_windows(listener)


def test_windows_reload_keeps_listener_and_async_subprocesses(unused_tcp_port):
    if sys.platform != "win32":
        return pytest.skip("Windows shared development sockets")

    from listeners import windows_loop

    async def generation(sock):
        async def respond(reader, writer):
            try:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-I",
                    "-c",
                    "print(42)",
                    stdout=asyncio.subprocess.PIPE,
                )
                stdout, _ = await proc.communicate()
                writer.write(stdout.strip())
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        async with asyncio.timeout(10):
            async with await asyncio.start_server(respond, sock=sock):
                reader, writer = await asyncio.open_connection(*sock.getsockname())
                try:
                    assert await reader.read() == b"42"
                finally:
                    writer.close()
                    await writer.wait_closed()

    with bind(unused_tcp_port) as owner:
        for _ in range(2):
            with socket.fromshare(owner.share(os.getpid())) as sock:
                asyncio.run(generation(sock), loop_factory=lambda: windows_loop([sock]))


async def test_worker_can_receive_the_reserved_socket_after_import(
    tmp_path, unused_tcp_port, monkeypatch
):
    import development_supervisor as development
    from db import Settings

    # On Windows, sending to the venv redirector before Python starts can
    # succeed by chance. Transfer only after the interpreter is already up.
    monkeypatch.setattr(development, "ROOT", tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src/development_worker.py").write_text(
        """
import json, os, socket, sys
if "--preload" in sys.argv:
    print("imported", flush=True)
config = json.loads(sys.stdin.buffer.readline())
handle, = config["sockets"]
with (socket.fromshare(bytes.fromhex(handle)) if sys.platform == "win32"
      else socket.socket(fileno=handle)) as sock:
    print(json.dumps([os.getpid(), sys.prefix, sock.getsockname()]), flush=True)
"""
    )
    staged = development.Preload()
    try:
        with bind(unused_tcp_port) as listener:
            if sys.platform == "win32":
                await staged.start({})
                assert staged.imported
                await asyncio.wait_for(staged.imported, 10)
                assert staged.ready()
            async with development.backend(
                Settings(data=tmp_path), listener, None, {}, staged
            ) as proc:
                assert proc.stdout
                pid, prefix, address = json.loads(
                    await asyncio.wait_for(proc.stdout.readline(), 10)
                )
                assert pid == proc.pid and Path(prefix) == Path(sys.prefix)
                assert tuple(address) == listener.getsockname()
    finally:
        await staged.discard()


def test_reserved_listener_queues_parallel_browser_connections(unused_tcp_port):
    # Reserve the listener before the worker is ready to accept a module burst.
    with ExitStack() as stack:
        owner = stack.enter_context(bind(unused_tcp_port))
        for _ in range(6):
            stack.enter_context(socket.create_connection(owner.getsockname(), timeout=2))


def test_reserved_ports(unused_tcp_port):
    with bind(unused_tcp_port) as first:
        assert first.getsockname() == ("127.0.0.1", unused_tcp_port)
        with pytest.raises(LaunchError):
            bind(unused_tcp_port)
        with bind(unused_tcp_port, strict=False) as other:
            assert other.getsockname()[1] > unused_tcp_port
    for port in (0, -1, 65536):
        with pytest.raises(LaunchError):
            bind(port)


async def test_dual_entry_transport(tls, unused_tcp_port_factory, caplog):
    lifecycle = []

    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append("start")
        yield
        lifecycle.append("stop")

    app = FastAPI(lifespan=lifespan)
    probes = []

    @app.get("/api/v1/health/ready")
    async def probe(request: Request):
        probes.append(request.scope["curio.entry"])
        return Response(status_code=204)

    @app.get("/entry")
    async def entry(request: Request):
        return {
            "name": request.scope["curio.entry"],
            "scheme": request.scope["scheme"],
            "ip": request.scope["client"][0],
            "headers": list(request.headers),
        }

    @app.websocket("/ws")
    async def ws(client: WebSocket):
        await client.accept()
        await client.send_json(
            {
                "name": client.scope["curio.entry"],
                "scheme": client.scope["scheme"],
                "headers": list(client.headers),
            }
        )
        await client.receive()

    spoofed = {
        "Authorization": "sensitive-probe",
        "Proxy-Authorization": "sensitive-probe",
        "Forwarded": "host=localhost;proto=https",
        "X-Forwarded-For": "192.0.2.1",
        "X-Forwarded-Host": "localhost",
        "X-Forwarded-Proto": "https",
        "X-Real-IP": "192.0.2.2",
        "X-Curio-Remote": "0",
    }
    ports = [unused_tcp_port_factory(), unused_tcp_port_factory()]
    started = asyncio.Event()
    stopping = asyncio.Event()
    with bind(ports[0]) as local, bind(ports[1]) as tunnel:
        task = asyncio.create_task(
            serve(app, local, tunnel, tls, started.set, stopping.is_set)
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
            assert lifecycle == ["start"]
            assert probes == ["local"]
            async with httpx.AsyncClient(verify=tls.client, trust_env=False) as client:
                for name, port, scheme, protocol in (
                    ("local", ports[0], "https", "wss"),
                    ("public", ports[1], "http", "ws"),
                ):
                    url = f"{scheme}://localhost:{port}/entry?secret=sensitive-probe"
                    data = (await client.get(url, headers=spoofed)).json()
                    assert data["name"] == name and data["scheme"] == scheme
                    assert data["ip"] == "127.0.0.1"
                    assert not {k.lower() for k in spoofed}.intersection(
                        data["headers"]
                    )
                    async with connect(
                        f"{protocol}://localhost:{port}/ws?secret=sensitive-probe",
                        additional_headers=spoofed,
                        proxy=None,
                        ssl=tls.client if name == "local" else None,
                    ) as conn:
                        message = json.loads(await conn.recv())
                        assert message["name"] == name and message["scheme"] == protocol
                        assert not {k.lower() for k in spoofed}.intersection(
                            message["headers"]
                        )
                with pytest.raises(httpx.TransportError):
                    await client.get(f"http://127.0.0.1:{ports[0]}/entry")
        finally:
            stopping.set()
            await asyncio.wait_for(task, timeout=10)
    assert lifecycle == ["start", "stop"]
    assert "sensitive-probe" not in caplog.text
    for port in ports:
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", port)) != 0


async def test_identity_over_actual_tls_and_loopback_upstream(
    tls, tmp_path, unused_tcp_port_factory, monkeypatch, caplog
):
    from account_client import API, PUBLIC, application

    from identity.core import ACCESS, REFRESH
    from identity.security import token

    ports = [unused_tcp_port_factory(), unused_tcp_port_factory()]
    local_origin = f"https://localhost:{ports[0]}"
    monkeypatch.setenv("CURIO_PORT", str(ports[0]))
    app = application(tmp_path)
    password = token()
    started = asyncio.Event()
    stopping = asyncio.Event()
    with bind(ports[0]) as local, bind(ports[1]) as tunnel:
        task = asyncio.create_task(
            serve(app, local, tunnel, tls, started.set, stopping.is_set)
        )
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
            async with (
                httpx.AsyncClient(
                    verify=tls.client, trust_env=False, base_url=local_origin + API
                ) as c,
                httpx.AsyncClient(
                    trust_env=False,
                    base_url=f"http://127.0.0.1:{ports[1]}" + API,
                    headers={"host": PUBLIC[8:]},
                ) as upstream,
            ):
                assert (await upstream.get("/auth/session")).status_code == 403
                view = (await c.get("/auth/session")).json()
                headers = {"origin": local_origin, "x-csrf-token": view["csrf_token"]}
                creds = {"password": password}
                response = await c.post(
                    "/auth/setup",
                    json={
                        **creds,
                        "password_confirm": password,
                    },
                    headers=headers,
                )
                assert response.status_code == 201 and not response.cookies
                signed = await c.post(
                    "/auth/login", json={**creds, "remember": True}, headers=headers
                )
                assert signed.status_code == 200
                assert {
                    item.name
                    for item in signed.cookies.jar
                    if item.secure and not item.domain_specified
                } == {ACCESS, REFRESH}
                view = signed.json()
                headers.update(
                    {
                        "x-session-id": view["session"]["id"],
                        "x-csrf-token": view["csrf_token"],
                    }
                )
                response = await c.put(
                    "/settings/public-domains",
                    json={"previous": [], "domains": [PUBLIC[8:]]},
                    headers=headers,
                )
                assert response.status_code == 200
                revision = (await c.get("/admin/network", headers=headers)).json()[
                    "revision"
                ]
                response = await c.patch(
                    "/admin/network",
                    json={"public_access_enabled": True},
                    headers={**headers, "if-match": f'"{revision}"'},
                )
                assert response.status_code == 200
                # A dedicated tunnel sees only its exact host. Even a copied
                # local Cookie and matching login headers cannot cross sites.
                attacker = {
                    "origin": PUBLIC,
                    "x-forwarded-host": local_origin[8:],
                    "x-forwarded-for": "127.0.0.1",
                    "cookie": "; ".join(f"{k}={v}" for k, v in c.cookies.items()),
                }
                assert (await upstream.get("/auth/session", headers=attacker)).json()[
                    "state"
                ] == "anonymous"
                assert (
                    await upstream.get("/admin/audit", headers={**headers, **attacker})
                ).status_code == 401
                catalog = await c.get("/projects", headers=headers)
                library = catalog.raise_for_status().json()["library_id"]
                async with connect(
                    f"wss://localhost:{ports[0]}{API}/ws",
                    additional_headers={"cookie": attacker["cookie"]},
                    origin=Origin(local_origin),
                    proxy=None,
                    ssl=tls.client,
                ) as conn:
                    await conn.send(
                        json.dumps(
                            {
                                "type": "auth",
                                "session_id": view["session"]["id"],
                                "csrf_token": view["csrf_token"],
                                "library_id": library,
                            }
                        )
                    )
                    assert json.loads(await asyncio.wait_for(conn.recv(), 5)) == {
                        "type": "auth.ok",
                        "branch_viewing": 1,
                        "question_queue": 1,
                        "library_id": library,
                    }
                    assert (
                        await c.post("/auth/refresh", headers=headers, json={})
                    ).status_code == 200
                    await conn.send(json.dumps({"type": "subscribe", "branch_ids": []}))
                    assert json.loads(await asyncio.wait_for(conn.recv(), 5)) == {
                        "type": "subscribed",
                        "branch_ids": [],
                    }
                    assert (
                        await c.post("/auth/logout", headers=headers, json={})
                    ).status_code == 204
                    await asyncio.wait_for(conn.wait_closed(), 5)
                    assert conn.close_code == 4401
                assert not c.cookies
                assert (await c.get("/admin/audit", headers=headers)).status_code == 401
                for value in (
                    password,
                    view["csrf_token"],
                    *signed.cookies.values(),
                ):
                    assert value not in caplog.text
        finally:
            stopping.set()
            await asyncio.wait_for(task, timeout=20)

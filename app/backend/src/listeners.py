"""Two loopback sockets, one application lifespan. No trust in proxy headers."""

import asyncio
import contextlib
import errno
import http.client
import os
import signal
import socket
import ssl
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from cryptography import x509
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from private_files import is_link


class LaunchError(Exception):
    """Only static, non-sensitive diagnostics can be shown by the launcher."""


@dataclass(frozen=True)
class LocalTLS:
    server: ssl.SSLContext
    client: ssl.SSLContext

    @classmethod
    def load(cls) -> "LocalTLS":
        try:
            cert = Path(os.environ["CURIOTREE_TLS_CERT"])
            key = Path(os.environ["CURIOTREE_TLS_KEY"])
            if not cert.is_absolute() or not key.is_absolute():
                raise ValueError
            if is_link(key) or not key.is_file() or key.stat().st_nlink != 1:
                raise ValueError
            if os.name != "nt" and key.stat().st_mode & 0o077:
                raise LaunchError("本机 TLS 私钥只允许服务账号访问，请检查权限。")
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key, password=b"")
            client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            if ca := os.getenv("CURIOTREE_TLS_CA"):
                client.load_verify_locations(cafile=ca)
            else:
                client.load_default_certs()
            client.hostname_checks_common_name = False
            # Validate the loaded key pair and chain before opening any listener.
            client_in, server_in = ssl.MemoryBIO(), ssl.MemoryBIO()
            client_out, server_out = ssl.MemoryBIO(), ssl.MemoryBIO()
            browser = client.wrap_bio(
                client_in, client_out, server_hostname="localhost"
            )
            site = server.wrap_bio(server_in, server_out, server_side=True)
            while True:
                try:
                    browser.do_handshake()
                    break
                except ssl.SSLWantReadError:
                    server_in.write(client_out.read())
                    with contextlib.suppress(ssl.SSLWantReadError):
                        site.do_handshake()
                    client_in.write(server_out.read())
            leaf = x509.load_der_x509_certificate(browser.getpeercert(True) or b"")
            names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName)
            if list(names.value) != [x509.DNSName("localhost")]:
                raise ValueError
            return cls(server, client)
        except (KeyError, OSError, ValueError, x509.ExtensionNotFound) as exc:
            raise LaunchError(
                "请先准备仅含 localhost 的受信证书并设置 CURIOTREE_TLS_CERT、"
                "CURIOTREE_TLS_KEY，必要时设置 CURIOTREE_TLS_CA。见后端 README。"
            ) from exc

    def ready(self, port: int) -> bool:
        conn = http.client.HTTPSConnection(
            "localhost", port, timeout=2, context=self.client
        )
        try:
            conn.request("GET", "/api/v1/health/ready")
            return conn.getresponse().status == 204
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()


def bind(port: int, *, strict: bool = True) -> socket.socket:
    """Reserve a port atomically. Never silently retarget a configured tunnel."""
    if not 1 <= port <= 65535:
        raise LaunchError("端口须在 1 至 65535 范围内。")
    for candidate in range(port, min(65536, port + (1 if strict else 100))):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                # Restart on the same origin even while old connections are in TIME_WAIT.
                # listen() immediately prevents a second SO_REUSEADDR bind during startup.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", candidate))
            sock.listen(1)
            return sock
        except OSError as exc:
            sock.close()
            if exc.errno != errno.EADDRINUSE:
                raise LaunchError("无法绑定回环端口，请检查端口设置。") from exc
    raise LaunchError("监听端口已占用，请核对服务实例及端口设置。")


class Entry:
    def __init__(self, app: ASGIApp, name: str):
        self.app = app
        self.name = name

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        scope["curio.entry"] = self.name
        scope["headers"] = [
            (k, v)
            for k, v in scope["headers"]
            if k.lower()
            not in {
                b"forwarded",
                b"x-curio-remote",
                b"x-real-ip",
                b"authorization",
                b"proxy-authorization",
            }
            and not k.lower().startswith(b"x-forwarded-")
        ]
        await self.app(scope, receive, send)


class Listener(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        # Both listeners share an outer signal handler and one shutdown barrier.
        yield


def listener(app: ASGIApp, name: str, tls: ssl.SSLContext | None) -> Listener:
    return Listener(
        uvicorn.Config(
            Entry(app, name),
            lifespan="off",
            proxy_headers=False,
            access_log=False,
            log_level="critical",
            server_header=False,
            workers=1,
            timeout_graceful_shutdown=15,
            ws_max_size=16 * 1024,
            ws_per_message_deflate=False,
            ssl_context_factory=(lambda *_: tls) if tls is not None else None,
        )
    )


async def serve(
    app: FastAPI,
    local: socket.socket,
    tunnel: socket.socket | None,
    tls: LocalTLS,
    on_ready: Callable[[], None],
    stopping: Callable[[], bool],
):
    servers = [(listener(app, "local", tls.server), local)]
    if tunnel is not None:
        servers.append((listener(app, "public", None), tunnel))

    shutdown = asyncio.Event()
    signals = [signal.SIGINT, signal.SIGTERM]
    if sys.platform != "win32":
        signals.append(signal.SIGHUP)
    previous = {sig: signal.signal(sig, lambda *_: shutdown.set()) for sig in signals}
    try:
        async with app.router.lifespan_context(app):
            tasks = [
                asyncio.create_task(server.serve([sock])) for server, sock in servers
            ]
            try:
                async with asyncio.timeout(15):
                    while not all(server.started for server, _ in servers):
                        if any(t.done() for t in tasks):
                            raise LaunchError("监听器启动失败。")
                        await asyncio.sleep(0.05)
                    if not await asyncio.to_thread(tls.ready, local.getsockname()[1]):
                        raise LaunchError("服务尚未就绪，请核对前端构建和实例状态。")
                on_ready()
                while not shutdown.is_set() and not stopping():
                    if any(t.done() for t in tasks):
                        raise LaunchError("监听器意外停止，已同时关闭两个入口。")
                    await asyncio.sleep(0.2)
            finally:
                for server, _ in servers:
                    server.should_exit = True
                await asyncio.gather(*tasks)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

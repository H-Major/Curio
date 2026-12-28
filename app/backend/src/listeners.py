"""Two loopback sockets, one application lifespan. No trust in proxy headers."""

import asyncio
import contextlib
import errno
import os
import signal
import socket
import ssl
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

import httpx
import uvicorn
from cryptography import x509
from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from app_paths import LaunchError
from identity.storage import require_owned
from private_files import is_link

RENEWAL_CHECK_SECONDS = 3600
DEVELOPMENT_HOST = "curio-dev.localhost"


def local_hostname(mode: str) -> str:
    if mode == "production":
        return "localhost"
    if mode == "development":
        return DEVELOPMENT_HOST
    raise LaunchError("未知运行模式。")


def local_origin(hostname: str, port: int, *, https: bool = True) -> str:
    scheme, default = ("https", 443) if https else ("http", 80)
    authority = hostname if port == default else f"{hostname}:{port}"
    return f"{scheme}://{authority}"


def tls_prefix(mode: str) -> str:
    return (
        "CURIO_DEV_TLS_"
        if local_hostname(mode) == DEVELOPMENT_HOST
        else "CURIO_TLS_"
    )


class LoopbackTransport(httpx.HTTPTransport):
    """Pin TCP to IPv4 loopback even where *.localhost lacks a DNS record."""

    def __init__(self, *, verify: ssl.SSLContext | None, trust_env: bool = False):
        # httpx also allocates a context for HTTP. Don't load any trust roots then.
        super().__init__(
            verify=verify or ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), trust_env=trust_env
        )
        self._scheme = "https" if verify is not None else "http"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # Keep the original URL for Host, cookie scope and certificate validation.
        if request.url.scheme != self._scheme or request.url.host not in (
            "localhost",
            DEVELOPMENT_HOST,
        ):
            raise LaunchError("探针仅可访问本机站点。")
        target = httpx.Request(
            request.method,
            request.url.copy_with(host="127.0.0.1"),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": request.url.host},
        )
        return super().handle_request(target)


@dataclass(frozen=True)
class LocalSite:
    hostname: str
    server: ssl.SSLContext | None = None
    client: ssl.SSLContext | None = None

    @property
    def https(self) -> bool:
        return self.server is not None

    def ready(self, port: int) -> bool:
        origin = local_origin(self.hostname, port, https=self.https)
        try:
            with (
                httpx.Client(
                    transport=LoopbackTransport(verify=self.client),
                    trust_env=False,
                    timeout=2,
                ) as client,
                client.stream("GET", origin + "/api/v1/health/ready") as response,
            ):
                return response.status_code == 204
        except (OSError, httpx.HTTPError):
            return False


@dataclass(frozen=True)
class LocalTLS(LocalSite):
    server: ssl.SSLContext
    client: ssl.SSLContext

    @classmethod
    def load(cls, mode: str = "production") -> "LocalTLS":
        """Explicit configuration only. Never replace an invalid operator certificate."""
        prefix = tls_prefix(mode)
        cert = os.getenv(prefix + "CERT")
        key = os.getenv(prefix + "KEY")
        ca = os.getenv(prefix + "CA")
        if not cert or not key or ca == "":
            raise LaunchError(
                f"手动 HTTPS 配置不完整。请同时设置 {prefix}CERT 和 {prefix}KEY，"
                f"可选 {prefix}CA。要自动配置，请取消设置这三个变量。"
            )
        return cls.from_files(
            Path(cert), Path(key), Path(ca) if ca else None, local_hostname(mode)
        )

    @classmethod
    def from_files(
        cls, cert: Path, key: Path, ca: Path | None, hostname: str = "localhost"
    ) -> "LocalTLS":
        try:
            if not all(p.is_absolute() for p in (cert, key, ca) if p is not None):
                raise LaunchError("本机 HTTPS 证书、私钥和 CA 须使用绝对路径。")
            if is_link(key) or not key.is_file() or key.stat().st_nlink != 1:
                raise LaunchError("请检查本机 TLS 私钥文件，不能使用链接或共享副本。")
            require_owned(key)
            if os.name != "nt" and key.stat().st_mode & 0o077:
                raise LaunchError("本机 TLS 私钥只允许服务账号访问，请检查权限。")
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key, password=b"")
            client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            if ca is not None:
                client.load_verify_locations(cafile=str(ca))
            else:
                client.load_default_certs()
            client.hostname_checks_common_name = False
            # Validate the loaded key pair and chain before opening any listener.
            client_in, server_in = ssl.MemoryBIO(), ssl.MemoryBIO()
            client_out, server_out = ssl.MemoryBIO(), ssl.MemoryBIO()
            browser = client.wrap_bio(client_in, client_out, server_hostname=hostname)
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
            if list(names.value) != [x509.DNSName(hostname)]:
                raise ValueError
            return cls(hostname, server, client)
        except (OSError, ValueError, x509.ExtensionNotFound) as exc:
            raise LaunchError(
                "本机 HTTPS 校验失败。请检查证书与私钥配对、有效期、信任链"
                f"以及 SAN 是否仅含 {hostname}。见后端 README。"
            ) from exc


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
            # Winsock can retain the first backlog after the worker takes over.
            # Allow parallel browser module requests from the first listen.
            sock.listen()
            return sock
        except OSError as exc:
            sock.close()
            if exc.errno != errno.EADDRINUSE:
                raise LaunchError("无法绑定回环端口，请检查端口设置。") from exc
    raise LaunchError("监听端口已占用，请核对服务实例及端口设置。")


async def accept_windows(listener: socket.socket):
    """Wait for readiness off-loop; accept only while this generation is alive."""
    import select

    while True:
        # A bounded wait also lets the executor drain when the worker exits.
        ready, _, _ = await asyncio.to_thread(select.select, [listener], [], [], 0.5)
        if not ready:
            continue
        try:
            client, address = listener.accept()
        except (BlockingIOError, ConnectionAbortedError, ConnectionResetError):
            continue
        except OSError as exc:
            if getattr(exc, "winerror", None) != 64:
                raise
            continue
        client.setblocking(False)
        return client, address


def windows_loop(listeners):
    # An interrupted AcceptEx (WinError 64) closes the entire listening socket
    # in Python 3.12. Use nonblocking accept on the reserved site sockets only.
    # Duplicated Winsock handles share one kernel object, which cannot move
    # from a departing worker's IOCP to the next worker's completion port.
    windows = import_module("asyncio.windows_events")

    class SiteProactor(windows.IocpProactor):
        def accept(self, listener):
            if listener in listeners:
                return asyncio.create_task(accept_windows(listener))
            return super().accept(listener)

    # All connected sockets, private listeners, pipes and subprocesses retain
    # the ordinary Proactor implementation.
    return windows.ProactorEventLoop(SiteProactor())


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
    site: LocalSite,
    on_ready: Callable[[], None],
    stopping: Callable[[], bool],
    *,
    renew: Callable[[], None] | None = None,
):
    if not site.https and (tunnel is not None or renew is not None):
        raise LaunchError("HTTP 模式只允许本机访问。")
    if local.getsockname()[0] != "127.0.0.1" or (
        tunnel is not None and tunnel.getsockname()[0] != "127.0.0.1"
    ):
        raise LaunchError("Curio 仅允许回环监听。")
    servers = [(listener(app, "local", site.server), local)]
    if tunnel is not None:
        servers.append((listener(app, "public", None), tunnel))

    shutdown = asyncio.Event()
    check_at = time.time() + RENEWAL_CHECK_SECONDS
    renewal = None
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
                    port = local.getsockname()[1]
                    if not await asyncio.to_thread(site.ready, port):
                        # A reset may have interrupted the loopback probe itself.
                        if sys.platform != "win32" or not await asyncio.to_thread(site.ready, port):
                            raise LaunchError("服务尚未就绪，请核对前端构建和实例状态。")
                on_ready()
                while not shutdown.is_set() and not stopping():
                    if any(t.done() for t in tasks):
                        raise LaunchError("监听器意外停止，已同时关闭两个入口。")
                    if renewal is not None and renewal.done():
                        if renewal.exception() is not None:
                            print(
                                "自动续签检查失败，请核对本机 HTTPS 文件和信任库。",
                                file=sys.stderr,
                            )
                        renewal = None
                    if renew and renewal is None and time.time() >= check_at:
                        check_at = time.time() + RENEWAL_CHECK_SECONDS
                        renewal = asyncio.create_task(asyncio.to_thread(renew))
                    await asyncio.sleep(0.2)
            finally:
                for server, _ in servers:
                    server.should_exit = True
                await asyncio.gather(*tasks)
                if renewal is not None:
                    await asyncio.gather(renewal, return_exceptions=True)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

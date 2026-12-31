"""The public UI never receives request credentials or controls its upstream."""

import asyncio
import json
import logging
import re
import ssl
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import httpx
from starlette.responses import Response
from starlette.types import Receive, Send
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException
from websockets.typing import Origin, Subprotocol

from db import Fault, require
from entry import _PAGE, HMR_PATH, Distribution
from frontend_build import ASSET_PATH, PUBLIC_ASSETS


class FrontendProvider(Protocol):
    development: bool

    @property
    def ready(self) -> bool: ...
    async def start(self) -> None: ...
    async def get(
        self, path: str, query: bytes, *, public: bool = False
    ) -> Response | None: ...
    async def hmr(
        self,
        protocol: str,
        query: bytes,
        receive: Receive,
        send: Send,
        *,
        alive: Callable[[], bool] | None = None,
    ) -> None: ...
    async def close(self) -> None: ...


class ProductionFrontend:
    development = False

    def __init__(self, root: Path):
        self.root = root
        self.dist: Distribution | None = None

    @property
    def ready(self) -> bool:
        return self.dist is not None

    async def start(self):
        self.dist = await asyncio.to_thread(Distribution.load, self.root)

    async def get(
        self, path: str, query: bytes, *, public: bool = False
    ) -> Response | None:
        return self.dist.response(path) if self.dist else None

    async def hmr(
        self,
        protocol: str,
        query: bytes,
        receive: Receive,
        send: Send,
        *,
        alive: Callable[[], bool] | None = None,
    ):
        raise Fault("NOT_FOUND", 404)

    async def close(self):
        self.dist = None


_INDEX = "/__dev/index.html"
_ACCESS = "/__dev/access/"
_BUNDLE = _ACCESS + "index.html"
_CLIENT = "/__dev/@vite/client"
_MAX_RESPONSE = 16 * 1024 * 1024
_FETCH_TIMEOUT = 15
_JS = {"text/javascript", "application/javascript"}
_ASSET_TYPES = _JS | {
    "image/svg+xml",
    "image/png",
    "image/jpeg",
    "image/webp",
    "application/wasm",
    "text/css",
    "font/woff",
    "font/woff2",
    "font/ttf",
}
_SOCKET_LOG = logging.getLogger("curio.vite.upstream")
_SOCKET_LOG.disabled = True  # Debug handshakes would include the private header.
_RESOURCE = re.compile(
    r"/__dev/(?:"
    r"@vite/(?:client|env)|@id/__x00__plugin-vue:export-helper|favicon\.svg|"
    r"src/lib/harnessIndex\.json|"
    r"src/(?:[\w-]+/)*[\w-][\w.-]*\.(?:vue|[cm]?[jt]s|css|svg|png|jpg|webp|wasm|woff2?|ttf)|"
    r"node_modules/\.vite-dev/deps/[\w$@.+-]+\.js|"
    r"node_modules/\.pnpm/(?:"
    r"katex@[\w.-]+/node_modules/katex/dist/fonts/KaTeX_[\w-]+\.(?:woff2?|ttf)|"
    r"vite@[\w@.+-]+/node_modules/vite/dist/client/env\.mjs))",
    re.ASCII,
)
_PARAMETER = re.compile(
    rb"(?:t=[0-9]{1,16}|v=[a-f0-9]{1,16}|import|direct|worker_file|type=module|"
    rb"vue|type=(?:style|script|template)|index=[0-9]{1,3}|scoped=[a-f0-9]{1,16}|"
    rb"lang\.(?:js|ts|css))"
)
_STYLE_SOURCE = re.compile(rb"src=(?:true|[a-f0-9]{8})")


def resource(path: str, query: bytes, *, public: bool = False) -> str | None:
    if _PAGE.fullmatch(path):
        return _BUNDLE if public else _INDEX  # Never forward the page URL.
    if len(path) > 1024 or len(query) > 256 or ".." in path:
        return None
    if public and path.startswith(_ACCESS):
        name = path.removeprefix(_ACCESS)
        # The icon revision only changes the browser cache key, never the upstream URL.
        if name == "favicon.svg" and re.fullmatch(rb"v=[a-f0-9]{8}", query):
            return "/__dev/favicon.svg"
        if name in PUBLIC_ASSETS and not query:
            return "/__dev/" + name
        return path if not query and ASSET_PATH.fullmatch(name) else None
    if not query and path.startswith("/") and path[1:] in PUBLIC_ASSETS:
        return "/__dev" + path
    if public:
        return None
    if path == "/favicon.svg":
        path = "/__dev/favicon.svg"
    if (
        path.startswith("/__dev/")
        and not query
        and path.removeprefix("/__dev/") in PUBLIC_ASSETS
    ):
        return path
    if not _RESOURCE.fullmatch(path):
        return None
    if query:
        if (
            path.startswith("/__dev/src/assets/icons/models/")
            and path.endswith(".svg")
            and query in (b"import&url&no-inline", b"no-inline")
        ):
            return path + "?" + query.decode("ascii")
        fields = query.split(b"&")
        vue_style = (
            path.endswith(".css") and b"vue" in fields and b"type=style" in fields
        )
        if len({p.partition(b"=")[0] for p in fields}) != len(fields) or not all(
            _PARAMETER.fullmatch(p) or (vue_style and _STYLE_SOURCE.fullmatch(p))
            for p in fields
        ):
            return None
        return path + "?" + query.decode("ascii")
    return path


def public_frame(frame: str) -> str | None:
    """The public client only receives the current bundle digest."""
    payload = json.loads(frame)
    if (
        isinstance(payload, dict)
        and payload.get("type") == "custom"
        and payload.get("event") == "curio:bundle"
        and isinstance(payload.get("data"), str)
        and re.fullmatch("[0-9a-f]{64}", payload["data"])
    ):
        return payload["data"]
    return None


class _UpstreamSocket(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # Never forward the private header or Vite token to another URL.
        return exc


def _message(text: str, modules: set[str]) -> str | None:
    if len(text.encode()) > 4096:
        return None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if value == {"type": "ping"}:
        return '{"type":"ping"}'
    if (
        not isinstance(value, dict)
        or value.keys() != {"type", "event", "data"}
        or value["type"] != "custom"
        or value["event"] != "vite:invalidate"
    ):
        return None
    data = value["data"]
    if (
        not isinstance(data, dict)
        or data.keys() - {"path", "firstInvalidatedBy", "message"}
        or not isinstance(data.get("message", ""), str)
        or not all(
            isinstance(data.get(k), str) and data[k] in modules
            for k in ("path", "firstInvalidatedBy")
        )
    ):
        return None
    # Serialize only validated fields. Don't relay arbitrary browser log messages.
    data.pop("message", None)
    return json.dumps(value)


class DevelopmentFrontend:
    development = True

    def __init__(self, *, port: int, secret: str, cert: str | None):
        if not 1 <= port <= 65535 or not re.fullmatch("[a-f0-9]{64}", secret):
            raise ValueError("Invalid Vite startup channel")
        authority = f"127.0.0.1:{port}"
        self._origin = ("https://" if cert is not None else "http://") + authority
        self._hmr = ("wss://" if cert is not None else "ws://") + authority + HMR_PATH
        self._headers = {"X-Curio-Upstream": secret}
        self._tls = None
        if cert is not None:
            self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self._tls.hostname_checks_common_name = False
            self._tls.load_verify_locations(cadata=cert)
        self._modules: set[str] = set()
        self._transport: httpx.AsyncHTTPTransport | None = None
        self._invalid = asyncio.Event()
        self._sockets = 0
        self.ready = False

    async def start(self):
        # Use the transport directly: connection pooling, no ambient settings,
        # cookie jar, redirection, default auth, URL logging or decompression.
        self._transport = httpx.AsyncHTTPTransport(
            verify=self._tls or ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
            trust_env=False,
            limits=httpx.Limits(max_connections=24, max_keepalive_connections=8),
        )
        page = await self._fetch(_INDEX)
        if page is not None and _CLIENT.encode() in bytes(page.body):
            script = await self._fetch(_CLIENT)
            self.ready = script is not None and bool(script.body)

    def invalidate(self):
        self.ready = False
        self._invalid.set()

    async def close(self):
        self.invalidate()
        if self._transport:
            await self._transport.aclose()
            self._transport = None
        self._modules.clear()

    async def get(
        self, path: str, query: bytes, *, public: bool = False
    ) -> Response | None:
        target = resource(path, query, public=public)
        if target is None:
            return None
        require(self.ready, "SERVICE_UNAVAILABLE", 503)
        return await self._fetch(target)

    async def _fetch(self, target: str) -> Response | None:
        if self._transport is None or self._invalid.is_set():
            raise Fault("SERVICE_UNAVAILABLE", 503)
        request = httpx.Request(
            "GET",
            self._origin + target,
            headers={**self._headers, "Accept-Encoding": "identity"},
        )
        try:
            async with asyncio.timeout(_FETCH_TIMEOUT):
                response = await self._transport.handle_async_request(request)
                try:
                    return await self._read(target, response)
                finally:
                    await response.aclose()
        except (httpx.TransportError, OSError, TimeoutError):
            raise Fault("SERVICE_UNAVAILABLE", 503) from None

    async def _read(self, target: str, response: httpx.Response) -> Response | None:
        if response.status_code in (403, 404):
            return None
        headers = response.headers
        kind = headers.get("content-type", "").partition(";")[0].strip().lower()
        allowed = _ASSET_TYPES
        if target in (_INDEX, _BUNDLE):
            allowed = {"text/html"}
        elif mime := PUBLIC_ASSETS.get(target.removeprefix("/__dev/")):
            allowed = {mime}
        elif target.partition("?")[0] == _CLIENT:
            allowed = _JS
        size = headers.get("content-length")
        require(
            response.status_code == 200
            and kind in allowed
            and "set-cookie" not in headers
            and "content-encoding" not in headers
            and (
                size is None
                or (len(size) <= 10 and size.isdigit() and int(size) <= _MAX_RESPONSE)
            ),
            "SERVICE_UNAVAILABLE",
            503,
        )
        body = bytearray()
        async for chunk in response.aiter_raw():
            require(len(body) + len(chunk) <= _MAX_RESPONSE, "SERVICE_UNAVAILABLE", 503)
            body.extend(chunk)
        require(
            not self._invalid.is_set() and (size is None or int(size) == len(body)),
            "SERVICE_UNAVAILABLE",
            503,
        )
        if (
            kind in _JS
            and target.startswith("/__dev/src/")
            and len(self._modules) < 4096
        ):
            self._modules.add(target.removeprefix("/__dev").partition("?")[0])
        return Response(bytes(body), media_type=kind)

    async def hmr(
        self,
        protocol: str,
        query: bytes,
        receive: Receive,
        send: Send,
        *,
        alive: Callable[[], bool] | None = None,
    ):
        target = self._hmr
        if query:
            target += "?" + query.decode("ascii")
        if (await receive())["type"] != "websocket.connect":
            return
        require(self.ready and self._sockets < 32, "SERVICE_UNAVAILABLE", 503)
        self._sockets += 1
        try:
            async with _UpstreamSocket(
                target,
                ssl=self._tls,
                proxy=None,
                compression=None,
                subprotocols=[Subprotocol(protocol)],
                origin=Origin(self._origin),
                additional_headers=self._headers,
                user_agent_header=None,
                open_timeout=5,
                close_timeout=2,
                max_size=1024 * 1024,
                max_queue=8,
                logger=_SOCKET_LOG,
            ) as socket:
                require(
                    self.ready
                    and (alive is None or alive())
                    and socket.subprotocol == protocol
                    and socket.response is not None
                    and "set-cookie" not in socket.response.headers,
                    "PERMISSION_DENIED",
                    403,
                )
                await send({"type": "websocket.accept", "subprotocol": protocol})
                code = (
                    1000
                    if protocol == "vite-ping"
                    else await self._bridge(socket, receive, send, alive)
                )
            if code is not None:
                await send({"type": "websocket.close", "code": code})
        finally:
            self._sockets -= 1

    async def _bridge(
        self,
        socket: ClientConnection,
        receive: Receive,
        send: Send,
        alive: Callable[[], bool] | None,
    ) -> int | None:
        async def upload():
            while True:
                message = await receive()
                if message["type"] == "websocket.disconnect":
                    return None
                if alive and not alive():
                    return 4401
                frame = message.get("text")
                if not isinstance(frame, str) or not (
                    safe := _message(frame, set() if alive else self._modules)
                ):
                    return 1008
                async with asyncio.timeout(5):
                    await socket.send(safe)

        async def download():
            async for frame in socket:
                if not isinstance(frame, str):
                    return 1008
                if alive:
                    if not alive():
                        return 4401
                    frame = public_frame(frame)
                    if frame is None:
                        continue
                async with asyncio.timeout(5):
                    await send({"type": "websocket.send", "text": frame})
            return 1012

        async def revoked():
            # Also close idle sockets on logout, expiry or a policy change.
            while alive and alive():
                await asyncio.sleep(1)
            return 4401

        tasks = [
            asyncio.create_task(upload()),
            asyncio.create_task(download()),
            asyncio.create_task(self._invalid.wait()),
        ]
        if alive:
            tasks.append(asyncio.create_task(revoked()))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if tasks[0] in done:
                return tasks[0].result()
            if tasks[1] in done:
                return tasks[1].result()
            return 1012 if tasks[2] in done else 4401
        except (WebSocketException, OSError, TimeoutError):
            return 1012
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

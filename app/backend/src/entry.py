"""One fail-closed boundary for the local site and the optional tunnel listener."""

import asyncio
import hashlib
import json
import mimetypes
import re
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from contracts import ApiErrorPayload
from db import ROOT, Fault, require, uid
from http_compression import AssetEncoding
from listeners import DEVELOPMENT_HOST, local_origin
from private_files import is_link
from records import error
from route_access import SYSTEM, WORKSPACE, resolve

_UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
_PAGE = re.compile(
    rf"/(?:app|login|register|setup|recover|projects/{_UUID}|trees/{_UUID}/branches/{_UUID})?"
)
_ASSET = re.compile(
    r"assets/[a-zA-Z0-9_.$+-]+\.(?:js|mjs|css|woff2?|ttf|svg|png|webp|jpg|wasm)"
)
_PUBLIC_ASSETS = {
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "manifest.webmanifest": "application/manifest+json",
}
_MAX_BUILD_BYTES = 128 * 1024 * 1024
_PROBE = "/api/v1/health/ready"
HMR_PATH = "/__dev/hmr"


def _regular(path: Path, limit: int) -> bytes:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError
    return path.read_bytes()


@dataclass(frozen=True)
class Distribution:
    """Serve only the bytes verified at startup. No catch-all filesystem mount."""

    assets: dict[str, bytes]

    @classmethod
    def load(cls, root: Path) -> "Distribution | None":
        try:
            if is_link(root) or is_link(root / "assets"):
                return None
            package = json.loads((ROOT.parent / "frontend/package.json").read_bytes())
            receipt = json.loads(_regular(root / "curio-build.json", 2_000_000))
            if (
                not isinstance(receipt, dict)
                or receipt.get("version") != package["version"]
                or receipt.get("mock") is not False
                or not isinstance(receipt.get("assets"), dict)
                or "index.html" not in receipt["assets"]
            ):
                return None
            files: dict[str, bytes] = {}
            remaining = _MAX_BUILD_BYTES
            for name, expected in receipt["assets"].items():
                if (
                    name != "index.html"
                    and name not in _PUBLIC_ASSETS
                    and not _ASSET.fullmatch(name)
                ):
                    return None
                data = _regular(root / name, remaining)
                if hashlib.sha256(data).hexdigest() != expected:
                    return None
                remaining -= len(data)
                files["/" + name] = data
            if not files["/index.html"] or not any(p.endswith(".js") for p in files):
                return None
            return cls(files)
        except (KeyError, OSError, ValueError, TypeError):
            return None

    def response(self, path: str) -> Response | None:
        if _PAGE.fullmatch(path):
            return Response(self.assets["/index.html"], media_type="text/html")
        if path in self.assets and path != "/index.html":
            kind = (
                "text/javascript"
                if path.endswith((".js", ".mjs"))
                else _PUBLIC_ASSETS.get(path[1:]) or mimetypes.guess_type(path)[0]
            )
            return Response(
                self.assets[path], media_type=kind or "application/octet-stream"
            )
        return None


@dataclass(frozen=True, slots=True)
class Site:
    entry: str
    host: str
    https: bool = True

    @property
    def origin(self) -> str:
        return ("https://" if self.https else "http://") + self.host


def identify(
    scope: Scope,
    port: int,
    public_allowed: Callable[[str], bool],
    *,
    https: bool,
    development: bool = False,
) -> Site:
    """Only the bound socket sets entry. Proxy metadata never confers authority."""
    entry = scope.get("curio.entry", "")
    client = scope.get("client")
    headers = Headers(scope=scope)
    denied = "PERMISSION_DENIED", 403
    require(client and client[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1"), *denied)
    for key in (
        "host",
        "origin",
        "sec-fetch-site",
        "sec-websocket-protocol",
        "content-type",
        "content-length",
        "x-session-id",
        "x-csrf-token",
        "x-library-id",
        "x-curio-activity",
        "idempotency-key",
        "x-catalog-revision",
        "x-impact-digest",
        "if-match",
    ):
        require(len(headers.getlist(key)) <= 1, *denied)
    host = headers.get("host", "").lower()
    require(host and host.isascii(), *denied)
    site = Site(entry, host, https)
    if development:
        # Don't let the ASGI server's URL decoding turn an ambiguous request
        # into a development module path or a different API operation.
        require(
            scope["path"].isascii()
            and scope.get("raw_path") == scope["path"].encode("ascii"),
            *denied,
        )
    if entry == "local":
        name = DEVELOPMENT_HOST if development else "localhost"
        scheme = "ws" if scope["type"] == "websocket" else "http"
        require(scope["scheme"] == (scheme + "s" if https else scheme), *denied)
        require(site.origin == local_origin(name, port, https=https), *denied)
    else:
        # The reverse proxy terminates TLS. Its client-facing origin is always HTTPS.
        require(https and entry == "public" and public_allowed(host), *denied)
    require(headers.get("sec-fetch-site") in (None, "same-origin", "none"), *denied)
    origin = headers.get("origin")
    if scope.get("method") != "GET" or origin is not None:
        require(origin == site.origin, *denied)
    return site


def socket_protocol(
    scope: Scope, development: bool, *, public: bool = False
) -> str | None:
    """The Vite exception never applies to business sockets."""
    protocol = Headers(scope=scope).get("sec-websocket-protocol")
    query = scope.get("query_string", b"")
    if development and scope["path"] == HMR_PATH:
        if public:
            require(protocol == "vite-hmr" and not query, "PERMISSION_DENIED", 403)
            return protocol
        if protocol == "vite-hmr" and re.fullmatch(rb"token=[A-Za-z0-9_-]{12}", query):
            return protocol
        if protocol == "vite-ping" and not query:
            return protocol
        raise Fault("PERMISSION_DENIED", 403)
    require(not query and protocol is None, "PERMISSION_DENIED", 403)
    return None


_FINGERPRINT = re.compile(
    r"/(?:__dev/access/)?assets/[\w.$+-]+-[\w$-]{8,}\.[a-z0-9]+", re.ASCII
)


def cache_asset(request: HTTPConnection, asset: Response) -> Response:
    """Only call for verified builds, never API data or live Vite modules."""
    if asset.status_code != 200 or "set-cookie" in asset.headers:
        return asset
    path = request.scope["path"]
    asset.headers["Cache-Control"] = (
        "public, max-age=31536000, immutable"
        if _FINGERPRINT.fullmatch(path)
        else "no-cache"
    )
    # The uncompressed representation identifies both encodings.
    tag = '"' + hashlib.sha256(asset.body).hexdigest() + '"'
    asset.headers["ETag"] = "W/" + tag
    if asset.media_type in AssetEncoding.media_types:
        asset.headers.add_vary_header("Accept-Encoding")
    for value in request.headers.getlist("if-none-match"):
        if any(
            part.strip().removeprefix("W/") in ("*", tag) for part in value.split(",")
        ):
            return Response(
                status_code=304,
                headers={
                    name: asset.headers[name]
                    for name in ("Cache-Control", "ETag", "Vary")
                    if name in asset.headers
                },
            )
    return asset


def harden(message: Message, site: Site | None, *, built: bool = False):
    if message["type"] != "http.response.start":
        return
    headers = MutableHeaders(scope=message)
    if not built or message["status"] not in (200, 304):
        headers["Cache-Control"] = "no-store"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = "no-referrer"
    headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if site and site.entry == "public":
        headers["Strict-Transport-Security"] = "max-age=31536000"
    if "content-security-policy" not in headers:
        headers["X-Frame-Options"] = "DENY"
        socket = (" wss://" if site.https else " ws://") + site.host if site else ""
        headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-src 'self' blob:; "
            "worker-src 'self' blob:; connect-src 'self'" + socket
        )


def failure(scope: Scope, exc: Fault) -> JSONResponse:
    state = scope["app"].state
    payload = error(exc.code) or {}
    if state.ready:
        state.identity.failure(scope, exc.code)
    headers = (
        {"Retry-After": str(getattr(exc, "retry_after", 1))}
        if exc.status == 429
        else None
    )
    checked = ApiErrorPayload.model_validate(payload)
    return JSONResponse(
        checked.model_dump(exclude_unset=True), exc.status, headers=headers
    )


async def identity_body(scope: Scope, receive: Receive) -> Receive:
    """Enforce the limit on the wire, including requests without Content-Length."""
    template = scope["curio.route"][0]
    params = HTTPConnection(scope).query_params
    paged = template == "/api/v1/admin/audit"
    require(
        not params
        or (
            paged
            and scope.get("method") == "GET"
            and all(
                key in ("cursor", "limit") and len(params.getlist(key)) == 1
                for key in params
            )
        ),
        "VALIDATION_ERROR",
        422,
    )
    if template == "/api/v1/speech/transcribe":
        # The authenticated handler bounds binary audio while reading the stream.
        return receive
    return await json_body(scope, receive, 16 * 1024, allow_empty=False)


async def json_body(
    scope: Scope, receive: Receive, maximum: int, *, allow_empty: bool
) -> Receive:
    headers = Headers(scope=scope)
    if scope["method"] in {"GET", "DELETE"}:
        maximum = 0
    require(not headers.get("content-encoding"), "VALIDATION_ERROR", 415)
    if maximum and (not allow_empty or headers.get("content-type")):
        require(
            headers.get("content-type", "").partition(";")[0].strip().lower()
            == "application/json",
            "VALIDATION_ERROR",
            415,
        )
    size = headers.get("content-length")
    if size is not None:
        require(
            size.isascii()
            and size.isdigit()
            and len(size) <= 10
            and int(size) <= maximum,
            "PAYLOAD_TOO_LARGE",
            413,
        )
    data = bytearray()
    async with asyncio.timeout(15):
        while True:
            message = await receive()
            if message["type"] != "http.request":
                raise Fault("VALIDATION_ERROR", 400)
            chunk = message.get("body", b"")
            require(
                len(data) + len(chunk) <= (int(size) if size is not None else maximum),
                "PAYLOAD_TOO_LARGE",
                413,
            )
            data.extend(chunk)
            if not message.get("more_body"):
                break
    require(size is None or int(size) == len(data), "VALIDATION_ERROR", 400)
    if data:
        require(headers.get("content-type"), "VALIDATION_ERROR", 415)

        def unique(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                raise ValueError
            return result

        try:
            value = json.loads(
                data.decode("utf-8"),
                object_pairs_hook=unique,
                parse_constant=lambda raw: int(raw),
            )
            if not isinstance(value, dict):
                raise TypeError
        except (TypeError, ValueError, RecursionError):
            raise Fault("VALIDATION_ERROR", 422) from None
    first = True

    async def replay():
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": bytes(data), "more_body": False}
        return await receive()

    return replay


class Boundary:
    def __init__(
        self, app: ASGIApp, *, port: int, https: bool, tunnel_configured: bool
    ):
        self.app = app
        self.port = port
        self.https = https
        self.tunnel_configured = tunnel_configured
        self.asset_encoding = AssetEncoding(True)

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        scope["curio.request_id"] = uid()
        received = time.monotonic()
        site = None
        started = False
        state = scope["app"].state

        guarded = False
        built = False
        workspace = False

        async def deliver(message: Message):
            nonlocal started
            harden(message, site, built=built)
            if (
                message["type"] == "http.response.start"
                and scope["method"] == "GET"
                and message["status"] in (200, 304)
                and (built or (workspace and scope.get("curio.principal")))
            ):
                elapsed_ms = round((time.monotonic() - received) * 1000)
                MutableHeaders(scope=message)["Server-Timing"] = f"app;dur={elapsed_ms}"
            if message["type"] == "http.response.start" and scope.get(
                "path", ""
            ).startswith("/api/v1/"):
                headers = MutableHeaders(scope=message)
                headers.add_vary_header("X-Harness-Contract")
                if Headers(scope=scope).get("x-harness-contract") == "2":
                    headers["X-Harness-Contract"] = "2"
            started = True
            await send(message)

        async def reply(message: Message):
            nonlocal guarded
            # No body follows an intentionally self-revoking 204. For data
            # responses recheck at headers and every subsequent handoff.
            if message["type"] == "http.response.start":
                guarded = 200 <= message["status"] < 300 and message["status"] != 204
            who = scope.get("curio.delivery") or scope.get("curio.principal")
            if guarded and who:
                state.identity.check_live(who)
            if (
                who
                and guarded
                and message["type"] == "http.response.start"
                and scope.get("curio.principal")
                and Headers(scope=scope).get("x-curio-activity") == "1"
            ):
                state.identity.touch(who.session_id)
            await deliver(message)

        try:
            frontend = state.frontend
            site = identify(
                scope,
                self.port,
                lambda host: self.tunnel_configured and state.public_allowed(host),
                https=self.https,
                development=frontend.development,
            )
            scope["curio.site"] = site
            method = scope.get("method", "WS")
            path = scope["path"]
            if method == "GET" and path == _PROBE:
                require(site.entry == "local", "NOT_FOUND", 404)
                return await self.app(scope, receive, reply)
            require(state.ready, "SERVICE_UNAVAILABLE", 503)
            remote_dev = frontend.development and site.entry == "public"
            if scope["type"] == "websocket":
                protocol = socket_protocol(
                    scope, frontend.development, public=remote_dev
                )
                if protocol:
                    alive = None
                    if remote_dev:
                        who = state.identity.frontend_session(scope)
                        require(who, "SESSION_INVALID", 401)

                        def still_allowed():
                            return state.identity.same_entry(
                                scope
                            ) and state.identity.live(who)

                        alive = still_allowed
                    return await frontend.hmr(
                        protocol, scope["query_string"], receive, deliver, alive=alive
                    )
            if not path.startswith("/api/v1/"):
                if (
                    method != "GET"
                    or path == "/api"
                    or path.startswith("/api/")
                    or (path == "/setup" and site.entry != "local")
                ):
                    raise Fault("NOT_FOUND", 404)
                if remote_dev:
                    state.identity.bind_entry(scope)
                asset = await frontend.get(
                    path, scope.get("query_string", b""), public=remote_dev
                )
                if asset is None:
                    raise Fault("NOT_FOUND", 404)
                request = HTTPConnection(scope)
                built = not frontend.development or remote_dev
                if built:
                    asset = cache_asset(request, asset)
                # Only verified bundles and filtered frontend modules. Exclude
                # HTML and Vite's client, which carries the HMR token.
                if path.startswith(
                    (
                        "/assets/",
                        "/__dev/access/assets/",
                        "/__dev/src/",
                        "/__dev/node_modules/.vite-dev/deps/",
                    )
                ):
                    asset = await self.asset_encoding.encode(request, asset)
                if remote_dev:
                    require(state.identity.same_entry(scope), "PERMISSION_DENIED", 403)
                return await asset(scope, receive, reply)
            versions = Headers(scope=scope).getlist("x-harness-contract")
            require(not versions or versions == ["2"], "VALIDATION_ERROR", 422)
            route = resolve(SYSTEM, method, path)
            if route:
                scope["curio.route"] = route
                state.identity.admit(scope)
                receive = await identity_body(scope, receive)
                require(state.identity.same_entry(scope), "PERMISSION_DENIED", 403)
                if "curio.principal" in scope:
                    state.identity.require_device(scope, route[1])
                return await self.app(scope, receive, reply)
            route = resolve(WORKSPACE, method, path)
            require(route, "NOT_FOUND", 404)
            workspace = True
            scope["curio.route"] = route
            state.identity.admit(scope)
            return await state.gateway(scope, receive, reply)
        except Fault as exc:
            problem = exc
        except Exception:  # noqa: BLE001 - do not expose provider or request details.
            problem = Fault("SERVICE_UNAVAILABLE", 503)
        if started:
            raise RuntimeError("Delivery interrupted") from None
        if scope["type"] == "websocket":
            if state.ready:
                state.identity.failure(scope, problem.code)
            await send(
                {
                    "type": "websocket.close",
                    "code": 4401 if problem.status == 401 else 4403,
                }
            )
        else:
            await failure(scope, problem)(scope, receive, deliver)

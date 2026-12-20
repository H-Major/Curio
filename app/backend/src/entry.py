"""One fail-closed boundary for the local HTTPS site and the tunnel listener."""

import hashlib
import json
import mimetypes
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from db import ROOT, Fault, require
from private_files import is_link
from records import error
from route_access import SYSTEM, WORKSPACE, Audience, resolve

_UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
_PAGE = re.compile(
    rf"/(?:login|register|setup|recover|projects/{_UUID}|trees/{_UUID}/branches/{_UUID})?"
)
_ASSET = re.compile(
    r"assets/[a-zA-Z0-9_.$+-]+\.(?:js|mjs|css|woff2?|ttf|svg|png|webp|jpg|wasm)"
)
_MAX_BUILD_BYTES = 128 * 1024 * 1024
_PROBE = "/api/v1/health/ready"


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
            receipt = json.loads(_regular(root / "curiotree-build.json", 2_000_000))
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
                if name not in {"index.html", "favicon.svg"} and not _ASSET.fullmatch(
                    name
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
                else mimetypes.guess_type(path)[0]
            )
            return Response(
                self.assets[path], media_type=kind or "application/octet-stream"
            )
        return None


@dataclass(frozen=True, slots=True)
class Site:
    entry: str
    host: str

    @property
    def origin(self) -> str:
        return "https://" + self.host


def identify(scope: Scope, port: int, public_allowed: Callable[[str], bool]) -> Site:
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
        "content-type",
        "content-length",
        "x-session-id",
        "x-csrf-token",
        "x-library-id",
        "x-curio-activity",
        "if-match",
    ):
        require(len(headers.getlist(key)) <= 1, *denied)
    host = headers.get("host", "").lower()
    require(host and host.isascii(), *denied)
    if entry == "local":
        expected = "localhost" if port == 443 else f"localhost:{port}"
        require(host == expected and scope["scheme"] in {"https", "wss"}, *denied)
    else:
        require(entry == "public" and public_allowed(host), *denied)
    site = Site(entry, host)
    require(headers.get("sec-fetch-site") in (None, "same-origin", "none"), *denied)
    origin = headers.get("origin")
    if scope.get("method") != "GET" or origin is not None:
        require(origin == site.origin, *denied)
    if scope["type"] == "websocket":
        require(
            not scope.get("query_string") and not headers.get("sec-websocket-protocol"),
            *denied,
        )
    return site


def harden(message: Message, site: Site | None):
    if message["type"] != "http.response.start":
        return
    headers = MutableHeaders(scope=message)
    headers["Cache-Control"] = "no-store"
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = "no-referrer"
    headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if site and site.entry == "public":
        headers["Strict-Transport-Security"] = "max-age=31536000"
    if "content-security-policy" not in headers:
        headers["X-Frame-Options"] = "DENY"
        socket = " wss://" + site.host if site else ""
        headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-src 'self' blob:; "
            "worker-src 'self' blob:; connect-src 'self'" + socket
        )


class Boundary:
    def __init__(self, app: ASGIApp, *, port: int, tunnel_configured: bool):
        self.app = app
        self.port = port
        self.tunnel_configured = tunnel_configured

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        site = None
        started = False
        state = scope["app"].state

        async def reply(message: Message):
            nonlocal started
            harden(message, site)
            started = True
            await send(message)

        try:
            site = identify(
                scope,
                self.port,
                lambda host: self.tunnel_configured and state.public_allowed(host),
            )
            scope["curio.site"] = site
            method = scope.get("method", "WS")
            path = scope["path"]
            if method == "GET" and path == _PROBE:
                require(site.entry == "local", "NOT_FOUND", 404)
                return await self.app(scope, receive, reply)
            require(state.ready, "SERVICE_UNAVAILABLE", 503)
            if not path.startswith("/api/v1/"):
                asset = state.dist.response(path) if method == "GET" else None
                if asset is None or (path == "/setup" and site.entry != "local"):
                    raise Fault("NOT_FOUND", 404)
                return await asset(scope, receive, reply)
            route = resolve(SYSTEM, method, path)
            if route:
                scope["curio.route"] = route
                return await self.app(scope, receive, reply)
            route = resolve(WORKSPACE, method, path)
            require(route and route[1].audience != Audience.DENY, "NOT_FOUND", 404)
            # No workspace traffic until a verified account owns a leased workspace.
            raise Fault("SESSION_INVALID", 401)
        except Fault as exc:
            code, status = exc.code, exc.status
        except Exception:  # noqa: BLE001 - do not expose provider or request details.
            code, status = "SERVICE_UNAVAILABLE", 503
        if started:
            raise RuntimeError("Delivery interrupted") from None
        if scope["type"] == "websocket":
            await send(
                {"type": "websocket.close", "code": 4401 if status == 401 else 4403}
            )
        else:
            await JSONResponse(error(code), status)(scope, receive, reply)

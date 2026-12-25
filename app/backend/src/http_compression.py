"""Negotiate encoding for allowlisted, fully buffered GET responses."""

import asyncio
import gzip
import re

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.requests import HTTPConnection

MIN_BYTES = 1024
ROUTES = frozenset(
    "/api/v1" + path
    for path in (
        "/projects",
        "/trees",
        "/trees/{id}",
        "/branches/{id}",
        "/branches/{id}/sync",
        "/branches/{id}/switch-history",
        "/versions/{id}",
        "/runs/{id}",
    )
)
_QUALITY = re.compile(r"q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)", re.ASCII)


def acceptable(value: str) -> tuple[bool, bool]:
    """Return whether to try gzip and whether identity is acceptable."""
    weights = {}
    for entry in value.lower().split(","):
        name, sep, parameter = entry.strip().partition(";")
        name = name.strip()
        if name not in ("gzip", "identity", "*"):
            continue
        match = _QUALITY.fullmatch(parameter.strip())
        weight = float(match[1]) if match else (0 if sep else 1)
        weights[name] = max(weights.get(name, 0), weight)
    gz = weights.get("gzip", weights.get("*", 0))
    identity = weights.get("identity", 0 if weights.get("*") == 0 else 1)
    return gz > 0 and gz >= weights.get("identity", 0), identity > 0


class _Encoding:
    media_types: frozenset[str]

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.slots = asyncio.Semaphore(2)

    async def encode(self, request: HTTPConnection, response: Response) -> Response:
        headers = response.headers
        if (
            response.status_code != 200
            or "range" in request.headers
            or "content-encoding" in headers
            or "content-range" in headers
            or headers.get("content-type", "").partition(";")[0].strip().lower()
            not in self.media_types
            or not isinstance(getattr(response, "body", None), bytes)
        ):
            return response
        vary = [v for line in headers.getlist("vary") for v in line.split(",")]
        if not any(v.strip().lower() in ("*", "accept-encoding") for v in vary):
            headers.append("Vary", "Accept-Encoding")
        compress, identity = acceptable(
            ",".join(request.headers.getlist("accept-encoding"))
        )
        body = response.body
        if self.enabled and compress and len(body) >= MIN_BYTES:
            try:
                async with self.slots:
                    encoded = await asyncio.to_thread(
                        gzip.compress, body, compresslevel=4, mtime=0
                    )
            except Exception:  # noqa: BLE001 - fall back to identity if supported
                encoded = None
            if encoded is not None and (not identity or len(encoded) < len(body)):
                response.body = encoded
                headers["Content-Encoding"] = "gzip"
                headers["Content-Length"] = str(len(encoded))
                return response
        if not identity:
            response.status_code = 406
            response.body = b""
            headers["Content-Length"] = "0"
            del headers["Content-Type"]
        return response


class JsonEncoding(_Encoding):
    media_types = frozenset({"application/json"})


class AssetEncoding(_Encoding):
    media_types = frozenset({"text/javascript", "application/javascript", "text/css"})


class WorkspaceRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.path not in ROUTES or "GET" not in (self.methods or set()):
            return handler

        async def negotiated(request: Request) -> Response:
            response = await handler(request)
            if request.method != "GET":
                return response
            return await request.app.state.json_encoding.encode(request, response)

        return negotiated

"""Machine-readable projection compiled from the authenticated route registry."""

import json
import re
from functools import cache
from hashlib import sha256

from route_access import PROJECTED

REQUEST_HEADERS = frozenset(
    [
        "content-type",
        "content-length",
        "accept-encoding",
        "if-match",
        "idempotency-key",
        "x-library-id",
        "x-branch-base",
        "x-catalog-revision",
        "x-impact-digest",
        "x-harness-contract",
        "x-model-catalog",
        "x-curio-sidebar",
        "x-curio-activity",
    ]
)
RESPONSE_HEADERS = frozenset(
    [
        "content-type",
        "content-length",
        "content-disposition",
        "content-encoding",
        "vary",
        "x-draft-revision",
        "x-curio-branch-sync",
        "x-harness-contract",
        "retry-after",
        "etag",
    ]
)
MAIL_PATH = "/api/v1/branches/session-channel"
FEATURES = [
    "session_channel_v1",
    "machine_activity_v1",
    "projection_v1",
    "portal_mount_v1",
]


def operation(method: str, template: str):
    from workspaces.gateway import _QUERY, _UPLOAD

    path = template.removeprefix("/api/v1")
    query = _QUERY.get(path, set()) if method == "GET" else set()
    if path == "/admin/audit":
        query = {"cursor", "limit"}
    if (
        method == "DELETE"
        and path.startswith("/connection/")
        and path.endswith("/login")
    ):
        query = {"login_id"}
    binary = (method == "PUT" and path == _UPLOAD) or path == "/speech/transcribe"
    file = (
        binary
        or path.endswith(("/content", "/export"))
        or path == "/development/files"
        or "/media/" in path
    )
    return {
        "method": method,
        "template": path,
        "params": {
            k: {"type": "string", "required": True, "max": 256}
            for k in re.findall(r"{(\w+)}", path)
        },
        "query": {k: {"type": "string", "required": False, "max": 8192} for k in query},
        "request_headers": sorted(REQUEST_HEADERS),
        "response_headers": sorted(RESPONSE_HEADERS),
        "body": "ws"
        if method == "WS"
        else "none"
        if method in ("GET", "DELETE")
        else "binary"
        if binary
        else "json",
        "traffic": "file" if file else "interactive",
    }


@cache
def manifest() -> bytes:
    return json.dumps(
        {
            "format": 1,
            "api_protocol_major": 1,
            "api_protocol_minor": 0,
            "features": FEATURES,
            "operations": [
                operation(*key) for key in sorted([*PROJECTED, ("WS", MAIL_PATH)])
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


@cache
def projection_id() -> str:
    return sha256(manifest()).hexdigest()

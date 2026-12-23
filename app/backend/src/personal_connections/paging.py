"""Stateless, owner- and revision-bound cursors. No upstream token crosses the API."""

import hashlib
import hmac
import json
import secrets

from db import require

from .contracts import ModelQuery

_KEY = secrets.token_bytes(32)
PAGE_SIZE = 50
LEGACY_BYTES = 2 * 1024**2


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _dict(row):
    return row if isinstance(row, dict) else row.model_dump()


def page(
    rows, scope, query: ModelQuery | None = None, *, describe=_dict, alternatives=None
):
    """Paginate a fully authorized snapshot in native order, never arbitrary offsets."""
    digest = hmac.new(_KEY, _encode(scope), hashlib.sha256)
    for row in rows:
        digest.update(b"\0")
        digest.update(_encode(describe(row)))
    revision = digest.hexdigest()
    q = (query.q or "").casefold() if query else ""
    limit = query.limit if query else PAGE_SIZE
    ids = set(query.ids) if query and query.ids else None
    recover = query.recover if query else None

    def match(row):
        value = describe(row)
        if recover:
            return alternatives is not None and value["id"] in alternatives
        if ids is not None:
            return value["id"] in ids
        return not q or any(
            q in (value.get(key) or "").casefold()
            for key in ("id", "label", "native_id", "source", "connection_label")
        )

    def cursor(offset):
        condition = ["recover", recover] if recover else q
        mac = hmac.digest(_KEY, _encode([revision, condition, offset]), "sha256").hex()
        return f"{offset}.{mac}"

    offset = 0
    if query and query.cursor:
        prefix = query.cursor.partition(".")[0]
        require(
            prefix.isascii()
            and prefix.isdecimal()
            and len(prefix) <= 10
            and query.cursor.isascii(),
            "CATALOG_CHANGED",
            409,
        )
        offset = int(prefix)
        require(
            0 < offset < len(rows)
            and hmac.compare_digest(query.cursor, cursor(offset)),
            "CATALOG_CHANGED",
            409,
        )
    result, token = [], None
    for i in range(offset, len(rows)):
        if not match(rows[i]):
            continue
        if ids is None and len(result) == limit:
            token = cursor(i)
            break
        result.append(rows[i])
    return {
        "models": result,
        "catalog": {
            "revision": revision,
            "next_cursor": token,
            "complete": token is None,
        },
    }


def legacy(rows):
    require(
        sum(len(_encode(_dict(row))) + 1 for row in rows) <= LEGACY_BYTES,
        "CLIENT_REFRESH_REQUIRED",
        409,
    )


def connection_models(rows, owner, library, h, item, name, query=None, *, source):
    """Project a page before building DTOs. Never expose a raw upstream cursor."""

    def describe(m):
        return {
            "id": name(m),
            "label": m.label,
            "context_window": m.context_window,
            "efforts": item.effort_overrides.get(m.id, m.efforts),
        }

    result = page(
        rows,
        (owner, library, h, "connection", item.connection_id, item.revision, source),
        query,
        describe=describe,
    )
    return [describe(m) for m in result["models"]], result["catalog"]

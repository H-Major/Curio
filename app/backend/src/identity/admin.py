"""Administrative audit, including historical records of retired accounts."""

from typing import Annotated

from fastapi import APIRouter, Header, Query
from itsdangerous import BadData

from db import Fault, require

from . import contracts as dto
from .common import stamp
from .core import Identity

Match = Annotated[str | None, Header(alias="If-Match")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=300)]


def register(router: APIRouter, auth: Identity) -> None:
    @router.get("/audit", response_model=dto.Page[dto.Event])
    async def events(cursor: Cursor = None, limit: Limit = 30):
        args: tuple = ()
        filt = ""
        if cursor:
            try:
                scope, created, identifier = auth.sign.loads(cursor)
            except (BadData, ValueError, TypeError):
                raise Fault("VALIDATION_ERROR", 422) from None
            require(
                scope == "audit_events"
                and isinstance(created, (float, int))
                and isinstance(identifier, str),
                "VALIDATION_ERROR",
                422,
            )
            filt, args = " WHERE (created_at,id)<(?,?)", (created, identifier)
        rows = auth.db.execute(
            "SELECT * FROM audit_events"
            + filt
            + " ORDER BY created_at DESC,id DESC LIMIT ?",
            (*args, limit + 1),
        ).fetchall()
        next_cursor = None
        if len(rows) > limit:
            rows.pop()
            next_cursor = auth.sign.dumps(
                ["audit_events", rows[-1]["created_at"], rows[-1]["id"]]
            )
        return {
            "items": [dict(r, created_at=stamp(r["created_at"])) for r in rows],
            "next_cursor": next_cursor,
        }

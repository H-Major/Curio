"""Administrative views expose account metadata, never a private workspace."""

import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from itsdangerous import BadData

from db import Fault, require, uid

from . import contracts as dto
from .accounts import SESSION_ERRORS
from .common import (
    Revocation,
    audit,
    optional_time,
    policy,
    revision,
    revoke_user,
    stamp,
    user,
)
from .core import DAY, Identity
from .security import digest, token

Match = Annotated[str | None, Header(alias="If-Match")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=300)]


def page(
    auth: Identity,
    table: Literal["audit_events", "users", "invitations"],
    cursor: str | None,
    limit: int,
    present,
):
    args: tuple = ()
    filt = ""
    if cursor:
        try:
            scope, created, identifier = auth.sign.loads(cursor)
        except (BadData, ValueError, TypeError):
            raise Fault("VALIDATION_ERROR", 422) from None
        require(
            scope == table
            and isinstance(created, (float, int))
            and isinstance(identifier, str),
            "VALIDATION_ERROR",
            422,
        )
        filt, args = " WHERE (created_at,id)<(?,?)", (created, identifier)
    source = {
        "users": "SELECT id,email,role,state,revision,created_at,delete_after FROM users",
        "audit_events": "SELECT * FROM audit_events",
        "invitations": "SELECT id,created_at,expires_at,used_at,revoked_at FROM invitations",
    }[table]
    rows = auth.db.execute(
        source + filt + " ORDER BY created_at DESC,id DESC LIMIT ?", (*args, limit + 1)
    ).fetchall()
    next_cursor = None
    if len(rows) > limit:
        rows.pop()
        next_cursor = auth.sign.dumps([table, rows[-1]["created_at"], rows[-1]["id"]])
    return {"items": [present(row) for row in rows], "next_cursor": next_cursor}


def account(auth: Identity, row: sqlite3.Row) -> dict:
    recovery = auth.db.execute(
        """SELECT id,expires_at FROM recovery_codes WHERE user_id=? AND expires_at>?
        AND revoked_at IS NULL AND used_at IS NULL""",
        (row["id"], auth.clock()),
    ).fetchone()
    return {
        "id": row["id"],
        "email": row["email"],
        "role": row["role"],
        "state": row["state"],
        "revision": row["revision"],
        "delete_after": optional_time(row["delete_after"]),
        "created_at": stamp(row["created_at"]),
        "recovery": {"id": recovery["id"], "expires_at": stamp(recovery["expires_at"])}
        if recovery
        else None,
    }


def invitation(row: sqlite3.Row, now: float) -> dict:
    if row["used_at"] is not None:
        state = "used"
    elif row["revoked_at"] is not None:
        state = "revoked"
    elif now >= row["expires_at"]:
        state = "expired"
    else:
        state = "unused"
    return {
        "id": row["id"],
        "state": state,
        "created_at": stamp(row["created_at"]),
        "expires_at": stamp(row["expires_at"]),
        "used_at": optional_time(row["used_at"]),
        "revoked_at": optional_time(row["revoked_at"]),
    }


def target(db: sqlite3.Connection, identifier: str, version: str | None):
    result = user(db, identifier)
    require(result["role"] == "user", "PERMISSION_DENIED", 403)
    require(result["revision"] == revision(version), "REVISION_CONFLICT")
    return result


async def transition(
    auth: Identity, req: Request, identifier: str, version: str | None, action: str
):
    allowed, state = {
        "disable": ({"active"}, "disabled"),
        "enable": ({"disabled"}, "active"),
        "delete": ({"disabled", "active"}, "pending_delete"),
        "undo-delete": ({"pending_delete"}, "disabled"),
    }[action]
    async with auth.write(req.scope) as (db, now):
        row = target(db, identifier, version)
        require(row["state"] in allowed, "STATE_CONFLICT")
        if action == "undo-delete":
            require(row["delete_after"] > now, "STATE_CONFLICT")
        if action in ("delete", "disable"):
            revoke_user(db, identifier, now, action)
        db.execute(
            "UPDATE users SET state=?,revision=revision+1,delete_after=? WHERE id=?",
            (state, (now + 7 * DAY) if action == "delete" else None, identifier),
        )
        audit(db, req.scope, now, "user." + action, target=identifier)
        updated = account(auth, user(db, identifier))
    if action in ("delete", "disable"):
        auth.on_revoke(Revocation(action, user_id=identifier, cancel_work=True))
    if action in {"delete", "undo-delete"}:
        auth.maintenance_changed()
    return updated


def routes(auth: Identity) -> APIRouter:
    router = APIRouter(prefix="/api/v1/admin", responses=SESSION_ERRORS)

    @router.get("/users", response_model=dto.Page[dto.ManagedUser])
    async def users(cursor: Cursor = None, limit: Limit = 30):
        return page(auth, "users", cursor, limit, lambda r: account(auth, r))

    @router.post("/users/{id}/disable", response_model=dto.ManagedUser)
    async def disable(id: str, req: Request, body: dto.Empty, match: Match = None):
        return await transition(auth, req, id, match, "disable")

    @router.post("/users/{id}/enable", response_model=dto.ManagedUser)
    async def enable(id: str, req: Request, body: dto.Empty, match: Match = None):
        return await transition(auth, req, id, match, "enable")

    @router.post("/users/{id}/undo-delete", response_model=dto.ManagedUser)
    async def undo(id: str, req: Request, body: dto.Empty, match: Match = None):
        return await transition(auth, req, id, match, "undo-delete")

    @router.delete("/users/{id}", status_code=202, response_model=dto.ManagedUser)
    async def delete(id: str, req: Request, match: Match = None):
        return await transition(auth, req, id, match, "delete")

    @router.post(
        "/users/{id}/recovery-codes", response_model=dto.IssuedRecovery, status_code=201
    )
    async def issue_recovery(
        id: str, req: Request, body: dto.Empty, match: Match = None
    ):
        issuer = req.scope["curio.principal"].user_id
        auth.limits.issue(issuer, "recovery")
        code, code_id = token(), uid()
        async with auth.write(req.scope) as (db, now):
            row = target(db, id, match)
            site = policy(db)
            require(site["user_access_enabled"], "USER_ACCESS_CLOSED", 403)
            require(row["state"] == "active", "STATE_CONFLICT")
            replaced = db.execute(
                "UPDATE recovery_codes SET revoked_at=? WHERE user_id=? AND used_at IS NULL AND revoked_at IS NULL",
                (now, id),
            )
            if replaced.rowcount:
                audit(db, req.scope, now, "recovery.replaced", target=id)
            expires = now + 900
            db.execute(
                """INSERT INTO recovery_codes(id,digest,user_id,issuer_id,created_at,expires_at,auth_epoch,access_epoch)
                VALUES(?,?,?,?,?,?,?,?)""",
                (
                    code_id,
                    digest("recovery", code),
                    id,
                    issuer,
                    now,
                    expires,
                    row["auth_epoch"],
                    site["access_epoch"],
                ),
            )
            db.execute("UPDATE users SET revision=revision+1 WHERE id=?", (id,))
            audit(db, req.scope, now, "recovery.issued", target=id)
        return {
            "id": code_id,
            "code": code,
            "expires_at": stamp(expires),
            "revision": row["revision"] + 1,
        }

    @router.delete("/users/{id}/recovery-codes/{code_id}", status_code=204)
    async def revoke_recovery(id: str, code_id: str, req: Request, match: Match = None):
        async with auth.write(req.scope) as (db, now):
            target(db, id, match)
            changed = db.execute(
                """UPDATE recovery_codes SET revoked_at=? WHERE id=? AND user_id=? AND expires_at>?
                    AND used_at IS NULL AND revoked_at IS NULL""",
                (now, code_id, id, now),
            )
            require(changed.rowcount == 1, "STATE_CONFLICT")
            db.execute("UPDATE users SET revision=revision+1 WHERE id=?", (id,))
            audit(db, req.scope, now, "recovery.revoked", target=id)

    @router.get("/invitations", response_model=dto.Page[dto.Invitation])
    async def invitations(cursor: Cursor = None, limit: Limit = 30):
        return page(
            auth, "invitations", cursor, limit, lambda r: invitation(r, auth.clock())
        )

    @router.post("/invitations", response_model=dto.IssuedInvitation, status_code=201)
    async def issue_invitation(req: Request, body: dto.Empty):
        issuer = req.scope["curio.principal"].user_id
        auth.limits.issue(issuer, "invite")
        code, code_id = token(), uid()
        async with auth.write(req.scope) as (db, now):
            config = policy(db)
            require(config["user_access_enabled"], "USER_ACCESS_CLOSED", 403)
            db.execute(
                "INSERT INTO invitations(id,digest,issuer_id,created_at,expires_at,access_epoch) VALUES(?,?,?,?,?,?)",
                (
                    code_id,
                    digest("invite", code),
                    issuer,
                    now,
                    now + DAY,
                    config["access_epoch"],
                ),
            )
            audit(db, req.scope, now, "invitation.issued", target=code_id)
            result = invitation(
                db.execute(
                    "SELECT * FROM invitations WHERE id=?", (code_id,)
                ).fetchone(),
                now,
            )
        return dict(result, code=code)

    @router.delete("/invitations/{id}", status_code=204)
    async def revoke_invitation(id: str, req: Request):
        async with auth.write(req.scope) as (db, now):
            changed = db.execute(
                "UPDATE invitations SET revoked_at=? WHERE id=? AND used_at IS NULL AND revoked_at IS NULL AND expires_at>?",
                (now, id, now),
            )
            require(changed.rowcount == 1, "STATE_CONFLICT")
            audit(db, req.scope, now, "invitation.revoked", target=id)

    @router.get("/audit", response_model=dto.Page[dto.Event])
    async def events(cursor: Cursor = None, limit: Limit = 30):
        return page(
            auth,
            "audit_events",
            cursor,
            limit,
            lambda r: dict(r, created_at=stamp(r["created_at"])),
        )

    return router

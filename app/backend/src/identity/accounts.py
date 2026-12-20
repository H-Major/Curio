"""Anonymous enrollment and login, session rotation, password and device actions."""

import hmac
import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Request, Response
from starlette.types import Scope

from contracts import ApiErrorPayload
from db import Fault, require, uid

from . import contracts as dto
from .common import Principal, Revocation, audit, policy, revoke_user, stamp, user
from .core import (
    ACCESS,
    ACCESS_LIFETIME,
    ANON,
    DAY,
    RACE_WINDOW,
    REFRESH,
    Identity,
    clear_device,
    device,
    idle,
)
from .security import digest, new_password, normalize_email, token

SESSION_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ApiErrorPayload}
    for status in (401, 403, 404, 409, 413, 415, 422, 428, 429, 503)
}


async def enroll(
    auth: Identity, scope: Scope, body: dto.Setup | dto.Register, response: Response
):
    setup = isinstance(body, dto.Setup)
    email, key = normalize_email(body.email)
    password = new_password(key, body.password, body.password_confirm)
    failed = ("SETUP_FAILED" if setup else "REGISTRATION_FAILED", 422)
    if isinstance(body, dto.Setup):
        code = digest("setup", body.setup_code)
        require(
            code
            and auth.unclaimed
            and auth.clock() < auth.setup_until
            and hmac.compare_digest(auth.setup_digest, code),
            *failed,
        )
    else:
        code = digest("invite", body.invite_code)
        require(policy(auth.db)["user_access_enabled"], "USER_ACCESS_CLOSED", 403)
        require(code, *failed)
    password_hash = await auth.passwords.hash(password)
    target = uid()
    kind = "upgrade" if setup and auth.store.legacy else "provision"
    async with auth.write(scope) as (db, now):
        site = policy(db)
        if setup:
            require(
                auth.unclaimed
                and now < auth.setup_until
                and hmac.compare_digest(auth.setup_digest, code),
                *failed,
            )
        else:
            require(site["user_access_enabled"], "USER_ACCESS_CLOSED", 403)
        require(
            not db.execute("SELECT 1 FROM users WHERE email_key=?", (key,)).fetchone(),
            *failed,
        )
        db.execute(
            """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at)
               VALUES(?,?,?,?,?,'provisioning',?,?)""",
            (target, email, key, password_hash, "admin" if setup else "user", now, now),
        )
        if not setup:
            used = db.execute(
                """UPDATE invitations SET used_by=?,used_at=?
                   WHERE digest=? AND access_epoch=? AND used_at IS NULL
                   AND revoked_at IS NULL AND expires_at>?""",
                (target, now, code, site["access_epoch"], now),
            )
            require(used.rowcount == 1, *failed)
        # Freeze the personal defaults at enrollment, not when a delayed
        # provisioning job retries after a policy change.
        enabled = [
            r[0]
            for r in db.execute(
                "SELECT harness_id FROM harness_policy WHERE enabled=1 AND (harness_id!='fake' OR ?) ORDER BY harness_id",
                (auth.cfg.provider == "fake",),
            )
        ]
        db.execute(
            "INSERT INTO maintenance_jobs(user_id,kind,stage,manifest_ref) VALUES(?,?,'snapshot',?)",
            (target, kind, json.dumps(enabled)),
        )
        audit(db, scope, now, "setup" if setup else "register", target=target)
    if setup:
        auth.setup_digest = b""
        auth.setup_until = 0
    # Acceptance is durable. A failed or interrupted build must never issue a
    # second identity, release a consumed invitation or repeat registration.
    if auth.provision and await auth.provision(target):
        response.status_code = 201
        return {"state": "active"}
    response.status_code = 202
    return {"state": "provisioning"}


def login_key(email: str) -> str:
    try:
        return normalize_email(email)[1]
    except Fault:
        return "invalid"


def login_permitted(row: sqlite3.Row | None, enabled: bool) -> bool:
    return bool(
        row and row["state"] == "active" and (row["role"] == "admin" or enabled)
    )


async def sign_in(auth: Identity, req: Request, response: Response, body: dto.Login):
    scope = req.scope
    site = scope["curio.site"]
    key = login_key(body.email)
    with auth.limits.attempt(key):
        initial = policy(auth.db)
        before = auth.db.execute(
            "SELECT * FROM users WHERE email_key=?", (key,)
        ).fetchone()
        valid, upgraded = await auth.passwords.verify(
            before["password_hash"] if before else None, body.password
        )
        session_id, access, refresh = uid(), token(), token()
        async with auth.write(scope) as (db, now):
            anon = auth.check_anonymous(scope)
            config = policy(db)
            row = db.execute("SELECT * FROM users WHERE email_key=?", (key,)).fetchone()
            if not (
                valid
                and before
                and row
                and row["id"] == before["id"]
                and row["password_hash"] == before["password_hash"]
                and row["auth_epoch"] == before["auth_epoch"]
                and login_permitted(before, initial["user_access_enabled"])
                and (
                    before["role"] == "admin"
                    or initial["access_epoch"] == config["access_epoch"]
                )
                and login_permitted(row, config["user_access_enabled"])
            ):
                raise Fault("LOGIN_FAILED", 401)
            if upgraded:
                db.execute(
                    "UPDATE users SET password_hash=? WHERE id=? AND password_hash=?",
                    (upgraded, row["id"], row["password_hash"]),
                )
            absolute = now + (90 * DAY if body.remember else 12 * 3600)
            db.execute(
                """INSERT INTO web_sessions(id,user_id,access_digest,refresh_digest,auth_epoch,access_epoch,remember,
                   entry,site,device,created_at,last_active_at,reauth_at,access_expires_at,idle_expires_at,absolute_expires_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    session_id,
                    row["id"],
                    digest(ACCESS, access),
                    digest(REFRESH, refresh),
                    row["auth_epoch"],
                    config["access_epoch"],
                    body.remember,
                    site.entry,
                    site.origin,
                    device(req.headers),
                    now,
                    now,
                    now,
                    now + ACCESS_LIFETIME,
                    now + idle(body.remember),
                    absolute,
                ),
            )
            audit(db, scope, now, "login", actor=row["id"])
    auth.consume_anonymous(anon)
    response.delete_cookie(ANON, path="/", secure=True, httponly=True, samesite="lax")
    return auth.set_session(scope, response, session_id, access, refresh)


async def rotate(auth: Identity, req: Request, response: Response):
    scope = req.scope
    current = digest(REFRESH, req.cookies.get(REFRESH, ""))
    sid = req.headers.get("x-session-id", "")
    require(current and sid, "SESSION_INVALID", 401)
    auth.csrf(scope, sid)
    replay = False
    access, refresh = token(), token()
    async with auth.write(scope) as (db, now):
        site = scope["curio.site"]
        row = auth.by_id(sid)
        if not row or not auth.valid(row, site, need_access=False):
            raise Fault("SESSION_INVALID", 401)
        if not hmac.compare_digest(row["refresh_digest"], current):
            old = db.execute(
                "SELECT rotated_at FROM spent_refresh WHERE digest=? AND session_id=? AND expires_at>?",
                (current, sid, now),
            ).fetchone()
            if not old:
                raise Fault("SESSION_INVALID", 401)
            require(now >= old["rotated_at"] + RACE_WINDOW, "REFRESH_RACE")
            db.execute(
                "UPDATE web_sessions SET revoked_at=?,revoke_reason='replay' WHERE id=?",
                (now, sid),
            )
            audit(
                db, scope, now, "refresh.replay", actor=row["user_id"], result="revoked"
            )
            replay = True
        else:
            auth.limits.request(row["user_id"], "write")
            db.execute(
                "INSERT INTO spent_refresh(digest,session_id,generation,rotated_at,expires_at) VALUES(?,?,?,?,?)",
                (current, sid, row["generation"], now, row["absolute_expires_at"]),
            )
            if req.headers.get("x-curio-activity") == "1":
                auth.touch(sid)
            db.execute(
                """UPDATE web_sessions SET access_digest=?,refresh_digest=?,generation=generation+1,
                   access_expires_at=min(?,idle_expires_at,absolute_expires_at) WHERE id=? AND refresh_digest=?""",
                (
                    digest(ACCESS, access),
                    digest(REFRESH, refresh),
                    now + ACCESS_LIFETIME,
                    sid,
                    current,
                ),
            )
            audit(db, scope, now, "refresh", actor=row["user_id"])
    if replay:
        auth.on_revoke(Revocation("replay", session_id=sid))
        raise Fault("SESSION_INVALID", 401)
    return auth.set_session(scope, response, sid, access, refresh)


async def verify_current(
    auth: Identity,
    scope: Scope,
    response: Response,
    raw: str,
    replacement: dto.ChangePassword | None = None,
):
    who: Principal = scope["curio.principal"]
    before = user(auth.db, who.user_id)
    with auth.limits.attempt(before["email_key"]):
        valid, upgrade = await auth.passwords.verify(before["password_hash"], raw)
        require(valid, "LOGIN_FAILED", 401)
        if replacement:
            upgrade = await auth.passwords.hash(
                new_password(
                    before["email_key"],
                    replacement.password,
                    replacement.password_confirm,
                )
            )
        async with auth.write(scope) as (db, now):
            row = user(db, who.user_id)
            require(
                row["password_hash"] == before["password_hash"], "SESSION_INVALID", 401
            )
            if replacement:
                db.execute(
                    "UPDATE users SET password_hash=?,password_changed_at=?,revision=revision+1 WHERE id=?",
                    (upgrade, now, who.user_id),
                )
                revoke_user(db, who.user_id, now, "password")
                audit(db, scope, now, "password")
            else:
                if upgrade:
                    db.execute(
                        "UPDATE users SET password_hash=? WHERE id=?",
                        (upgrade, who.user_id),
                    )
                db.execute(
                    "UPDATE web_sessions SET reauth_at=? WHERE id=?",
                    (now, who.session_id),
                )
                auth.touch(who.session_id)
                audit(db, scope, now, "reauth")
    if replacement:
        auth.on_revoke(Revocation("password", user_id=who.user_id, cancel_work=True))
        clear_device(response)
        return None
    return auth.view(scope, response)


async def reset(auth: Identity, scope: Scope, body: dto.Recovery):
    key = login_key(body.email)
    password = new_password(key, body.password, body.password_confirm)
    with auth.limits.attempt(key):
        code = digest("recovery", body.recovery_code)
        fail = "RECOVERY_FAILED", 422
        require(code, *fail)
        phc = await auth.passwords.hash(password)
        async with auth.write(scope) as (db, now):
            config = policy(db)
            row = db.execute(
                "SELECT * FROM users WHERE email_key=? AND role='user' AND state='active'",
                (key,),
            ).fetchone()
            if not row or not config["user_access_enabled"]:
                raise Fault(*fail)
            changed = db.execute(
                """UPDATE recovery_codes SET used_at=? WHERE user_id=? AND digest=? AND used_at IS NULL
                   AND revoked_at IS NULL AND expires_at>? AND auth_epoch=? AND access_epoch=?""",
                (now, row["id"], code, now, row["auth_epoch"], config["access_epoch"]),
            )
            require(changed.rowcount == 1, *fail)
            db.execute(
                "UPDATE users SET password_hash=?,password_changed_at=?,revision=revision+1 WHERE id=?",
                (phc, now, row["id"]),
            )
            revoke_user(db, row["id"], now, "recovery")
            audit(db, scope, now, "recovery.used", target=row["id"])
    auth.on_revoke(Revocation("recovery", user_id=row["id"], cancel_work=True))


def routes(auth: Identity) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth", responses=SESSION_ERRORS)

    @router.get(
        "/session", response_model=dto.SessionView, response_model_exclude_none=True
    )
    async def session(req: Request, response: Response):
        return auth.view(req.scope, response)

    creation: dict[int | str, dict[str, Any]] = {202: {"model": dto.Accepted}}

    @router.post(
        "/setup", status_code=201, response_model=dto.Accepted, responses=creation
    )
    async def setup(req: Request, response: Response, body: dto.Setup):
        with auth.limits.attempt(None):
            return await enroll(auth, req.scope, body, response)

    @router.post(
        "/register", status_code=201, response_model=dto.Accepted, responses=creation
    )
    async def register(req: Request, response: Response, body: dto.Register):
        return await enroll(auth, req.scope, body, response)

    @router.post(
        "/login", response_model=dto.Authenticated, response_model_exclude_none=True
    )
    async def login(req: Request, response: Response, body: dto.Login):
        return await sign_in(auth, req, response, body)

    @router.post(
        "/refresh", response_model=dto.Authenticated, response_model_exclude_none=True
    )
    async def refresh(req: Request, response: Response, body: dto.Empty):
        return await rotate(auth, req, response)

    @router.post(
        "/reauth", response_model=dto.Authenticated, response_model_exclude_none=True
    )
    async def reauth(req: Request, response: Response, body: dto.Verify):
        return await verify_current(auth, req.scope, response, body.password)

    @router.post("/password", status_code=204)
    async def password(req: Request, response: Response, body: dto.ChangePassword):
        await verify_current(auth, req.scope, response, body.current_password, body)

    @router.post("/recover", status_code=204)
    async def recover(req: Request, body: dto.Recovery):
        await reset(auth, req.scope, body)

    @router.get("/sessions", response_model=dto.Devices)
    async def sessions(req: Request):
        who: Principal = req.scope["curio.principal"]
        now = auth.clock()
        rows = auth.db.execute(
            """SELECT * FROM web_sessions WHERE user_id=? AND auth_epoch=? AND revoked_at IS NULL
               AND idle_expires_at>? AND absolute_expires_at>? ORDER BY created_at DESC,id DESC""",
            (who.user_id, who.auth_epoch, now, now),
        )
        return {
            "items": [
                {
                    "id": r["id"],
                    "current": r["id"] == who.session_id,
                    "device": r["device"],
                    "entry": r["entry"],
                    "created_at": stamp(r["created_at"]),
                    "last_active_at": stamp(r["last_active_at"]),
                    "absolute_expires_at": stamp(r["absolute_expires_at"]),
                }
                for r in rows
            ]
        }

    @router.delete("/sessions/{id}", status_code=204)
    async def remove(req: Request, response: Response, id: str):
        who: Principal = req.scope["curio.principal"]
        async with auth.write(req.scope) as (db, now):
            row = db.execute(
                """UPDATE web_sessions SET revoked_at=?,revoke_reason='device' WHERE id=? AND user_id=?
                   AND revoked_at IS NULL AND idle_expires_at>? AND absolute_expires_at>?""",
                (now, id, who.user_id, now, now),
            )
            require(row.rowcount == 1, "NOT_FOUND", 404)
            audit(db, req.scope, now, "device.revoke", target=who.user_id)
        auth.on_revoke(Revocation("device", session_id=id))
        if id == who.session_id:
            clear_device(response)

    @router.post("/logout", status_code=204)
    async def logout(req: Request, response: Response, body: dto.Empty):
        sid = req.headers.get("x-session-id", "")
        async with auth.write(req.scope) as (db, now):
            row = auth.lookup(req.scope) or auth.lookup(req.scope, refresh=True)
            if row or sid:
                require(sid and (not row or sid == row["id"]), "SESSION_INVALID", 401)
                auth.csrf(req.scope, sid)
            else:
                auth.check_anonymous(req.scope)
            if not row and sid:
                old = db.execute(
                    "SELECT rotated_at FROM spent_refresh WHERE digest=? AND session_id=?",
                    (digest(REFRESH, req.cookies.get(REFRESH, "")), sid),
                ).fetchone()
                if old and now < old["rotated_at"] + RACE_WINDOW:
                    raise Fault("REFRESH_RACE", 409)
                candidate = auth.by_id(sid)
                require(
                    not candidate
                    or not auth.valid(
                        candidate, req.scope["curio.site"], need_access=False
                    ),
                    "SESSION_INVALID",
                    401,
                )
            if row:
                auth.limits.request(row["user_id"], "control")
                db.execute(
                    "UPDATE web_sessions SET revoked_at=?,revoke_reason='logout' WHERE id=?",
                    (now, sid),
                )
                audit(db, req.scope, now, "logout", actor=row["user_id"])
        if row:
            auth.on_revoke(Revocation("logout", session_id=sid))
            clear_device(response)

    @router.post("/logout-all", status_code=204)
    async def logout_all(req: Request, response: Response, body: dto.Empty):
        who: Principal = req.scope["curio.principal"]
        async with auth.write(req.scope) as (db, now):
            revoke_user(db, who.user_id, now, "logout-all")
            db.execute(
                "UPDATE users SET revision=revision+1 WHERE id=?", (who.user_id,)
            )
            audit(db, req.scope, now, "logout.all")
        auth.on_revoke(Revocation("logout-all", user_id=who.user_id, cancel_work=True))
        clear_device(response)

    return router

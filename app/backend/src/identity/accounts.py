"""Anonymous enrollment and login, session rotation, password and device actions."""

import hmac
import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Request, Response
from starlette.types import Scope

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
    device,
    idle,
)
from .security import digest, new_password, normalize_email, token


def create_owner(auth: Identity, db, now, email="", key="", password_hash="!"):
    # Empty email cannot be normalized as a login. "!" is a disabled hash.
    target = uid()
    db.execute(
        """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at)
           VALUES(?,?,?,?,'admin','provisioning',?,?)""",
        (target, email, key, password_hash, now, now),
    )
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
        "INSERT INTO maintenance_jobs(user_id,kind,stage,manifest_ref) VALUES(?,'provision','snapshot',?)",
        (target, json.dumps(enabled)),
    )
    return target


async def local_session(auth: Identity, req: Request, response: Response):
    scope = req.scope
    require(not auth.cfg.https, "PERMISSION_DENIED", 403)
    async with auth.write(scope) as (db, now):
        owner = db.execute("SELECT id,state FROM users WHERE role='admin'").fetchone()
        if owner is None:
            target = create_owner(auth, db, now)
            audit(db, scope, now, "local.init", target=target)
        else:
            target = owner["id"]
    # Provision outside the transaction. Parallel tabs share the same durable job.
    if (owner is None or owner["state"] == "provisioning") and auth.provision:
        await auth.provision(target)
    async with auth.write(scope) as (db, now):
        anon = auth.check_anonymous(scope)
        row = user(db, target)
        require(login_permitted(row), "WORKSPACE_UNAVAILABLE", 503)
        session = new_session(db, now, req, row, policy(db)["access_epoch"], True)
        audit(db, scope, now, "local.session", actor=target)
    auth.consume_anonymous(anon)
    auth.cookies.delete(response, ANON)
    return auth.set_session(scope, response, *session)


async def enroll(auth: Identity, scope: Scope, body: dto.Setup, response: Response):
    email, key = normalize_email(body.email)
    password = new_password(key, body.password, body.password_confirm)
    require(auth.registration_needed, "SETUP_FAILED", 422)
    password_hash = await auth.passwords.hash(password)
    async with auth.write(scope) as (db, now):
        require(auth.registration_needed, "SETUP_FAILED", 422)
        owner = db.execute("SELECT id,state FROM users WHERE role='admin'").fetchone()
        if owner is None:
            require(auth.cfg.https, "PERMISSION_DENIED", 403)
            target = create_owner(auth, db, now, email, key, password_hash)
        else:
            target = owner["id"]
            db.execute(
                """UPDATE users SET email=?,email_key=?,password_hash=?,password_changed_at=?,
                   revision=revision+1 WHERE id=?""",
                (email, key, password_hash, now, target),
            )
        audit(db, scope, now, "setup", target=target)
    if owner and owner["state"] == "active":
        response.status_code = 201
        return {"state": "active"}
    # Acceptance is durable. An interrupted build cannot issue another owner.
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


def login_permitted(row: sqlite3.Row | None) -> bool:
    return bool(
        row
        and not row["is_demo"]
        and row["state"] == "active"
        and row["role"] == "admin"
    )


def new_session(db, now, req, row, epoch, remember):
    site = req.scope["curio.site"]
    session_id, access, refresh = uid(), token(), token()
    absolute = now + (90 * DAY if remember else 12 * 3600)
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
            epoch,
            remember,
            site.entry,
            site.origin,
            device(req.headers),
            now,
            now,
            now,
            now + ACCESS_LIFETIME,
            now + idle(remember),
            absolute,
        ),
    )
    return session_id, access, refresh


async def sign_in(auth: Identity, req: Request, response: Response, body: dto.Login):
    scope = req.scope
    key = login_key(body.email)
    with auth.limits.attempt(key):
        before = auth.db.execute(
            "SELECT * FROM users WHERE email_key=?", (key,)
        ).fetchone()
        valid, upgraded = await auth.passwords.verify(
            before["password_hash"] if before else None, body.password
        )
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
                and login_permitted(before)
                and login_permitted(row)
            ):
                raise Fault("LOGIN_FAILED", 401)
            if upgraded:
                db.execute(
                    "UPDATE users SET password_hash=? WHERE id=? AND password_hash=?",
                    (upgraded, row["id"], row["password_hash"]),
                )
            session_id, access, refresh = new_session(
                db, now, req, row, config["access_epoch"], body.remember
            )
            audit(db, scope, now, "login", actor=row["id"])
    auth.consume_anonymous(anon)
    auth.cookies.delete(response, ANON)
    return auth.set_session(scope, response, session_id, access, refresh)


async def rotate(auth: Identity, req: Request, response: Response):
    scope = req.scope
    current = digest(REFRESH, auth.cookies.read(req, REFRESH))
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


async def apply_password(
    auth: Identity,
    scope: Scope,
    response: Response,
    body: dto.Verify | dto.ChangePassword,
):
    who: Principal = scope["curio.principal"]
    before = user(auth.db, who.user_id)
    replacement = isinstance(body, dto.ChangePassword)
    with auth.limits.attempt(before["email_key"]):
        upgrade = None
        require(who.role == "admin", "PERMISSION_DENIED", 403)
        require(before["email_key"], "PERMISSION_DENIED", 403)
        if replacement and not auth.cfg.https:
            valid, _ = await auth.passwords.verify(
                before["password_hash"], body.current_password or ""
            )
            require(valid, "LOGIN_FAILED", 401)
        if not replacement:
            valid, upgrade = await auth.passwords.verify(
                before["password_hash"], body.password
            )
            require(valid, "LOGIN_FAILED", 401)
        if replacement:
            upgrade = await auth.passwords.hash(
                new_password(
                    before["email_key"],
                    body.password,
                    body.password_confirm,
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
        auth.cookies.clear_device(response)
        return None
    return auth.view(scope, response)


def register(router: APIRouter, auth: Identity) -> None:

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
        require(auth.cfg.https, "PERMISSION_DENIED", 403)
        with auth.limits.attempt(None):
            return await enroll(auth, req.scope, body, response)

    @router.post(
        "/local", response_model=dto.Authenticated, response_model_exclude_none=True
    )
    async def local(req: Request, response: Response, body: dto.Empty):
        return await local_session(auth, req, response)

    @router.post("/local/register", status_code=201, response_model=dto.Accepted)
    async def register_local(req: Request, response: Response, body: dto.Setup):
        require(not auth.cfg.https, "PERMISSION_DENIED", 403)
        with auth.limits.attempt(None):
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
        return await apply_password(auth, req.scope, response, body)

    @router.post("/password", status_code=204)
    async def password(req: Request, response: Response, body: dto.ChangePassword):
        await apply_password(auth, req.scope, response, body)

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
            auth.cookies.clear_device(response)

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
                    (digest(REFRESH, auth.cookies.read(req, REFRESH)), sid),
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
            auth.cookies.clear_device(response)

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
        auth.cookies.clear_device(response)

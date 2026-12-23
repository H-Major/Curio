"""Revocable, public-site-only access to one shared non-administrative workspace."""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Literal

from fastapi import Request, Response
from itsdangerous import URLSafeSerializer
from pydantic import Field

from contracts import Contract
from db import require, uid
from harness_plugins.registry import BUILTINS

from .accounts import new_session
from .admin import Match
from .common import Revocation, audit, policy, revoke_user, stamp
from .contracts import Activation, Empty, SessionView
from .core import ANON, DEMO_COOKIE, cookie
from .policy import barrier, check_version
from .security import RateLimit, digest, token

INTENT_TTL = 1800
UNAVAILABLE = "DEMO_UNAVAILABLE"


class DemoGroup(Contract):
    harness_id: str
    display_name: str
    enabled: bool
    selected_count: int
    available_count: int | None
    catalog_state: str


class DemoPolicy(Contract):
    revision: int
    enabled: bool
    state: Literal["off", "preparing", "ready", "failed"]
    link_issued: bool
    can_copy: bool
    sandbox_mode: Literal["auto", "off"]
    harnesses: list[DemoGroup]


class Domain(Contract):
    domain: str | None = None


class Link(Contract):
    url: str = Field(repr=False)
    revision: int


class Prepare(Contract):
    key: str = Field(max_length=512, repr=False)


class Prepared(Contract):
    intent_id: str = Field(repr=False)
    expires_at: str


class Enter(Contract):
    intent_id: str = Field(max_length=64, repr=False)
    confirm_switch: bool


@dataclass(frozen=True)
class Intent:
    origin: str
    generation: str
    epoch: int
    binding: bytes
    expires: float


def account(db):
    return db.execute("SELECT * FROM users WHERE is_demo=1").fetchone()


def ready(db, config):
    row = account(db)
    require(
        config["demo_enabled"]
        and config["sandbox_mode"] == "auto"
        and row
        and row["state"] == "active",
        UNAVAILABLE,
        403,
    )
    return row


def link_key(auth, origin, config):
    # Never deserialize attacker-controlled payloads. Only the current canonical
    # signed representation is accepted, including for previously issued links.
    nonce = config["demo_link_nonce"]
    require(nonce, UNAVAILABLE, 403)
    signer = URLSafeSerializer(
        auth.store.secret,
        salt="curio-demo-link-v1",
        signer_kwargs={"digest_method": hashlib.sha256},
    )
    return signer.dumps([origin, base64.urlsafe_b64encode(nonce).decode("ascii")])


def snapshot(gateway):
    auth = gateway.auth
    config = policy(auth.db)
    row = account(auth.db)
    state = "off"
    if config["demo_enabled"]:
        require(row, "SERVICE_UNAVAILABLE", 503)
        if row["state"] == "active":
            state = "ready"
        else:
            job = auth.db.execute(
                "SELECT error_code FROM maintenance_jobs WHERE user_id=? AND kind='provision'",
                (row["id"],),
            ).fetchone()
            require(job, "SERVICE_UNAVAILABLE", 503)
            state = "failed" if job["error_code"] else "preparing"
    return DemoPolicy(
        revision=config["revision"],
        enabled=bool(config["demo_enabled"]),
        state=state,
        link_issued=config["demo_link_nonce"] is not None,
        can_copy=state == "ready" and any(auth.public_allowed(h) for h in auth.domains),
        sandbox_mode=config["sandbox_mode"],
        harnesses=list(gateway.demo.groups()),
    )


def advance(db, now, identifier, reason):
    db.execute("UPDATE system_policy SET demo_epoch=demo_epoch+1 WHERE id=1")
    revoke_user(db, identifier, now, reason)
    return Revocation(reason, user_id=identifier, cancel_work=True)


def register(router, gateway):
    auth = gateway.auth
    intents: dict[str, Intent] = {}

    @router.get("/admin/demo", response_model=DemoPolicy)
    async def status():
        return snapshot(gateway)

    @router.patch("/admin/demo", response_model=DemoPolicy)
    async def toggle(
        req: Request, response: Response, body: Activation, match: Match = None
    ):
        config = check_version(auth, match)
        enable = body.enabled
        password = None
        if enable and not account(auth.db):
            require(config["sandbox_mode"] == "auto", "SANDBOX_REQUIRED")
            password = await auth.passwords.hash(token())
        change = None
        prepare = None
        async with barrier(
            auth, req, match, enable and not config["demo_enabled"], ordinary=True
        ) as (db, now, old):
            row = account(db)
            if enable and not row:
                require(password, "REVISION_CONFLICT")
                identifier = uid()
                name = "demo:" + identifier
                db.execute(
                    """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at,is_demo)
                        VALUES(?,?,?,?,'user','provisioning',?,?,1)""",
                    (identifier, name, name, password, now, now),
                )
                db.execute(
                    """INSERT INTO maintenance_jobs(user_id,kind,stage,manifest_ref)
                            VALUES(?,'provision','snapshot','[]')""",
                    (identifier,),
                )
                row = account(db)
            if enable and row["state"] == "provisioning":
                prepare = row["id"]
            if enable != bool(old["demo_enabled"]):
                if enable:
                    db.execute(
                        """UPDATE system_policy SET demo_enabled=1,ever_multi_user=1,
                        demo_link_nonce=coalesce(demo_link_nonce,?),revision=revision+1 WHERE id=1""",
                        (secrets.token_bytes(32),),
                    )
                else:
                    db.execute(
                        "UPDATE system_policy SET demo_enabled=0,revision=revision+1 WHERE id=1"
                    )
                    change = advance(db, now, row["id"], "demo.close")
                audit(
                    db,
                    req.scope,
                    now,
                    "demo.open" if enable else "demo.close",
                    target=row["id"],
                )
        if change:
            intents.clear()
            auth.on_revoke(change)
        if prepare:
            await auth.provision(prepare)
        result = snapshot(gateway)
        if result.state == "preparing":
            response.status_code = 202
        return result

    @router.post("/admin/demo/link", response_model=Link)
    async def copy_link(req: Request, body: Domain):
        site = req.scope["curio.site"]
        if site.entry == "public":
            require(body.domain is None, "PERMISSION_DENIED", 403)
            host = site.host
        else:
            host = body.domain or (
                auth.domain_list[0] if len(auth.domain_list) == 1 else None
            )
        async with auth.write(req.scope) as (db, now):
            config = policy(db)
            require(
                host and auth.public_allowed(host) and config["demo_enabled"],
                "STATE_CONFLICT",
            )
            row = ready(db, config)
            origin = "https://" + host
            key = link_key(auth, origin, config)
            audit(db, req.scope, now, "demo.copy", target=row["id"])
            return Link(url=origin + "/#demo=" + key, revision=config["revision"])

    @router.post("/admin/demo/rotate", response_model=DemoPolicy)
    async def rotate(req: Request, body: Empty, match: Match = None):
        async with auth.write(req.scope) as (db, now):
            require(check_version(auth, match)["demo_link_nonce"], "STATE_CONFLICT")
            row = account(db)
            require(row, "STATE_CONFLICT")
            db.execute(
                "UPDATE system_policy SET demo_link_nonce=?,revision=revision+1 WHERE id=1",
                (secrets.token_bytes(32),),
            )
            change = advance(db, now, row["id"], "demo.rotate")
            audit(db, req.scope, now, "demo.rotate", target=row["id"])
        intents.clear()
        auth.on_revoke(change)
        return snapshot(gateway)

    @router.patch("/admin/demo/harnesses/{h}", response_model=DemoPolicy)
    async def group(req: Request, h: str, body: Activation, match: Match = None):
        changed = False
        async with auth.write(req.scope) as (db, now):
            config = check_version(auth, match)
            old = db.execute(
                "SELECT enabled FROM demo_harnesses WHERE harness_id=?", (h,)
            ).fetchone()
            require(
                h in BUILTINS.ids
                or (h == "fake" and auth.cfg.provider == "fake")
                or (old and not body.enabled),
                "NOT_FOUND",
                404,
            )
            if bool(old and old[0]) != body.enabled:
                db.execute(
                    """INSERT INTO demo_harnesses VALUES(?,?,?)
                   ON CONFLICT(harness_id) DO UPDATE SET enabled=excluded.enabled,revision=excluded.revision""",
                    (h, body.enabled, config["revision"] + 1),
                )
                db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
                audit(
                    db,
                    req.scope,
                    now,
                    "demo.group.enable" if body.enabled else "demo.group.disable",
                    target=h,
                )
                changed = True
        if changed:
            gateway.demo.changed(h, not body.enabled)
        return snapshot(gateway)

    @router.post("/auth/demo/prepare", response_model=Prepared)
    async def prepare_link(req: Request, response: Response, body: Prepare):
        async with auth.write(req.scope) as (db, now):
            config = policy(db)
            ready(db, config)
            origin = req.scope["curio.site"].origin
            require(
                hmac.compare_digest(
                    link_key(auth, origin, config).encode(), body.key.encode()
                ),
                UNAVAILABLE,
                403,
            )
            for key in [k for k, v in intents.items() if v.expires <= now]:
                del intents[key]
            if len(intents) >= 512:
                raise RateLimit()
            raw = req.cookies.get(DEMO_COOKIE, "")
            if not digest(DEMO_COOKIE, raw):
                raw = token()
            cookie(response, DEMO_COOKIE, raw, INTENT_TTL)
            key = token()
            intents[key] = Intent(
                origin,
                req.scope["curio.generation"],
                config["demo_epoch"],
                digest(DEMO_COOKIE, raw),
                now + INTENT_TTL,
            )
            return Prepared(intent_id=key, expires_at=stamp(now + INTENT_TTL))

    @router.post(
        "/auth/demo/enter", response_model=SessionView, response_model_exclude_none=True
    )
    async def enter(req: Request, response: Response, body: Enter):
        scope = req.scope
        who = scope.get("curio.principal")
        anon = None
        async with auth.write(scope) as (db, now):
            config = policy(db)
            row = ready(db, config)
            value = intents.get(body.intent_id)
            require(
                value
                and value.expires > now
                and value.epoch == config["demo_epoch"]
                and value.origin == scope["curio.site"].origin
                and value.generation == scope["curio.generation"]
                and hmac.compare_digest(
                    value.binding, digest(DEMO_COOKIE, req.cookies.get(DEMO_COOKIE, ""))
                ),
                UNAVAILABLE,
                403,
            )
            if who and who.role == "demo":
                session = None
            else:
                if who:
                    require(body.confirm_switch, "DEMO_SWITCH_REQUIRED")
                    db.execute(
                        "UPDATE web_sessions SET revoked_at=?,revoke_reason='switch' WHERE id=?",
                        (now, who.session_id),
                    )
                else:
                    require(not body.confirm_switch, "SESSION_INVALID", 401)
                    anon = auth.check_anonymous(scope)
                session = new_session(db, now, req, row, config["demo_epoch"], False)
            audit(
                db,
                scope,
                now,
                "demo.enter",
                target=row["id"],
                actor=who.user_id if who else row["id"],
            )
        # No suspension between committing the transaction and consuming intent.
        intents.pop(body.intent_id, None)
        if session is None:
            return auth.view(scope, response)
        if anon:
            auth.consume_anonymous(anon)
            response.delete_cookie(
                ANON, path="/", secure=True, httponly=True, samesite="lax"
            )
        if who:
            auth.on_revoke(Revocation("switch", session_id=who.session_id))
        return auth.set_session(scope, response, *session)

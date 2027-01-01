"""Instance and device authentication. Only an access token grants business access."""

import asyncio
import hashlib
import hmac
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING

from itsdangerous import BadData, URLSafeSerializer
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.types import Scope

from db import Fault, Settings, require, uid
from entry import Site
from public_domains import PublicDomains
from route_access import Audience, Permission
from tunnel_config import TUNNEL_PORT_FILE

from .common import Principal, Revocation, audit, policy, stamp
from .security import Limiter, Passwords, digest, token
from .storage import SystemStore

if TYPE_CHECKING:
    from client_update import Updates

ACCESS = "__Host-ct-access"
REFRESH = "__Host-ct-refresh"
ANON = "__Host-ct-anon"
DAY = 86400
ACCESS_LIFETIME = 900
REAUTH = 300
ANON_LIFETIME = 600
RACE_WINDOW = 5
DEMO_COOKIE = "__Host-ct-demo"

_CONTROL = {
    ("POST", "/api/v1/executions/{id}/interactions/{interaction_id}/reply"),
    ("POST", "/api/v1/executions/{id}/jobs/{job_id}/stop"),
    ("PATCH", "/api/v1/admin/demo"),
    ("POST", "/api/v1/admin/demo/rotate"),
    ("PATCH", "/api/v1/admin/demo/harnesses/{h}"),
    ("PATCH", "/api/v1/admin/demo/harnesses/{h}/models"),
    ("DELETE", "/api/v1/auth/sessions/{id}"),
    ("POST", "/api/v1/auth/logout-all"),
    ("DELETE", "/api/v1/admin/endpoints/{id}"),
    ("PATCH", "/api/v1/admin/network"),
    ("PATCH", "/api/v1/admin/harnesses/{harness_id}"),
    ("PUT", "/api/v1/settings/public-domains"),
    ("PUT", "/api/v1/settings/tunnel-port"),
}


def domain_digest(domains) -> bytes:
    # Domain labels are validated ASCII and cannot contain a NUL.
    return hashlib.sha256(b"\0".join(d.encode("ascii") for d in domains)).digest()


_SESSION = """
SELECT s.*,
       CASE WHEN u.is_demo THEN 'demo' ELSE u.role END AS role,u.task_epoch,u.state,u.auth_epoch AS current_auth,
       p.demo_enabled,p.demo_epoch
FROM web_sessions s JOIN users u ON u.id=s.user_id CROSS JOIN system_policy p
WHERE p.id=1 AND """


def idle(remember: bool) -> int:
    return 14 * DAY if remember else 1800


@dataclass(frozen=True, slots=True)
class SessionCookies:
    """Keep the HTTPS names and digest labels stable when switching protocols."""

    secure: bool

    def name(self, key: str) -> str:
        return key if self.secure else key.removeprefix("__Host-")

    def read(self, request: HTTPConnection, key: str) -> str:
        return request.cookies.get(self.name(key), "")

    def set(self, response: Response, key: str, value: str, age: int | None):
        response.set_cookie(
            self.name(key),
            value,
            max_age=age,
            secure=self.secure,
            httponly=True,
            samesite="lax",
            path="/",
        )

    def delete(self, response: Response, *keys: str):
        for key in keys:
            response.delete_cookie(
                self.name(key),
                path="/",
                secure=self.secure,
                httponly=True,
                samesite="lax",
            )

    def clear_device(self, response: Response):
        self.delete(response, ACCESS, REFRESH, ANON)


def device(headers: Headers) -> str:
    agent = headers.get("user-agent", "").lower()
    if "iphone" in agent or "ipad" in agent:
        return "iOS"
    if "android" in agent:
        return "Android"
    return "桌面浏览器" if "mozilla/" in agent else "其他设备"


def authenticated(row: sqlite3.Row, site: Site) -> Principal:
    return Principal(
        row["user_id"],
        row["id"],
        row["role"],
        row["auth_epoch"],
        row["task_epoch"],
        row["access_epoch"],
        site,
    )


type PrepareEnable = Callable[[str], Awaitable[Callable[[], bool]]]


class Identity:
    def __init__(
        self,
        cfg: Settings,
        clock: Callable[[], float],
        tunnel: bool,
        *,
        tunnel_port: int | None = None,
        shutdown_enabled=False,
    ):
        self.cfg = cfg
        self.shutdown_enabled = shutdown_enabled
        self.updater: Updates | None = None
        self.remote_until: Callable[[Principal], float] = lambda _: 0.0
        self.store = SystemStore(cfg.data)
        self.clock = clock
        self.tunnel = cfg.https and tunnel
        self.active_tunnel_port = tunnel_port if self.tunnel else None
        self.cookies = SessionCookies(cfg.https)
        self.domains_path = cfg.data / "public-domains.json"
        self.tunnel_port_path = cfg.data / TUNNEL_PORT_FILE
        self.domains: frozenset[str] = frozenset()
        self.pending_hosts: set[str] = set()
        self.failures: dict[tuple[str, str | None, str], float] = {}
        self.consumed: dict[str, float] = {}
        self.on_revoke: Callable[[Revocation], None] = lambda event: None
        self.change_gate = asyncio.Lock()
        self.can_enable: Callable[[str], bool] = lambda _: False
        # Verify real program bytes outside the transaction. The returned
        # predicate binds this particular selection to the policy commit.
        self.prepare_enable: PrepareEnable | None = None
        self.provision: Callable[[str], Awaitable[bool]] | None = None

    def start(self):
        self.store.open()
        self.store.prune(self.clock())
        self.passwords = Passwords()
        self.limits = Limiter(self.store.secret, self.clock)
        self.sign = URLSafeSerializer(
            self.store.secret,
            # Frozen cookie signing salt for existing browser sessions.
            salt="curiotree-device-v1",
            signer_kwargs={"digest_method": hashlib.sha256},
        )
        # An anonymous context is intentionally invalidated by a service restart.
        self.anonymous = URLSafeSerializer(
            self.store.secret,
            salt="curio-anon-" + token(),
            signer_kwargs={"digest_method": hashlib.sha256},
        )
        self.domain_list = tuple(PublicDomains.load(self.domains_path).domains)
        self.domains = frozenset(self.domain_list)
        self.public_generation = {host: token() for host in self.domains}
        config = policy(self.db)
        # File and SQLite commits cannot be atomic as a pair. Never inherit
        # public access for a list that was not confirmed in the transaction.
        if config["public_access_enabled"] and (
            not self.domains
            or config["domains_digest"] != domain_digest(self.domain_list)
        ):
            now = self.clock()
            with self.store.transaction() as db:
                db.execute(
                    "UPDATE system_policy SET public_access_enabled=0, revision=revision+1 WHERE id=1"
                )
                db.execute(
                    "UPDATE web_sessions SET revoked_at=?, revoke_reason='domain' WHERE entry='public' AND revoked_at IS NULL",
                    (now,),
                )
                audit(
                    db,
                    {"curio.request_id": uid()},
                    now,
                    "domains.mismatch",
                    result="closed",
                )
        if self.cfg.provider == "fake":
            with self.store.transaction() as db:
                db.execute(
                    "INSERT OR IGNORE INTO harness_policy(harness_id,enabled) VALUES('fake',1)"
                )
            self.can_enable = lambda h: h == "fake"

    def close(self):
        if hasattr(self, "passwords"):
            self.passwords.close()
        self.store.close()

    @property
    def db(self):
        return self.store.db

    @property
    def registration_needed(self) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM users WHERE role='admin' AND password_hash<>'!'"
            ).fetchone()
            is None
        )

    def public_allowed(self, host: str) -> bool:
        return bool(
            self.tunnel
            and host in self.domains
            and host not in self.pending_hosts
            and policy(self.db)["public_access_enabled"]
            and not self.registration_needed
        )

    def origin_active(self, site: Site) -> bool:
        return site.entry == "local" or self.public_allowed(site.host)

    def same_entry(self, scope: Scope) -> bool:
        site: Site = scope["curio.site"]
        if site.entry == "remote":
            actor = scope.get("curio.principal")
            return bool(actor and actor.site == site and self.live(actor))
        return self.origin_active(site) and (
            site.entry == "local"
            or scope.get("curio.generation") == self.public_generation[site.host]
        )

    def valid(
        self, row: sqlite3.Row | None, site: Site, *, need_access: bool = True
    ) -> bool:
        now = self.clock()
        return bool(
            row
            and row["entry"] == site.entry
            and row["site"] == site.origin
            and self.origin_active(site)
            and row["state"] == "active"
            and row["revoked_at"] is None
            and row["auth_epoch"] == row["current_auth"]
            and (
                row["role"] == "admin"
                or (
                    row["role"] == "demo"
                    and row["demo_enabled"]
                    and row["access_epoch"] == row["demo_epoch"]
                )
            )
            and now < min(row["absolute_expires_at"], row["idle_expires_at"])
            and (not need_access or now < row["access_expires_at"])
        )

    def by_id(self, sid: str) -> sqlite3.Row | None:
        return self.db.execute(_SESSION + "s.id=?", (sid,)).fetchone()

    def live(self, who: Principal) -> bool:
        if who.site.entry == "remote":
            return self.remote_until(who) > self.clock()
        row = self.by_id(who.session_id)
        return (
            self.valid(row, who.site)
            and row is not None
            and authenticated(row, who.site) == who
        )

    def _check_recent(self, row: sqlite3.Row):
        """Only the administrator can perform account management operations."""
        require(row["role"] == "admin", "PERMISSION_DENIED", 403)

    def check_live(self, who: Principal, *, recent: bool = False):
        """Distinguish expiry mid-operation from a revoked or replaced device."""
        if who.site.entry == "remote":
            require(self.live(who), "SESSION_INVALID", 401)
            require(who.role == "admin", "PERMISSION_DENIED", 403)
            return
        row = self.by_id(who.session_id)
        if (
            row is None
            or authenticated(row, who.site) != who
            or not self.valid(row, who.site, need_access=False)
        ):
            raise Fault("SESSION_INVALID", 401)
        require(self.valid(row, who.site), "ACCESS_EXPIRED", 401)
        if recent:
            self._check_recent(row)

    def lookup(self, scope: Scope, *, refresh: bool = False) -> sqlite3.Row | None:
        site = scope["curio.site"]
        name = REFRESH if refresh else ACCESS
        value = digest(name, self.cookies.read(HTTPConnection(scope), name))
        if not value:
            return None
        column = "s.refresh_digest" if refresh else "s.access_digest"
        row = self.db.execute(_SESSION + column + "=?", (value,)).fetchone()
        return row if self.valid(row, site, need_access=not refresh) else None

    def device_csrf(self, site: Site, sid: str) -> str:
        return self.sign.dumps(["csrf", site.entry, site.origin, sid])

    def csrf(self, scope: Scope, sid: str):
        headers = Headers(scope=scope)
        require(headers.get("x-session-id") == sid, "SESSION_INVALID", 401)
        expected = self.device_csrf(scope["curio.site"], sid).encode()
        require(
            hmac.compare_digest(expected, headers.get("x-csrf-token", "").encode()),
            "CSRF_INVALID",
            403,
        )

    def anonymous_context(self, scope: Scope) -> str | None:
        raw = self.cookies.read(HTTPConnection(scope), ANON)
        if not raw or len(raw) > 512:
            return None
        try:
            origin, nonce, expires = self.anonymous.loads(raw)
        except (BadData, ValueError, TypeError):
            return None
        if (
            origin != scope["curio.site"].origin
            or expires <= self.clock()
            or nonce in self.consumed
        ):
            return None
        return raw

    def check_anonymous(self, scope: Scope) -> str:
        require(
            not self.lookup(scope) and not self.lookup(scope, refresh=True),
            "STATE_CONFLICT",
        )
        raw = self.anonymous_context(scope)
        supplied = Headers(scope=scope).get("x-csrf-token", "").encode()
        if raw is None or not hmac.compare_digest(
            self.anonymous.dumps(["csrf", raw]).encode(), supplied
        ):
            raise Fault("CSRF_INVALID", 403)
        return raw

    def consume_anonymous(self, raw: str):
        _, nonce, expiry = self.anonymous.loads(raw)
        now = self.clock()
        if len(self.consumed) >= 512:
            self.consumed = {k: v for k, v in self.consumed.items() if v > now}
        self.consumed[nonce] = expiry

    def view(
        self, scope: Scope, response: Response, row: sqlite3.Row | None = None
    ) -> dict:
        site: Site = scope["curio.site"]
        result: dict = {
            "entry": site.entry,
            "user_access_enabled": False,
        }
        if site.entry == "local":
            result["setup_required"] = self.cfg.https and self.registration_needed
            if not self.cfg.https:
                result["local_auto"] = True
        row = row or self.lookup(scope)
        if row is None:
            renewal = self.lookup(scope, refresh=True)
            if renewal:
                return dict(
                    result,
                    state="refresh_required",
                    session={"id": renewal["id"]},
                    csrf_token=self.device_csrf(site, renewal["id"]),
                )
            raw = self.anonymous_context(scope)
            if not raw:
                raw = self.anonymous.dumps(
                    [site.origin, token(), self.clock() + ANON_LIFETIME]
                )
                self.cookies.set(response, ANON, raw, ANON_LIFETIME)
            return dict(
                result,
                state="anonymous",
                csrf_token=self.anonymous.dumps(["csrf", raw]),
            )
        who = authenticated(row, site)
        if site.entry == "local" and not self.cfg.https:
            result["setup_required"] = self.registration_needed
        permissions = who.permissions
        if self.shutdown_enabled and "host.manage" in permissions:
            permissions.append("host.shutdown")
            if self.updater and self.updater.enabled:
                permissions.append("host.update")
        scope["curio.delivery"] = who
        return dict(
            result,
            state="authenticated",
            csrf_token=self.device_csrf(site, who.session_id),
            user={"id": who.user_id, "email": "", "role": who.role},
            session={
                "id": who.session_id,
                "remember": bool(row["remember"]),
                "access_expires_at": stamp(row["access_expires_at"]),
                "idle_expires_at": stamp(row["idle_expires_at"]),
                "absolute_expires_at": stamp(row["absolute_expires_at"]),
                "reauth_until": stamp(row["reauth_at"] + REAUTH),
            },
            permissions=permissions,
        )

    def set_session(
        self, scope: Scope, response: Response, sid: str, access: str, refresh: str
    ) -> dict:
        row = self.by_id(sid)
        if not row or not self.valid(row, scope["curio.site"]):
            raise Fault("SESSION_INVALID", 401)
        for name, value, expires in (
            (ACCESS, access, "access_expires_at"),
            (REFRESH, refresh, "absolute_expires_at"),
        ):
            age = (
                max(
                    0,
                    int(
                        min(
                            row[expires],
                            row["idle_expires_at"],
                            row["absolute_expires_at"],
                        )
                        - self.clock()
                    ),
                )
                if row["remember"]
                else None
            )
            self.cookies.set(response, name, value, age)
        return self.view(scope, response, row)

    def require_device(
        self, scope: Scope, permission: Permission, *, charge: bool = False
    ) -> Principal:
        if scope["curio.site"].entry == "remote":
            actor = scope["curio.principal"]
            require(
                permission.remote and actor.site == scope["curio.site"],
                "PERMISSION_DENIED",
                403,
            )
            self.check_live(actor)
            if charge:
                self._charge(actor, scope)
            return actor
        headers = Headers(scope=scope)
        row = self.lookup(scope)
        if not row:
            renewal = self.lookup(scope, refresh=True)
            if renewal and headers.get("x-session-id") == renewal["id"]:
                raise Fault("ACCESS_EXPIRED", 401)
            raise Fault("SESSION_INVALID", 401)
        who = authenticated(row, scope["curio.site"])
        if scope["type"] != "websocket":
            require(
                headers.get("x-session-id") == who.session_id, "SESSION_INVALID", 401
            )
            if scope.get("method") != "GET":
                self.csrf(scope, who.session_id)
        scope["curio.principal"] = who
        if charge:
            self._charge(who, scope)
        require(who.role != "demo" or permission.demo, "PERMISSION_DENIED", 403)
        if permission.audience in (Audience.ADMIN, Audience.HOST):
            require(who.role == "admin", "PERMISSION_DENIED", 403)
        if permission.audience in (Audience.HOST, Audience.LOCAL_SESSION):
            require(who.site.entry == "local", "PERMISSION_DENIED", 403)
        if permission.recent:
            self._check_recent(row)
        return who

    def _charge(self, who: Principal, scope: Scope):
        method = scope.get("method", "WS")
        template = scope["curio.route"][0]
        control = (method, template) in _CONTROL or (
            method == "POST" and template.endswith("/cancel")
        )
        self.limits.request(
            who.user_id,
            "stream"
            if template
            in {
                "/api/v1/development/terminals/{id}/io",
                "/api/v1/executions/{id}/timeline",
            }
            else "control"
            if control
            else "read"
            if method in {"GET", "WS"}
            else "write",
        )

    def bind_entry(self, scope: Scope):
        site: Site = scope["curio.site"]
        headers = Headers(scope=scope)
        if site.entry == "public":
            scope["curio.generation"] = self.public_generation[site.host]
        require(len(headers.getlist("cookie")) <= 1, "SESSION_INVALID", 401)
        for key in (ACCESS, REFRESH, ANON, DEMO_COOKIE):
            name = self.cookies.name(key)
            count = sum(
                item.partition("=")[0].strip() == name
                for value in headers.getlist("cookie")
                for item in value.split(";")
            )
            require(count <= 1, "SESSION_INVALID", 401)

    def frontend_session(self, scope: Scope) -> Principal | None:
        """Build notifications never count as user activity."""
        self.bind_entry(scope)
        row = self.lookup(scope)
        return authenticated(row, scope["curio.site"]) if row else None

    def admit(self, scope: Scope):
        self.bind_entry(scope)
        template, permission = scope["curio.route"]
        site: Site = scope["curio.site"]
        if template == "/api/v1/auth/session":
            self.limits.probe(site.origin)
            return
        if permission.audience == Audience.DEMO_ENTRY:
            require(site.entry == "public", "DEMO_UNAVAILABLE", 403)
            self.limits.auth(site.origin, None)
            if Headers(scope=scope).get("x-session-id") is not None:
                self.require_device(scope, permission)
            else:
                self.check_anonymous(scope)
            return
        if permission.audience == Audience.SETUP:
            require(site.entry == "local", "PERMISSION_DENIED", 403)
        if permission.audience in (Audience.SHELL, Audience.SETUP):
            self.limits.auth(
                site.origin, scope["client"][0] if site.entry == "local" else None
            )
            self.check_anonymous(scope)
            return
        if permission.audience == Audience.REFRESH:
            if template.endswith("/refresh"):
                self.limits.probe(site.origin)
            return
        self.require_device(scope, permission, charge=True)

    def touch(self, sid: str):
        now = self.clock()
        self.db.execute(
            """UPDATE web_sessions SET last_active_at=?,idle_expires_at=min(absolute_expires_at,
               ? + CASE remember WHEN 1 THEN ? ELSE ? END)
               WHERE id=? AND revoked_at IS NULL AND last_active_at<?""",
            (now, now, idle(True), idle(False), sid, now),
        )

    @asynccontextmanager
    async def write(self, scope: Scope):
        """Recheck the actor at commit, including after any off-loop work."""
        async with self.store.gate:
            with self.store.transaction() as db:
                require(self.same_entry(scope), "PERMISSION_DENIED", 403)
                if "curio.principal" in scope:
                    self.require_device(scope, scope["curio.route"][1])
                elif scope["curio.route"][1].audience != Audience.REFRESH:
                    self.check_anonymous(scope)
                yield db, self.clock()

    def failure(self, scope: Scope, result: str):
        if not hasattr(self, "store") or "curio.request_id" not in scope:
            return
        path = scope.get("curio.route", ("",))[0]
        event = {
            "/api/v1/auth/demo/enter": "demo.enter",
            "/api/v1/auth/demo/prepare": "demo.prepare",
            "/api/v1/auth/login": "login",
            "/api/v1/auth/setup": "setup",
            "/api/v1/auth/local/register": "setup",
            "/api/v1/auth/local": "local.session",
            "/api/v1/auth/reauth": "reauth",
            "/api/v1/auth/refresh": "refresh",
            "/api/v1/auth/password": "password",
        }.get(path, "authorization")
        who = scope.get("curio.principal")
        key = event, who.user_id if who else None, result
        now = self.clock()
        if now < self.failures.get(key, -1):
            return
        if len(self.failures) > 2048:
            self.failures.clear()
        self.failures[key] = now + 30
        with suppress(sqlite3.Error, RuntimeError), self.store.transaction() as db:
            audit(db, scope, now, event, result=result)

    async def maintain(self):
        while True:
            await asyncio.sleep(3600)
            async with self.store.gate:
                with suppress(sqlite3.Error):
                    self.store.prune(self.clock())

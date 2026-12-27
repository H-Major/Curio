"""Administrative policy commands. No runtime sandbox probe is used for admission."""

import asyncio
import ctypes
import ctypes.util
import errno
import hashlib
import ipaddress
import re
import socket
import sys
import time
from collections import OrderedDict
from contextlib import ExitStack, asynccontextmanager
from contextvars import Context
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Request

from db import Fault, require, uid
from harness_plugins import activity as clock
from harness_plugins.registry import BUILTINS
from personal_credentials import Vault, VaultError
from public_domains import PublicDomains, UpdatePublicDomains

from . import contracts as dto
from .admin import Match
from .common import Revocation, audit, policy, revision
from .core import Identity, domain_digest
from .security import token


def enable_for_admin(
    auth: Identity, req: Request, db, now, harness_id: str, rollback: ExitStack
):
    """Join the actor's manifest change to the global policy write."""
    try:
        vault = Vault(auth.store.root, req.scope["curio.principal"].user_id)
        previous = vault.list(harness_id)
        if previous.enabled:
            return
        changed = vault.set_enabled(
            harness_id, True, expected_revision=previous.revision
        )
    except VaultError as exc:
        if exc.code == "REVISION_CONFLICT":
            raise Fault("REVISION_CONFLICT", 409) from None
        raise Fault("SERVICE_UNAVAILABLE", 503) from None
    rollback.callback(vault.rollback_activation, changed, previous)
    audit(db, req.scope, now, "personal.enable", target=harness_id)


def snapshot(auth: Identity):
    row = policy(auth.db)
    programs = auth.db.execute(
        "SELECT harness_id,enabled FROM harness_policy ORDER BY harness_id"
    )
    return {
        "revision": row["revision"],
        "user_access_enabled": bool(row["user_access_enabled"]),
        "sandbox_mode": row["sandbox_mode"],
        "ever_multi_user": bool(row["ever_multi_user"]),
        "demo_enabled": bool(row["demo_enabled"]),
        "harnesses": [
            {"harness_id": h, "enabled": bool(enabled)}
            for h, enabled in programs
            if h in BUILTINS.ids or (h == "fake" and auth.cfg.provider == "fake")
        ],
    }


def network(auth: Identity):
    row = policy(auth.db)
    return {
        "revision": row["revision"],
        "public_access_enabled": bool(row["public_access_enabled"]),
    }


def endpoints(auth: Identity):
    rows = auth.db.execute(
        "SELECT endpoint_id AS id,harness_id,base_url FROM allowed_endpoints WHERE enabled=1 ORDER BY harness_id,base_url"
    )
    return {
        "revision": policy(auth.db)["revision"],
        "items": [
            dict(r)
            for r in rows
            if (spec := BUILTINS.get(r["harness_id"])) and spec.features.custom_endpoint
        ],
    }


def check_version(auth: Identity, match: str | None):
    row = policy(auth.db)
    require(row["revision"] == revision(match), "REVISION_CONFLICT")
    return row


def public_address(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local:
            return False
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            return False
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_link_local
    )


def foreign_address(value: str) -> bool:
    """Reject public addresses assigned to this host as well as non-public IPs."""
    return public_address(value) and _off_host(value)


class _Sockaddr(ctypes.Structure):
    _fields_ = [("sa_family", ctypes.c_ushort), ("sa_data", ctypes.c_char * 14)]


class _SockaddrIn(ctypes.Structure):
    _fields_ = [
        ("sin_family", ctypes.c_ushort),
        ("sin_port", ctypes.c_ushort),
        ("sin_addr", ctypes.c_ubyte * 4),
        ("sin_zero", ctypes.c_char * 8),
    ]


class _SockaddrIn6(ctypes.Structure):
    _fields_ = [
        ("sin6_family", ctypes.c_ushort),
        ("sin6_port", ctypes.c_ushort),
        ("sin6_flowinfo", ctypes.c_uint32),
        ("sin6_addr", ctypes.c_ubyte * 16),
        ("sin6_scope_id", ctypes.c_uint32),
    ]


class _Ifaddrs(ctypes.Structure):
    pass


_Ifaddrs._fields_ = [
    ("ifa_next", ctypes.POINTER(_Ifaddrs)),
    ("ifa_name", ctypes.c_char_p),
    ("ifa_flags", ctypes.c_uint),
    ("ifa_addr", ctypes.POINTER(_Sockaddr)),
    ("ifa_netmask", ctypes.POINTER(_Sockaddr)),
    ("ifa_ifu", ctypes.c_void_p),
    ("ifa_data", ctypes.c_void_p),
]

_libc: ctypes.CDLL | None | bool = None


def _linux_libc() -> ctypes.CDLL | None:
    global _libc
    if _libc is None:
        if sys.platform != "linux":
            _libc = False
        else:
            try:
                lib = ctypes.CDLL(
                    ctypes.util.find_library("c") or "libc.so.6", use_errno=True
                )
                lib.getifaddrs.argtypes = [ctypes.POINTER(ctypes.POINTER(_Ifaddrs))]
                lib.getifaddrs.restype = ctypes.c_int
                lib.freeifaddrs.argtypes = [ctypes.POINTER(_Ifaddrs)]
                lib.freeifaddrs.restype = None
                _libc = lib
            except (OSError, AttributeError):
                _libc = False
    return _libc if isinstance(_libc, ctypes.CDLL) else None


def _linux_host_addresses() -> (
    set[ipaddress.IPv4Address | ipaddress.IPv6Address] | None
):
    lib = _linux_libc()
    if lib is None:
        return None
    head = ctypes.POINTER(_Ifaddrs)()
    if lib.getifaddrs(ctypes.byref(head)) != 0:
        return None
    addresses: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    try:
        node = head
        while node:
            sa = node.contents.ifa_addr
            if sa:
                family = sa.contents.sa_family
                if family == socket.AF_INET:
                    raw = ctypes.cast(sa, ctypes.POINTER(_SockaddrIn)).contents.sin_addr
                    addresses.add(ipaddress.IPv4Address(bytes(raw)))
                elif family == socket.AF_INET6:
                    raw = ctypes.cast(
                        sa, ctypes.POINTER(_SockaddrIn6)
                    ).contents.sin6_addr
                    addresses.add(ipaddress.IPv6Address(bytes(raw)))
            node = node.contents.ifa_next
    finally:
        lib.freeifaddrs(head)
    return addresses


def _off_host(value: str) -> bool:
    if (local := _linux_host_addresses()) is not None:
        try:
            return ipaddress.ip_address(value) not in local
        except ValueError:
            return False
    family = socket.AF_INET6 if ":" in value else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as check:
            check.bind((value, 0))
    except OSError as exc:
        return exc.errno == errno.EADDRNOTAVAIL
    return False


_PUBLIC_DNS_TTL = 30.0
_PUBLIC_DNS_MAX = 256
_public_dns_cache: WeakKeyDictionary[
    asyncio.AbstractEventLoop,
    OrderedDict[tuple[str, int], tuple[tuple[str, ...], float]],
] = WeakKeyDictionary()
_public_dns_pending: WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[tuple[str, int], asyncio.Task[tuple[str, ...]]]
] = WeakKeyDictionary()


# Benchmark ranges used by dual-stack Fake-IP DNS. Never connect to them.
_PROXY_RANGES = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("2001:2::/48"),
)


class ProxyMapping(Fault):
    """A DNS placeholder, never a dialable address or a public cache entry."""

    def __init__(self):
        super().__init__("ENDPOINT_NOT_PUBLIC", 422)


def proxy_mapping(addresses: list[str]) -> bool:
    return bool(addresses) and all(
        any(ip in block for block in _PROXY_RANGES)
        for ip in map(ipaddress.ip_address, addresses)
    )


async def _raw_resolve(host: str, port: int) -> list[str]:
    try:
        answers = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
        addresses = list(
            dict.fromkeys(str(ipaddress.ip_address(item[4][0])) for item in answers)
        )
        require(addresses, "ENDPOINT_DNS_FAILED", 422)
        if proxy_mapping(addresses):
            raise ProxyMapping
        return addresses
    except (OSError, ValueError):
        raise Fault("ENDPOINT_DNS_FAILED", 422) from None


async def _resolve(host: str, port: int) -> list[str]:
    try:
        async with asyncio.timeout(clock.CONNECT if clock.current() else 5):
            return await _raw_resolve(host, port)
    except TimeoutError:
        raise Fault(
            "NETWORK_TIMEOUT" if clock.current() else "ENDPOINT_DNS_FAILED",
            503 if clock.current() else 422,
        ) from None


async def resolve_public(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    key = (host.lower(), port)
    cache = _public_dns_cache.setdefault(loop, OrderedDict())
    pending = _public_dns_pending.setdefault(loop, {})
    now = time.monotonic()
    entry = cache.get(key)
    if entry is not None:
        ips, expires = entry
        if now < expires and all(foreign_address(ip) for ip in ips):
            cache.move_to_end(key)
            return list(ips)
        cache.pop(key, None)

    task = pending.get(key)
    if task is None:

        async def fetch() -> tuple[str, ...]:
            async with asyncio.timeout(clock.CONNECT):
                addresses = await _raw_resolve(host, port)
            require(
                all(foreign_address(ip) for ip in addresses),
                "ENDPOINT_NOT_PUBLIC",
                422,
            )
            ips = tuple(addresses)
            cache[key] = (ips, time.monotonic() + _PUBLIC_DNS_TTL)
            cache.move_to_end(key)
            while len(cache) > _PUBLIC_DNS_MAX:
                cache.popitem(last=False)
            return ips

        task = asyncio.create_task(fetch(), context=Context())
        pending[key] = task

        def cleanup(done):
            if pending.get(key) is task:
                pending.pop(key, None)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(cleanup, context=Context())

    try:
        async with asyncio.timeout(clock.CONNECT if clock.current() else 5):
            ips = await asyncio.shield(task)
    except TimeoutError:
        raise Fault(
            "NETWORK_TIMEOUT" if clock.current() else "ENDPOINT_DNS_FAILED",
            503 if clock.current() else 422,
        ) from None
    require(all(foreign_address(ip) for ip in ips), "ENDPOINT_NOT_PUBLIC", 422)
    return list(ips)


_INTRANET = tuple(
    ipaddress.ip_network(cidr)
    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


async def intranet_target(host: str, port: int) -> tuple[str, str] | None:
    """Only local imports can pin RFC 1918 answers. Never dial a public alternative."""
    private = []
    try:
        addresses = await _resolve(host, port)
    except ProxyMapping:
        # A virtual answer cannot establish a private network grant.
        await _mapped_target(host, port)
        return None
    for value in addresses:
        ip = ipaddress.ip_address(value)
        if any(ip in network for network in _INTRANET):
            require(_off_host(value), "ENDPOINT_NOT_PUBLIC", 422)
            private.append(value)
        else:
            require(foreign_address(value), "ENDPOINT_NOT_PUBLIC", 422)
    if not private:
        return None
    pin = hashlib.sha256(",".join(sorted(private)).encode()).hexdigest()
    return private[0], pin


def endpoint_url(raw: str) -> str:
    try:
        if not re.fullmatch(
            r"https://[A-Za-z0-9.-]+(?::[1-9][0-9]{0,4})?(?:/[a-zA-Z0-9._~-]+)*/?", raw
        ):
            raise ValueError
        value = urlsplit(raw)
        host = value.hostname or ""
        PublicDomains(domains=[host])
        if host.endswith((".local", ".lan", ".internal", ".home.arpa")) or any(
            part in (".", "..") for part in value.path.split("/")
        ):
            raise ValueError
        port = value.port or 443
        return (
            "https://"
            + host
            + (f":{port}" if port != 443 else "")
            + value.path.rstrip("/")
        )
    except ValueError:
        raise Fault("VALIDATION_ERROR", 422) from None


async def _mapped_target(host: str, port: int):
    from isolation import proxy, proxy_dns

    try:
        await proxy_dns.mapped(
            host, port, proxy.select(host, port), lambda: None, fresh=True
        )
    except (proxy.ProxyError, TimeoutError):
        raise Fault("ENDPOINT_DNS_FAILED", 422) from None


async def approved_url(raw: str) -> str:
    base = endpoint_url(raw)
    value = urlsplit(base)
    host, port = value.hostname or "", value.port or 443
    if cache := _public_dns_cache.get(asyncio.get_running_loop()):
        cache.pop((host.lower(), port), None)
    try:
        await resolve_public(host, port)
    except ProxyMapping:
        await _mapped_target(host, port)
    return base


@asynccontextmanager
async def barrier(
    auth: Identity, req: Request, match: str | None, enabling: bool, ordinary=False
):
    """Retire direct children outside the system transaction, then recheck."""
    async with auth.change_gate:
        row = check_version(auth, match)
        if enabling and ordinary:
            require(row["sandbox_mode"] == "auto", "SANDBOX_REQUIRED")
        auth.direct_blocked = enabling
        try:
            if enabling and auth.retire_direct:
                await auth.retire_direct()
            async with auth.write(req.scope) as (db, now):
                row = check_version(auth, match)
                yield db, now, row
        finally:
            auth.direct_blocked = False


def close_ordinary(db, now: float):
    db.execute(
        """UPDATE web_sessions SET revoked_at=?,revoke_reason='access'
        WHERE revoked_at IS NULL AND user_id IN (SELECT id FROM users WHERE role='user' AND is_demo=0)""",
        (now,),
    )
    db.execute(
        "UPDATE invitations SET revoked_at=? WHERE used_at IS NULL AND revoked_at IS NULL",
        (now,),
    )
    db.execute("""UPDATE users SET revision=revision+1 WHERE id IN
               (SELECT user_id FROM recovery_codes WHERE used_at IS NULL AND revoked_at IS NULL)""")
    db.execute(
        "UPDATE recovery_codes SET revoked_at=? WHERE used_at IS NULL AND revoked_at IS NULL",
        (now,),
    )
    db.execute("UPDATE system_policy SET access_epoch=access_epoch+1 WHERE id=1")


def register(router: APIRouter, auth: Identity) -> None:

    @router.get("/admin/policy", response_model=dto.Policy)
    async def read_policy():
        return snapshot(auth)

    @router.patch("/admin/policy", response_model=dto.Policy)
    async def update(req: Request, body: dto.ChangePolicy, match: Match = None):
        enable = body.user_access_enabled
        change = None
        async with barrier(auth, req, match, enable is True, ordinary=True) as (
            db,
            now,
            old,
        ):
            if enable is not None:
                require(not enable or old["sandbox_mode"] == "auto", "SANDBOX_REQUIRED")
                if not enable and old["user_access_enabled"]:
                    close_ordinary(db, now)
                    change = Revocation("access", ordinary=True, cancel_work=True)
                db.execute(
                    """UPDATE system_policy SET user_access_enabled=?,ever_multi_user=max(ever_multi_user,?),
                             revision=revision+1 WHERE id=1""",
                    (enable, enable),
                )
                event = "policy.open" if enable else "policy.close"
            else:
                require(
                    body.sandbox_mode != "off" or not old["user_access_enabled"],
                    "USER_ACCESS_OPEN",
                )
                require(
                    body.sandbox_mode != "off" or not old["demo_enabled"],
                    "DEMO_ACCESS_OPEN",
                )
                db.execute(
                    "UPDATE system_policy SET sandbox_mode=?,revision=revision+1 WHERE id=1",
                    (body.sandbox_mode,),
                )
                event = "sandbox." + str(body.sandbox_mode)
                if body.sandbox_mode != old["sandbox_mode"]:
                    change = Revocation("sandbox", cancel_work=True)
            audit(db, req.scope, now, event)
        if change:
            auth.on_revoke(change)
        return snapshot(auth)

    @router.patch("/admin/harnesses/{harness_id}", response_model=dto.Policy)
    async def harness(
        req: Request, harness_id: str, body: dto.Activation, match: Match = None
    ):
        require(
            harness_id in BUILTINS.ids
            or harness_id == "fake"
            and auth.cfg.provider == "fake",
            "NOT_FOUND",
            404,
        )
        ready = None
        if body.enabled and harness_id != "fake" and auth.prepare_enable:
            check_version(auth, match)
            if auth.db.execute(
                "SELECT 1 FROM harness_policy WHERE harness_id=? AND enabled=0",
                (harness_id,),
            ).fetchone():
                ready = await auth.prepare_enable(harness_id)
        with ExitStack() as rollback:
            async with auth.write(req.scope) as (db, now):
                row = check_version(auth, match)
                current = db.execute(
                    "SELECT enabled FROM harness_policy WHERE harness_id=?",
                    (harness_id,),
                ).fetchone()
                if current is None or (
                    harness_id == "fake" and auth.cfg.provider != "fake"
                ):
                    raise Fault("NOT_FOUND", 404)
                if bool(current["enabled"]) == body.enabled:
                    return snapshot(auth)
                if body.enabled:
                    require(
                        auth.can_enable("fake")
                        if harness_id == "fake"
                        else ready is not None and ready(),
                        "SERVICE_UNAVAILABLE",
                        503,
                    )
                    enable_for_admin(auth, req, db, now, harness_id, rollback)
                db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
                db.execute(
                    "UPDATE harness_policy SET enabled=?,revision=? WHERE harness_id=?",
                    (body.enabled, row["revision"] + 1, harness_id),
                )
                db.execute(
                    "UPDATE harness_auto SET stopped=?,notice=0,personal_revision=NULL,failure=NULL WHERE harness_id=?",
                    (not body.enabled, harness_id),
                )
                if not body.enabled:
                    db.execute("DELETE FROM hq_holds WHERE harness_id=?", (harness_id,))
                audit(
                    db,
                    req.scope,
                    now,
                    "harness.enable" if body.enabled else "harness.disable",
                    target=harness_id,
                )
            rollback.pop_all()
        auth.on_revoke(
            Revocation("harness", harness_id=harness_id, cancel_work=not body.enabled)
        )
        return snapshot(auth)

    @router.get("/admin/network", response_model=dto.Network)
    async def read_network():
        return network(auth)

    @router.patch("/admin/network", response_model=dto.Network)
    async def update_network(
        req: Request, body: dto.NetworkSwitch, match: Match = None
    ):
        enabled = body.public_access_enabled
        async with barrier(auth, req, match, enabled) as (db, now, _):
            require(not enabled or (auth.domains and auth.tunnel), "STATE_CONFLICT")
            db.execute(
                "UPDATE system_policy SET revision=revision+1,public_access_enabled=?,domains_digest=? WHERE id=1",
                (enabled, domain_digest(auth.domain_list)),
            )
            if not enabled:
                db.execute(
                    "UPDATE web_sessions SET revoked_at=?,revoke_reason='network' WHERE entry='public' AND revoked_at IS NULL",
                    (now,),
                )
            audit(db, req.scope, now, "network.open" if enabled else "network.close")
        if not enabled:
            auth.public_generation = {h: token() for h in auth.domains}
            auth.on_revoke(
                Revocation(
                    "network", sites=frozenset("https://" + h for h in auth.domains)
                )
            )
        return network(auth)

    @router.get("/settings/public-domains", response_model=PublicDomains)
    async def domains():
        return {"domains": list(auth.domain_list)}

    @router.put("/settings/public-domains", response_model=PublicDomains)
    async def update_domains(req: Request, body: UpdatePublicDomains):
        updated = PublicDomains(domains=body.domains)
        async with auth.change_gate:
            require(body.previous == list(auth.domain_list), "PUBLIC_DOMAINS_CHANGED")
            removed = auth.domains.difference(updated.domains)
            sites = frozenset("https://" + h for h in removed)
            auth.pending_hosts.update(removed)
            try:
                async with auth.write(req.scope) as (db, now):
                    if not updated.domains:
                        db.execute(
                            "UPDATE system_policy SET public_access_enabled=0,revision=revision+1 WHERE id=1"
                        )
                    for site in sites:
                        db.execute(
                            """UPDATE web_sessions SET revoked_at=?,revoke_reason='domain'
                            WHERE entry='public' AND site=? AND revoked_at IS NULL""",
                            (now, site),
                        )
                    audit(db, req.scope, now, "domains.prepare")
                if sites:
                    auth.on_revoke(Revocation("domain", sites=sites))
                async with auth.write(req.scope) as (db, now):
                    db.execute(
                        "UPDATE system_policy SET domains_digest=? WHERE id=1",
                        (domain_digest(updated.domains),),
                    )
                    audit(db, req.scope, now, "domains.update")
                    updated.save(auth.domains_path)
                auth.domain_list = tuple(updated.domains)
                auth.domains = frozenset(updated.domains)
                auth.public_generation = {
                    h: auth.public_generation.get(h) or token() for h in auth.domains
                }
            finally:
                auth.pending_hosts.difference_update(removed)
        return updated

    @router.get("/admin/endpoints", response_model=dto.ManagedEndpoints)
    async def read_endpoints():
        return endpoints(auth)

    @router.get("/connection/endpoints", response_model=dto.Endpoints)
    async def choices():
        return {"items": endpoints(auth)["items"]}

    @router.post(
        "/admin/endpoints", response_model=dto.ManagedEndpoints, status_code=201
    )
    async def add_endpoint(req: Request, body: dto.EndpointInput, match: Match = None):
        check_version(auth, match)
        base = await approved_url(body.base_url)
        identifier = uid()
        async with auth.write(req.scope) as (db, now):
            row = check_version(auth, match)
            require(
                urlsplit(base).hostname not in auth.domains, "ENDPOINT_NOT_PUBLIC", 422
            )
            # Reapproval uses a new ID. A retired connection cannot silently revive.
            existing = db.execute(
                "SELECT enabled FROM allowed_endpoints WHERE harness_id=? AND base_url=?",
                (body.harness_id, base),
            ).fetchone()
            require(not existing or not existing["enabled"], "STATE_CONFLICT")
            db.execute(
                """INSERT INTO allowed_endpoints(endpoint_id,harness_id,base_url,enabled,revision) VALUES(?,?,?,1,?)
                ON CONFLICT(harness_id,base_url) DO UPDATE SET endpoint_id=excluded.endpoint_id,enabled=1,revision=excluded.revision""",
                (identifier, body.harness_id, base, row["revision"] + 1),
            )
            db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
            audit(db, req.scope, now, "endpoint.approve", target=identifier)
        return endpoints(auth)

    @router.delete("/admin/endpoints/{id}", response_model=dto.ManagedEndpoints)
    async def remove_endpoint(req: Request, id: str, match: Match = None):
        async with auth.write(req.scope) as (db, now):
            row = check_version(auth, match)
            changed = db.execute(
                "UPDATE allowed_endpoints SET enabled=0,revision=? WHERE enabled=1 AND endpoint_id=?",
                (row["revision"] + 1, id),
            )
            require(changed.rowcount == 1, "NOT_FOUND", 404)
            db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
            audit(db, req.scope, now, "endpoint.revoke", target=id)
        auth.on_revoke(Revocation("endpoint", endpoint_id=id, cancel_work=True))
        return endpoints(auth)

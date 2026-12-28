"""Authenticated A and AAAA lookups for subscription origins and proxy Fake-IP."""

from __future__ import annotations

import asyncio
import ipaddress
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from weakref import WeakKeyDictionary

from db import Fault
from harness_plugins import activity as clock
from identity import policy
from personal_credentials.safe import decode

from . import proxy

RESOLVER = "cloudflare-dns.com"
ADDRESS = "1.1.1.1"


# Cache only DNS answers, never credentials, HTTP results or untrusted mappings.
_mappings = WeakKeyDictionary()


async def mapped(host, port, relay, check, *, fresh=False) -> str:
    """Resolve a uniform proxy placeholder through the selected relay only."""
    pin = await mapped_pin(host, port, relay, check, fresh=fresh)
    return pin.address


def _key(host, port, relay):
    return host, port, relay.host, relay.port, relay.secure


async def mapped_pin(
    host, port, relay, check, *, fresh=False, retry_probe=False
) -> Pin:
    from . import egress

    if (
        not relay
        or not egress.valid_host(host)
        or host.endswith((".localhost", ".local", ".lan", ".internal", ".home.arpa"))
        or host == RESOLVER
        or proxy.select(host, port) != relay
    ):
        raise Fault("ENDPOINT_NOT_PUBLIC", 422)
    check()
    if proxy.select(RESOLVER, 443) != relay:
        raise ResolutionError
    cache = _mappings.setdefault(asyncio.get_running_loop(), OrderedDict())
    key = _key(host, port, relay)
    pin = cache.pop(key, None)
    if (
        pin
        and not fresh
        and not relay.authorization
        and time.monotonic() < pin.expires
        and policy.foreign_address(pin.address)
    ):
        cache[key] = pin
        return pin
    tls = egress.client_tls()

    async def query(kind):
        if retry_probe:
            return await egress.probe_dns(host, port, kind, relay, tls, check)
        return await egress.dns_query(host, kind, relay, tls, check)

    pin = await Resolver(host, prefer_encrypted=True).primary(relay, query, check)
    if not relay.authorization:
        cache[key] = pin
        if len(cache) > 256:
            cache.popitem(last=False)
    return pin


async def connect_mapped(host, port, relay, pin: Pin, dial, check):
    """Retry only the origin TLS handshake, before the caller owns a stream."""
    cache = _mappings.get(asyncio.get_running_loop(), {})
    key = _key(host, port, relay)
    try:
        return await dial(pin.address)
    except proxy.OriginHandshakeError:
        if cache.get(key) is pin:
            cache.pop(key)
        check()
        if (
            not pin.alternate
            or time.monotonic() >= pin.expires
            or proxy.select(host, port) != relay
            or proxy.select(RESOLVER, 443) != relay
            or not policy.foreign_address(pin.alternate)
        ):
            raise
        result = await dial(pin.alternate)
        if not relay.authorization and len(cache) < 256:
            cache.setdefault(key, replace(pin, address=pin.alternate, alternate=None))
        return result


class ResolutionError(proxy.ProxyError):
    """No fully validated DNS result. Never include a name or address in errors."""


def answers(raw: bytes, host: str, kind: int) -> tuple[list[str], int]:
    """Accept only the requested RRset and its in-response alias chain."""
    data = decode(raw)
    (question,) = data["Question"]
    if (
        data["Status"] != 0
        or data["TC"] is not False
        or question["name"].removesuffix(".") != host
        or question["type"] != kind
    ):
        raise proxy.ProxyError
    ttl = 60
    ips = []
    owner = host
    records = data.get("Answer", [])
    if not isinstance(records, list):
        raise proxy.ProxyError
    for record in records:
        if (
            record["name"].removesuffix(".") != owner
            or not isinstance(record["data"], str)
            or type(record["TTL"]) is not int
            or record["TTL"] < 0
        ):
            raise proxy.ProxyError
        ttl = min(ttl, record["TTL"])
        if record["type"] == 5 and not ips:
            owner = record["data"].removesuffix(".")
            continue
        ip = ipaddress.ip_address(record["data"])
        if (
            record["type"] != kind
            or ip.version != (4 if kind == 1 else 6)
            or "%" in str(ip)
            or not policy.foreign_address(str(ip))
        ):
            raise proxy.ProxyError
        ips.append(str(ip))
    return ips, ttl


@dataclass(frozen=True, slots=True)
class Pin:
    original: str | None
    address: str
    expires: float
    alternate: str | None = None


class Resolver:
    """One short-lived, non-secret pin per explicitly registered DNS name."""

    def __init__(self, host: str, *, prefer_encrypted=False):
        self.host = host
        self.prefer_encrypted = prefer_encrypted
        self.pin: Pin | None = None
        self._pending: dict[tuple[int, proxy.Proxy, str | None], asyncio.Task[Pin]] = {}

    async def _resolve(self, original: str | None, query) -> Pin:
        start = time.monotonic()
        async with asyncio.TaskGroup() as group:
            a = group.create_task(query(1))
            aaaa = group.create_task(query(28))
        v4, ttl4 = answers(a.result(), self.host, 1)
        v6, ttl6 = answers(aaaa.result(), self.host, 28)
        candidates = list(dict.fromkeys(ip for ip in v4 + v6 if ip != original))
        if not candidates:
            raise proxy.ProxyError
        return Pin(
            original,
            candidates[0],
            start + min(ttl4, ttl6),
            candidates[1] if len(candidates) > 1 else None,
        )

    async def _lookup(self, scope, relay, original, query):
        if scope is None:
            return await self._resolve(original, query)
        # Only concurrent reads on this exact, live Operation can join. The
        # owner drains the DNS task. A departing waiter cannot cancel it.
        key = (id(scope), relay, original)
        if pending := self._pending.get(key):
            return await asyncio.shield(pending)
        pending = asyncio.create_task(self._resolve(original, query))
        self._pending[key] = pending
        try:
            return await pending
        finally:
            del self._pending[key]

    async def primary(self, relay, query, check, *, scope=None) -> Pin:
        """One validated DNS authority. Never substitute a direct route."""
        if (
            not self.prefer_encrypted
            or proxy.select(RESOLVER, 443) != relay
            or not policy.foreign_address(ADDRESS)
        ):
            raise ResolutionError
        check()
        try:
            async with asyncio.timeout(clock.CONNECT):
                resolved = await self._lookup(scope, relay, None, query)
        except (Fault, TimeoutError):
            raise
        except Exception as exc:  # noqa: BLE001 - never expose the upstream result
            check()
            # TaskGroup wraps interrupted A/AAAA requests. Keep these distinct
            # from malformed records, policy failures and proxy rejection.
            if isinstance(exc, ExceptionGroup) and all(
                isinstance(error, proxy.CatalogInterrupted) for error in exc.exceptions
            ):
                raise proxy.CatalogInterrupted from None
            raise ResolutionError from None
        check()
        if not policy.foreign_address(resolved.address):
            raise ResolutionError
        return resolved

    async def connect(
        self,
        relay: proxy.Proxy,
        original: str | None,
        dial,
        query,
        check,
        *,
        scope=None,
    ):
        try:
            if original is None:
                pin = await self.primary(relay, query, check, scope=scope)
                return await dial(pin.address)
            same_proxy = proxy.select(RESOLVER, 443) == relay
            pin = self.pin
            if (
                pin
                and pin.original == original
                and time.monotonic() < pin.expires
                and same_proxy
                and policy.foreign_address(pin.address)
            ):
                try:
                    return await dial(pin.address)
                except proxy.OriginHandshakeError:
                    self.pin = None
                    raise
            try:
                return await dial(original)
            except proxy.OriginHandshakeError:
                if not same_proxy or not policy.foreign_address(ADDRESS):
                    raise

            # No proxy refusal, outer TLS error or application response reaches here.
            check()
            async with asyncio.timeout(clock.CONNECT):
                alternate = await self._lookup(scope, relay, original, query)
            check()
            if not policy.foreign_address(alternate.address):
                raise proxy.ProxyError
            result = await dial(alternate.address)
            self.pin = alternate
            return result
        except TimeoutError:
            if clock.current():
                raise Fault("NETWORK_TIMEOUT", 503) from None
            raise proxy.ProxyError from None
        except (Fault, proxy.ProxyError):
            raise
        except Exception:  # noqa: BLE001 - never expose resolver or transport details
            check()
            raise proxy.ProxyError from None

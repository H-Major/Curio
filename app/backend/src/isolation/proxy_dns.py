"""Authenticated A and AAAA lookups for fixed subscription origins."""

import asyncio
import ipaddress
import time
from dataclasses import dataclass

from db import Fault
from harness_plugins import activity as clock
from identity import policy
from personal_credentials.safe import decode

from . import proxy

RESOLVER = "cloudflare-dns.com"
ADDRESS = "1.1.1.1"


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
        for address in v4 + v6:
            if address != original:
                return Pin(original, address, start + min(ttl4, ttl6))
        raise proxy.ProxyError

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
            same_proxy = proxy.select(RESOLVER, 443) == relay
            if original is None:
                # Explicit primary source. Never rescue a rejected system
                # answer, nor fall back to another source after a refusal.
                if (
                    not self.prefer_encrypted
                    or not same_proxy
                    or not policy.foreign_address(ADDRESS)
                ):
                    raise ResolutionError
                check()
                try:
                    async with asyncio.timeout(clock.CONNECT):
                        resolved = await self._lookup(scope, relay, None, query)
                except (Fault, TimeoutError):
                    raise
                except Exception:  # noqa: BLE001 - includes malformed upstream DNS and TaskGroup failures
                    check()
                    raise ResolutionError from None
                check()
                if not policy.foreign_address(resolved.address):
                    raise ResolutionError
                return await dial(resolved.address)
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

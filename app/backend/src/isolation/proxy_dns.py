"""A second DNS view for fixed subscription origins with unusable public answers."""

import asyncio
import ipaddress
import time
from dataclasses import dataclass

from db import Fault
from identity import policy
from personal_credentials.safe import decode

from . import proxy

RESOLVER = "cloudflare-dns.com"
ADDRESS = "1.1.1.1"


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
    original: str
    address: str
    expires: float


class Resolver:
    """One short-lived, non-secret pin per explicitly registered DNS name."""

    def __init__(self, host: str):
        self.host = host
        self.pin: Pin | None = None

    async def _resolve(self, original: str, query) -> Pin:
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

    async def connect(self, relay: proxy.Proxy, original: str, dial, query, check):
        try:
            async with asyncio.timeout(12):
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
                alternate = await self._resolve(original, query)
                check()
                result = await dial(alternate.address)
                self.pin = alternate
                return result
        except (Fault, proxy.ProxyError):
            raise
        except Exception:  # noqa: BLE001 - never expose resolver or transport details
            check()
            raise proxy.ProxyError from None

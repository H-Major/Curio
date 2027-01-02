"""Host-only transport for already approved HTTPS requests.

The proxy receives a numeric CONNECT target. Only the inner TLS connection
sees the provider's HTTP request. The service selects the proxy for managed requests.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import re
import ssl
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from importlib import import_module
from typing import cast
from urllib.parse import unquote_to_bytes, urlsplit
from urllib.request import getproxies_environment

import h11

from db import Fault
from harness_plugins import activity as clock


class ProxyError(Exception):
    """A fixed failure without proxy configuration or response data."""


class TemporaryProxyError(ProxyError):
    """Interrupted transport before a provider request was sent."""


class OriginHandshakeError(ProxyError):
    """CONNECT succeeded, but TLS to the pinned origin failed before HTTP."""


class InterruptedHandshake(OriginHandshakeError, TemporaryProxyError):
    """Transport reset during TLS, distinct from a certificate rejection."""


class CatalogInterrupted(Fault):
    """A timed inspection exhausted its transport retries."""

    def __init__(self):
        super().__init__("CATALOG_TRANSPORT_INTERRUPTED", 503)


@dataclass(frozen=True, slots=True, repr=False)
class Proxy:
    host: str
    port: int
    secure: bool
    authorization: bytes | None


def _bypass(host: str, port: int, exclusions: str) -> bool:
    # The approved origin is always a DNS name. Never let its DNS answers
    # select a different route, even when an address matches a local subnet.
    for entry in exclusions.lower().split(","):
        name, sep, number = entry.strip().partition(":")
        if sep and number != str(port):
            continue
        if name == "*":
            return True
        if name.startswith("*."):
            if host.endswith(name[1:]):
                return True
            continue
        name = name.removeprefix(".")
        if name and (host == name or host.endswith("." + name)):
            return True
    return False


def _system_proxy(host: str, port: int) -> str | None:
    """Manual proxies only. No PAC execution, DNS probes or global changes."""
    if sys.platform == "darwin":
        return _macos_proxy(host)
    if sys.platform != "win32":
        return None
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            if not winreg.QueryValueEx(key, "ProxyEnable")[0]:
                return None
            setting = winreg.QueryValueEx(key, "ProxyServer")[0]
            try:
                bypass = winreg.QueryValueEx(key, "ProxyOverride")[0]
            except FileNotFoundError:
                bypass = ""
    except OSError:
        return None
    return _windows_target(host, port, setting, bypass)


def _macos_proxy(host: str) -> str | None:
    # CPython's SystemConfiguration bridge reads live settings. urllib's
    # bypass helper also resolves hostnames for IP rules, outside our DNS policy.
    system = import_module("_scproxy")
    settings = system._get_proxy_settings()
    if settings.get("exclude_simple") and "." not in host:
        return None
    for pattern in settings.get("exceptions") or ():
        if fnmatchcase(host.lower(), pattern.lower()):
            return None
    return system._get_proxies().get("https")


def inherit_system_https_proxy(env: dict[str, str], hosts: tuple[str, ...]):
    """Bridge the manual system HTTPS proxy to a native CLI's environment."""
    if any(name.lower() in {"https_proxy", "all_proxy"} for name in env):
        return
    routes = {host: _system_proxy(host, 443) for host in hosts}
    address = next((route for route in routes.values() if route), None)
    if address is None:
        return
    try:
        if _parse(address).authorization is not None:
            return
    except ProxyError:
        return
    if "://" not in address:
        address = "http://" + address
    excluded = env.get("NO_PROXY") or env.get("no_proxy", "")
    bypass = ",".join(
        filter(None, [excluded, *(host for host, route in routes.items() if not route)])
    )
    env.update(
        HTTPS_PROXY=address, https_proxy=address, NO_PROXY=bypass, no_proxy=bypass
    )


def _windows_target(host: str, port: int, setting: str, bypass: str) -> str | None:
    if not isinstance(setting, str) or not isinstance(bypass, str):
        return None
    for rule in bypass.lower().split(";"):
        rule = rule.strip()
        if rule == "<local>" and "." not in host:
            return None
        if rule and fnmatchcase(host.lower(), rule):
            return None
        if ":" in rule and fnmatchcase(f"{host.lower()}:{port}", rule):
            return None
    if "=" not in setting:
        return setting.strip()
    for entry in setting.split(";"):
        scheme, _, address = entry.partition("=")
        if scheme.strip().lower() == "https":
            return address.strip()
    return None


def select(host: str, port: int) -> Proxy | None:
    env = getproxies_environment()
    if _bypass(host, port, env.get("no", "")):
        return None
    raw = env.get("https") or env.get("all") or env.get("http")
    if not raw:
        raw = _system_proxy(host, port)
    if not raw:
        return None
    return _parse(raw)


def https_proxy_address(host: str, port: int) -> str | None:
    """Resolve a host HTTPS proxy for callers with their own HTTP transport."""
    env = getproxies_environment()
    if _bypass(host, port, env.get("no", "")):
        return None
    address = env.get("https") or env.get("all") or _system_proxy(host, port)
    if address and "://" not in address:
        return "http://" + address
    return address


def _parse(raw: str) -> Proxy:
    if not re.fullmatch(r"[!-~]{1,4096}", raw) or any(c in raw for c in "?#\\"):
        raise ProxyError
    try:
        url = urlsplit(raw if "://" in raw else "http://" + raw)
        name, number = url.hostname, url.port
    except ValueError:
        raise ProxyError from None
    if (
        url.scheme not in ("http", "https")
        or url.path not in ("", "/")
        or not name
        or not re.fullmatch(r"[a-z0-9.:-]{1,253}", name)
        or url.netloc.endswith(":")
        or number == 0
        or url.netloc.count("@") > 1
    ):
        raise ProxyError
    secure = url.scheme == "https"
    authorization = None
    if url.username is not None:
        user = unquote_to_bytes(url.username)
        pair = user + b":" + unquote_to_bytes(url.password or "")
        if not user or b":" in user or any(c < 32 or c == 127 for c in pair):
            raise ProxyError
        authorization = b"Basic " + base64.b64encode(pair)
    return Proxy(name, number or (443 if secure else 80), secure, authorization)


async def _connect(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    proxy: Proxy,
    target: str,
    limit: int,
):
    headers = [(b"Host", target.encode("ascii"))]
    if proxy.authorization is not None:
        if not proxy.secure:
            peer = writer.get_extra_info("peername")
            if not peer or not ipaddress.ip_address(peer[0]).is_loopback:
                raise ProxyError
        headers.append((b"Proxy-Authorization", proxy.authorization))
    conn = h11.Connection(h11.CLIENT, max_incomplete_event_size=limit)
    writer.write(
        conn.send(h11.Request(method="CONNECT", target=target, headers=headers)) or b""
    )
    writer.write(conn.send(h11.EndOfMessage()) or b"")
    await writer.drain()

    # Consume the entire buffered prefix. Plaintext beyond the CONNECT
    # response must never become part of the authenticated HTTP response.
    remaining = limit
    while True:
        data = await reader.read(remaining + 1)
        if not data and sys.platform == "darwin":
            raise TemporaryProxyError
        if not data or len(data) > remaining:
            raise ProxyError
        remaining -= len(data)
        conn.receive_data(data)
        event = conn.next_event()
        if event is h11.NEED_DATA:
            continue
        if (
            not isinstance(event, h11.Response)
            or event.status_code != 200
            or conn.trailing_data[0]
            or any(
                k == b"transfer-encoding" or (k == b"content-length" and v != b"0")
                for k, v in event.headers
            )
        ):
            raise ProxyError
        cast(asyncio.Transport, writer.transport).pause_reading()
        return


async def tunnel(
    proxy: Proxy,
    ip: str,
    port: int,
    hostname: str | None,
    tls: ssl.SSLContext,
    check: Callable[[], None],
    limit: int,
):
    address = ipaddress.ip_address(ip)
    target = f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}"
    writer = None
    try:
        async with asyncio.timeout(clock.CONNECT):
            reader, writer = await asyncio.open_connection(
                proxy.host,
                proxy.port,
                # Dual-stack proxy names (notably localhost) can have only
                # one listening family. Race TCP only, never a provider request.
                happy_eyeballs_delay=0.25,
                ssl=tls if proxy.secure else None,
                server_hostname=proxy.host if proxy.secure else None,
                ssl_handshake_timeout=clock.CONNECT if proxy.secure else None,
            )
        check()
        async with asyncio.timeout(clock.CONNECT):
            await _connect(reader, writer, proxy, target, limit)
        check()
        if hostname is None:
            # The isolated HTTPS client negotiates its own end-to-end TLS.
            cast(asyncio.Transport, writer.transport).resume_reading()
            return reader, writer
        async with asyncio.timeout(clock.CONNECT):
            try:
                await writer.start_tls(
                    tls, server_hostname=hostname, ssl_handshake_timeout=clock.CONNECT
                )
            except OSError as exc:
                if isinstance(exc, ConnectionError):
                    raise InterruptedHandshake from None
                raise OriginHandshakeError from None
            if not writer.get_extra_info("ssl_object"):
                raise ProxyError
            return reader, writer
    except BaseException as exc:
        if writer is not None:
            writer.transport.abort()
        if isinstance(exc, TimeoutError) and clock.current():
            raise Fault("NETWORK_TIMEOUT", 503) from None
        if isinstance(exc, (Fault, ProxyError)) or not isinstance(exc, Exception):
            raise
        if isinstance(exc, (ConnectionError, TimeoutError)):
            raise TemporaryProxyError from None
        raise ProxyError from None

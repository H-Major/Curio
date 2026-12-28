"""Per-process HTTP egress.

A private address inside a new network namespace never doubles as the upstream.
The adapter chooses an exact service and rebuilds the request for each operation.
Only the parent can perform DNS, establish TLS, or inject an upstream API key.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import ssl
import zlib
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import certifi
import h11
import httpx
import zstandard
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from db import Fault, require
from harness_plugins import activity as clock
from identity import policy
from personal_credentials.models import NativeConnection

from . import proxy, proxy_dns
from .platforms.contract import Binding, Image, Platform
from .stream_progress import StreamProgress

BLOCK = "PERMISSION_DENIED"
NATIVE_LAN = tuple(
    ipaddress.ip_network(cidr)
    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)
LIMIT = 16 * 1024**2
HEAD = 32 * 1024
ORIGIN = re.compile(r"https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?")
PATH = re.compile(r"(?:/[a-zA-Z0-9_.~:@-]+)*/?")
HEADER = re.compile(r"[a-zA-Z][a-zA-Z0-9-]{0,63}")
FORBIDDEN = {
    "connection",
    "proxy-connection",
    "host",
    "transfer-encoding",
    "content-length",
    "proxy-authenticate",
    "proxy-authorization",
    "upgrade",
    "cookie",
    "set-cookie",
    "expect",
    "trailer",
    "te",
    "forwarded",
    "via",
    "origin",
    "referer",
    "accept-encoding",
    "content-encoding",
    "keep-alive",
}


@dataclass(frozen=True, slots=True, repr=False)
class Request:
    method: str
    path: str
    query: str
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True, slots=True, repr=False)
class Forward:
    path: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    transform: Callable[[int, bytes], bytes] | None = None
    generation: bool = False
    delivered: Callable[[], None] | None = None
    receipt: Callable[[dict], bool] | None = None
    # True marks a terminal event for this exchange only.
    on_event: Callable[[dict], bool | None] | None = None
    on_error: Callable[[int, bytes], None] | None = None


@dataclass(frozen=True, slots=True, repr=False)
class Local:
    status: int
    body: bytes
    content_type: str = "application/json"


@dataclass(frozen=True, slots=True, repr=False)
class Service:
    upstream: str
    check: Callable[[Request], Forward | Local | Awaitable[Forward | Local]]
    search: bool = False
    resolver: proxy_dns.Resolver | None = None


def allow(ok):
    require(ok, BLOCK, 403)


def generation_failure(status: int) -> str | None:
    """Only an authorized model request can supply a provider status."""
    if 200 <= status < 300:
        return None
    if status in (408, 504):
        return "NETWORK_TIMEOUT"
    if 400 <= status < 500:
        return {
            401: "LOGIN_REQUIRED",
            402: "PROVIDER_BALANCE",
            403: "PROVIDER_ACCESS_DENIED",
            413: "PAYLOAD_TOO_LARGE",
            429: "PROVIDER_LIMIT",
        }.get(status, "PROVIDER_REQUEST_REJECTED")
    return "PROVIDER_UNAVAILABLE"


def transport_failure(exc: Exception, *, generation: bool, before_response: bool):
    """Map transport failures without retaining addresses or exception text."""
    if isinstance(exc, TimeoutError):
        return "NETWORK_TIMEOUT"
    if isinstance(exc, Fault) and exc.code in {
        "TOOL_AUTH_TIMEOUT",
        "NETWORK_TIMEOUT",
        "RUN_IDLE_TIMEOUT",
        "EXECUTION_RESOURCE_LIMIT",
    }:
        return exc.code
    if not generation:
        return None
    if isinstance(exc, proxy_dns.ResolutionError):
        return "ENDPOINT_DNS_FAILED"
    if isinstance(exc, proxy.ProxyError):
        return "PROXY_UNAVAILABLE"
    if isinstance(exc, Fault) and exc.code in {
        "ENDPOINT_DNS_FAILED",
        "ENDPOINT_NOT_PUBLIC",
        "INTRANET_PROXY",
        "INTRANET_CHANGED",
    }:
        return exc.code
    # A CLI can close its local pipe after consuming the terminal frame.
    if before_response and isinstance(exc, (OSError, h11.RemoteProtocolError)):
        return "PROVIDER_UNAVAILABLE"
    return None


def path_and_query(value):
    path, _, query = value.partition("?")
    allow(
        path.startswith("/")
        and PATH.fullmatch(path)
        and not any(part in (".", "..") for part in path.split("/"))
        and all(32 < ord(c) < 127 and c not in "#\\" for c in query)
        and len(value) <= 8192
    )
    return path, query


def destination(ctx, service: Service):
    address = urlsplit(service.upstream)
    base = address.path
    if (
        isinstance(ctx.profile, NativeConnection)
        and ctx.profile.endpoint_id
        and not service.search
    ):
        allow(
            service.upstream == ctx.profile.base_url
            and address.scheme in ("http", "https")
            and address.hostname
            and address.hostname not in ctx.denied_hosts()
            and address.hostname != "metadata.google.internal"
            and PATH.fullmatch(base)
            and not any(part in (".", "..") for part in base.split("/"))
        )
        return address
    allow(
        address.hostname
        and valid_host(address.hostname)
        and ORIGIN.fullmatch("https://" + address.netloc)
        and service.upstream == "https://" + address.netloc + base
        and PATH.fullmatch(base)
        and not any(part in (".", "..") for part in base.split("/"))
        and address.hostname not in ctx.denied_hosts()
    )
    if service.search:
        allow(service.upstream in {"https://mcp.exa.ai", "https://api.exa.ai"})
    elif ctx.profile.endpoint_id:
        allow(ctx.profile.base_url == service.upstream)
    return address


def upstream_headers(values, host):
    headers = {"host": host, "connection": "close", "accept-encoding": "identity"}
    for name, value in values.items():
        name = name.lower()
        allow(
            HEADER.fullmatch(name)
            and name not in FORBIDDEN
            and name not in headers
            and not name.startswith(
                (
                    "x-forwarded-",
                    "proxy-",
                    "sec-",
                    "x-original-",
                    "x-rewrite-",
                    "x-http-method",
                )
            )
            and all(32 <= ord(c) < 127 for c in value)
        )
        headers[name] = value
    allow(sum(len(k) + len(v) + 4 for k, v in headers.items()) <= HEAD)
    return headers


async def next_event(conn, stream):
    while True:
        event = conn.next_event()
        if event is not h11.NEED_DATA:
            return event
        conn.receive_data(await stream.read(16384))


class Content(httpx.AsyncByteStream):
    def __init__(self, conn, reader):
        self.conn, self.reader = conn, reader

    async def __aiter__(self):
        received = 0
        while True:
            event = await next_event(self.conn, self.reader)
            if isinstance(event, h11.EndOfMessage):
                return
            if not isinstance(event, h11.Data):
                raise TypeError
            received += len(event.data)
            allow(received <= LIMIT * 2)
            yield bytes(event.data)


def client_tls():
    # Both TLS layers use bundled roots, never an environment CA override.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cafile=certifi.where())
    tls.set_alpn_protocols(["http/1.1"])
    return tls


async def dns_query(name, kind, relay, tls, check):
    """Only a hostname and record type leave the host, never provider headers."""
    check()
    streams = await proxy.tunnel(
        relay, proxy_dns.ADDRESS, 443, proxy_dns.RESOLVER, tls, check, HEAD
    )
    path = f"/dns-query?name={name}&type={kind}"
    headers = upstream_headers({"accept": "application/dns-json"}, proxy_dns.RESOLVER)
    async with _request(*streams, check, "GET", path, headers, b"") as response:
        if response.status_code in {502, 503, 504}:
            raise proxy.TemporaryProxyError
        if response.status_code != 200:
            raise proxy.ProxyError
        return await bounded(response, 16384)


async def probe_dns(name, port, kind, relay, tls, check):
    return await _probe_transport(
        lambda: dns_query(name, kind, relay, tls, check),
        check,
        name,
        port,
        relay,
        dns=True,
    )


async def _probe_transport(call, check, name, port, relay, *, dns=False, mapped=False):
    """Retry before provider HTTP, still inside the caller's inspection timer."""
    delays = (0.3, 0.8) if dns else (0.3,)
    for delay in delays:
        try:
            return await call()
        except proxy.InterruptedHandshake:
            if mapped:
                raise
        except (proxy.TemporaryProxyError, ConnectionError, TimeoutError):
            pass
        await asyncio.sleep(delay)
        check()
        if proxy.select(name, port) != relay or (
            dns and proxy.select(proxy_dns.RESOLVER, 443) != relay
        ):
            raise proxy.ProxyError from None
    try:
        return await call()
    except proxy.InterruptedHandshake:
        if mapped:
            raise
        raise proxy.CatalogInterrupted from None
    except (proxy.TemporaryProxyError, ConnectionError, TimeoutError):
        raise proxy.CatalogInterrupted from None


async def prepare_mapped_dns(ctx, service: Service):
    """Resolve a fixed service before starting a CLI with a short HTTP deadline."""
    ctx.authorize()
    address = destination(ctx, service)
    host = address.hostname
    assert host
    port = address.port or 443
    relay = proxy.select(host, port)
    # Only anonymous proxy routes can reuse the verified address cache.
    if not relay or relay.authorization:
        return

    def check():
        ctx.authorize()
        destination(ctx, service)
        allow(proxy_dns.RESOLVER not in ctx.denied_hosts())

    if timing := getattr(ctx, "timing", None):
        timing.contact()
    try:
        await policy.resolve_public(host, port)
    except policy.ProxyMapping:
        await proxy_dns.mapped_pin(host, port, relay, check, retry_probe=True)
    ctx.authorize()


@asynccontextmanager
async def exchange(ctx, service: Service, method: str, msg: Forward):
    """One connection to a validated IP. TLS unless explicitly native HTTP. No redirects."""
    if timing := getattr(ctx, "timing", None):
        timing.contact()
    ctx.authorize()
    address = destination(ctx, service)
    name = address.hostname
    assert name
    port = address.port or (443 if address.scheme == "https" else 80)
    headers = upstream_headers(msg.headers, address.netloc)
    path_and_query(msg.path)
    allow(method in {"GET", "POST"} and len(msg.body) <= LIMIT)
    target = address.path.rstrip("/") + msg.path
    if method == "POST":
        headers["content-length"] = str(len(msg.body))
    else:
        allow(not msg.body)
    native = (
        isinstance(ctx.profile, NativeConnection)
        and ctx.profile.endpoint_id
        and not service.search
    )
    relay = None if native else proxy.select(name, port)
    retry_probe = timing is not None
    resolver = service.resolver
    if resolver:
        allow(
            not ctx.profile.endpoint_id
            and not service.search
            and service.upstream == "https://" + resolver.host
        )
    # Choose one DNS authority before looking up the target. A negative or
    # mixed answer from either source must never cause a second attempt.
    encrypted = (
        resolver is not None
        and resolver.prefer_encrypted
        and relay is not None
        and proxy.select(proxy_dns.RESOLVER, 443) == relay
        and proxy_dns.RESOLVER not in ctx.denied_hosts()
    )

    def recheck():
        ctx.authorize()
        destination(ctx, service)

    def check_dns():
        recheck()
        allow(proxy_dns.RESOLVER not in ctx.denied_hosts())

    mapping = None
    ip = None
    if native:
        allow(not resolver)
        async with asyncio.timeout(clock.CONNECT):
            results = await asyncio.get_running_loop().getaddrinfo(
                name, port, type=socket.SOCK_STREAM
            )
        allow(results)
        addresses = [str(row[4][0]) for row in results]
        if policy.proxy_mapping(addresses) and address.scheme == "https":
            relay = proxy.select(name, port)
            mapping = await proxy_dns.mapped_pin(
                name, port, relay, check_dns, retry_probe=retry_probe
            )
            ip = mapping.address
        else:
            for value in addresses:
                numeric = ipaddress.ip_address(value)
                numeric = getattr(numeric, "ipv4_mapped", None) or numeric
                allow(
                    numeric.is_loopback
                    or policy.public_address(str(numeric))
                    or any(numeric in net for net in NATIVE_LAN)
                )
            ip = addresses[0]
    elif ctx.profile.intranet_pin and not service.search:
        allow(ctx.profile.endpoint_id)
        require(relay is None, "INTRANET_PROXY", 422)
        pinned = await policy.intranet_target(name, port)
        if not pinned or pinned[1] != ctx.profile.intranet_pin:
            raise Fault("INTRANET_CHANGED", 422)
        ip = pinned[0]
    elif encrypted:
        allow(method == "GET")
    else:
        try:
            ips = await policy.resolve_public(name, port)
        except policy.ProxyMapping:
            # No business bytes have been sent. Resolve this virtual mapping once.
            mapping = await proxy_dns.mapped_pin(
                name, port, relay, check_dns, retry_probe=retry_probe
            )
            ips = [mapping.address]
            resolver = None
        except Fault:
            if resolver and resolver.prefer_encrypted:
                raise proxy_dns.ResolutionError from None
            raise
        allow(ips and all(policy.public_address(value) for value in ips))
        ip = ips[0]

    recheck()
    tls = client_tls()
    if native and address.scheme == "http":
        assert ip is not None
        async with asyncio.timeout(clock.CONNECT):
            reader, writer = await asyncio.open_connection(ip, port)
    elif relay:

        async def dial(ip):
            if resolver or mapping:
                recheck()

            def connect():
                return proxy.tunnel(relay, ip, port, name, tls, recheck, HEAD)

            if retry_probe:
                return await _probe_transport(
                    connect, recheck, name, port, relay, mapped=mapping is not None
                )
            return await connect()

        async def query(kind):
            if retry_probe:
                return await probe_dns(name, port, kind, relay, tls, check_dns)
            return await dns_query(name, kind, relay, tls, check_dns)

        if mapping:
            try:
                reader, writer = await proxy_dns.connect_mapped(
                    name, port, relay, mapping, dial, check_dns
                )
            except proxy.InterruptedHandshake:
                if retry_probe:
                    raise proxy.CatalogInterrupted from None
                raise
        elif resolver:
            reader, writer = await resolver.connect(
                relay, ip, dial, query, recheck, scope=ctx if timing else None
            )
        else:
            assert ip is not None
            reader, writer = await dial(ip)
    else:
        assert ip is not None
        async with asyncio.timeout(clock.CONNECT):
            reader, writer = await asyncio.open_connection(
                ip,
                port,
                ssl=tls,
                server_hostname=name,
                ssl_handshake_timeout=clock.CONNECT,
            )
    async with _request(
        reader, writer, recheck, method, target, headers, msg.body
    ) as response:
        yield response


@asynccontextmanager
async def _request(reader, writer, recheck, method, target, headers, body):
    try:
        recheck()
        conn = h11.Connection(h11.CLIENT, max_incomplete_event_size=HEAD)
        request = h11.Request(
            method=method, target=target, headers=list(headers.items())
        )
        writer.write(conn.send(request) or b"")
        if body:
            writer.write(conn.send(h11.Data(data=body)) or b"")
        writer.write(conn.send(h11.EndOfMessage()) or b"")
        async with asyncio.timeout(clock.CONNECT):
            await writer.drain()
        response = await next_event(conn, reader)
        if not isinstance(response, h11.Response):
            raise TypeError
        yield httpx.Response(
            response.status_code,
            headers=list(response.headers),
            stream=Content(conn, reader),
        )
    finally:
        writer.close()
        with suppress(TimeoutError, OSError):
            async with asyncio.timeout(1):
                await writer.wait_closed()


def tls_context(sites, platform: Platform):
    """An ephemeral private trust anchor, never written to a filesystem."""
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    root = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "Curio ephemeral egress")]
    )

    def base(subject, private):
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(root)
            .public_key(private.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
        )

    authority = (
        base(root, key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    cert = (
        base(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Curio")]), leaf)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name) for name in sites]),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.set_alpn_protocols(["http/1.1"])
    pem = serialization.Encoding.PEM
    platform.load_identity(
        context,
        cert.public_bytes(pem)
        + leaf.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
    )
    return context, authority.public_bytes(pem)


class UpgradeRefused(Exception):
    """Local protocol negotiation only. No upstream request is permitted."""


async def read_request(conn, reader, host, *, http_fallback=frozenset()):
    head = await next_event(conn, reader)
    if not isinstance(head, h11.Request) or head.method not in {b"GET", b"POST"}:
        raise ValueError
    headers = {}
    size = 0
    for k, v in head.headers:
        size += len(k) + len(v) + 4
        name = k.decode("ascii").lower()
        allow(size <= HEAD and name not in headers and HEADER.fullmatch(name))
        headers[name] = v.decode("latin1")
    allow(headers["host"].lower() == host)
    if (
        head.method == b"GET"
        and head.target in http_fallback
        and headers.get("upgrade", "").lower() == "websocket"
    ):
        raise UpgradeRefused
    allow(
        not any(k in headers for k in ("upgrade", "expect", "trailer"))
        and headers.get("content-encoding", "identity") in {"identity", "gzip", "zstd"}
        and int(headers.get("content-length", "0")) <= LIMIT
    )
    path, query = path_and_query(head.target.decode("ascii"))
    body = bytearray()
    while True:
        event = await next_event(conn, reader)
        if isinstance(event, h11.EndOfMessage):
            allow(not event.headers)
            break
        if not isinstance(event, h11.Data):
            raise TypeError
        body.extend(event.data)
        allow(len(body) <= LIMIT)
    allow(head.method != b"GET" or not body)
    encoding = headers.pop("content-encoding", "identity")
    if encoding == "gzip":
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        body = decoder.decompress(body, LIMIT + 1)
        allow(len(body) <= LIMIT and decoder.eof and not decoder.unused_data)
    elif encoding == "zstd":
        params = zstandard.get_frame_parameters(bytes(body))
        allow(
            params.window_size <= LIMIT
            and (
                params.content_size == zstandard.CONTENTSIZE_UNKNOWN
                or params.content_size <= LIMIT
            )
        )
        raw = bytes(body)
        body = zstandard.ZstdDecompressor().decompress(
            raw, max_output_size=LIMIT, allow_extra_data=False
        )
        allow(len(body) <= LIMIT)
        # For frames without a declared size, the one-shot decoder can
        # silently ignore trailing bytes. Check the first frame's exact end
        # only after the bounded pass has established its actual output size.
        if params.content_size == zstandard.CONTENTSIZE_UNKNOWN:
            verify = zstandard.ZstdDecompressor().decompressobj()
            allow(
                verify.decompress(raw) == body and verify.eof and not verify.unused_data
            )
    headers.pop("content-length", None)
    return Request(head.method.decode("ascii"), path, query, headers, bytes(body))


async def reply(
    ctx, conn, writer, response, message: Forward | None = None, *, generation_run=None
):
    allow(
        200 <= response.status_code <= 599
        and not 300 <= response.status_code < 400
        and response.headers.get("content-encoding", "identity") == "identity"
    )
    headers = {"connection": "close"}
    for key in ("content-type", "retry-after", "request-id", "x-request-id"):
        if key in response.headers:
            headers[key] = response.headers[key]
    ctx.authorize()
    writer.write(
        conn.send(
            h11.Response(
                status_code=response.status_code, headers=list(headers.items())
            )
        )
        or b""
    )
    total = 0
    success = 200 <= response.status_code < 300
    accepted = False

    def event(data):
        nonlocal accepted
        if success and message:
            # A provider can fail after sending 200 headers. Only explicit
            # protocol failures count, never a phrase in the model's output.
            if generation_run and (
                data.get("type") in ("error", "response.failed")
                or "type" not in data
                and isinstance(data.get("error"), dict)
                and data["error"]
            ):
                generation_run.generation_error = "PROVIDER_UNAVAILABLE"
                return
            terminal = message.on_event and message.on_event(data)
            if message.receipt and message.receipt(data):
                accepted = True
            return message.generation and terminal

    # All generation routes explicitly request SSE. Some providers omit or
    # mislabel Content-Type even when the CLI receives valid event frames.
    # The observer still accepts only bounded data lines from this response.
    media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
    streaming = media_type == "text/event-stream" or bool(
        message and message.generation
    )
    observer = StreamProgress(event) if success and streaming else None
    buffered = (
        bytearray()
        if success and message and message.receipt and not streaming
        else None
    )
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        allow(total <= LIMIT * 2)
        ctx.authorize()
        # drain() can yield to the CLI's ACP callback. Establish provenance
        # before it can deliver the first (possibly only) answer chunk.
        if observer is not None:
            observer.feed(chunk)
        writer.write(conn.send(h11.Data(data=chunk)) or b"")
        if observer is not None and observer.completed:
            # Do not wait for trailing HTTP framing after a protocol terminal.
            # Complete the local response before yielding to the CLI again.
            break
        async with asyncio.timeout(clock.IO_IDLE):
            await writer.drain()
        if buffered is not None:
            if total <= 1024**2:
                buffered.extend(chunk)
            else:
                buffered = None
        if message and not message.generation and chunk and (timer := clock.current()):
            timer.progress("io", local=True)
    if buffered:
        from personal_credentials.safe import VaultError, decode

        with suppress(VaultError, ValueError, RecursionError):
            value = decode(bytes(buffered))
            if isinstance(value, dict):
                event(value)
    writer.write(conn.send(h11.EndOfMessage()) or b"")
    async with asyncio.timeout(clock.IO_IDLE):
        await writer.drain()
    if accepted and message and message.delivered:
        ctx.authorize()
        message.delivered()
    return total


async def bounded(response, limit=524288):
    allow(
        response.headers.get("content-encoding", "identity") == "identity"
        and not 300 <= response.status_code < 400
    )
    data = bytearray()
    async for chunk in response.aiter_bytes():
        data.extend(chunk)
        allow(len(data) <= limit)
    return bytes(data)


class Network:
    def __init__(self, ctx, routes: dict[str, Service], *, http_fallback=frozenset()):
        self.ctx = ctx
        self.routes = routes
        self.http_fallback = http_fallback
        self.bound = False
        self.calls = set()
        run = clock.current()
        self.resources = run.resources if run else clock.Resources()
        self.closed = False
        self.proxy_failed = False

    def authorize(self):
        allow(not self.closed)
        self.ctx.authorize()

    def bindings(self, plan: Image, platform: Platform) -> list[Binding]:
        self.ctx.authorize()
        allow(not self.closed and not self.bound and 0 < len(self.routes) <= 12)
        self.bound = True
        bindings = []
        hosts = [urlsplit(k).hostname for k in self.routes if k.startswith("https://")]
        tls = None
        if hosts:
            tls, pem = tls_context(hosts, platform)
            ca_file = platform.target.paths.private(".ca.pem")
            plan.files[ca_file] = pem
            for name in (
                "SSL_CERT_FILE",
                "NODE_EXTRA_CA_CERTS",
                "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
                "REQUESTS_CA_BUNDLE",
            ):
                plan.env[name] = ca_file
            if plan.ca_variable:
                plan.env[plan.ca_variable] = ca_file
        for origin, service in self.routes.items():
            destination(self.ctx, service)
            addr = urlsplit(origin)
            context = None
            if ORIGIN.fullmatch(origin):
                allow(not addr.port and addr.hostname and valid_host(addr.hostname))
                hostname, port = addr.hostname, 443
                context = tls
            else:
                allow(
                    re.fullmatch(r"http://127.0.0.1:[1-9]\d{3,4}", origin)
                    and addr.port
                    and addr.port >= 1024
                )
                assert addr.port is not None
                hostname, port = None, addr.port

            def receive(
                reader, writer, host=addr.netloc, route=service, context=context
            ):
                if self.closed or not self.resources.enter():
                    if not self.closed:
                        clock.transport_error("EXECUTION_RESOURCE_LIMIT")
                    writer.close()
                    return
                if context:
                    writer.transport.pause_reading()
                task = asyncio.create_task(
                    self._handle(reader, writer, host, route, context)
                )
                self.calls.add(task)
                task.add_done_callback(self.calls.discard)
                task.add_done_callback(lambda _: self.resources.leave())
                # A revocation may cancel a task before its first async step.
                task.add_done_callback(lambda _: writer.close())

            bindings.append(Binding(hostname, port, receive))
        return bindings

    async def _handle(self, reader, writer, host, service, tls=None):
        # Admission must precede upstream I/O but end before TLS shutdown.
        # Finalize the result and close the CLI side first, so delayed cleanup
        # cannot overwrite a later round's failure or hold its generation slot.
        # The network budget still covers the entire lifetime of this task.
        upstream = AsyncExitStack()
        try:
            await self._relay(reader, writer, host, service, tls, upstream)
        finally:
            # Never surface an upstream close exception (it can carry private
            # data) after the result is final. Cancellation still propagates.
            with suppress(Exception):
                await upstream.aclose()

    async def _relay(self, reader, writer, host, service, tls, upstream):
        conn = h11.Connection(h11.SERVER, max_incomplete_event_size=HEAD)
        generation_run = None
        try:
            async with asyncio.timeout(clock.CONNECT):
                self.authorize()
                if tls:
                    # Count handshakes in the connection budget before spending
                    # any CPU on TLS. Never accept a pre-handshake HTTP buffer.
                    await writer.start_tls(
                        tls, ssl_handshake_timeout=clock.CONNECT, ssl_shutdown_timeout=1
                    )
                    allow(writer.get_extra_info("ssl_object") is not None)
                request = await read_request(
                    conn,
                    reader,
                    host,
                    http_fallback=self.http_fallback,
                )
            self.authorize()
            message = service.check(request)
            if isinstance(message, Awaitable):
                # Only the adapter knows whether this operation is waiting
                # for tool correlation, approval or another bounded service.
                message = await message
                self.authorize()
            generation = isinstance(message, Forward) and message.generation
            if generation:
                # Capture the turn before entering the per-connection watch.
                generation_run = clock.current()
                clock.transport_error(None)
            duration = clock.IDLE if generation else clock.IO_IDLE
            code = "RUN_IDLE_TIMEOUT" if generation else "NETWORK_TIMEOUT"
            async with clock.watch(duration, code), clock.generation_slot(generation):
                if isinstance(message, Local):
                    response = httpx.Response(
                        message.status,
                        content=message.body,
                        headers={"content-type": message.content_type},
                    )
                    await reply(self, conn, writer, response)
                elif isinstance(message, Forward):
                    destination(self.ctx, service)
                    path_and_query(message.path)
                    upstream_headers(message.headers, host)
                    self.authorize()
                    response = await upstream.enter_async_context(
                        exchange(self.ctx, service, request.method, message)
                    )
                    if generation:
                        upstream.push_async_callback(response.aclose)
                    if generation_run:
                        generation_run.generation_error = generation_failure(
                            response.status_code
                        )
                    if message.on_error and response.status_code in (400, 404, 422):
                        raw = await bounded(response)
                        self.authorize()
                        message.on_error(response.status_code, raw)
                        response = httpx.Response(
                            response.status_code,
                            content=raw,
                            headers=response.headers,
                        )
                    if message.transform:
                        data = await bounded(response)
                        self.authorize()
                        data = message.transform(response.status_code, data)
                        response = httpx.Response(
                            response.status_code,
                            content=data,
                            headers={"content-type": "application/json"},
                        )
                    await reply(
                        self,
                        conn,
                        writer,
                        response,
                        message,
                        generation_run=generation_run,
                    )
                else:
                    raise TypeError
        except UpgradeRefused:
            with suppress(Exception):
                writer.write(
                    b"HTTP/1.1 426 Upgrade Required\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
        except Exception as exc:  # noqa: BLE001 - never log an SDK error, bearer token or upstream response
            if isinstance(exc, proxy.ProxyError):
                self.proxy_failed = True
            before_response = conn.our_state is h11.SEND_RESPONSE
            failure = transport_failure(
                exc,
                generation=generation_run is not None,
                before_response=before_response,
            )
            if generation_run:
                generation_run.generation_error = (
                    generation_run.generation_error or failure
                )
            elif failure:
                clock.transport_error(failure)
            # No exception text, URL, payload or upstream body may reach logs.
            if not writer.is_closing() and before_response:
                with suppress(Exception):
                    writer.write(
                        b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    )
        finally:
            writer.close()

    def stop(self):
        """Close admission and interrupt outbound I/O before any child cleanup."""
        if self.closed:
            return
        self.closed = True
        for task in tuple(self.calls):
            task.cancel()

    async def close(self):
        self.stop()
        await asyncio.gather(*self.calls, return_exceptions=True)
        # Bound callbacks can own an operation's authorization headers. Detach
        # them after draining, without modifying the adapter's original table.
        self.routes = {}


def valid_host(host):
    return (
        len(host) < 254
        and "." in host
        and all(
            re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", k) and not k.endswith("-")
            for k in host.split(".")
        )
        and not host.rsplit(".", 1)[1].isdigit()
    )

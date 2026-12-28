"""Offline host proxy tests. Real CONNECT and nested TLS on loopback only."""

import asyncio
import base64
import json
import os
import ssl
from contextlib import asynccontextmanager, suppress
from unittest.mock import AsyncMock, Mock

import pytest
from test_isolation_egress import context, service
from test_listeners import issue

from db import Fault
from identity import policy
from identity.security import token
from isolation import antigravity, egress, proxy, proxy_dns
from isolation.antigravity import google
from isolation.codex import authorization as auth
from personal_connections import native_sources
from personal_credentials import Profile

HOST = "model.example.org"
OK = b"HTTP/1.1 200 Connection established\r\n\r\n"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in tuple(os.environ):
        if name.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}:
            monkeypatch.delenv(name)
    monkeypatch.delenv("REQUEST_METHOD", raising=False)
    connect = asyncio.open_connection

    async def only_local(host, port, **options):
        if host not in ("localhost", "127.0.0.1"):
            pytest.fail("unapproved direct connection")
        return await connect(host, port, **options)

    monkeypatch.setattr(asyncio, "open_connection", only_local)


def test_windows_manual_proxy_and_overrides(monkeypatch):
    settings = "http=other:80;https=127.0.0.1:8877"

    def manual(host, port):
        return proxy._windows_target(
            host, port, settings, "<local>;*.lan;direct.test:443"
        )

    monkeypatch.setattr(proxy, "_system_proxy", manual)
    chosen = proxy.select(HOST, 443)
    assert chosen and chosen.port == 8877
    assert proxy.select("direct.test", 443) is None
    assert proxy.select("name.lan", 443) is None
    assert proxy.select("localhost", 443) is None
    assert proxy._windows_target(HOST, 443, "localhost:7890", "") == "localhost:7890"
    monkeypatch.setenv("NO_PROXY", HOST)
    assert proxy.select(HOST, 443) is None
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:9999")
    chosen = proxy.select("another.example", 443)
    assert chosen and chosen.port == 9999


def test_host_environment_precedence(monkeypatch):
    assert proxy.select(HOST, 443) is None
    for name, value, port, secure in [
        ("HTTP_PROXY", "localhost:8888", 8888, False),
        ("all_proxy", "http://localhost/", 80, False),
        ("HTTPS_PROXY", "https://localhost", 443, True),
        ("https_proxy", "http://[::1]:1080", 1080, False),
    ]:
        monkeypatch.setenv(name, value)
        chosen = proxy.select(HOST, 443)
        assert chosen and chosen.port == port and chosen.secure is secure


@pytest.mark.parametrize(
    "address,expected",
    [
        ("127.0.0.1:8080", "http://127.0.0.1:8080"),
        ("https://localhost:8080", "https://localhost:8080"),
        ("http://user:password@localhost:8080", None),
        ("socks5://localhost:8080", None),
        (None, None),
    ],
)
def test_native_child_inherits_manual_https_proxy(monkeypatch, address, expected):
    def manual(host, port):
        assert port == 443
        return None if host == "direct.test" else address

    monkeypatch.setattr(proxy, "_system_proxy", manual)
    hosts = (HOST, "direct.test")
    initial = {"HTTP_PROXY": "http://other.test:80", "NO_PROXY": "localhost"}
    env = initial.copy()
    proxy.inherit_system_https_proxy(env, hosts)
    if expected is None:
        assert env == initial
    else:
        assert env["HTTPS_PROXY"] == env["https_proxy"] == expected
        assert env["NO_PROXY"] == env["no_proxy"] == "localhost,direct.test"
        assert env["HTTP_PROXY"] == initial["HTTP_PROXY"]

    for explicit in (
        {"HTTPS_PROXY": ""},
        {"all_proxy": "http://explicit.test:8080"},
        {"Https_Proxy": "http://explicit.test:8081"},
    ):
        env = explicit.copy()
        proxy.inherit_system_https_proxy(env, hosts)
        assert env == explicit


@pytest.mark.parametrize(
    ("rule", "excluded"),
    [
        ("*", True),
        ("localhost, .EXAMPLE.org", True),
        ("example.org:8443", True),
        ("*.example.org", True),
        ("model.example.org", True),
        ("model.example.org:443", False),
        ("xample.org", False),
        ("elsewhere.example.org", False),
        ("8.8.8.8", False),
    ],
)
def test_no_proxy_only_matches_original_name_and_port(monkeypatch, rule, excluded):
    monkeypatch.setenv("https_proxy", "http://localhost:8888")
    monkeypatch.setenv("NO_PROXY", rule)
    assert (proxy.select(HOST, 8443) is None) is excluded


@pytest.mark.parametrize(
    "value",
    [
        "socks5://localhost:1080",
        "https://",
        "http://[bad",
        "http://localhost:65536",
        "http://localhost:0",
        "http://localhost/path",
        "http://localhost?arg",
        "http://localhost#target",
        "http://localhost\r\nHeader:value",
        "http://one@two@localhost",
        "http://name:%0A@localhost",
    ],
)
def test_invalid_selected_proxy_does_not_fall_back(monkeypatch, value):
    monkeypatch.setenv("https_proxy", value)
    monkeypatch.setenv("http_proxy", "http://localhost:8888")
    with pytest.raises(proxy.ProxyError) as err:
        proxy.select(HOST, 443)
    assert value not in repr(err.value)


def certificates(tmp_path, monkeypatch, names):
    issue(tmp_path, names=names)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "cert", tmp_path / "key")
    monkeypatch.setattr(egress.certifi, "where", lambda: str(tmp_path / "ca"))
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing"))
    return context


@asynccontextmanager
async def relay(
    monkeypatch, callback, *, outer=None, ip="8.8.8.8", auth="", origin=(HOST, 8443)
):
    async def accept(reader, writer):
        try:
            await callback(reader, writer)
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

    async def resolve(host, port):
        assert (host, port) == origin
        return [ip]

    monkeypatch.setattr(policy, "resolve_public", resolve)
    scheme = "https" if outer else "http"
    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:

        def connected(reader, writer):
            tasks.create_task(accept(reader, writer))

        async with await asyncio.start_server(
            connected, "127.0.0.1", 0, ssl=outer
        ) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setenv("HTTPS_PROXY", f"{scheme}://{auth}localhost:{port}")
            yield


@pytest.mark.parametrize(
    ("secure", "ip", "authority"),
    [
        (False, "8.8.8.8", "8.8.8.8:8443"),
        (True, "2001:4860:4860::8888", "[2001:4860:4860::8888]:8443"),
    ],
)
async def test_pinned_connect_then_origin_tls(
    monkeypatch, tmp_path, secure, ip, authority
):
    server = certificates(tmp_path, monkeypatch, ("localhost", HOST))
    sni = []
    server.set_servername_callback(lambda _, host, __: sni.append(host))
    password, key = token(), token()
    basic = base64.b64encode(f"user:{password}@".encode())
    expected = (
        f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n".encode()
        + b"Proxy-Authorization: Basic "
        + basic
        + b"\r\n\r\n"
    )

    async def respond(reader, writer):
        assert await reader.readuntil(b"\r\n\r\n") == expected
        writer.write(OK[:15])
        await writer.drain()
        writer.write(OK[15:])
        await writer.start_tls(server)
        request = await reader.readuntil(b"\r\n\r\n")
        assert request.startswith(b"POST /base/ask HTTP/1.1\r\n")
        assert b"host: model.example.org:8443\r\n" in request.lower()
        assert b"Bearer " + key.encode() in request
        assert b"proxy-" not in request.lower() and basic not in request
        assert await reader.readexactly(2) == b"{}"
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await writer.drain()

    async with relay(
        monkeypatch,
        respond,
        outer=server if secure else None,
        ip=ip,
        auth=f"user:{password}%40@",
    ):
        assert password not in repr(proxy.select(HOST, 8443))
        msg = egress.Forward("/ask", {"authorization": "Bearer " + key}, b"{}")
        async with egress.exchange(context(), service(), "POST", msg) as response:
            assert await egress.bounded(response) == b"ok"
    assert sni == (["localhost", HOST] if secure else [HOST])


@pytest.mark.parametrize(
    "reply",
    [
        b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n",
        b"HTTP/1.1 302 Found\r\nLocation: https://elsewhere.example.org\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nX: " + b"x" * egress.HEAD + b"\r\n\r\n",
        OK + b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
    ],
    ids=["407", "redirect", "framing", "oversize", "trailing-plaintext"],
)
async def test_bad_connect_never_sends_origin_request(monkeypatch, reply):
    async def respond(reader, writer):
        assert b"authorization" not in (await reader.readuntil(b"\r\n\r\n")).lower()
        writer.write(reply)
        await writer.drain()
        with suppress(ConnectionResetError):
            assert not await reader.read()

    async with relay(monkeypatch, respond):
        msg = egress.Forward("/ask", {"authorization": "Bearer " + token()})
        with pytest.raises(proxy.ProxyError):
            async with egress.exchange(context(), service(), "GET", msg):
                pytest.fail("invalid CONNECT was accepted")


async def test_wrong_origin_certificate(monkeypatch, tmp_path):
    server = certificates(tmp_path, monkeypatch, ("localhost",))

    async def respond(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(OK)
        with pytest.raises(OSError):
            await writer.start_tls(server)

    async with relay(monkeypatch, respond, outer=server):
        with pytest.raises(proxy.ProxyError):
            async with egress.exchange(
                context(), service(), "GET", egress.Forward("/")
            ):
                pytest.fail("accepted a certificate for the proxy as the origin")


async def test_verify_outer_proxy_before_sending_auth(monkeypatch, tmp_path):
    server = certificates(tmp_path, monkeypatch, (HOST,))
    seen = []
    server.set_servername_callback(lambda _, host, __: seen.append(host))

    async def unexpected(reader, writer):
        pytest.fail("untrusted proxy received a request")

    async with relay(monkeypatch, unexpected, outer=server, auth=f"user:{token()}@"):
        with pytest.raises(proxy.ProxyError):
            async with egress.exchange(
                context(), service(), "GET", egress.Forward("/")
            ):
                pytest.fail("accepted the origin certificate for the proxy")
    assert seen == ["localhost"]


async def test_no_basic_over_remote_plaintext_proxy(monkeypatch):
    async def respond(reader, writer):
        assert not await reader.read()

    original = asyncio.StreamWriter.get_extra_info

    def nonlocal_peer(self, name, default=None):
        if name == "peername":
            return ("192.0.2.1", 8888)
        return original(self, name, default)

    monkeypatch.setattr(asyncio.StreamWriter, "get_extra_info", nonlocal_peer)
    async with relay(monkeypatch, respond, auth=f"user:{token()}@"):
        with pytest.raises(proxy.ProxyError):
            async with egress.exchange(
                context(), service(), "GET", egress.Forward("/")
            ):
                pytest.fail("sent authentication over a non-loopback HTTP proxy")


@pytest.mark.parametrize("cancel", [True, False])
async def test_close_tunnel_on_cancellation_or_revocation(monkeypatch, cancel):
    ctx = context()
    started = asyncio.Event()

    async def respond(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        started.set()
        if not cancel:
            ctx.denied_hosts = lambda: frozenset({HOST})
            writer.write(OK)
            await writer.drain()
        assert not await reader.read()

    async def contact():
        async with egress.exchange(ctx, service(), "GET", egress.Forward("/")):
            pytest.fail("request after revocation")

    async with relay(monkeypatch, respond):
        task = asyncio.create_task(contact())
        await started.wait()
        if cancel:
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else Fault):
            await task


async def test_reject_local_destination_before_proxy_contact(monkeypatch):
    async def dns(*_args, **_kwargs):
        return [(None, None, None, None, (ip, 8443)) for ip in ("8.8.8.8", "127.0.0.1")]

    def forbidden(*_args, **_kwargs):
        pytest.fail("attempt to contact proxy for unapproved target")

    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setattr(asyncio, "open_connection", forbidden)
    with pytest.raises(Fault):
        async with egress.exchange(context(), service(), "GET", egress.Forward("/")):
            pytest.fail("unapproved target")


def dns_response(host, kind, ip):
    return {
        "Status": 0,
        "TC": False,
        "Question": [{"name": host, "type": kind}],
        "Answer": [{"name": host, "type": kind, "TTL": 300, "data": ip}],
    }


@pytest.mark.parametrize("case", ["valid", "mixed", "excluded", "denied", "direct"])
async def test_metadata_uses_one_verified_dns_source(monkeypatch, tmp_path, case):
    host = "chatgpt.com"
    server = certificates(tmp_path, monkeypatch, (host, proxy_dns.RESOLVER))
    ctx = context()
    ctx.profile = Profile(
        alias="test", kind="codex", provider="openai", purpose="oauth"
    )
    secret = token()
    message = egress.Forward(auth.CHECK, {"authorization": "Bearer " + secret})
    contacts, queries, local = [], [], []

    async def system(name, port):
        assert (name, port) == (host, 443)
        local.append(True)
        raise Fault("VALIDATION_ERROR", 422)

    async def respond(reader, writer):
        connect = await reader.readuntil(b"\r\n\r\n")
        assert secret.encode() not in connect
        target = connect.split()[1]
        contacts.append(target)
        writer.write(OK)
        await writer.start_tls(server)
        request = await reader.readuntil(b"\r\n\r\n")
        if target == b"1.1.1.1:443":
            assert request.startswith(b"GET /dns-query?name=chatgpt.com&type=")
            assert (
                secret.encode() not in request
                and b"authorization:" not in request.lower()
            )
            assert b"host: cloudflare-dns.com" in request.lower()
            kind = int(request.split()[1].split(b"=")[-1])
            queries.append(kind)
            v6 = "fc00::1" if case == "mixed" else "2001:4860:4860::8888"
            ip = "8.8.4.4" if kind == 1 else v6
            body = json.dumps(dns_response(host, kind, ip)).encode()
        else:
            assert case == "valid" and target == b"8.8.4.4:443"
            assert (
                b"host: chatgpt.com" in request.lower() and secret.encode() in request
            )
            body = b"ok"
        writer.write(
            f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        )
        await writer.drain()

    async def read():
        async with egress.exchange(ctx, auth.METADATA, "GET", message) as response:
            return await egress.bounded(response)

    async with relay(monkeypatch, respond):
        monkeypatch.setattr(policy, "resolve_public", system)
        if case == "excluded":
            monkeypatch.setenv("NO_PROXY", proxy_dns.RESOLVER)
        if case == "denied":
            ctx.denied_hosts = lambda: frozenset({proxy_dns.RESOLVER})
        if case == "direct":
            monkeypatch.setenv("NO_PROXY", host)
        if case == "valid":
            assert await read() == b"ok"
        else:
            with pytest.raises(proxy_dns.ResolutionError):
                await read()
    if case in ("direct", "excluded", "denied"):
        assert local == [True] and not contacts
    else:
        assert sorted(queries) == [1, 28] and not local
        assert len(contacts) == (3 if case == "valid" else 2)


@pytest.mark.parametrize("host", ["auth.openai.com", "chatgpt.com", "api.openai.com"])
async def test_fixed_codex_origin_replaces_bad_dns_before_http(
    monkeypatch, tmp_path, host
):
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    untrusted = certificates(wrong, monkeypatch, ("elsewhere.example.org",))
    server = certificates(tmp_path, monkeypatch, (host, proxy_dns.RESOLVER))
    names = []
    server.set_servername_callback(lambda _, name, __: names.append(name))
    attempts, sent = [], []
    secret = token().encode()
    origin = "https://" + host
    resolver = auth.RESOLVERS[origin]
    monkeypatch.setattr(resolver, "pin", None)
    route = auth.upstream(origin, lambda _: None)
    ctx = context()
    ctx.profile = Profile(
        alias="local",
        kind="codex",
        provider="openai",
        purpose="api_key" if origin == auth.API else "oauth",
    )

    async def respond(reader, writer):
        connect = await reader.readuntil(b"\r\n\r\n")
        assert secret not in connect
        target = connect.split()[1]
        attempts.append(target)
        writer.write(OK)
        if target == b"8.8.8.8:443":
            with pytest.raises(OSError):
                await writer.start_tls(untrusted)
            return
        await writer.start_tls(server)
        request = await reader.readuntil(b"\r\n\r\n")
        assert b"proxy-" not in request.lower()
        if target == b"1.1.1.1:443":
            assert secret not in request and b"authorization" not in request.lower()
            assert b"host: cloudflare-dns.com" in request.lower()
            assert request.startswith(f"GET /dns-query?name={host}&type=".encode())
            kind = int(request.split()[1].split(b"=")[-1])
            ip = {1: "8.8.4.4", 28: "2001:4860:4860::8888"}[kind]
            body = json.dumps(dns_response(host, kind, ip)).encode()
        else:
            assert target == b"8.8.4.4:443"
            assert f"host: {host}".encode() in request.lower()
            sent.append(request.split()[0])
            if request.startswith(b"POST"):
                assert await reader.readexactly(len(secret)) == secret
            body = b"ok"
        writer.write(
            f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        )
        await writer.drain()

    async with relay(monkeypatch, respond, origin=(host, 443), auth="user:password@"):
        msg = egress.Forward(auth.TOKEN, body=secret)
        async with egress.exchange(ctx, route, "POST", msg) as response:
            assert await egress.bounded(response) == b"ok"
        async with egress.exchange(ctx, route, "GET", egress.Forward("/")) as response:
            assert await egress.bounded(response) == b"ok"
    assert sent == [b"POST", b"GET"]
    assert attempts == [
        b"8.8.8.8:443",
        b"1.1.1.1:443",
        b"1.1.1.1:443",
        b"8.8.4.4:443",
        b"8.8.4.4:443",
    ]
    assert names == [proxy_dns.RESOLVER, proxy_dns.RESOLVER, host, host]


@pytest.mark.parametrize(
    "case",
    ["mixed", "proxy", "excluded", "wrong_question", "same", "revoked", "second_tls"],
)
async def test_subscription_dns_fails_closed(monkeypatch, case):
    monkeypatch.setenv("https_proxy", "localhost:8080")
    if case == "excluded":
        monkeypatch.setenv("no_proxy", proxy_dns.RESOLVER)
    resolver = proxy_dns.Resolver("chatgpt.com")
    relay_config = proxy.select(resolver.host, 443)
    assert relay_config is not None
    attempts, queries = [], []

    async def dial(ip):
        attempts.append(ip)
        if case == "proxy":
            raise proxy.ProxyError
        raise proxy.OriginHandshakeError

    async def query(kind):
        queries.append(kind)
        ip = "8.8.4.4" if kind == 1 else "2001:4860:4860::8888"
        if case == "same":
            ip = "8.8.8.8"
        data = dns_response(resolver.host, kind, ip)
        if case == "same" and kind == 28:
            data["Answer"] = []
        if case == "mixed" and kind == 28:
            data["Answer"][0]["data"] = "::1"
        if case == "wrong_question":
            data["Question"][0]["name"] = "example.org"
        return json.dumps(data).encode()

    def check():
        if case == "revoked" and queries:
            raise Fault("PERMISSION_DENIED", 403)

    with pytest.raises(Fault if case == "revoked" else proxy.ProxyError):
        await resolver.connect(relay_config, "8.8.8.8", dial, query, check)
    assert attempts == (["8.8.8.8", "8.8.4.4"] if case == "second_tls" else ["8.8.8.8"])
    assert sorted(queries) == ([] if case in ("proxy", "excluded") else [1, 28])
    assert resolver.pin is None


def test_subscription_dns_follows_only_in_response_aliases():
    host = "auth.openai.com"
    target = "origin.example.org"
    data = dns_response(host, 1, "8.8.4.4")
    data["Answer"][0]["name"] = target
    data["Answer"].insert(0, {"name": host, "type": 5, "TTL": 5, "data": target + "."})
    assert proxy_dns.answers(json.dumps(data).encode(), host, 1) == (["8.8.4.4"], 5)
    data["Answer"][0]["data"] = "elsewhere.example.org."
    with pytest.raises(proxy.ProxyError):
        proxy_dns.answers(json.dumps(data).encode(), host, 1)


@pytest.mark.parametrize("other", ["same", "operation", "address", "proxy"])
async def test_subscription_dns_shares_only_the_pending_lookup(monkeypatch, other):
    monkeypatch.setenv("https_proxy", "localhost:8080")
    resolver = proxy_dns.Resolver("chatgpt.com")
    relay_config = proxy.select(resolver.host, 443)
    assert relay_config is not None
    scope = object()
    queries, attempts = [], []

    async def dial(ip):
        attempts.append(ip)
        if ip != "8.8.4.4":
            raise proxy.OriginHandshakeError
        return object()

    async def query(kind):
        queries.append(kind)
        await asyncio.sleep(0)
        ip = "8.8.4.4" if kind == 1 else "2001:4860:4860::8888"
        return json.dumps(dns_response(resolver.host, kind, ip)).encode()

    async def connect(second):
        selected = relay_config
        if second and other == "proxy":
            monkeypatch.setenv("https_proxy", "localhost:8081")
            selected = proxy.select(resolver.host, 443)
        assert selected is not None
        return await resolver.connect(
            selected,
            "9.9.9.9" if second and other == "address" else "8.8.8.8",
            dial,
            query,
            lambda: None,
            scope=object() if second and other == "operation" else scope,
        )

    first, second = await asyncio.gather(connect(False), connect(True))
    assert first is not second and attempts.count("8.8.4.4") == 2
    assert sorted(queries) == ([1, 28] if other == "same" else [1, 1, 28, 28])
    assert not resolver._pending


@pytest.mark.parametrize("expired", [False, True])
async def test_subscription_dns_pin_needs_current_address_and_ttl(monkeypatch, expired):
    monkeypatch.setenv("https_proxy", "localhost:8080")
    resolver = proxy_dns.Resolver("chatgpt.com")
    selected = proxy.select(resolver.host, 443)
    assert selected is not None
    resolver.pin = proxy_dns.Pin("8.8.8.8", "8.8.4.4", 0 if expired else float("inf"))
    original = "8.8.8.8" if expired else "9.9.9.9"

    async def dial(ip):
        return ip

    result = await resolver.connect(selected, original, dial, pytest.fail, lambda: None)
    assert result == original


@pytest.mark.parametrize(
    "case", ["mapped", "direct", "mixed", "excluded", "literal", "invalid"]
)
async def test_fake_ip_requires_independent_public_resolution(monkeypatch, case):
    requests, attempts = [], []

    async def dns(name, port, **_):
        ips = ["198.18.0.17", "2001:2::45"]
        if case == "mixed":
            ips.append("127.0.0.1")
        return [(None, None, None, None, (ip, port)) for ip in ips]

    async def resolve(name, kind, relay, tls, check):
        check()
        assert name == HOST and relay.port == 8080
        requests.append(kind)
        v6 = "::1" if case == "invalid" else "2001:4860:4860::8888"
        return json.dumps(
            dns_response(name, kind, "8.8.8.8" if kind == 1 else v6)
        ).encode()

    async def connect(relay, ip, port, hostname, tls, check, limit):
        check()
        attempts.append((ip, port, hostname))
        raise proxy.ProxyError

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setattr(egress, "dns_query", resolve)
    monkeypatch.setattr(proxy, "tunnel", connect)
    if case != "direct":
        monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    if case == "excluded":
        monkeypatch.setenv("NO_PROXY", proxy_dns.RESOLVER)
    if case == "literal":
        with pytest.raises(Fault):
            await proxy_dns.mapped(
                "198.18.0.17", 443, proxy.select(HOST, 443), lambda: None
            )
    else:
        with pytest.raises((Fault, proxy.ProxyError)):
            async with egress.exchange(
                context(), service(), "POST", egress.Forward("/ask", body=b"{}")
            ):
                pytest.fail("unexpected response")
    assert sorted(requests) == ([1, 28] if case in ("mapped", "invalid") else [])
    assert attempts == ([("8.8.8.8", 8443, HOST)] if case == "mapped" else [])


@pytest.mark.parametrize(("inspection", "attempts"), [(True, 2), (False, 1)])
async def test_only_timed_inspections_retry_an_interrupted_tunnel(
    monkeypatch, inspection, attempts
):
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    monkeypatch.setattr(policy, "resolve_public", AsyncMock(return_value=["8.8.8.8"]))
    tunnel = AsyncMock(side_effect=proxy.TemporaryProxyError)
    monkeypatch.setattr(proxy, "tunnel", tunnel)
    ctx = context()
    if inspection:
        ctx.timing = Mock()
    expected = Fault if attempts == 2 else proxy.TemporaryProxyError
    with pytest.raises(expected) as failure:
        async with egress.exchange(ctx, service(), "GET", egress.Forward("/models")):
            pytest.fail("no provider request expected")
    if isinstance(failure.value, Fault):
        assert failure.value.code == "CATALOG_TRANSPORT_INTERRUPTED"
    assert tunnel.await_count == attempts


@pytest.mark.parametrize("recovers", [True, False])
async def test_timed_fake_ip_uses_alternate_before_reporting_interruption(
    monkeypatch, recovers
):
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    monkeypatch.setattr(
        policy, "resolve_public", AsyncMock(side_effect=policy.ProxyMapping)
    )
    pin = proxy_dns.Pin(None, "8.8.8.8", float("inf"), "2001:4860:4860::8888")
    monkeypatch.setattr(proxy_dns, "mapped_pin", AsyncMock(return_value=pin))
    streams = Mock(), Mock()
    tunnel = AsyncMock(
        side_effect=[
            proxy.InterruptedHandshake(),
            streams if recovers else proxy.InterruptedHandshake(),
        ]
    )
    monkeypatch.setattr(proxy, "tunnel", tunnel)
    requests = []

    @asynccontextmanager
    async def request(*args):
        requests.append(args[:2])
        yield object()

    monkeypatch.setattr(egress, "_request", request)
    ctx = context()
    ctx.timing = Mock()
    exchange = egress.exchange(ctx, service(), "GET", egress.Forward("/models"))
    if recovers:
        async with exchange:
            assert requests == [streams]
    else:
        with pytest.raises(proxy.CatalogInterrupted) as failure:
            async with exchange:
                pytest.fail("no provider request expected")
        assert failure.value.code == "CATALOG_TRANSPORT_INTERRUPTED"
        assert requests == []
    assert [call.args[1] for call in tunnel.await_args_list] == [
        pin.address,
        pin.alternate,
    ]


@pytest.mark.parametrize(
    "case", ["recover", "reset", "rejected", "changed", "certificate"]
)
async def test_dns_retry_requires_same_route(monkeypatch, case):
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    relay = proxy.select(HOST, 443)
    failure = proxy.ProxyError if case == "rejected" else proxy.TemporaryProxyError
    outcomes = [failure(), b"ok"]
    if case == "reset":
        outcomes = [proxy.InterruptedHandshake(), proxy.InterruptedHandshake(), b"ok"]
    if case == "certificate":
        outcomes = [proxy.OriginHandshakeError()]
    query = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(egress, "dns_query", query)
    if case == "changed":
        monkeypatch.setenv("NO_PROXY", proxy_dns.RESOLVER)
    read = egress.probe_dns(HOST, 443, 1, relay, None, lambda: None)
    if case in {"recover", "reset"}:
        assert await read == b"ok"
        assert query.await_count == len(outcomes)
    else:
        with pytest.raises(proxy.ProxyError):
            await read
        assert query.await_count == 1


async def test_mapped_endpoint_reuses_only_live_same_route(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8080")
    relay_config = proxy.select(HOST, 443)
    queries = []

    async def query(name, kind, selected, tls, check):
        check()
        queries.append(kind)
        data = dns_response(
            name, kind, "8.8.8.8" if kind == 1 else "2001:4860:4860::8888"
        )
        return json.dumps(data).encode()

    monkeypatch.setattr(egress, "dns_query", query)
    for fresh, count in [(False, 2), (False, 2), (True, 4)]:
        result = await proxy_dns.mapped(
            HOST, 443, relay_config, lambda: None, fresh=fresh
        )
        assert result == "8.8.8.8" and len(queries) == count
    monkeypatch.setenv("NO_PROXY", proxy_dns.RESOLVER)
    with pytest.raises(proxy_dns.ResolutionError):
        await proxy_dns.mapped(HOST, 443, relay_config, lambda: None)


@pytest.mark.parametrize(
    "failure", ["origin", "proxy", "expired", "revoked", "changed"]
)
async def test_mapped_tls_uses_one_checked_alternate_only_before_request(
    monkeypatch, failure
):
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:8080")
    selected = proxy.select(HOST, 443)
    assert selected
    candidates = []

    async def query(name, kind, *args):
        data = dns_response(
            name, kind, "8.8.8.8" if kind == 1 else "2001:4860:4860::8888"
        )
        return json.dumps(data).encode()

    monkeypatch.setattr(egress, "dns_query", query)
    pin = await proxy_dns.mapped_pin(HOST, 443, selected, lambda: None)
    if failure == "expired":
        pin = proxy_dns.Pin(None, pin.address, 0, pin.alternate)

    async def dial(ip):
        candidates.append(ip)
        if len(candidates) == 1:
            if failure == "proxy":
                raise proxy.ProxyError
            if failure == "changed":
                monkeypatch.setenv("NO_PROXY", HOST)
            raise proxy.OriginHandshakeError
        return "connected"

    def check():
        if failure == "revoked":
            raise Fault("PERMISSION_DENIED", 403)

    call = proxy_dns.connect_mapped(HOST, 443, selected, pin, dial, check)
    if failure == "origin":
        assert await call == "connected"
        assert candidates == ["8.8.8.8", "2001:4860:4860::8888"]
        assert await proxy_dns.mapped(HOST, 443, selected, check) == candidates[1]
    else:
        with pytest.raises((Fault, proxy.ProxyError)):
            await call
        assert candidates == ["8.8.8.8"]


@pytest.mark.parametrize("reset", [True, False])
async def test_tls_reset_is_retryable_but_invalid_certificate_is_not(
    monkeypatch, reset
):
    writer = Mock()
    error = ConnectionResetError() if reset else ssl.SSLCertVerificationError()
    writer.start_tls = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        asyncio, "open_connection", AsyncMock(return_value=(Mock(), writer))
    )
    monkeypatch.setattr(proxy, "_connect", AsyncMock())
    relay = proxy.Proxy("localhost", 8080, False, None)
    with pytest.raises(proxy.OriginHandshakeError) as failure:
        await proxy.tunnel(
            relay, "1.1.1.1", 443, "example.org", Mock(), lambda: None, 4096
        )
    assert isinstance(failure.value, proxy.TemporaryProxyError) is reset
    writer.transport.abort.assert_called_once()


async def test_mapped_login_dns_precedes_agy_status_without_credentials(monkeypatch):
    profile = Profile(alias="test", provider="google", kind="google", purpose="oauth")
    item = native_sources.Candidate(profile, None, "host-agy", host_login=True)
    ctx = Mock(profile=item.connection("owner", "antigravity"), discovery=None)
    ctx.discovery = Mock(identify=None)
    events = []

    async def mapped(host, port, relay, check, *, retry_probe):
        check()
        assert host == "oauth2.googleapis.com" and port == 443 and retry_probe
        events.append("dns")

    async def status(ctx, secret):
        assert secret is None
        events.append("status")
        return "verified", None, None

    monkeypatch.setattr(antigravity, "supports", lambda *_: True)
    monkeypatch.setattr(google, "_status_once", status)
    monkeypatch.setattr(antigravity, "catalog", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        proxy, "select", lambda *_: proxy.Proxy("localhost", 8080, False, None)
    )
    monkeypatch.setattr(
        policy, "resolve_public", AsyncMock(side_effect=policy.ProxyMapping)
    )
    monkeypatch.setattr(proxy_dns, "mapped_pin", mapped)
    ctx.denied_hosts.return_value = frozenset()
    await antigravity.inspect(ctx, None)
    assert events == ["dns", "status"]
    ctx.timing = None
    await google.status(ctx, None)
    assert events == ["dns", "status", "dns", "status"]
    ctx.denied_hosts.return_value = {proxy_dns.RESOLVER}
    with pytest.raises(Fault):
        await antigravity.inspect(ctx, None)
    assert events == ["dns", "status", "dns", "status"]

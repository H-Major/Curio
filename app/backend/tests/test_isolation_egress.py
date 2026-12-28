"""Egress must revalidate the exact target on every connection, even on an approved ID."""

import asyncio
import gzip
import json
import ssl
from contextlib import asynccontextmanager
from types import SimpleNamespace

import h11
import httpx
import pytest
import zstandard

from db import Fault
from harness_plugins import activity as clock
from identity import policy
from isolation import driver, proxy
from isolation import egress as net
from isolation.codex.transport import Channel
from isolation.opencode.network import Inference
from isolation.process import Process
from isolation.turn import Turn, refusals
from personal_credentials import Model, Profile

SITE = "https://model.example.org:8443/base"
SECRET = "test-only-alias"


def context():
    native = Model(id="ct-custom/unit", source="custom", billing="provider")
    profile = Profile(
        alias="local",
        provider="ct-custom",
        purpose="api_key",
        kind="custom",
        models=[native],
        base_url=SITE,
        protocol="openai_chat",
        endpoint_id="a" * 32,
    )
    return SimpleNamespace(
        authorize=lambda: None, denied_hosts=frozenset, profile=profile
    )


def service():
    return net.Service(SITE, lambda req: net.Local(403, b""))


@pytest.mark.parametrize(
    "path",
    [
        "//host/path",
        "/a/..",
        "/a/./b",
        "/a//b",
        "/a/%2e%2e/b",
        "/a\\b",
        "/a?a=b\r\n",
        "http://another",
        "/a#frag",
        "/?a=#x",
    ],
)
def test_url_smuggling(path):
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        net.path_and_query(path)


@pytest.mark.parametrize(
    "name",
    [
        "Host",
        "proxy-authorization",
        "Forwarded",
        "x-forwarded-host",
        "X-Original-URI",
        "Proxy-Connection",
        "TE",
        "Content-Length",
        "Cookie",
        "Transfer-Encoding",
        "Content-Encoding",
        "Connection",
        "Referer",
        "X-Rewrite-URL",
    ],
)
def test_no_forwarded_transport_headers(name):
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        net.upstream_headers({name: "value"}, "model.example.org")


@pytest.mark.parametrize(
    "site",
    [
        "http://model.example.org",
        "https://model.example.org@other.example.org",
        "https://127.0.0.1",
        "https://[::1]",
        "https://model.example.org:8443/../base",
        "https://model.example.org:8443/base?",
        "https://changed.example.org/v1",
    ],
)
def test_service_restrictions(site):
    ctx = context()
    with pytest.raises(Fault):
        net.destination(ctx, net.Service(site, service().check))
    ctx.denied_hosts = lambda: frozenset({"model.example.org"})
    with pytest.raises(Fault):
        net.destination(ctx, service())


@pytest.mark.parametrize(
    "bad",
    [
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "192.168.1.1",
        "::1",
        "::ffff:8.8.8.8",
        "fc00::1",
        "2002:7f00:1::",
        "64:ff9b::a00:1",
        "fe80::1",
        "ff02::1",
        "224.1.1.1",
        "240.1.1.1",
    ],
)
async def test_refuse_entire_mixed_rrset(monkeypatch, bad):
    async def dns(name, port, **_):
        return [(None, None, None, None, (ip, port)) for ip in ("8.8.8.8", bad)]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    with pytest.raises(Fault):
        await policy.resolve_public("model.example.org", 443)


async def test_resolve_public_deduplicates_caches_short_ttl_and_skips_failures(
    monkeypatch,
):
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0
    current = ["8.8.8.8"]
    now = [100.0]

    async def dns(name, port, **_):
        nonlocal calls
        calls += 1
        assert (name, port) == ("model.example.org", 443)
        started.set()
        await release.wait()
        return [(None, None, None, None, (ip, port)) for ip in current]

    monkeypatch.setattr(loop, "getaddrinfo", dns)
    monkeypatch.setattr(policy.time, "monotonic", lambda: now[0])

    # Concurrent lookups deduplicate; cancelling one waiter does not cancel siblings.
    first = asyncio.create_task(policy.resolve_public("model.example.org", 443))
    second = asyncio.create_task(policy.resolve_public("MODEL.EXAMPLE.ORG", 443))
    third = asyncio.create_task(policy.resolve_public("model.example.org", 443))
    await asyncio.wait_for(started.wait(), 2)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    assert await second == ["8.8.8.8"]
    assert await third == ["8.8.8.8"]
    assert calls == 1

    # Within TTL, repeated calls hit cache; approved_url evicts cache for live check.
    current[:] = ["8.8.4.4"]
    assert await policy.resolve_public("model.example.org", 443) == ["8.8.8.8"]
    assert calls == 1
    assert await policy.approved_url("https://model.example.org") == (
        "https://model.example.org"
    )
    assert calls == 2

    # Cached hits still revalidate foreign_address before returning and evict stale entries.
    current[:] = ["8.8.4.4"]
    monkeypatch.setattr(policy, "foreign_address", lambda ip: ip != "8.8.4.4")
    with pytest.raises(Fault, match="ENDPOINT_NOT_PUBLIC"):
        await policy.resolve_public("model.example.org", 443)
    assert calls == 3
    monkeypatch.undo()

    # Re-pin loop/clock to verify expiry and non-caching of mixed/failed lookups.
    monkeypatch.setattr(loop, "getaddrinfo", dns)
    monkeypatch.setattr(policy.time, "monotonic", lambda: now[0])
    current[:] = ["1.1.1.1"]
    assert await policy.resolve_public("model.example.org", 443) == ["1.1.1.1"]
    before = calls
    now[0] += policy._PUBLIC_DNS_TTL + 1
    current[:] = ["8.8.8.8", "127.0.0.1"]
    with pytest.raises(Fault, match="ENDPOINT_NOT_PUBLIC"):
        await policy.resolve_public("model.example.org", 443)
    assert calls == before + 1
    current[:] = ["9.9.9.9"]
    assert await policy.resolve_public("model.example.org", 443) == ["9.9.9.9"]
    assert calls == before + 2


def test_off_host_uses_interface_snapshot_and_falls_back(monkeypatch):
    import ipaddress

    monkeypatch.setattr(
        policy,
        "_linux_host_addresses",
        lambda: {
            ipaddress.ip_address("127.0.0.1"),
            ipaddress.ip_address("203.0.113.10"),
        },
    )
    assert not policy._off_host("127.0.0.1")
    assert not policy._off_host("203.0.113.10")
    assert policy._off_host("8.8.8.8")
    assert not policy.foreign_address("203.0.113.10")
    assert policy.foreign_address("8.8.8.8")

    # Fallback path when interface enumeration is unavailable.
    monkeypatch.setattr(policy, "_linux_host_addresses", lambda: None)
    assert not policy._off_host("127.0.0.1")
    assert policy._off_host("8.8.8.8")


class Writer:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, value):
        self.data.extend(value)

    async def drain(self):
        return

    def close(self):
        self.closed = True

    def is_closing(self):
        return self.closed

    async def wait_closed(self):
        assert self.closed


async def forward(ctx, message, writer):
    peer = asyncio.StreamReader()
    peer.feed_data(
        b"POST / HTTP/1.1\r\nHost: model.example.org\r\nContent-Length: 0\r\n\r\n"
    )
    peer.feed_eof()
    await net.Network(ctx, {})._handle(
        peer, writer, "model.example.org", net.Service(SITE, lambda _: message)
    )


@pytest.mark.parametrize("cleanup", ["normal", "cancel", "error"])
async def test_tool_round_can_continue_during_previous_close(monkeypatch, cleanup):
    ctx = context()
    closing, closed = asyncio.Event(), asyncio.Event()
    streaming, finish = asyncio.Event(), asyncio.Event()
    sent = []

    class Frames(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
            streaming.set()
            await finish.wait()

    @asynccontextmanager
    async def exchange(ctx, service, method, message):
        sent.append(message.body)
        if message.body == b"first":
            yield httpx.Response(200, content=b'data: {"type":"response.completed"}\n\n')
            closing.set()
            await closed.wait()
            if cleanup == "error":
                raise TimeoutError(SECRET)
        else:
            yield httpx.Response(200, stream=Frames())

    monkeypatch.setattr(net, "exchange", exchange)

    async def generate(body, writer):
        await forward(ctx, net.Forward("/responses", body=body, generation=True), writer)

    async with (
        clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as run,
        asyncio.TaskGroup() as group,
    ):
        run.resources.execution_group = object()
        first, second = Writer(), Writer()
        previous = group.create_task(generate(b"first", first))
        await asyncio.wait_for(closing.wait(), 2)
        assert first.closed and b"response.completed" in first.data
        current = group.create_task(generate(b"tool-result", second))
        await asyncio.wait_for(streaming.wait(), 2)
        if cleanup == "cancel":
            previous.cancel()
            with pytest.raises(asyncio.CancelledError):
                await previous
        else:
            closed.set()
            await previous
        assert run.generation_error is None
        # A sibling shares the resource but has its own failure state. Closing
        # the old connection must not let it overtake the live generation.
        async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as sibling:
            rejected = Writer()
            await generate(b"overlap", rejected)
            assert rejected.data.startswith(b"HTTP/1.1 403")
            assert sibling.generation_error == "EXECUTION_RESOURCE_LIMIT"
            assert sibling.resources.limits_hit == {"generation_concurrency"}
        finish.set()
        await current
        assert b"ok" in second.data and run.generation_error is None
        assert sent == [b"first", b"tool-result"]


async def test_codex_tool_continuation_ends_at_complete_sse_frame(monkeypatch):
    ctx = context()
    turn = Turn(ctx.profile.models[0], None, False, "question", None, None, None)
    channel = Channel(ctx, {"OPENAI_API_KEY": SECRET}, turn)
    channel.ready = True
    completed = b'data: {"type":"response.completed","response":{"status":"completed"}}'
    events = []

    class Frames(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"type":"response.output_text.delta","delta":"response.completed"}\n\n'
            yield b'data: {"type":"response.completed","response":{"status":"in_progress"}}\n\n'
            yield completed + b"\ndata: invalid\n\n"
            yield b'data: {"type":"response.output_item.done","item":{"type":"tool_search_call"}}\n\n'
            yield b"event: response.completed\r\n" + completed[:-2]
            yield completed[-2:] + b"\r\n\r"
            events.append("delimiter")
            yield b"\n"
            pytest.fail("The CLI can resume now, without waiting for HTTP EOF")

        async def aclose(self):
            events.append("closed")

    @asynccontextmanager
    async def exchange(*_):
        yield httpx.Response(200, stream=Frames())

    monkeypatch.setattr(net, "exchange", exchange)
    message = net.Forward(
        "/responses", generation=True, on_event=lambda data: channel.event(0, data)
    )
    writer = Writer()
    async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as run:
        run.resources.execution_group = object()
        await forward(ctx, message, writer)
        assert run.generation_error is None
    assert events == ["delimiter", "closed"] and b"tool_search_call" in writer.data


@pytest.mark.parametrize(
    "mime", [None, "application/octet-stream", "text/event-stream"]
)
async def test_generation_observes_split_sse_before_first_acp_text(monkeypatch, mime):
    ctx = context()
    turn = Turn(ctx.profile.models[0], None, False, "question", None, None, None)
    channel = Channel(ctx, {"OPENAI_API_KEY": SECRET}, turn)
    channel.ready = True
    observed = []

    class Frames(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b': ping\r\ndata: not-json\r\n\r\ndata: {"type":"response.created"}\r\n\r\n'
            yield b'event: response.output_text.delta\r\ndata: {"type":"response.out'
            yield b'put_text.delta","delta":"\\nOK"}\r\n\r\n'

    @asynccontextmanager
    async def exchange(*_):
        headers = {"content-type": mime} if mime else {}
        yield httpx.Response(200, headers=headers, stream=Frames())

    class ImmediateCLI(Writer):
        async def drain(self):
            # The real CLI can send session/update while drain is pending.
            observed.append(channel.assistant)

    monkeypatch.setattr(net, "exchange", exchange)
    message = net.Forward(
        "/responses", generation=True, on_event=lambda data: channel.event(0, data)
    )
    writer = ImmediateCLI()
    async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as run:
        await forward(ctx, message, writer)
        assert run.last_kind == "model"
    assert observed[:3] == [False, False, True]
    assert writer.data.count(b"\\nOK") == 1


@pytest.mark.parametrize(
    "status, expected",
    [
        (401, "LOGIN_REQUIRED"),
        (402, "PROVIDER_BALANCE"),
        (403, "PROVIDER_ACCESS_DENIED"),
        (429, "PROVIDER_LIMIT"),
        (502, "PROVIDER_UNAVAILABLE"),
        (504, "NETWORK_TIMEOUT"),
        (400, "PROVIDER_REQUEST_REJECTED"),
        (404, "MODEL_UNAVAILABLE"),
        (200, "PROVIDER_UNAVAILABLE"),
        (None, "PROXY_UNAVAILABLE"),
    ],
)
async def test_generation_failure_beats_cli_diagnostics(monkeypatch, status, expected):
    ctx = context()
    ctx.harness_id = "sample"
    # The synthetic adapter sends no subprocess, but the ACP session needs a cwd.
    monkeypatch.setattr(
        "isolation.process.target",
        lambda: SimpleNamespace(paths=SimpleNamespace(work="/work")),
    )
    output, sent = [], []
    turn = Turn(
        ctx.profile.models[0],
        None,
        False,
        "q",
        output.append,
        None,
        None,
        replace=output.append,
    )

    @asynccontextmanager
    async def exchange(*_):
        sent.append(True)
        if status is None:
            raise proxy.ProxyError(SECRET)
        if status == 200:
            yield httpx.Response(200, content=b'data: {"type":"response.failed"}\n\n')
        else:
            code = "model_not_found" if status == 404 else "unexpected"
            yield httpx.Response(
                status, json={"error": {"code": code, "message": SECRET}}
            )

    async def generate(ctx, secret, current):
        request = net.Forward("/model", generation=True, on_error=refusals(current))
        await forward(ctx, request, Writer())
        current.delta(SECRET)
        current.replace(SECRET)
        if status in (403, 502):
            raise Fault("EMPTY_RESPONSE", 503)

    class Checked(driver.Driver):
        async def verify_program(self, ctx, *, personal=False):
            assert not personal
            ctx.authorize()

    monkeypatch.setattr(net, "exchange", exchange)
    monkeypatch.setattr(driver.managed, "adapter", lambda _: SimpleNamespace(generate=generate))
    with pytest.raises(Fault, match=expected):
        await Checked(None, None).generate(ctx, None, turn)
    assert sent == [True] and not output
    assert turn.feedback.denied == (status == 404)


async def test_auxiliary_rejection_is_not_a_model_failure(monkeypatch):
    @asynccontextmanager
    async def exchange(*_):
        yield httpx.Response(
            403,
            content=b'data: {"type":"response.output_text.delta","delta":"x"}\n\n',
            headers={"content-type": "text/event-stream"},
        )

    events = []
    monkeypatch.setattr(net, "exchange", exchange)
    async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as run:
        await forward(
            context(), net.Forward("/quota", on_event=events.append), Writer()
        )
        assert not events and run.generation_error is None


@pytest.mark.parametrize(
    "name, path, status",
    [
        ("codex", "/v1/responses", 426),
        ("codex", "/backend-api/codex/responses", 426),
        ("codex", "/v1/responses?extra", 403),
        ("opencode", "/v1/responses", 403),
    ],
)
async def test_upgrade_terminates_locally(name, path, status):
    ctx = context()
    network = (
        Channel(ctx, {}, None).network() if name == "codex" else net.Network(ctx, {})
    )
    route = net.Service(SITE, lambda _: pytest.fail("upgrade reached outbound route"))
    peer, output = asyncio.StreamReader(), Writer()
    peer.feed_data(
        f"GET {path} HTTP/1.1\r\nHost: model.example.org\r\n"
        "Connection: Upgrade\r\nUpgrade: websocket\r\n\r\n".encode()
    )
    peer.feed_eof()
    await network._handle(peer, output, "model.example.org", route)
    assert output.closed and output.data.startswith(f"HTTP/1.1 {status} ".encode())


@pytest.mark.parametrize("cause", ["timeout", "close"])
async def test_egress_stops_before_child_is_reaped(monkeypatch, cause):
    waiting, interrupted = asyncio.Event(), asyncio.Event()
    outbound = []

    async def delayed(_):
        waiting.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # A late adapter result is still forbidden after the channel closes.
            interrupted.set()
        return net.Forward("/late")

    def forbidden(*args):
        outbound.append(True)
        raise AssertionError

    monkeypatch.setattr(net, "exchange", forbidden)
    ctx = context()
    network = net.Network(ctx, {})
    proc = Process(ctx.authorize, network)
    reader, output = asyncio.StreamReader(), Writer()
    reader.feed_data(b"GET / HTTP/1.1\r\nHost: model.example.org\r\n\r\n")
    reader.feed_eof()
    task = asyncio.create_task(
        network._handle(reader, output, "model.example.org", net.Service(SITE, delayed))
    )
    network.calls.add(task)
    task.add_done_callback(network.calls.discard)
    await asyncio.wait_for(waiting.wait(), 3)
    async with proc.launch:
        if cause == "timeout":
            await proc._timeout(0)
            assert network.closed and task.cancelling()
        closing = asyncio.create_task(proc.close())
        await asyncio.wait_for(interrupted.wait(), 3)
        assert proc.done and network.closed and not closing.done()
        with pytest.raises(Fault):
            network.authorize()
    await closing
    assert not outbound and not network.calls and output.closed and not network.routes


async def test_intranet_only_dials_approved_private_addresses(monkeypatch):
    ctx = context()
    addresses = ["8.8.8.8", "10.2.3.4"]
    calls = []

    async def dns(host, port, **_):
        assert (host, port) == ("model.example.org", 8443)
        return [(None, None, None, None, (ip, port)) for ip in addresses]

    async def connect(ip, port, *, ssl, server_hostname, **_):
        assert ssl.check_hostname and ssl.verify_mode == 2
        calls.append((ip, port, server_hostname))
        reader = asyncio.StreamReader()
        reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        reader.feed_eof()
        return reader, Writer()

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
    monkeypatch.setattr(asyncio, "open_connection", connect)
    monkeypatch.setenv("no_proxy", "model.example.org")
    pinned = await policy.intranet_target("model.example.org", 8443)
    assert pinned
    ctx.profile = ctx.profile.model_copy(update={"intranet_pin": pinned[1]})
    msg = net.Forward("/chat/completions", body=b"{}")
    for remote in (False, True):
        ctx.remote = remote
        async with net.exchange(ctx, service(), "POST", msg) as response:
            assert response.status_code == 200
    for replacement in (
        ["8.8.8.8"],
        ["10.2.3.5"],
        ["10.2.3.4", "127.0.0.1"],
        ["169.254.169.254"],
        ["100.100.100.200"],
        ["::ffff:10.2.3.4"],
    ):
        addresses[:] = replacement
        with pytest.raises(Fault):
            async with net.exchange(ctx, service(), "POST", msg):
                pytest.fail("changed or forbidden address")
    assert calls == [("10.2.3.4", 8443, "model.example.org")] * 2


async def test_pinned_sni_rebinding_revoke_and_no_redirect(monkeypatch):
    ctx = context()
    queries = []
    writes = []
    answers = ["8.8.8.8", "127.0.0.1", "8.8.8.8", "8.8.8.8"]
    response = (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok"
    )
    revoked = False

    async def resolve(name, port):
        queries.append((name, port))
        return [answers.pop(0)]

    async def connect(ip, port, *, ssl: ssl.SSLContext, server_hostname, **_):
        assert (
            ip == "8.8.8.8" and port == 8443 and server_hostname == "model.example.org"
        )
        assert ssl.check_hostname and ssl.verify_mode == 2
        reader = asyncio.StreamReader()
        reader.feed_data(response)
        reader.feed_eof()
        writer = Writer()
        writes.append(writer)
        if revoked:
            ctx.authorize = lambda: net.allow(False)
        return reader, writer

    monkeypatch.setattr(policy, "resolve_public", resolve)
    monkeypatch.setattr(asyncio, "open_connection", connect)
    monkeypatch.setenv("HTTPS_PROXY", "https://proxy.example.org")
    # Direct connections still pin and revalidate the target under NO_PROXY.
    monkeypatch.setenv("no_proxy", "model.example.org:8443")
    message = net.Forward(
        "/chat/completions", {"authorization": "Bearer " + SECRET}, b"{}"
    )
    async with net.exchange(ctx, service(), "POST", message) as resp:
        assert await net.bounded(resp) == b"ok"
    assert writes[0].closed and writes[0].data.startswith(
        b"POST /base/chat/completions HTTP/1.1\r\n"
    )
    assert b"host: model.example.org:8443\r\n" in writes[0].data.lower()
    with pytest.raises(Fault):
        async with net.exchange(ctx, service(), "POST", message):
            pytest.fail("connected after DNS rebinding")
    response = b"HTTP/1.1 302 Found\r\nLocation: https://other.example.org\r\nContent-Length: 0\r\n\r\n"
    async with net.exchange(ctx, service(), "POST", message) as resp:
        with pytest.raises(Fault):
            await net.bounded(resp)
    revoked = True
    with pytest.raises(Fault):
        async with net.exchange(ctx, service(), "POST", message):
            pytest.fail("request released after revocation")
    assert len(writes) == 3 and all(w.closed for w in writes)
    assert not writes[-1].data and queries == [("model.example.org", 8443)] * 4


async def read(data, encoding="identity"):
    peer = asyncio.StreamReader()
    peer.feed_data(
        b"POST /example HTTP/1.1\r\nHost: model.example.org\r\nContent-Encoding: "
        + encoding.encode()
        + b"\r\nContent-Length: "
        + str(len(data)).encode()
        + b"\r\n\r\n"
        + data
    )
    peer.feed_eof()
    return await net.read_request(h11.Connection(h11.SERVER), peer, "model.example.org")


@pytest.mark.parametrize(
    "encoding,encode",
    [
        ("gzip", gzip.compress),
        ("zstd", zstandard.ZstdCompressor().compress),
        ("zstd", zstandard.ZstdCompressor(write_content_size=False).compress),
    ],
)
async def test_compression_limits_and_trailing_frame(encoding, encode, monkeypatch):
    monkeypatch.setattr(net, "LIMIT", 2048)
    content = b'{"test":true}'
    request = await read(encode(content), encoding)
    assert (
        request.body == content
        and not {"content-length", "content-encoding"} & request.headers.keys()
    )
    for invalid in (encode(b"x" * 8192), encode(content) + encode(content)):
        with pytest.raises((Fault, zstandard.ZstdError)):
            await read(invalid, encoding)
    with pytest.raises(Fault):
        await read(content, "br")


def test_no_ungranted_tools_and_server_selects_key():
    ctx = context()
    scope = Turn(ctx.profile.models[0], None, False, "bound question", None, None, None)
    access = Inference(ctx, {"type": "api", "key": SECRET}, scope)

    def send(data):
        return access.call(
            net.Request(
                "POST",
                "/v1/chat/completions",
                "",
                {
                    "x-forwarded-host": "evil.example.org",
                    "authorization": "Bearer unrelated",
                },
                json.dumps(data).encode(),
            )
        )

    valid = {
        "model": "unit",
        "stream": True,
        "messages": [{"role": "user", "content": scope.prompt}],
    }
    with pytest.raises(Fault):
        send(valid)
    access.active = True
    for change in (
        {"model": "another"},
        {"store": True},
        {"tools": [{"function": {"name": "websearch"}}]},
        {"tools": [{"type": "computer_use"}]},
        {"background": True},
        {"previous_response_id": "another"},
        {"messages": []},
        {"messages": [{"role": "user", "content": "another"}]},
    ):
        with pytest.raises(Fault):
            send({**valid, **change})
    with pytest.raises(Fault):
        access.search(net.Request("POST", "/mcp", "", {}, b"{}"))
    request = send(valid)
    assert isinstance(request, net.Forward)
    assert request.path == "/chat/completions"
    assert request.headers["authorization"] == "Bearer " + SECRET
    assert "x-forwarded-host" not in request.headers
    with pytest.raises(Fault):
        send(valid)


async def test_bounded_rejects_redirect_compression_and_oversize():
    for response in (
        httpx.Response(301),
        httpx.Response(200, headers={"content-encoding": "gzip"}),
        httpx.Response(200, content=b"x" * 65),
    ):
        with pytest.raises(Fault):
            await net.bounded(response, 64)


async def test_native_http_only_for_exact_host_profile(monkeypatch):
    from personal_credentials.models import NativeConnection

    ctx = context()
    address = "http://127.0.0.1:8111/v1"
    upstream = net.Service(address, lambda req: net.Local(403, b""))
    with pytest.raises(Fault):
        net.destination(ctx, upstream)
    ctx.profile = NativeConnection(
        **{**ctx.profile.model_dump(), "base_url": address},
        origin="source",
        source_revision="rev",
        connection_id="c" * 32,
    )
    with pytest.raises(Fault):
        net.destination(ctx, service())

    async def connect(ip, port):
        assert (ip, port) == ("127.0.0.1", 8111)
        reader = asyncio.StreamReader()
        reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        reader.feed_eof()
        return reader, Writer()

    monkeypatch.setattr(asyncio, "open_connection", connect)
    async with net.exchange(
        ctx, upstream, "POST", net.Forward("/chat/completions", body=b"{}")
    ) as response:
        assert response.status_code == 200

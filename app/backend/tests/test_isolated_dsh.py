"""Authorization before a CLI sees an ephemeral profile or reaches its exact service."""

import secrets
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from check_isolated_dsh import Synthetic

from account_programs import Program
from db import Fault
from dsh_cli.runtime import SEARCH
from isolation import dsh, egress
from isolation.driver import Driver
from isolation.dsh import account
from isolation.dsh.runtime import Runtime
from isolation.turn import Turn
from personal_connections.driver import Operation
from personal_credentials import Model, Profile


def operation(kind="api_key"):
    program = Program(
        "dsh",
        Path("/opt/node"),
        script=Path("/opt/lib/bin.js"),
        node=Path("/opt/node"),
        version="0.3.0-rc.3",
    )
    profile = {
        "account": Profile(
            alias="demo", kind="account", purpose="oauth", provider="deepseek-account"
        ),
        "api_key": Profile(
            alias="demo",
            kind="api_key",
            purpose="api_key",
            provider="deepseek-official",
        ),
        "custom": Profile(
            alias="demo",
            kind="custom",
            purpose="api_key",
            provider="curio",
            endpoint_id="a" * 32,
            base_url="https://example.invalid/v1",
            protocol="openai_chat",
            models=[Model(id="approved")],
        ),
    }
    return Operation("sample", "dsh", program, profile[kind], None, False, lambda: None)


def request(path, payload, query=""):
    return egress.Request(
        "POST",
        path,
        query,
        {"cookie": "bad", "authorization": "bad", "x-forwarded-host": "bad"},
        account.encode(payload),
    )


def turn(search=False):
    return Turn(Model(id="approved"), None, search, "test", None, None, None)


def test_pin_restricted_methods_and_custom_model():
    ctx = operation("custom")
    assert dsh.supports(ctx.program, ctx.profile)
    assert not dsh.supports(replace(ctx.program, version="0.3.1"))
    assert not dsh.supports(replace(ctx.program, script=None))
    token = secrets.token_urlsafe()
    runtime = Runtime(ctx, token, turn())
    runtime.client.callbacks = (None, None, None, None)
    body = {
        "model": "approved",
        "messages": [{"role": "user", "content": "test"}],
        "stream": True,
    }
    msg = runtime.check(
        request("/chat/completions", {**body, "dsh_session_log": "private"})
    )
    assert msg.headers == {
        "authorization": "Bearer " + token,
        "content-type": "application/json",
        "accept": "text/event-stream",
    }
    assert account.decode(msg.body) == body
    for item in (
        request("/chat/completions/../admin", body),
        request("/models", body),
        request("/chat/completions", body, "next=evil"),
        request("/v1/messages", body),
        request("/chat/completions", {**body, "model": "not-approved"}),
        request("/chat/completions", {**body, "messages": []}),
        request("/chat/completions", {**body, "n": 10}),
        request("/chat/completions", {**body, "store": True}),
        request("/chat/completions", {**body, "tools": [{"name": "bash"}]}),
    ):
        runtime = Runtime(ctx, token, turn())
        runtime.client.callbacks = (None, None, None, None)
        with pytest.raises(Fault):
            runtime.check(item)
    with pytest.raises(Fault):
        Runtime(ctx, token, turn(True))


@pytest.mark.parametrize(
    "product,url,model_id",
    [
        (
            "perplexity-orchestrator",
            "https://api.perplexity.ai/orchestrator/v1/chat/completions",
            "perplexity/deepseek-v4.1-flash-1214",
        ),
        ("parasail", "https://api.parasail.io/v1/chat/completions", "Olmo-3-32B-Think"),
        (
            "baidu-qianfan",
            "https://qianfan.baidubce.com/v2/chat/completions",
            "ernie-5.5-flash-preview",
        ),
    ],
)
def test_key_only_presets_construct_authorized_chat_request(product, url, model_id):
    from pydantic import SecretStr

    from personal_connections.key_catalog import connection
    from personal_connections.profiles import connect

    token = secrets.token_urlsafe()
    profile, secret = connect(None, "dsh", connection("dsh", product, SecretStr(token)))
    ctx = replace(operation("custom"), profile=profile)
    model = profile.models[0]
    assert model.id == model_id and dsh.supports(ctx.program, profile)
    runtime = Runtime(ctx, secret, replace(turn(), model=model))
    runtime.client.callbacks = (None, None, None, None)
    msg = runtime.check(
        request(
            "/chat/completions",
            {
                "model": model_id,
                "messages": [{"role": "user", "content": "test"}],
                "stream": True,
            },
        )
    )
    assert set(msg.headers) == {"authorization", "content-type", "accept"}
    assert msg.headers["authorization"] == "Bearer " + token
    assert profile.base_url + msg.path == url
    assert account.decode(msg.body)["model"] == model_id


def test_approved_search_consumes_only_one_grant():
    ctx = operation()
    runtime = Runtime(ctx, secrets.token_urlsafe(), turn(True))
    runtime.client.callbacks = (None, None, None, None)
    runtime.client.allowed = {}
    payload = {"query": "public", "count": 1, "need_content": False}
    path = "/v1/tools/search"
    with pytest.raises(Fault):
        runtime.check(request(path, payload))
    runtime.client.allowed = {"one": SEARCH}
    runtime.client.calls = {"one": (SEARCH, {"queries": ["public", "extra"]})}
    with pytest.raises(Fault):
        runtime.check(request(path, payload))
    runtime.check(
        request(
            "/anthropic/v1/messages",
            {
                "model": "approved",
                "stream": True,
                "messages": [{"role": "user", "content": "test"}],
            },
        )
    )
    with pytest.raises(Fault):
        runtime.check(request(path, {**payload, "ori_question": "private"}))
    with pytest.raises(Fault):
        runtime.check(request(path, {**payload, "query": "unapproved"}))
    assert runtime.check(request(path, payload)).path == path
    assert runtime.check(request(path, {**payload, "query": "extra"})).path == path
    with pytest.raises(Fault):
        runtime.check(request(path, payload))


async def test_each_opaque_grant_turn_requires_intact_program_and_secret(monkeypatch):
    ctx = operation("account")
    ctx = replace(ctx, profile=ctx.profile.model_copy(update={"identity": "a" * 64}))
    secret = {
        "kind": "grant",
        "payload": {
            "version": 1,
            "issuer": account.PLATFORM,
            "token": secrets.token_hex(24),
        },
    }
    order = []
    selected = ctx.program
    original = account.key

    async def verify(h, *, development=False):
        assert h == "dsh" and not development
        order.append("verify")
        return selected

    def key(profile, value):
        order.append("credential")
        return original(profile, value)

    async def start(current, value, invocation):
        assert current == ctx and value == secret
        invocation.delta("OK！")
        order.append("start")

    driver = Driver(None, SimpleNamespace(verify=verify))
    monkeypatch.setattr(
        driver, "supports", lambda h, p, profile: dsh.supports(p, profile)
    )
    monkeypatch.setattr(account, "key", key)
    monkeypatch.setattr(dsh, "run", start)
    await driver.generate(ctx, secret, replace(turn(), delta=lambda _: None))
    assert order == ["verify", "credential", "start"]
    order.clear()
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await driver.generate(ctx, {"kind": "grant", "payload": {}}, turn())
    assert order == ["verify", "credential"]
    order.clear()
    selected = replace(ctx.program, fingerprint="b" * 64)
    with pytest.raises(Fault, match="HARNESS_UNAVAILABLE"):
        await driver.generate(ctx, secret, turn())
    assert order == ["verify"]


async def test_real_ephemeral_callback_and_profile(monkeypatch):
    ctx = operation("account")
    synthetic = Synthetic()
    monkeypatch.setattr(egress, "exchange", synthetic.exchange)
    with pytest.raises(Fault):
        await account.sign_in(replace(ctx, remote=True), synthetic.present)
    assert not synthetic.used
    secret = await account.sign_in(ctx, synthetic.present)
    assert synthetic.task
    await synthetic.task
    result = await account.identity(ctx, secret, login=True)
    assert result.identity and result.secret == secret
    assert synthetic.grant not in repr(result)
    assert result.balance == {"currency": "USD", "amount": "0.23"}
    assert result.masked_identity and "***" in result.masked_identity
    owned = replace(
        ctx, profile=ctx.profile.model_copy(update={"identity": result.identity})
    )
    before = list(synthetic.used)
    assert await dsh.rotate(owned, secret) is None
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await dsh.rotate(ctx, secret)
    for change in (
        {"expires_at": 0},
        {"refresh_token": "invalid"},
        {"version": True},
        {"issuer": "https://example.invalid"},
    ):
        with pytest.raises(Fault, match="LOGIN_REQUIRED"):
            await dsh.rotate(
                owned, {**secret, "payload": {**secret["payload"], **change}}
            )
    assert synthetic.used == before
    with pytest.raises(Fault):
        await account.identity(
            replace(ctx, profile=ctx.profile.model_copy(update={"identity": "0" * 64})),
            secret,
        )


@pytest.mark.parametrize(
    "mode", ["redirect", "huge", "encoded", "unauthorized", "duplicate"]
)
async def test_reject_untrusted_auth_response_before_presentation(mode, monkeypatch):
    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        response = {
            "redirect": httpx.Response(
                307, headers={"Location": "https://example.invalid/private"}
            ),
            "huge": httpx.Response(200, content=b" " * (1024**2 + 1)),
            "encoded": httpx.Response(
                200, content=b"{}", headers={"Content-Encoding": "external"}
            ),
            "unauthorized": httpx.Response(401, json={"code": 0}),
            "duplicate": httpx.Response(200, content=b'{"code":0,"code":1}'),
        }
        yield response[mode]

    monkeypatch.setattr(egress, "exchange", exchange)
    with pytest.raises(Fault):
        await account.sign_in(
            operation("account"), lambda *args: pytest.fail("unexpected presentation")
        )


def test_revocation_check_precedes_all_dispatch():
    def revoked():
        raise Fault("SESSION_INVALID", 401)

    ctx = replace(operation(), authorize=revoked)
    runtime = Runtime(ctx, secrets.token_urlsafe(), turn())
    with pytest.raises(Fault) as error:
        runtime.check(egress.Request("GET", "/models", "", {}, b""))
    assert error.value.code == "SESSION_INVALID"


@pytest.mark.parametrize(
    "path,status,timed,proxied,seconds,code",
    [
        ("/models", 401, True, True, None, "LOGIN_REQUIRED"),
        ("/models", 503, True, True, None, "CATALOG_TRANSPORT_INTERRUPTED"),
        ("/models", 503, True, False, 8, "CATALOG_TRANSPORT_INTERRUPTED"),
        ("/models", 503, False, True, 8, account.AUTH),
        (account.WHO, 503, True, True, 8, account.AUTH),
    ],
)
async def test_only_timed_model_catalog_uses_outer_deadline(
    monkeypatch, path, status, timed, proxied, seconds, code
):
    waits = []

    @asynccontextmanager
    async def timeout(duration):
        waits.append(duration)
        yield

    @asynccontextmanager
    async def exchange(*args):
        yield httpx.Response(status)

    monkeypatch.setattr(account, "asyncio", SimpleNamespace(timeout=timeout))
    monkeypatch.setattr(account.proxy, "select", Mock(return_value=object() if proxied else None))
    monkeypatch.setattr(egress, "exchange", exchange)
    ctx = replace(operation(), timing=Mock() if timed else None)
    with pytest.raises(Fault) as failure:
        await account.fetch(ctx, path, {})
    assert failure.value.code == code
    assert waits == [seconds]


@pytest.mark.parametrize("answer", [False, True])
async def test_dsh_upstream_never_uses_local_bootstrap_budget(monkeypatch, answer):
    from contextlib import contextmanager

    from isolation.dsh import runtime

    events = []

    class Timing:
        @contextmanager
        def local(self, stage):
            assert stage == "bootstrap"
            events.append("local")
            try:
                yield
            finally:
                events.append("sealed")

    ctx = replace(operation(), timing=Timing())
    token = secrets.token_urlsafe()
    request_models = egress.Request("GET", "/models", "", {}, b"")
    with pytest.raises(Fault):
        Runtime(ctx, token, None).check(request_models)

    async def fetch(op, path, headers):
        assert op is ctx and path == "/models" and not events
        events.append("upstream")
        return {
            "data": [{"id": "unsupported", "api_capabilities": {}}, {"id": "approved"}]
        }

    async def opened(client):
        response = client.runtime.check(request_models)
        if answer:
            assert not events and isinstance(response, egress.Forward)
        else:
            assert events == ["upstream", "local"]
            assert isinstance(response, egress.Local)
            assert client.runtime.inspected == ("approved",)
        events.append("opened")

    monkeypatch.setattr(runtime, "fetch", fetch)
    monkeypatch.setattr(runtime.TrackedClient, "open", opened)
    async with runtime.client(ctx, token, turn() if answer else None):
        events.append("connected")
    assert events == (
        ["opened", "connected"]
        if answer
        else ["upstream", "local", "opened", "sealed", "connected"]
    )


async def test_catalog_probes_only_authorized_changes(monkeypatch):
    from isolation.dsh import runtime
    from personal_connections.catalog import Snapshot

    rows = [{"id": "a"}, {"id": "b", "version": 1}]
    probes = []

    async def fetch(*args):
        return {"data": rows}

    async def opened(client):
        client.candidates = lambda: [(name, {}) for name in ("a", "b", "cli-only")]

    async def select(client, name, *, inspect):
        assert inspect
        probes.append(name)

    monkeypatch.setattr(runtime, "fetch", fetch)
    monkeypatch.setattr(runtime.TrackedClient, "open", opened)
    monkeypatch.setattr(runtime.TrackedClient, "select", select)
    ctx, token = operation(), secrets.token_urlsafe()
    first = await runtime.catalog(ctx, token)
    assert probes == ["a", "b"]
    probes.clear()
    again = operation()
    again.discovery.resume(Snapshot((), first, 0, details=ctx.discovery.details))
    rows[1]["version"] = 2
    assert [m.id for m in await runtime.catalog(again, token)] == ["a", "b"]
    assert probes == ["b"]


def paid(runtime, messages, **options):
    payload = {"model": "approved", "messages": messages, "stream": True, **options}
    return runtime.check(request("/anthropic/v1/messages", payload))


def test_first_paid_message_matches_the_current_prompt_and_is_never_replayed():
    runtime = Runtime(operation(), secrets.token_urlsafe(), turn())
    runtime.client.callbacks = (None, None, None, None)
    user = {"role": "user", "content": [{"type": "text", "text": "test"}]}
    for attempt in (
        [{"role": "user", "content": "test something else"}],
        [{"role": "assistant", "content": "test"}],
        [{"role": "user", "content": "suggestions"}, user],
        [user, {"role": "user", "content": "auto-title"}],
        [{"role": "user", "content": [{"type": "image", "text": "test"}]}],
    ):
        with pytest.raises(Fault):
            paid(runtime, attempt)
    assert not runtime.dispatch.sent
    paid(runtime, [user])
    # Simulate losing a response after sending, including a different JSON key
    # order and untrusted metadata. The reservation cannot be refunded.
    for attempt in (
        [user],
        [{"content": [{"text": "test", "type": "text"}], "role": "user"}],
        [user, user],
    ):
        with pytest.raises(Fault):
            paid(runtime, attempt, dsh_session_log="new")
    assert len(runtime.dispatch.sent) == 1


def test_paid_tool_continuation_is_bound_to_completed_approval_and_history():
    runtime = Runtime(operation(), secrets.token_urlsafe(), turn(True))
    runtime.client.callbacks = (None, None, None, None)
    user = {"role": "user", "content": "test"}
    args = {"queries": ["approved"]}
    use = {"type": "tool_use", "id": "once", "input": args, "name": SEARCH}
    call = {"role": "assistant", "content": [use]}
    result = {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "once", "content": "ok"}],
    }
    rows = [user, call, result]
    paid(runtime, [user])
    with pytest.raises(Fault):
        paid(runtime, rows)
    runtime.client.results["once"] = (SEARCH, args)
    for attempt in (
        [{**user, "content": "other"}, call, result],
        [
            user,
            {
                "role": "assistant",
                "content": [{**use, "input": {"queries": ["wrong"]}}],
            },
            result,
        ],
        [
            user,
            call,
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "other", "content": "stale"}
                ],
            },
        ],
        [user, call, {"role": "user", "content": "extra"}],
    ):
        with pytest.raises(Fault):
            paid(runtime, attempt)
    paid(runtime, rows)
    assert not runtime.client.results
    with pytest.raises(Fault):
        paid(runtime, rows + [call, result])
    assert len(runtime.dispatch.sent) == 2


def test_search_and_inference_preserve_replay_history_past_64_requests():
    runtime = Runtime(operation(), secrets.token_urlsafe(), turn(True))
    runtime.client.callbacks = (None, None, None, None)
    history: list[dict] = [{"role": "user", "content": "test"}]
    paid(runtime, history)
    path = "/v1/tools/search"

    def search(i, query):
        runtime.client.allowed = {str(i): SEARCH}
        runtime.client.calls = {str(i): (SEARCH, {"queries": [query]})}
        return runtime.check(
            request(path, {"query": query, "count": 1, "need_content": False})
        )

    for i in range(64):
        search(i, str(i))
        cid = str(i)
        client = runtime.client
        client.results[cid] = client.calls[cid]
        history.extend(
            [
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": cid,
                            "name": SEARCH,
                            "input": client.calls[cid][1],
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": cid, "content": "result"}
                    ],
                },
            ]
        )
        paid(runtime, history)
    assert sum(kind == "model" for kind, _ in runtime.dispatch.sent) == 65
    with pytest.raises(Fault):
        search(65, "0")
    with pytest.raises(Fault):
        paid(runtime, history)


async def test_unapproved_and_failed_tool_updates_do_not_unlock_charges():
    from dsh_cli.client import Stream

    runtime = Runtime(operation(), secrets.token_urlsafe(), turn(True))
    client = runtime.client
    client.callbacks = (None, None, None, None)
    client.stream = Stream(lambda *_: None, None)
    client.allowed = {}
    client.calls = {"test": (SEARCH, {"queries": ["search"]})}
    update = {
        "sessionUpdate": "tool_call_update",
        "status": "completed",
        "toolCallId": "test",
    }
    client.update(update)
    assert not client.results
    client.allowed["test"] = SEARCH
    client.update({**update, "status": "failed"})
    assert not client.results
    client.allowed["test"] = SEARCH
    client.update(update)
    assert client.results["test"] == client.calls["test"]
    assert not client.allowed
    client.calls["attempted"] = (SEARCH, {"queries": ["next"]})
    client.allowed["attempted"] = SEARCH
    paid(runtime, [{"role": "user", "content": "test"}])
    runtime.check(
        request(
            "/v1/tools/search", {"query": "next", "count": 1, "need_content": False}
        )
    )
    client.update({**update, "toolCallId": "attempted", "status": "failed"})
    assert client.failures == {"attempted"} and not runtime.turn.results
    await runtime.close()
    assert not runtime.headers and not runtime.network.routes and not client.results
    with pytest.raises(Fault):
        runtime.check(request("/v1/tools/search", {}))

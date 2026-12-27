"""MU-07. Real OpenCode and real private IPC. Explicit binary required, no upstream."""

import asyncio
import hashlib
import json
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from check_isolated_codex import sse as responses_stream
from check_isolated_dsh import sse as messages_stream
from reviewed_program import reviewed

from attachments import BlobStore, ToolEnv
from db import Fault, Settings, uid
from isolation import egress, opencode
from isolation.probe import probe_program
from isolation.process import installed
from isolation.turn import Turn
from personal_connections.driver import Operation
from personal_credentials import Model, Profile
from reader_broker import AuthorizedBlob, ReaderBroker


@pytest.fixture(scope="module")
def program():
    assert installed()
    entry = Path(os.environ["CURIO_TEST_OPENCODE"]).resolve(strict=True)
    p = reviewed("opencode", entry)
    assert opencode.supports(p)
    return p


def completion(model, text="", tool=None):
    if tool:
        calls = [
            {
                "index": 0,
                "id": "call_" + tool[0],
                "type": "function",
                "function": {"name": tool[0], "arguments": json.dumps(tool[1])},
            }
        ]
        deltas = [{"role": "assistant", "tool_calls": calls}, {}]
    else:
        deltas = [{"role": "assistant", "content": part} for part in ("结果", text)] + [
            {}
        ]
    chunks = []
    for delta in deltas:
        choice = {
            "index": 0,
            "delta": delta,
            "finish_reason": None if delta else ("tool_calls" if tool else "stop"),
        }
        payload = {
            "id": "chatcmpl-synthetic",
            "object": "chat.completion.chunk",
            "model": model,
            "created": 1,
            "choices": [choice],
            "usage": {"completion_tokens": 5, "total_tokens": 14, "prompt_tokens": 9},
        }
        chunks.append(b"data: " + json.dumps(payload).encode() + b"\n\n")
    return httpx.Response(
        200,
        content=b"".join(chunks) + b"data: [DONE]\n\n",
        headers={"content-type": "text/event-stream"},
    )


class Fixture:
    def __init__(self):
        self.people = {}
        self.tool_calls = []
        self.mode = "normal"
        self.requests = []

    def session(self, program, kind, who, provider="opencode"):
        secret = secrets.token_urlsafe(39)
        params = {}
        if kind == "custom":
            provider = "ct-custom"
            params.update(
                endpoint_id=uid().replace("-", ""),
                base_url="https://model.example.org/v1",
                protocol="openai_chat",
                models=[Model(id="test-model")],
            )
        p = Profile(
            kind=kind,
            alias="同名连接",
            purpose="oauth"
            if kind == "console"
            else "anonymous"
            if kind == "free"
            else "api_key",
            provider=provider,
            **params,
        )
        person = SimpleNamespace(
            key=secret,
            text=who,
            ref=secrets.token_urlsafe(10),
            code="TEST-" + who,
            ctx=Operation(uid(), "opencode", program, p, None, True, lambda: None),
            org=uid(),
            user=uid(),
            calls=0,
            flow=[],
            used=False,
        )
        self.people[person.ctx.owner] = person
        return person

    def auth(self, actor, method, msg):
        headers = msg.headers
        if msg.path == "/console/auth/device/code":
            assert method == "POST" and not actor.flow
            actor.flow.append("issue")
            return httpx.Response(
                200,
                json={
                    "user_code": actor.code,
                    "device_code": actor.ref,
                    "interval": 1,
                    "expires_in": 240,
                    "verification_uri": "https://opencode.ai/authorize",
                    "verification_uri_complete": "https://opencode.ai/authorize?user_code="
                    + actor.code,
                },
            )
        if msg.path == "/console/auth/device/token":
            assert (
                method == "POST"
                and actor.flow == ["issue"]
                and json.loads(msg.body)["device_code"] == actor.ref
            )
            actor.flow.append("redeem")
            return httpx.Response(
                200,
                json={
                    "access_token": actor.key,
                    "refresh_token": secrets.token_urlsafe(32),
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        assert method == "GET" and headers.get("authorization") == "Bearer " + actor.key
        if msg.path == "/console/api/user":
            return httpx.Response(
                200,
                json={
                    "id": actor.user,
                    "email": "test@example.invalid",
                    "name": "Demo",
                },
            )
        assert msg.path == "/console/api/orgs"
        return httpx.Response(
            200, json=[{"id": actor.org, "name": "Dept", "role": "member"}]
        )

    def inference(self, actor, ctx, header, data):
        actor.calls += 1
        self.requests.append((actor.text, data))
        assert actor.key not in json.dumps(data)
        if ctx.profile.purpose != "anonymous":
            assert header.get("authorization") == "Bearer " + actor.key
            if ctx.profile.purpose == "oauth":
                assert header["x-org-id"] == actor.org
        else:
            assert "authorization" not in header
        if self.mode == "tools":
            names = {tool["function"]["name"] for tool in data.get("tools", [])}
            assert names == {"curio_read_attachment", "websearch"}
            if actor.calls == 1:
                return completion(
                    "test-model",
                    tool=("curio_read_attachment", {"attachment_id": actor.aid}),
                )
            if actor.calls == 2:
                assert actor.marker in json.dumps(data["messages"][-1])
                self.tool_calls.append("read")
                return completion(
                    "test-model", tool=("websearch", {"query": "Python 3"})
                )
            assert actor.calls == 3 and "search-success" in json.dumps(
                data["messages"][-1]
            )
        elif self.mode == "workbench":
            # The full answer path includes workspace tools. Check the
            # upstream request after filtering unauthorized native tools.
            from opencode.runtime import WORK_TOOLS

            names = {tool["function"]["name"] for tool in data["tools"]}
            required = {"curio_read_attachment", "runtime_execute_code", "runtime_delegate_task"}
            assert required <= names <= required | WORK_TOOLS
        else:
            assert not data.get("tools")
        return completion(data["model"], actor.text)

    @asynccontextmanager
    async def exchange(self, ctx, service, method, msg):
        ctx.authorize()
        actor = self.people[ctx.owner]
        if msg.path.startswith("/console/"):
            assert service.upstream == "https://opencode.ai"
            yield self.auth(actor, method, msg)
            return
        data = json.loads(msg.body)
        if msg.path == "/mcp":
            assert (
                self.mode == "tools"
                and method == "POST"
                and service.upstream == "https://mcp.exa.ai"
            )
            assert data["params"]["arguments"]["query"] == "Python 3"
            assert "authorization" not in msg.headers
            self.tool_calls.append("search")
            record = (
                "Title: Demo\nURL: https://docs.example.org/demo\nText: search-success"
            )
            result = {
                "jsonrpc": "2.0",
                "id": data["id"],
                "result": {"content": [{"type": "text", "text": record}]},
            }
            yield httpx.Response(
                200,
                content="event: message\ndata: " + json.dumps(result) + "\n\n",
                headers={"content-type": "text/event-stream"},
            )
            return
        assert method == "POST"
        if ctx.profile.kind == "custom":
            assert (
                service.upstream == ctx.profile.base_url
                and msg.path == "/chat/completions"
            )
        elif ctx.profile.kind == "provider":
            assert (
                service.upstream == "https://api.deepseek.com"
                and msg.path == "/chat/completions"
            )
        else:
            assert service.upstream == "https://opencode.ai" and msg.path in (
                "/inference/openai/v1/chat/completions",
                "/inference/go/openai/v1/chat/completions",
            )
        yield self.inference(actor, ctx, msg.headers, data)


async def connect(person):
    ctx = person.ctx
    secret = None
    if ctx.profile.purpose == "oauth":
        shown = []
        result = await opencode.login(
            ctx, lambda url, code, **kwargs: shown.append((url, code)), None
        )
        assert shown == [
            ("https://opencode.ai/authorize?user_code=" + person.code, person.code)
        ]
        assert person.flow == ["issue", "redeem"]
        secret = result.secret
        assert secret["access"] == person.key and result.identity
    else:
        if ctx.profile.purpose == "api_key":
            secret = {"type": "api", "key": person.key}
        result = await opencode.inspect(ctx, secret)
    assert result.models and person.key not in str(result.models)
    profile = ctx.profile.model_copy(
        update={"identity": result.identity, "models": result.models}
    )
    person.ctx = replace(ctx, profile=profile)
    person.secret = secret
    if profile.kind == "free":
        assert all(m.billing == "free" for m in result.models)
    return next(
        (m for m in result.models if m.id.endswith("/deepseek-v4.1-flash")),
        result.models[0],
    )


async def generate(person, model, *, broker=None, token=None, prefix="结果"):
    out = []
    turn = Turn(
        model,
        "default",
        bool(token),
        "提问-" + person.text,
        out.append,
        lambda *_: None,
        lambda: None,
        reader=broker.sock_path if broker else None,
        token=token,
        broker=broker,
    )
    await opencode.generate(person.ctx, person.secret, turn)
    assert "".join(out) == prefix + person.text
    if token:
        assert turn.results == {
            "read": "supported",
            "search": "supported",
            "read_search": "supported",
        }


async def test_parallel_device_login_and_own_acp(program, monkeypatch):
    assert await probe_program(program) == program.version
    service = Fixture()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    a, b = (service.session(program, "console", who) for who in ("ALPHA", "BRAVO"))
    x, y = await asyncio.gather(connect(a), connect(b))
    assert a.ctx.profile.identity != b.ctx.profile.identity
    await asyncio.gather(generate(a, x), generate(b, y))
    assert a.calls == b.calls == 1
    with pytest.raises(Fault, match="OPENCODE_AUTH"):
        await opencode.generate(
            a.ctx, b.secret, Turn(x, None, False, "", None, None, None)
        )
    assert a.calls == b.calls == 1
    initial = a.ctx.profile.identity
    assert (await opencode.inspect(a.ctx, a.secret)).identity == initial
    a.user = uid()
    with pytest.raises(Fault, match="OPENCODE_AUTH"):
        await opencode.inspect(a.ctx, a.secret)


@pytest.mark.parametrize("kind", ["provider", "free"])
async def test_builtin_and_no_key(program, monkeypatch, kind):
    service = Fixture()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    actor = service.session(
        program, kind, "BRAVO", "deepseek" if kind == "provider" else "opencode"
    )
    await generate(actor, await connect(actor))
    assert actor.calls == 1


def interactions_stream(model, text, *, tool=None):
    interaction = {
        "id": "v1_test",
        "model": model,
        "object": "interaction",
        "status": "completed",
        "usage": {
            "total_tokens": 13,
            "total_input_tokens": 8,
            "total_output_tokens": 5,
        },
    }
    events = [
        (
            "interaction.status_update",
            {"interaction_id": "v1_test", "status": "in_progress"},
        ),
        ("step.start", {"index": 0, "step": {"type": "model_output"}}),
        ("step.delta", {"index": 0, "delta": {"type": "text", "text": "结果"}}),
        ("step.delta", {"index": 0, "delta": {"type": "text", "text": text}}),
        ("step.stop", {"index": 0}),
        ("interaction.completed", {"interaction": interaction}),
    ]
    if tool:
        step = {
            "type": "function_call",
            "id": "call_abc",
            "name": tool[0],
            "arguments": tool[1],
        }
        events[1:4] = [("step.start", {"index": 0, "step": step})]
    data = "".join(
        f"event: {name}\ndata: {json.dumps(dict(body, event_type=name))}\n\n"
        for name, body in events
    )
    return httpx.Response(
        200, content=data, headers={"content-type": "text/event-stream"}
    )


@pytest.mark.parametrize(
    "vendor,host,path",
    [
        ("openai", "api.openai.com", "/v1/responses"),
        ("anthropic", "api.anthropic.com", "/v1/messages?beta=true"),
        ("google", "generativelanguage.googleapis.com", "/v1beta/interactions"),
        ("deepseek", "api.deepseek.com", "/chat/completions"),
        (
            "alibaba-cn",
            "dashscope.aliyuncs.com",
            "/compatible-mode/v1/chat/completions",
        ),
        (
            "alibaba",
            "dashscope-intl.aliyuncs.com",
            "/compatible-mode/v1/chat/completions",
        ),
        ("zhipuai", "open.bigmodel.cn", "/api/paas/v4/chat/completions"),
        ("zai", "api.z.ai", "/api/paas/v4/chat/completions"),
        ("moonshotai-cn", "api.moonshot.cn", "/v1/chat/completions"),
        ("moonshotai", "api.moonshot.ai", "/v1/chat/completions"),
    ],
)
async def test_provider_routes_with_real_client(
    program, monkeypatch, vendor, host, path
):
    fixture = Fixture()
    a, b = (
        fixture.session(program, "provider", prefix + vendor, vendor)
        for prefix in ("KEY-", "OTHER-")
    )
    assert a.key != b.key and a.ctx.owner != b.ctx.owner
    models = {}

    @asynccontextmanager
    async def upstream(ctx, service, method, msg):
        actor = fixture.people[ctx.owner]
        other = a if actor is b else b
        model = models[ctx.owner]
        assert ctx.owner == actor.ctx.owner and method == "POST"
        assert service.upstream == "https://" + host and msg.path == path
        name = {"google": "x-goog-api-key", "anthropic": "x-api-key"}.get(
            vendor, "authorization"
        )
        assert (
            msg.headers[name]
            == ("Bearer " if name == "authorization" else "") + actor.key
        )
        data = json.loads(msg.body)
        assert "prompt_cache_key" not in data
        assert actor.key.encode() not in msg.body and actor.text.encode() in msg.body
        assert (
            other.text.encode() not in msg.body and other.key.encode() not in msg.body
        )
        assert other.key not in str(msg.headers)
        assert data["model"] == model.id.split("/", 1)[-1] and data["stream"] is True
        actor.calls += 1
        if vendor == "openai":
            yield responses_stream(None, actor.text)
        elif vendor == "anthropic":
            assert msg.headers["anthropic-version"] == "2023-06-01"
            yield messages_stream(data["model"], True, "结果" + actor.text)
        elif vendor == "google":
            yield interactions_stream(data["model"], actor.text)
        else:
            yield completion(data["model"], actor.text)

    monkeypatch.setattr(egress, "exchange", upstream)
    x, y = await asyncio.gather(connect(a), connect(b))
    models.update({a.ctx.owner: x, b.ctx.owner: y})
    prefix = "合成" if vendor == "openai" else "结果"
    await asyncio.gather(generate(a, x, prefix=prefix), generate(b, y, prefix=prefix))
    assert a.calls == b.calls == 1


async def test_custom_real_reader_and_search(program, monkeypatch, tmp_path):
    fixture = Fixture()
    fixture.mode = "tools"
    monkeypatch.setattr(egress, "exchange", fixture.exchange)
    a = fixture.session(program, "custom", "CHARLIE")
    model = await connect(a)
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    a.marker = secrets.token_hex(16)
    a.aid = uid()
    raw = a.marker.encode()
    store.object_path(a.aid).write_bytes(raw)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    await broker.start()
    assert broker.ready
    run = uid()
    token = broker.register_run(
        run,
        uid(),
        1,
        [
            AuthorizedBlob(
                a.aid, a.aid, hashlib.sha256(raw).hexdigest(), "txt", "available"
            )
        ],
    )
    try:
        await generate(a, model, broker=broker, token=token)
        assert fixture.tool_calls == ["read", "search"] and a.calls == 3
        assert not broker._native_sessions
    finally:
        broker.revoke_run(run)
        await broker.close()


@pytest.mark.parametrize("vendor", ["openai", "anthropic", "google"])
async def test_native_tool_continuation_per_protocol(vendor, program, monkeypatch):
    service = Fixture()
    service.mode = "tools"
    actor = service.session(program, "provider", "SYNTHETIC", vendor)

    @asynccontextmanager
    async def upstream(ctx, srv, method, msg):
        if msg.path == "/mcp":
            async with service.exchange(ctx, srv, method, msg) as reply:
                yield reply
            return
        actor.calls += 1
        assert actor.calls <= 2
        tool = ("websearch", {"query": "Python 3"}) if actor.calls == 1 else None
        data = json.loads(msg.body)
        if not tool:
            assert b"search-success" in msg.body
        if vendor == "openai":
            call = (
                {
                    "id": "fc_abc",
                    "call_id": "call_abc",
                    "type": "function_call",
                    "name": tool[0],
                    "arguments": json.dumps(tool[1]),
                    "status": "completed",
                }
                if tool
                else None
            )
            yield responses_stream(call, actor.text)
        elif vendor == "anthropic":
            yield messages_stream(data["model"], True, "结果" + actor.text, tool=tool)
        else:
            yield interactions_stream(data["model"], actor.text, tool=tool)

    monkeypatch.setattr(egress, "exchange", upstream)
    model = await connect(actor)
    result = []
    turn = Turn(
        model,
        "default",
        True,
        "提问-" + actor.text,
        result.append,
        lambda *_: None,
        lambda: None,
    )
    await opencode.generate(actor.ctx, actor.secret, turn)
    assert service.tool_calls == ["search"] and actor.calls == 2
    assert "".join(result).endswith(actor.text)


async def test_same_approved_service_rechecks_legacy_model_list(program, monkeypatch):
    from personal_connections.profiles import checked_result, restore_custom

    service = Fixture()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    person = service.session(program, "custom", "REPLACED")
    destination = person.ctx.profile
    longer = ["m" * length for length in (246, 247, 256)]
    extra = ["ct-custom/" + raw for raw in longer]
    raw_ids = ["test-model", "another-model", *longer]
    previous = Profile(
        alias="legacy",
        provider="ct-custom",
        kind="custom",
        purpose="api_key",
        base_url=destination.base_url,
        protocol="openai_chat",
        enabled=False,
        models=[Model(id=raw) for raw in raw_ids],
        imported_efforts={
            "ct-custom/test-model": {
                "variants": {"medium": {"body": {"reasoning_effort": "medium"}}}
            }
        },
        effort_overrides={
            native: ["default", "high"]
            for native in ["ct-custom/another-model", *extra]
        },
    )
    restored = restore_custom(destination, previous)
    assert restored.endpoint_id == destination.endpoint_id
    assert restored.effort_overrides == previous.effort_overrides
    ctx = replace(person.ctx, profile=restored)
    result = checked_result(
        await opencode.inspect(ctx, {"type": "api", "key": person.key}), restored
    )
    assert result.models
    assert [m.id for m in result.models] == [
        "ct-custom/test-model",
        "ct-custom/another-model",
        *extra,
    ]
    assert result.models[0].efforts == ["default", "medium"]
    assert all(m.program_fingerprint == program.fingerprint for m in result.models)
    rechecked = restored.model_copy(update={"models": result.models})
    second = checked_result(
        await opencode.inspect(
            replace(ctx, profile=rechecked), {"type": "api", "key": person.key}
        ),
        rechecked,
    )
    assert second.models == result.models
    assert person.calls == 0


async def test_native_default_detached_code_and_scoped_delegation(program, monkeypatch):
    """Real MCP and child ACP, one frozen connection, no paid network."""
    from reviewed_program import answer_script, controlled

    fixture = Fixture()
    actor = fixture.session(program, "custom", "root")
    model = await connect(actor)
    received = []

    def respond(who, ctx, headers, data):
        assert who is actor
        assert headers["authorization"] == "Bearer " + actor.key
        assert data["model"] == "test-model"
        from opencode.runtime import WORK_TOOLS

        tools = {row["function"]["name"] for row in data["tools"]}
        runtime = {"runtime_execute_code", "runtime_delegate_task"}
        assert runtime <= tools <= runtime | WORK_TOOLS
        messages = data["messages"]
        received.append(len(messages))
        latest = json.dumps(messages[-1])
        if len(received) == 1:
            assert "parent-only" in latest
            return completion(
                data["model"],
                tool=(
                    "runtime_execute_code",
                    {
                        "runtime": "python",
                        "code": answer_script("173 * 7"),
                    },
                ),
            )
        if len(received) == 2:
            assert "1211" in latest
            return completion(
                data["model"], tool=("runtime_delegate_task", {"task": "child-only"})
            )
        if len(received) == 3:
            assert "child-only" in latest and "parent-only" not in json.dumps(messages)
            return completion(data["model"], "child-finished")
        assert "child-finished" in latest
        return completion(data["model"], "parent-finished")

    monkeypatch.setattr(fixture, "inference", respond)
    monkeypatch.setattr(egress, "exchange", fixture.exchange)
    answer = await controlled(actor.ctx, actor.secret, model)
    assert len(received) == 4 and answer == "结果parent-finished"

"""Explicit native release fixture. Only isolated binaries, synthetic credentials and local upstreams."""

import asyncio
import base64
import hashlib
import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from reviewed_program import reviewed

import codex as sdk
from db import Fault, uid
from identity.security import token
from isolation import codex, egress
from isolation.codex import authorization as auth
from isolation.codex.transport import API_PATH, OAUTH_MODELS, OAUTH_PATH, USAGE
from isolation.turn import Turn
from personal_connections import Operation
from personal_credentials import Connection, Profile


def program():
    def binary(name):
        return Path(os.environ["CURIO_TEST_" + name]).resolve(strict=True)

    exe, acp, node = binary("CODEX"), binary("CODEX_ACP"), binary("NODE")
    return reviewed("codex", exe, acp=acp, node=node)


@pytest.mark.parametrize("name", ["NODE", "CODEX_ACP"])
def test_native_evidence_rejects_unreviewed_dependency(tmp_path, monkeypatch, name):
    substitute = tmp_path / "substitute"
    substitute.write_bytes(b"unapproved fixture")
    monkeypatch.setenv("CURIO_TEST_" + name, str(substitute))
    with pytest.raises(AssertionError, match="Unqualified test combination"):
        program()


def sample_identity(account):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    claims = {
        "sub": "subject",
        "email": "example@example.invalid",
        "https://api.openai.com/auth": {
            "chatgpt_account_id": account,
            "chatgpt_plan_type": "plus",
            "chatgpt_user_id": "user-123",
        },
        "exp": int(time.time()) + 3600,
    }
    return part({"typ": "JWT", "alg": "RS256"}) + "." + part(claims) + ".c3ludGhldGlj"


def sse(step, text):
    parts = []

    def send(kind, **data):
        name = "response." + kind
        event = json.dumps({"type": name, **data})
        parts.append(f"event: {name}\ndata: {event}\n\n")

    output = []
    response = {"id": "resp_" + uid(), "output": output, "status": "in_progress"}
    send("created", response=response)
    if step:
        send("output_item.added", output_index=0, item=step)
        send("output_item.done", output_index=0, item=step)
        output.append(step)
    if not step or step["type"] == "web_search_call":
        index = len(output)
        body = {"type": "output_text", "text": "", "annotations": []}
        item = {
            "id": "msg_local",
            "type": "message",
            "role": "assistant",
            "status": "in_progress",
            "content": [],
        }
        ref = {"item_id": item["id"], "output_index": index, "content_index": 0}
        send("output_item.added", output_index=index, item=item)
        send("content_part.added", **ref, part=body)
        for chunk in ["合成", text]:
            send("output_text.delta", **ref, delta=chunk)
            body["text"] += chunk
        send("output_text.done", **ref, text=body["text"])
        send("content_part.done", **ref, part=body)
        item.update(status="completed", content=[body])
        send("output_item.done", output_index=index, item=item)
        output.append(item)
    response.update(
        status="completed",
        usage={"input_tokens": 120, "output_tokens": 9, "total_tokens": 129},
    )
    send("completed", response=response)
    return httpx.Response(
        200, content="".join(parts), headers={"content-type": "text/event-stream"}
    )


class Site:
    def __init__(self, model="gpt-5.5"):
        self.model = model
        self.account = uid()
        self.api_key = token()
        self.oauth = sample_identity(self.account)
        self.rotating = token()
        self.issued = 0
        self.expire_directory_once = False
        self.steps = []
        self.received = []
        self.verifier = token()
        self.started = []
        self.calls = []
        self.week = False
        self.percent = 15
        self.reply = uid()
        self.owner = uid()

    def present(self, url, code, ttl):
        assert url == auth.DEVICE and code == "ABCD-1234" and ttl == 300
        self.started.append(True)

    @asynccontextmanager
    async def exchange(self, ctx, service, method, msg):
        assert ctx.owner == self.owner
        ctx.authorize()
        target = service.upstream
        self.calls.append((target, method, msg.path))
        if target == auth.AUTH and method == "POST":
            if msg.path.endswith("usercode"):
                data = {
                    "device_auth_id": "synthetic-auth",
                    "user_code": "ABCD-1234",
                    "interval": "1",
                }
            elif msg.path.endswith("/deviceauth/token"):
                proof = (
                    base64.urlsafe_b64encode(
                        hashlib.sha256(self.verifier.encode()).digest()
                    )
                    .decode()
                    .rstrip("=")
                )
                data = {
                    "authorization_code": "synthetic",
                    "code_verifier": self.verifier,
                    "code_challenge": proof,
                }
            else:
                assert msg.path == auth.TOKEN
                if self.issued:
                    assert json.loads(msg.body)["refresh_token"] == self.rotating
                    self.rotating = token()
                self.issued += 1
                data = {
                    "access_token": self.oauth,
                    "refresh_token": self.rotating,
                    "id_token": self.oauth,
                    "expires_in": 3600,
                    "token_type": "Bearer",
                }
        elif method == "GET" and target == auth.CHAT and msg.path == auth.CHECK:
            data = {
                "accounts": [
                    {
                        "id": self.account,
                        "workspace_backend_origin": auth.CHAT,
                        "account_routing_override": "NO_CONSTRAINT",
                    }
                ]
            }
        elif method == "GET" and target == auth.CHAT and msg.path == USAGE:
            assert msg.headers == {
                "authorization": "Bearer " + self.oauth,
                "chatgpt-account-id": self.account,
            }
            data = {
                "plan_type": "plus",
                "account_id": self.account,
                "rate_limit": {
                    "allowed": True,
                    "limit_reached": False,
                    "primary_window": {
                        "used_percent": self.percent,
                        "limit_window_seconds": 18000,
                        "reset_after_seconds": 3600,
                        "reset_at": int(time.time()) + 3600,
                    },
                },
            }
            if self.week:
                data["rate_limit"]["secondary_window"] = {
                    "used_percent": 35,
                    "limit_window_seconds": 604800,
                    "reset_after_seconds": 7200,
                    "reset_at": int(time.time()) + 7200,
                }
        elif (
            method == "GET"
            and target == auth.CHAT
            and msg.path == OAUTH_MODELS + ctx.program.version
        ):
            if self.expire_directory_once:
                self.expire_directory_once = False
                yield httpx.Response(401)
                return
            data = {"models": [{"slug": self.model, "visibility": "list"}]}
        elif method == "GET" and target == auth.API and msg.path == "/v1/models":
            data = {"data": [{"id": self.model}]}
        else:
            assert (target, msg.path) in [
                (auth.API, API_PATH),
                (auth.CHAT, OAUTH_PATH),
            ] and method == "POST"
            expected = self.api_key if target == auth.API else self.oauth
            assert msg.headers["authorization"] == "Bearer " + expected
            value = json.loads(msg.body)
            assert value["model"] == self.model and not value["store"]
            self.received.append(value)
            yield sse(self.steps.pop(0) if self.steps else None, self.reply)
            return
        yield httpx.Response(200, json=data)


async def account(site, program, oauth):
    p = Profile(
        alias="tester",
        kind="codex",
        provider="openai",
        purpose="oauth" if oauth else "api_key",
    )
    ctx = Operation(site.owner, "codex", program, p, None, False, lambda: None)
    if oauth:
        result = await codex.login(ctx, site.present, None)
        assert (
            site.started == [True]
            and result.identity == hashlib.sha256(site.account.encode()).hexdigest()
        )
        ctx = replace(
            ctx,
            profile=p.model_copy(
                update={"identity": result.identity, "models": result.models}
            ),
        )
        assert "refresh_token" in result.secret["tokens"]
        assert not auth.snapshot(result.secret)["tokens"]["refresh_token"]
        stale = {**result.secret, "last_refresh": "2020-01-01T00:00:00Z"}
        checked = await codex.inspect(ctx, stale)
        assert checked.identity == result.identity and site.issued == 2
        secret = checked.secret
    else:
        secret = {"OPENAI_API_KEY": site.api_key}
        checked = await codex.inspect(ctx, secret)
    assert checked.models and len(checked.models) == 1
    return ctx, secret, checked.models[0]


async def test_native_quota_without_turn_or_device(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site()
    site.week = True
    monkeypatch.setattr(egress, "exchange", site.exchange)
    secret = {
        "auth_mode": "chatgpt",
        "last_refresh": datetime.now(UTC).isoformat(),
        "tokens": {
            "account_id": site.account,
            "access_token": site.oauth,
            "id_token": site.oauth,
            "refresh_token": site.rotating,
        },
    }
    item = Connection(
        connection_id=uid(),
        credential_ref=uid(),
        alias="tester",
        kind="codex",
        provider="openai",
        purpose="oauth",
        identity=auth.identity(secret),
    )
    ctx = Operation(site.owner, "codex", program(), item, item, True, lambda: None)
    monkeypatch.setattr(
        codex, "worker", lambda *_, **__: pytest.fail("report must not launch ACP")
    )
    published = []
    await codex.report(ctx, secret, published.append)
    assert len(published) == 1 and sdk.quota(published[0]) == ("codex", 85, 65)
    assert site.calls == [(auth.CHAT, "GET", USAGE)]
    assert not site.issued and not site.received and not site.started


@pytest.mark.parametrize("oauth", [False, True])
async def test_native_device_directory_rotation_ask(tmp_path, monkeypatch, oauth):
    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site()
    monkeypatch.setattr(egress, "exchange", site.exchange)
    selected = program()
    assert codex.supports(selected)
    async with asyncio.timeout(100):
        ctx, secret, model = await account(site, selected, oauth)
        answer = []
        quota = []

        async def deny():
            return False

        turn = Turn(
            model,
            model.default_effort,
            False,
            "synthetic check",
            answer.append,
            lambda *_: None,
            deny,
            quota=quota.append,
        )
        await codex.generate(ctx, secret, turn)
        if oauth:
            assert quota and sdk.quota(quota[-1]) == ("codex", 85, None)
        else:
            assert not quota
        assert "".join(answer) == "合成" + site.reply and len(site.received) == 1


@pytest.mark.parametrize("oauth", [True, False])
@pytest.mark.parametrize("name", ["gpt-6.3-astra", "gpt-5.6-luna"])
async def test_native_search_only(tmp_path, monkeypatch, oauth, name):
    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site(model=name)
    monkeypatch.setattr(egress, "exchange", site.exchange)
    ctx, secret, model = await account(site, program(), oauth)
    assert model.id == name and model.search_available and not site.received
    assert model.read_available and model.read_search_available and model.vision

    async def deny():
        return False

    for enabled in (True, False):
        if enabled:
            site.steps.append(
                {
                    "type": "web_search_call",
                    "id": "ws_local",
                    "status": "completed",
                    "action": {"type": "search", "query": "Python documentation"},
                }
            )
        events, answer = [], []
        turn = Turn(
            model,
            model.default_effort,
            enabled,
            "synthetic check",
            answer.append,
            lambda *_: None,
            deny,
            activity=events.append,
        )
        async with asyncio.timeout(60):
            await codex.generate(ctx, secret, turn)
        assert len(site.received) == 1 and not site.steps
        body = site.received.pop()
        expected = [{"type": "web_search", "external_web_access": True}]
        assert body.get("tools", []) == (expected if enabled else [])
        assert all(item["type"] == "message" for item in body["input"])
        assert events == (["search", None] if enabled else [])
        assert "".join(answer) == "合成" + site.reply


async def test_native_search_rejects_rewritten_effort_before_forwarding(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site(model="gpt-6.3-astra")
    monkeypatch.setattr(egress, "exchange", site.exchange)
    ctx, secret, model = await account(site, program(), False)
    for effort in ("ultra", "persistent"):
        assert effort in model.efforts
        output = []
        turn = Turn(
            model, effort, True, "synthetic check", output.append, lambda *_: None, None
        )
        async with asyncio.timeout(45):
            with pytest.raises(Fault, match="UNSUPPORTED_EFFORT"):
                await codex.generate(ctx, secret, turn)
        assert not site.received and not output


@pytest.mark.parametrize("oauth", [True, False])
@pytest.mark.parametrize("name", ["gpt-5.5", "gpt-6.3-astra", "gpt-5.6-luna"])
async def test_native_combined_private_attachment_search_and_image(
    tmp_path, monkeypatch, oauth, name
):
    from attachments import BlobStore, ToolEnv
    from db import Settings
    from reader_broker import AuthorizedBlob, ReaderBroker

    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site(model=name)
    monkeypatch.setattr(egress, "exchange", site.exchange)
    selected = program()
    ctx, secret, model = await account(site, selected, oauth)
    aid = uid()
    sample = token().encode()
    site.steps.extend(
        [
            {
                "type": "tool_search_call",
                "id": "ts_local",
                "call_id": "discover",
                "execution": "client",
                "status": "completed",
                "arguments": {"query": "read_attachment"},
            },
            {
                "type": "function_call",
                "id": "fc_local",
                "call_id": "read",
                "namespace": "mcp__curio_attachments",
                "name": "read_attachment",
                "status": "completed",
                "arguments": json.dumps({"attachment_id": aid}),
            },
            {
                "type": "web_search_call",
                "id": "ws_local",
                "status": "completed",
                "action": {"type": "search", "query": "Python documentation"},
            },
        ]
    )
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    store.object_path(aid).write_bytes(sample)
    await broker.start()
    try:
        assert broker.ready
        capability = broker.register_run(
            "run",
            "branch",
            1,
            [
                AuthorizedBlob(
                    aid, aid, hashlib.sha256(sample).hexdigest(), "txt", "available"
                )
            ],
        )

        async def approve():
            return True

        output = []
        events = []
        images = [
            {
                "data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
                "mime_type": "image/png",
            }
        ]
        turn = Turn(
            model,
            model.default_effort,
            True,
            "synthetic check",
            output.append,
            lambda *_: None,
            approve,
            images=images,
            reader=broker.sock_path,
            token=capability,
            broker=broker,
            activity=events.append,
        )
        async with asyncio.timeout(90):
            await codex.generate(ctx, secret, turn)
        assert not site.steps and len(site.received) == 3
        assert "".join(output) == "合成" + site.reply
        assert events == ["attachment", None, "search", None]
        assert turn.results == {
            "read": "supported",
            "search": "supported",
            "read_search": "supported",
        }
        assert any(t["type"] == "web_search" for t in site.received[0]["tools"])
        assert not any(
            t.get("name") in ("image_gen", "apply_patch")
            for p in site.received
            for t in p.get("tools", [])
        )
        assert any(
            i["type"] == "tool_search_output" and "read_attachment" in str(i)
            for i in site.received[1]["input"]
        )
        assert any(
            i["type"] == "function_call_output" and sample.decode() in str(i)
            for i in site.received[2]["input"]
        )
        assert "data:image/png;base64," in str(site.received[0]["input"])
        assert capability not in str(site.received)
    finally:
        broker.revoke_run("run")
        await broker.close()


async def test_native_runtime_tool_discovery(tmp_path, monkeypatch):
    from reviewed_program import controlled

    monkeypatch.setenv("HOME", str(tmp_path))
    site = Site(model="gpt-6.3-astra")
    monkeypatch.setattr(egress, "exchange", site.exchange)
    ctx, secret, model = await account(site, program(), False)
    site.steps.extend(
        [
            {
                "type": "tool_search_call",
                "id": "ts",
                "call_id": "discover",
                "execution": "client",
                "status": "completed",
                "arguments": {"query": "execute_code"},
            },
            {
                "type": "function_call",
                "id": "fc",
                "call_id": "compute",
                "namespace": "mcp__runtime",
                "name": "execute_code",
                "status": "completed",
                "arguments": json.dumps(
                    {
                        "runtime": "python",
                        "code": "open('/outputs/answer.txt','w').write('ready')\nprint(317*9)",
                    }
                ),
            },
            {
                "type": "tool_search_call",
                "id": "ts2",
                "call_id": "list",
                "execution": "client",
                "status": "completed",
                "arguments": {"query": "delegate_task"},
            },
            {
                "type": "function_call",
                "id": "fc2",
                "call_id": "child",
                "namespace": "mcp__runtime",
                "name": "delegate_task",
                "status": "completed",
                "arguments": json.dumps({"task": "child-only"}),
            },
        ]
    )
    assert await controlled(ctx, secret, model) == "合成" + site.reply
    assert len(site.received) == 6 and not site.steps
    assert "2853" in str(site.received[2]["input"][-1])
    assert "child-only" in str(site.received[4]["input"][-1])
    assert site.reply in str(site.received[-1]["input"][-1])

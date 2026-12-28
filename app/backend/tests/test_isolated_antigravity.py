"""MU-07. Native agy only runs in the new sandbox. All upstream responses are synthetic."""

import asyncio
import hashlib
import json
import os
import re
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from reviewed_program import reviewed

from account_programs import Program
from antigravity_cli.client import Client
from db import Fault, uid
from identity.security import token
from isolation import antigravity as adapter
from isolation import egress
from isolation.antigravity import gemini
from isolation.turn import Turn
from personal_connections import Operation
from personal_connections.catalog import Snapshot
from personal_credentials import Model, Profile

# Sample upstream directory for the real ACP fixture. Production discovers
# the intersection each time and does not import this list.
GEMINI_CATALOG = {
    "gemini-3.1-pro": "gemini-3.1-pro-preview",
    "gemini-4-neon": "gemini-4-neon",
    "gemini-4-carbon": "gemini-4-carbon",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "gemini-4-argon": "gemini-4-argon",
    "gemini-3.8-flash": "gemini-3.8-flash",
    "gemini-3.7-flash": "gemini-3.7-flash",
    "gemini-3.6-flash": "gemini-3.6-flash",
}


def operation(program, authorized=lambda: None):
    profile = Profile(
        alias="example", provider="google", kind="gemini_key", purpose="api_key"
    )
    return Operation(uid(), "antigravity", program, profile, None, False, authorized)


async def test_catalog_accepts_new_shared_model_without_opening_other_routes(
    tmp_path, monkeypatch
):
    ctx = operation(Program("antigravity", tmp_path / "agy", version="1.5.30"))
    invalid = ["../other", "other:generateContent", "a?b", "gemini-3.1-flash-lite"]
    names = [
        "future.model",
        "client-only",
        "unknown.method",
        "blocked.method",
        *invalid,
    ]
    select = AsyncMock(return_value=None)
    client = Client(SimpleNamespace(), "1.5.30")
    client.current = {"model": SimpleNamespace(current_value=names[0])}
    monkeypatch.setattr(client, "values", lambda option: {n: n for n in names})
    monkeypatch.setattr(client, "select", select)

    @asynccontextmanager
    async def worker(*args):
        yield client

    monkeypatch.setattr(adapter, "worker", worker)
    pages = []

    @asynccontextmanager
    async def exchange(ctx, service, method, message):
        pages.append(message.path)
        assert service.upstream == gemini.ORIGIN and method == "GET"
        if len(pages) == 1:
            data = {
                "models": [
                    {"name": "models/" + n}
                    for n in ["remote-only", "unknown.method", *invalid]
                ],
                "nextPageToken": "x/+?=&",
            }
        else:
            assert len(pages) == 2 and message.path.endswith(
                "&pageToken=x%2F%2B%3F%3D%26"
            )
            data = {
                "models": [
                    {
                        "name": "models/future.model",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {"name": "models/blocked.method", "supportedGenerationMethods": []},
                ]
            }
        yield httpx.Response(200, json=data)

    monkeypatch.setattr(egress, "exchange", exchange)
    result = await adapter.inspect(ctx, "synthetic")
    assert result.models and [(m.id, m.catalog_status) for m in result.models] == [
        ("future.model", "listed"),
        ("unknown.method", "unconfirmed"),
    ]
    assert [call.args[0] for call in select.await_args_list] == [
        "future.model",
        "unknown.method",
    ]
    pages.clear()
    select.reset_mock()
    again = operation(ctx.program)
    again.discovery.resume(
        Snapshot((), result.models, 0, details=ctx.discovery.details)
    )
    assert (await adapter.inspect(again, "synthetic")).models == result.models
    assert len(pages) == 2
    select.assert_not_awaited()


def test_inference_pinned_to_one_service_model_and_approved_tools(tmp_path):
    program = Program("antigravity", tmp_path / "agy", version="1.5.30")
    state = [True]

    def authorized():
        if not state[0]:
            raise Fault("PERMISSION_DENIED", 403)

    ctx = operation(program, authorized)
    turn = Turn(Model(id="gemini-3.1-pro"), None, False, "hello", None, None, None)
    secret = token()
    gateway = gemini.gateway(ctx, secret, turn)
    from isolation.platforms import loopback

    route = gateway.routes[loopback(gemini.BRIDGE)]
    assert route.upstream == "https://generativelanguage.googleapis.com"
    path = "/v1beta/models/gemini-3.1-pro-preview:streamGenerateContent"
    body = {
        "contents": [{"parts": [{"text": "hello"}]}],
        "tools": [{"functionDeclarations": [{"name": "manage_task"}]}],
    }
    request = egress.Request(
        "POST",
        path,
        "alt=sse",
        {"authorization": "rejected", "x-forwarded-host": "example.invalid"},
        json.dumps(body).encode(),
    )
    forwarded = route.check(request)
    assert isinstance(forwarded, egress.Forward)
    assert forwarded.headers == {
        "x-goog-api-key": secret,
        "content-type": "application/json",
    }
    assert not json.loads(forwarded.body).get("tools")
    assert secret.encode() not in forwarded.body and secret not in repr(forwarded)
    for invalid in [
        replace(request, method="GET"),
        replace(request, path="/v1beta/models/other:streamGenerateContent"),
        replace(request, query="alt=sse&token=1"),
        replace(request, path=gemini.UTILITY + "generateContent", query=""),
        replace(
            request, body=json.dumps(dict(body, tools=[{"googleSearch": {}}])).encode()
        ),
        replace(
            request,
            body=json.dumps(
                dict(
                    body,
                    contents=[{"fileData": {"fileUri": "https://example.invalid"}}],
                )
            ).encode(),
        ),
        replace(
            request,
            body=json.dumps(
                dict(body, tools=[{"functionDeclarations": [{"name": "read_file"}]}])
            ).encode(),
        ),
    ]:
        with pytest.raises(Fault):
            route.check(invalid)
    with pytest.raises(Fault):
        route.check(request)
    state[0] = False
    with pytest.raises(Fault):
        route.check(request)


def check_part(payload) -> dict:
    last = str(payload["contents"][-1])
    if payload.get("tools") == [{"googleSearch": {}}]:
        return {"text": "synthetic-search-result"}
    tools = {
        part["name"]
        for group in payload.get("tools", [])
        for part in group["functionDeclarations"]
    }
    assert tools <= {"call_mcp_tool", "search_web", "update_steps"}
    if (
        "这是一次工具检查" in last
        and "call_mcp_tool" in tools
        and "functionResponse" not in last
    ):
        match = re.search(r"#ct-file/([a-f0-9-]+)", last)
        assert match
        return {
            "functionCall": {
                "name": "call_mcp_tool",
                "args": {
                    "ServerName": "curio",
                    "ToolName": "read_attachment",
                    "Arguments": {"attachment_id": match[1]},
                },
            }
        }
    if "search_web" in tools and "synthetic-search-result" not in last:
        return {
            "functionCall": {"name": "search_web", "args": {"query": "Python release"}}
        }
    contents = str(payload["contents"])
    if "这是一次工具检查" in contents:
        marker = re.search(r"资料编号 ([a-f0-9]{12})", contents)
        ref = re.search(r"#ct-file/[a-f0-9-]+", contents)
        answer = (
            f"{marker[1]} 2023-10-02 [记录]({ref[0]}?line_start=1&line_end=2)"
            if marker and ref
            else ""
        )
        if "synthetic-search-result" in last:
            answer += " 2024-10-07 [官方](https://www.python.org/downloads/release/python-3130/)"
        return {"text": answer}
    return {"text": "reply"}


def reply(part):
    return {
        "candidates": [
            {"content": {"parts": [part], "role": "model"}, "finishReason": "STOP"}
        ],
        "usageMetadata": {
            "promptTokenCount": 100,
            "candidatesTokenCount": 7,
            "totalTokenCount": 107,
        },
    }


@pytest.fixture
def program(tmp_path, monkeypatch):
    binary = os.getenv("CURIO_ISOLATED_AGY")
    if not binary:
        if os.getenv("CURIO_MU_REQUIRE_NATIVE"):
            pytest.fail("CURIO_ISOLATED_AGY is required for native acceptance")
        pytest.skip("Provide a trusted Linux agy via CURIO_ISOLATED_AGY")
    path = Path(binary).resolve(strict=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    return reviewed("antigravity", path)


async def test_real_isolated_gemini_concurrent_accounts_and_tools(program, monkeypatch):
    assert adapter.supports(program)
    assert not adapter.supports(replace(program, version="9.9.9"))
    first, second = operation(program), operation(program)
    secrets = {ctx.owner: token() for ctx in (first, second)}
    calls = []

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        ctx.authorize()
        assert (
            service.upstream == gemini.ORIGIN
            and secrets[ctx.owner] == msg.headers["x-goog-api-key"]
        )
        calls.append((ctx.owner, msg.path))
        if method == "GET":
            assert msg.path == "/v1beta/models?pageSize=1000"
            yield httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/" + name,
                            "supportedGenerationMethods": ["generateContent"],
                        }
                        for name in GEMINI_CATALOG.values()
                    ]
                },
            )
        else:
            assert method == "POST"
            part = check_part(json.loads(msg.body))
            data = reply(part)
            if "stream" in msg.path:
                yield httpx.Response(
                    200,
                    content="data: " + json.dumps(data) + "\n\n",
                    headers={"content-type": "text/event-stream"},
                )
            else:
                yield httpx.Response(200, json=data)

    monkeypatch.setattr(egress, "exchange", exchange)

    async def ask(ctx):
        secret = secrets[ctx.owner]
        result = await adapter.inspect(ctx, secret)
        assert result.models and {m.id for m in result.models} == set(GEMINI_CATALOG)
        model = result.models[0]
        bound = replace(
            ctx, profile=ctx.profile.model_copy(update={"models": result.models})
        )
        answer = []

        async def deny():
            return False

        turn = Turn(
            model,
            model.default_effort,
            False,
            "synthetic test",
            answer.append,
            lambda *_: None,
            deny,
        )
        await adapter.generate(bound, secret, turn)
        assert "".join(answer) == "reply"
        with pytest.raises(Fault):
            await adapter.generate(bound, secret, replace(turn, search=True))
        return bound

    async with asyncio.timeout(100):
        attrs = await asyncio.gather(ask(first), ask(second))
        model = attrs[0].profile.models[0]
        for read, search in [(True, False), (False, True), (True, True)]:
            proof = await adapter.verify(
                attrs[0], secrets[first.owner], model.id, read, search
            )
            assert (
                proof.text
                and proof.read == read
                and proof.search == search
                and proof.read_search == (read and search)
            )
    assert all(
        any(
            owner == ctx.owner and "streamGenerateContent" in path
            for owner, path in calls
        )
        for ctx in attrs
    )
    assert not any(
        owner == second.owner and ":generateContent" in path for owner, path in calls
    )


def test_google_callback_state_pkce_and_redirect_are_single_use():
    import base64
    from urllib.parse import urlencode

    from isolation.antigravity import google

    verifier = token()
    state = token()
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    client = "synthetic.apps.googleusercontent.com"
    auth = {
        "client_id": client,
        "state": state,
        "redirect_uri": google.REDIRECT,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "response_type": "code",
        "access_type": "offline",
        "scope": google.FLEXIBLE,
        "prompt": "consent",
    }
    url = "https://accounts.google.com/o/oauth2/auth?" + urlencode(auth)
    with pytest.raises(Fault):
        google.Consent(
            "https://accounts.google.com/o/oauth2/auth?"
            + urlencode(dict(auth, scope="unexpected"))
        )
    request = google.Consent(url)
    code = token()
    callback = google.REDIRECT + "?" + urlencode({"code": code, "state": state})
    for bad in (
        callback.replace(state, token()),
        code,
        callback.replace("antigravity.google", "example.invalid"),
        callback + "&state=" + state,
        callback + "&iss=https://example.invalid",
        callback + "&error=access_denied",
        callback + "&code=" + token(),
        google.REDIRECT + "?state=" + state,
        google.REDIRECT + "?code=" + code,
    ):
        with pytest.raises(Fault):
            request.complete(bad)
    assert request.complete(callback) == code
    with pytest.raises(Fault):
        request.complete(callback)
    fields = {
        "client_id": client,
        "redirect_uri": google.REDIRECT,
        "code": code,
        "code_verifier": verifier,
    }
    with pytest.raises(Fault):
        request.consume(dict(fields, code_verifier=token()))
    with pytest.raises(Fault):
        request.consume(dict(fields, scope="email extra"))
    manual = google.Consent(url)
    shown = "4/" + token()
    assert manual.complete(shown) == shown
    with pytest.raises(Fault):
        manual.complete(shown)
    with pytest.raises(Fault):
        manual.consume(dict(fields, code=shown, code_verifier=token()))
    manual.consume(dict(fields, code=shown))
    assert manual.consumed
    request.consume(fields)
    assert request.consumed
    with pytest.raises(Fault):
        request.consume(fields)


class GoogleSite:
    def __init__(self, owner, answer=None, expires=3600):
        self.owner, self.answer, self.expires = owner, answer, expires
        self.access, self.refresh = token(), token()
        self.observed = []
        self.revoked = False

    @asynccontextmanager
    async def exchange(self, ctx, service, method, msg):
        from isolation.antigravity import google

        ctx.authorize()
        access, refresh = self.access, self.refresh
        self.observed.append((service.upstream, msg.path))
        if service.upstream == google.TOKEN and msg.path == "/token":
            if self.revoked:
                yield httpx.Response(400, json={"error": "invalid_grant"})
                return
            result = {
                "access_token": access,
                "token_type": "Bearer",
                "expires_in": self.expires,
                "refresh_token": refresh,
                "scope": "openid email",
            }
        elif service.upstream == google.INFO and msg.path == "/oauth2/v2/userinfo":
            result = {
                "id": "synthetic",
                "sub": "synthetic",
                "email": self.owner,
                "verified_email": True,
                "email_verified": True,
            }
        elif (
            service.upstream == google.CATALOG
            and msg.path == "/v1internal:loadCodeAssist"
        ):
            result = {
                "cloudaicompanionProject": "synthetic-12345",
                "paidTier": {"id": "standard-tier", "name": "synthetic"},
                "currentTier": {"id": "standard-tier", "name": "synthetic"},
            }
        elif (
            service.upstream == google.CATALOG
            and msg.path == "/v1internal:fetchAvailableModels"
        ):
            result = {
                "models": {
                    "gemini-3.1-pro": {
                        "model": "MODEL_PLACEHOLDER_M37",
                        "modelId": "gemini-3.1-pro",
                        "displayName": "Gemini Pro",
                        "supportsThinking": True,
                        "quotaInfo": {
                            "remainingFraction": 1,
                            "resetTime": "2030-01-01T00:00:00Z",
                        },
                    }
                },
                "webSearchModelIds": ["gemini-3.1-pro"],
                "agentModelSorts": [
                    {
                        "name": "default",
                        "groups": [
                            {"name": "Featured", "modelIds": ["gemini-3.1-pro"]}
                        ],
                    }
                ],
            }
        elif "generate" in msg.path.lower():
            assert service.upstream == google.CATALOG and method == "POST"
            assert msg.headers["authorization"] == "Bearer " + access
            assert refresh.encode() not in msg.body and access.encode() not in msg.body
            envelope = json.loads(msg.body)
            assert envelope["project"] == "synthetic-12345"
            assert envelope["model"] == "gemini-3.1-pro"
            if envelope["requestType"] == "web_search":
                assert msg.path == "/v1internal:generateContent"
                result = {"response": reply({"text": "synthetic-search-result"})}
            else:
                assert msg.path == "/v1internal:streamGenerateContent?alt=sse"
                assert envelope["requestType"] == "agent"
                part = (
                    check_part(envelope["request"])
                    if self.answer is None
                    or "这是一次工具检查" in str(envelope["request"]["contents"])
                    else {"text": self.answer}
                )
                yield httpx.Response(
                    200,
                    content="data: " + json.dumps({"response": reply(part)}) + "\n\n",
                    headers={"content-type": "text/event-stream"},
                )
                return
        elif msg.path == "/v1internal:retrieveUserQuotaSummary":
            assert service.upstream == google.CATALOG and method == "POST"
            assert json.loads(msg.body) == {"project": "synthetic-12345"}
            result = {
                "groups": [
                    {
                        "displayName": name,
                        "buckets": [
                            {
                                "displayName": "Five Hour Limit Remaining",
                                "remainingFraction": fraction,
                                "resetTime": "2030-01-01T00:00:00Z",
                            },
                            {
                                "displayName": "Weekly Limit Remaining",
                                "remainingFraction": 0.75,
                                "resetTime": "2030-01-04T00:00:00Z",
                            },
                        ],
                    }
                    for name, fraction in (
                        ("Gemini Models", 0.5),
                        ("Claude and GPT models", 0),
                    )
                ]
            }
        else:
            assert service.upstream == google.CATALOG and msg.path in {
                "/v1internal:fetchUserInfo",
                "/v1internal:fetchAdminControls",
                "/v1internal:listExperiments",
            }
            result = {}
        yield httpx.Response(200, json=result)


async def test_real_google_subscription_login_rotation_and_tools(program, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from antigravity_cli.profiles import account_id
    from isolation.antigravity import google

    profile = Profile(alias="test", kind="google", provider="google", purpose="oauth")
    ctx = replace(operation(program), profile=profile)
    assert adapter.supports_login(program) and adapter.supports(program, profile)
    assert not adapter.supports(
        program, profile.model_copy(update={"kind": "gemini_key"})
    )
    site = GoogleSite("synthetic@example.invalid", expires=5)
    observed = site.observed
    monkeypatch.setattr(egress, "exchange", site.exchange)
    received = []

    def present(url):
        received.append(parse_qs(urlsplit(url).query)["state"][0])

    async def complete():
        return google.REDIRECT + "?state=" + received.pop() + "&code=" + token()

    async with asyncio.timeout(35):
        result = await adapter.login(ctx, present, complete)
    assert (
        result.identity == account_id(site.owner)
        and result.masked_identity == "s***c@example.invalid"
    )
    files = result.secret
    assert set(files) == set(google.GOOGLE_FILES)
    assert result.models and len(result.models) == 1
    model = result.models[0]
    assert model.id == "gemini-3.1-pro" and model.agent and model.billing == "account"
    assert (google.TOKEN, "/token") in observed and (
        google.INFO,
        "/oauth2/v2/userinfo",
    ) in observed
    ctx = replace(
        ctx,
        profile=profile.model_copy(
            update={"identity": result.identity, "models": result.models}
        ),
    )
    site.revoked = True
    with pytest.raises(Fault):
        await adapter.rotate(ctx, files)
    site.revoked = False
    site.expires = 3600
    observed.clear()
    rotated = await adapter.rotate(ctx, files)
    assert (google.TOKEN, "/token") in observed
    if rotated:
        assert rotated.identity == result.identity
        files = rotated.secret
    wrong = replace(
        ctx,
        profile=profile.model_copy(
            update={"identity": account_id("other@example.invalid")}
        ),
    )
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await adapter.rotate(wrong, files)
    checked = await adapter.inspect(ctx, files)
    assert checked.identity == result.identity and checked.models
    reports = []
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await adapter.report(wrong, files, reports.append)
    await adapter.report(ctx, files, reports.append)
    assert reports == [
        {
            "gemini": {"five_hour": (50, 1893456000000), "week": (75, 1893715200000)},
            "other": {"five_hour": (0, 1893456000000), "week": (75, 1893715200000)},
        }
    ]
    assert not any("generate" in path.lower() for _, path in observed)
    answer = []
    turn = Turn(
        model, None, False, "synthetic test", answer.append, lambda *_: None, None
    )
    await adapter.generate(ctx, files, turn)
    assert "".join(answer) == "reply"
    proof = await adapter.verify(ctx, files, model.id, True, True)
    # This synthetic subscription exposes native search but no MCP dispatcher.
    # Never infer attachment delivery from a successful search.
    assert proof.text and proof.search and not proof.read and not proof.read_search


async def test_gemini_binds_actually_observed_tool_ids_arguments_and_search(tmp_path):
    from isolation.antigravity.transcript import Transcript

    program = Program("antigravity", tmp_path / "agy", version="1.5.30")
    ctx = operation(program)
    turn = Turn(
        Model(id="gemini-3.1-pro"),
        None,
        True,
        "hello",
        None,
        None,
        None,
        reader=tmp_path,
        token=token(),
    )
    track = Transcript()
    user = {"role": "user", "parts": [{"text": "hello"}]}
    for invalid in [
        [],
        [user, user],
        [user | {"role": "model"}],
        [user | {"parts": [{"text": "hello again"}]}],
        [user | {"parts": [{"text": "hello"}, {"text": "again"}]}],
    ]:
        with pytest.raises(Fault):
            track.accept(invalid, turn)
    track.accept([user], turn)

    def pair(name, cid, args):
        action = {"name": name, "id": cid}
        call = {"role": "model", "parts": [{"functionCall": action | {"args": args}}]}
        result = {
            "role": "model",
            "parts": [{"functionResponse": action | {"response": {"output": "done"}}}],
        }
        event = {"toolCallId": cid, "name": name, "rawInput": args}
        return event, call, result

    args = {
        "ServerName": "curio",
        "ToolName": "read_attachment",
        "Arguments": {"attachment_id": uid()},
    }
    event, call, reply = pair("call_mcp_tool", "read", args)
    with pytest.raises(Fault):
        track.accept([user, call, reply], turn)
    track.observe(event)
    _, other, wrong_id = pair("call_mcp_tool", "other", args)
    _, changed, _ = pair(
        "call_mcp_tool", "read", args | {"Arguments": {"attachment_id": uid()}}
    )
    for invalid in [
        [user, user, call, reply],
        [user, reply],
        [user, call],
        [user, other, reply],
        [user, changed, reply],
        [user, call, wrong_id],
        [user, call, reply, call, reply],
        [user | {"role": "model"}, call, reply],
    ]:
        with pytest.raises(Fault):
            track.accept(invalid, turn)
    first = [user, call, reply]
    track.accept(first, turn)
    track.observe(event)
    with pytest.raises(Fault):
        track.accept([*first, call, reply], turn)
    event, search, answer = pair("search_web", "search", {"query": "item"})
    track.observe(event)
    with pytest.raises(Fault):
        track.accept([*first, search, answer], turn)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(track.search(ctx, "other", "payload"), 0.02)
    assert await track.search(ctx, "item", "payload") == "payload"
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(track.search(ctx, "item", "payload"), 0.02)
    track.accept([*first, search, answer], turn)
    with pytest.raises(Fault):
        track.accept(first, turn)
    rows = [*first, search, answer]
    for i in range(62):
        update, request, result = pair("call_mcp_tool", str(i), args)
        track.observe(update)
        rows.extend([request, result])
        track.accept(rows, turn)
    with pytest.raises(Fault):
        track.accept(rows, turn)


@pytest.mark.parametrize("mode", ["auto", "manual"])
async def test_native_runtime_mcp_permissions(program, monkeypatch, mode):
    from reviewed_program import answer_script, controlled

    ctx = operation(program)
    calls = []

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        if method == "GET":
            yield httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/" + n,
                            "supportedGenerationMethods": ["generateContent"],
                        }
                        for n in GEMINI_CATALOG.values()
                    ]
                },
            )
            return
        data = json.loads(msg.body)
        calls.append(data["contents"])
        if len(calls) == 1:
            assert {
                f["name"] for g in data["tools"] for f in g["functionDeclarations"]
            } == {"call_mcp_tool", "update_steps"}
            part = {
                "functionCall": {
                    "name": "update_steps",
                    "args": {
                        "steps": [{"title": "Calculate total", "status": "in_progress"}]
                    },
                }
            }
        elif len(calls) == 2:
            part = {
                "functionCall": {
                    "name": "call_mcp_tool",
                    "args": {
                        "ServerName": "runtime",
                        "ToolName": "execute_code",
                        "Arguments": {
                            "runtime": "shell",
                            "code": answer_script("317*9", shell=True),
                        },
                    },
                }
            }
        else:
            part = {"text": "reply"}
        yield httpx.Response(
            200,
            content="data: " + json.dumps(reply(part)) + "\n\n",
            headers={"content-type": "text/event-stream"},
        )

    monkeypatch.setattr(egress, "exchange", exchange)
    models = (await adapter.inspect(ctx, "synthetic")).models
    assert models
    model = models[0]
    grant = AsyncMock(return_value=True)
    assert await controlled(ctx, "synthetic", model, approval_mode=mode, approve=grant) == "reply"
    for args, _ in grant.await_args_list:
        assert args in (("execute_code", False), ("checklist", False))
    assert len(calls) == 3 and "2853" in str(calls[-1][-1])


async def test_google_grouped_models_intersect_acp_options_and_pin_effort(
    tmp_path, monkeypatch
):
    from isolation.antigravity import subscription
    from isolation.antigravity.transcript import Transcript

    base = "future-model"
    ctx = replace(
        operation(Program("antigravity", tmp_path / "agy", version="1.6.0")),
        profile=Profile(
            alias="test", kind="google", provider="google", purpose="oauth"
        ),
    )
    levels = ["low", "high", "ultra", "retired", "disabled", "missing", "no-acp"]
    rows = {base + "-" + k: {} for k in levels if k != "missing"}
    rows[base + "-disabled"] = {"disabled": True}
    data = {
        "models": {**rows, "flat": {}, "undeclared-high": {}, "off": {}},
        "groupedModels": {
            base: {
                "supportedThinkingLevels": [
                    {"thinkingSuffix": k} for k in levels if k != "ultra"
                ],
            },
            "off": {"disabled": True},
        },
        "deprecatedModelIds": {base + "-retired": {}},
    }
    routes = subscription.Subscription(ctx, None, Transcript())
    routes.load(200, b'{"cloudaicompanionProject":"test"}')
    routes.catalog(200, json.dumps(data).encode())
    client = Client(SimpleNamespace(subscription=routes), "1.6.0")
    client.current = {"model": SimpleNamespace(current_value=base)}
    client.values = lambda key: dict.fromkeys(
        [base, "flat", "undeclared", "off"] if key == "model" else levels[:-1], "choice"
    )

    async def select(name, **kwargs):
        return SimpleNamespace(current_value="high") if name == base else None

    @asynccontextmanager
    async def worker(*args):
        yield client

    monkeypatch.setattr(client, "select", select)
    monkeypatch.setattr(adapter, "worker", worker)
    grouped, flat = models = await adapter.catalog(ctx, {})
    assert grouped.id == base and grouped.efforts == ["low", "high"]
    assert grouped.default_effort == "high" and flat.id == "flat"

    def message(model):
        body = {
            "project": "test",
            "requestId": "agent/test",
            "userAgent": "antigravity",
            "requestType": "agent",
            "model": model,
            "request": {"contents": [{"parts": [{"text": "hello"}]}]},
        }
        return egress.Request(
            "POST",
            subscription.STREAM,
            "alt=sse",
            {"authorization": "Bearer synthetic"},
            json.dumps(body).encode(),
        )

    for requested, selected in ((None, "high"), ("low", "low")):
        turn = Turn(grouped, requested, False, "hello", None, None, None)
        outbound = subscription.Subscription(ctx, turn, Transcript())
        outbound.load(200, b'{"cloudaicompanionProject":"test"}')
        outbound.catalog(200, json.dumps(data).encode())
        for wrong in (base, "flat", base + ("-low" if requested is None else "-high")):
            with pytest.raises(Fault):
                outbound.directory(message(wrong))
        assert outbound.directory(message(base + "-" + selected)).generation
        outbound.catalog(403, b"{}")
        assert not outbound.target()

    # A retired level must also disappear on incremental refresh.
    prior = Snapshot((), models, 0, details=ctx.discovery.details)
    fresh = replace(ctx, discovery=type(ctx.discovery)())
    fresh.discovery.resume(prior)
    data["deprecatedModelIds"][base + "-high"] = {}
    routes.ctx = fresh
    routes.catalog(200, json.dumps(data).encode())
    refreshed, _ = await adapter.catalog(fresh, {})
    assert refreshed.efforts == ["low"] and refreshed.default_effort is None


def test_subscription_requires_current_directory_prompt_and_explicit_routes(tmp_path):
    from isolation.antigravity import google, subscription
    from isolation.antigravity.transcript import Transcript

    ctx = operation(Program("antigravity", tmp_path / "agy", version="1.6.0"))
    turn = Turn(Model(id="vendor/new:model"), None, False, "hello", None, None, None)
    headers = {"authorization": "Bearer synthetic", "x-goog-api-key": "unrelated"}
    request = {
        "project": "first",
        "requestId": "agent/sample",
        "userAgent": "antigravity",
        "requestType": "agent",
        "model": turn.model.id,
        "request": {
            "contents": [{"parts": [{"text": turn.prompt}]}],
            "tools": [
                {
                    "functionDeclarations": [
                        {"name": n}
                        for n in (
                            "search_web",
                            "run_command",
                            "read_file",
                            "call_mcp_tool",
                        )
                    ]
                }
            ],
        },
    }

    def message(data, path=subscription.STREAM, query="alt=sse"):
        return egress.Request("POST", path, query, headers, json.dumps(data).encode())

    routes = subscription.Subscription(ctx, turn, Transcript())
    assert set(routes.network().routes) == {google.INFO, google.TOKEN, google.CATALOG}
    with pytest.raises(Fault):
        google.Routes(ctx).directory(message(request))
    with pytest.raises(Fault):
        subscription.Subscription(ctx, None, Transcript()).directory(message(request))
    routes.load(200, b'{"cloudaicompanionProject":"first"}')
    with pytest.raises(Fault):
        routes.directory(message(request))
    listing = json.dumps(
        {
            "models": {
                turn.model.id: {},
                "other": {},
                "disabled": {"disabled": True},
                "old": {},
            },
            "deprecatedModelIds": {"old": {"newModelId": "other"}},
            "webSearchModelIds": ["search", "disabled", "old"],
        }
    ).encode()
    routes.catalog(200, listing)
    assert set(routes.models) == {turn.model.id, "other"} and routes.search_models == {
        "search"
    }
    with pytest.raises(Fault):
        routes.load(200, b'{"cloudaicompanionProject":"other"}')
    assert not routes.models and not routes.search_models
    with pytest.raises(Fault):
        routes.catalog(200, listing)
    routes.load(200, b'{"cloudaicompanionProject":"first"}')
    routes.catalog(200, listing)
    for bad in (
        message(request | {"project": "other"}),
        message(request | {"model": "other"}),
        message(request | {"requestType": "other"}),
        message(request | {"allowedCreditTypes": ["extra"]}),
        message(request, query="alt=sse&key=other"),
        message(request, path="/v1internal:other"),
        message(request | {"request": request["request"] | {"fileData": {}}}),
        message(
            request | {"request": {"contents": [{"parts": [{"text": "changed"}]}]}}
        ),
    ):
        with pytest.raises(Fault):
            routes.directory(bad)
    assert isinstance(
        routes.directory(message(request | {"requestType": "checkpoint"})), egress.Local
    )
    forwarded = routes.directory(message(request))
    assert forwarded.generation and "tools" not in json.loads(forwarded.body)["request"]
    assert "x-goog-api-key" not in forwarded.headers
    with pytest.raises(Fault):
        routes.directory(message(request))
    with pytest.raises(Fault):
        routes.directory(
            message(
                request
                | {
                    "model": "search",
                    "requestType": "web_search",
                    "request": {
                        "contents": [{"parts": [{"text": "query"}]}],
                        "tools": [{"googleSearch": {}}],
                    },
                },
                subscription.SEARCH,
                "",
            )
        )
    assert not routes.answered
    forwarded.on_event({"response": reply({"text": "internal", "thought": True})})
    assert not routes.answered
    forwarded.on_event({"response": reply({"text": "answer"})})
    assert routes.answered
    routes.catalog(403, b"{}")
    assert not routes.models and not routes.search_models


def test_native_agy_refresh_allows_omitted_scope_only_for_original_grant(tmp_path):
    from urllib.parse import urlencode

    from isolation.antigravity import google
    from personal_connections.native_sources import Candidate

    ctx = operation(Program("antigravity", tmp_path / "agy", version="1.6.4"))
    profile = Profile(alias="test", kind="google", provider="google", purpose="oauth")
    native = Candidate(profile, None, "windows-agy", host_login=True).connection(
        ctx.owner, ctx.harness_id
    )
    routes = google.Routes(replace(ctx, profile=native))
    form = urlencode(dict(grant_type="refresh_token", client_id="test",
                          client_secret=token(), refresh_token=token())).encode()
    request = egress.Request("POST", "/token", "", {}, form)
    assert routes.token(request).body == form
    for suffix in (b"&scope=other", b"&scope=", b"&extra=value"):
        with pytest.raises(Fault):
            routes.token(replace(request, body=form + suffix))
    with pytest.raises(Fault):
        google.Routes(replace(ctx, profile=profile)).token(request)


async def test_agy_startup_retries_the_read_only_probe_on_one_connection():
    import acp

    runtime = SimpleNamespace(cwd="project", confirm=lambda: None)
    client = Client(runtime, "1.6.4")
    lookup = AsyncMock(side_effect=[acp.RequestError(-32000, "Authentication required"), None])
    client.conn = SimpleNamespace(list_sessions=lookup)
    await client.wait_for_login()
    assert lookup.await_count == 2
    lookup.side_effect = acp.RequestError(-32000, "invalid_grant")
    with pytest.raises(acp.RequestError):
        await client.wait_for_login()
    assert lookup.await_count == 3


def test_google_transient_refresh_failure_does_not_revoke_the_grant(tmp_path):
    from urllib.parse import urlencode

    from isolation.antigravity import google

    routes = google.Routes(
        operation(Program("antigravity", tmp_path / "agy", version="1.6.0"))
    )
    form = urlencode(
        {
            "grant_type": "refresh_token",
            "client_id": "synthetic",
            "client_secret": token(),
            "refresh_token": token(),
            "scope": google.CLOUD,
        }
    )
    request = egress.Request("POST", "/token", "", {}, form.encode())
    message = routes.token(request)
    message.transform(503, b"{}")
    with pytest.raises(Fault, match="PROVIDER_UNAVAILABLE"):
        routes.check_tokens()
    success = b'{"access_token":"synthetic"}'
    late = routes.token(request)
    retry = routes.token(request)
    late.transform(200, success)
    with pytest.raises(Fault, match="PROVIDER_UNAVAILABLE"):
        routes.check_tokens()
    retry.transform(200, success)
    routes.check_tokens()
    routes.token(request).transform(400, b'{"error":"invalid_grant"}')
    routes.token(request).transform(200, success)
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        routes.check_tokens()


async def test_google_session_output_whitelist_and_legacy_compatibility():
    from isolation.antigravity import google

    first, old, unified = google.outputs()
    value = b"opaque-test-grant"
    observed = {}
    collect = AsyncMock(side_effect=lambda: dict(observed))
    ctx = SimpleNamespace(authorize=lambda: None)
    sandbox = SimpleNamespace(collect=collect)
    for files in ({first: value, old: b""}, {first: value, unified: b""}):
        observed = files
        creds = await google.credentials(ctx, sandbox)
        image = SimpleNamespace(files={})
        google.mount(image, creds)
        assert image.files == {first: value, old: b"", unified: b""}
    for observed in (
        {first: value},
        {first: b"", unified: b""},
        {first: value, unified: b"another"},
        {first: value, old: b"other", unified: b""},
        {first: value, old: b"", unified: b"", "unknown": b""},
    ):
        with pytest.raises(Fault, match="LOGIN_REQUIRED"):
            await google.credentials(ctx, sandbox)


async def test_google_plan_selection_accepts_automatic_or_one_existing_plan():
    from isolation.antigravity import google

    ctx = SimpleNamespace(authorize=lambda: None)

    async def select(output):
        stream = asyncio.StreamReader()
        stream.feed_data(output)
        stream.feed_eof()
        child = SimpleNamespace(
            stdout=stream, stdin=SimpleNamespace(write=sent.append, drain=AsyncMock())
        )
        await google.select_plan(ctx, child)

    sent = []
    await select(b"Already selected")
    assert not sent
    for text in (b"1-2", b"0-1", b"1-10"):
        with pytest.raises(Fault):
            await select(
                b"Select a plan for test. Enter plan number ("
                + text
                + b", or q to cancel): "
            )
    assert not sent
    await select(b"Select a plan for test. Enter plan number (1-1, or q to cancel): ")
    assert sent == [b"1\n"]

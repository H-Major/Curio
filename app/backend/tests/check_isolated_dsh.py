"""Opt-in real ACP subprocess, systemd scope and bubblewrap. No external traffic."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from account_client import application, browser, call, initialize

from account_programs.qualification import qualified_here
from db import Fault
from isolation import dsh, egress
from isolation.dsh import account
from isolation.probe import probe_program
from isolation.turn import Turn
from personal_connections.driver import Operation
from personal_credentials import Model, Profile


def sse(model, anthropic, text, tool=None):
    def pack(data):
        label = "event: " + data["type"] + "\n" if "type" in data else ""
        return label + "data: " + json.dumps(data) + "\n\n"

    if anthropic:
        start = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": text}
        if tool:
            start = {
                "type": "tool_use",
                "id": "call-" + tool[0],
                "name": tool[0],
                "input": {},
            }
            delta = {"type": "input_json_delta", "partial_json": json.dumps(tool[1])}
        lines = [
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": model,
                    "content": [],
                    "usage": {"input_tokens": 12, "output_tokens": 0},
                },
            },
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use" if tool else "end_turn"},
                "usage": {"output_tokens": 2},
            },
            {"type": "message_stop"},
        ]
        content = "".join(map(pack, lines))
    else:
        first = {"role": "assistant", "content": text}
        if tool:
            first = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call-" + tool[0],
                        "type": "function",
                        "function": {"name": tool[0], "arguments": json.dumps(tool[1])},
                    }
                ],
            }
        content = (
            "".join(
                pack(
                    {
                        "id": "answer",
                        "object": "chat.completion.chunk",
                        "model": model,
                        "created": 1,
                        "choices": [
                            {
                                "index": 0,
                                "delta": delta,
                                "finish_reason": None
                                if delta
                                else ("tool_calls" if tool else "stop"),
                            }
                        ],
                    }
                )
                for delta in [first, {}]
            )
            + "data: [DONE]\n\n"
        )
    return httpx.Response(
        200, content=content.encode(), headers={"content-type": "text/event-stream"}
    )


class Synthetic:
    def __init__(self):
        self.secret = secrets.token_urlsafe(32)
        self.grant = secrets.token_urlsafe(32)
        self.code = secrets.token_urlsafe(24)
        self.used = []
        self.searches = 0
        self.interrupted = 0
        self.mode = ""
        self.auth = None
        self.task = None

    async def callback(self):
        assert self.auth
        async with httpx.AsyncClient(trust_env=False) as client:
            for ok in (False, True):
                state = self.auth["state"] if ok else "wrong"
                response = await client.get(
                    self.auth["redirect_uri"],
                    params={"state": state, "code": self.code},
                )
                assert response.status_code == (200 if ok else 400)

    def present(self, url, device, expires):
        assert (
            expires <= 300
            and not device
            and url.startswith(account.PLATFORM + "/dsh/authorize?")
        )
        self.task = asyncio.create_task(self.callback())

    def auth_request(self, msg):
        if msg.path == account.INIT:
            self.auth = json.loads(msg.body)
            assert self.auth["code_challenge_method"] == "S256"
            return {
                "authorize_url": account.PLATFORM + "/dsh/authorize?attempt=1",
                "authorize_id": "1",
                "expires_in": 60,
            }
        if msg.path == account.EXCHANGE:
            data = json.loads(msg.body)
            assert self.auth
            assert (
                data["code"] == self.code
                and data["redirect_uri"] == self.auth["redirect_uri"]
            )
            assert (
                base64.urlsafe_b64encode(
                    hashlib.sha256(data["code_verifier"].encode()).digest()
                )
                .rstrip(b"=")
                .decode()
                == self.auth["code_challenge"]
            )
            return {
                "authorized_url": account.PLATFORM + "/dsh/authorized",
                "token": self.grant,
            }
        assert msg.headers.get("x-dsh-auth-token") == self.grant
        if msg.path == account.WHO:
            return {"id": "sample-user", "email": "sample@example.invalid"}
        assert msg.path == account.BALANCE
        return {"normal_wallets": [{"currency": "USD", "balance": "0.23"}]}

    @asynccontextmanager
    async def exchange(self, ctx, service, method, msg):
        self.used.append(msg.path)
        if service.upstream == account.PLATFORM:
            yield httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"biz_code": 0, "biz_data": self.auth_request(msg)},
                },
            )
            return
        if ctx.profile.purpose == "oauth":
            assert msg.headers.get("x-dsh-auth-token") == self.grant
        elif ctx.profile.purpose == "anonymous":
            assert not {"authorization", "x-api-key"} & msg.headers.keys()
        elif ctx.profile.protocol == "anthropic_messages":
            assert msg.headers.get("x-api-key") == self.secret
        else:
            assert msg.headers.get("authorization") == "Bearer " + self.secret
        assert (
            self.secret.encode() not in msg.body and self.grant.encode() not in msg.body
        )
        if msg.path == "/models":
            yield httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": "deepseek-flash",
                            "object": "model",
                            "owned_by": "deepseek",
                            "api_capabilities": {"anthropic_messages": {}},
                        }
                    ],
                },
            )
            return
        data = json.loads(msg.body)
        if msg.path == "/v1/tools/search":
            self.searches += 1
            yield httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Python",
                            "url": "https://www.python.org/downloads/release/python-3130/",
                            "date": "2024-10-07",
                            "snippet": "Release date",
                        }
                    ]
                },
            )
            return
        assert method == "POST" and msg.path in {
            "/chat/completions",
            "/v1/messages",
            "/v1/messages?beta=true",
            "/anthropic/v1/messages",
        }
        assert not any(k in data for k in ("dsh_session_log", "dsh_plugin_packages"))
        text = "OK"
        tool = None
        if self.mode == "interrupt":
            self.interrupted += 1
            raise httpx.ReadError("synthetic upstream interrupted after acceptance")
        if self.mode in {"combined", "attachment"}:
            raw = json.dumps(data["messages"], ensure_ascii=False)
            aid = re.search(r"#ct-file/([a-f0-9-]+)\?", raw)
            assert aid
            evidence = re.search(r"资料编号 ([a-f0-9]{16})", raw)
            tool_names = {item.get("function", item)["name"] for item in data["tools"]}
            expected = {"mcp__curio-attachments__read_attachment"}
            if self.mode == "combined":
                expected.add("web_search")
            assert tool_names == expected
            if not evidence and "tool_result" not in raw:
                tool = (
                    "mcp__curio-attachments__read_attachment",
                    {"attachment_id": aid[1]},
                )
            elif evidence and self.mode == "attachment":
                text = f"{evidence[1]} 2023-10-02 [发布记录](#ct-file/{aid[1]}?line_start=1&line_end=2)"
            elif evidence and "call-web_search" not in raw:
                tool = ("web_search", {"queries": ["Python 3.13 release date"]})
            elif evidence and self.searches:
                text = f"{evidence[1]} 2023-10-02 [发布记录](#ct-file/{aid[1]}?line_start=1&line_end=2) 2024-10-07 [Python](https://www.python.org/downloads/release/python-3130/)"
        yield sse(data["model"], "messages" in msg.path, text, tool)


async def scenario(
    program, *, protocols=("openai_chat", "anthropic_messages", None, "oauth")
):
    synthetic = Synthetic()
    with patch.object(egress, "exchange", synthetic.exchange):
        for proto in protocols:
            if proto == "oauth":
                profile = Profile(
                    alias="sample",
                    kind="account",
                    provider="deepseek-account",
                    purpose="oauth",
                )
            elif proto:
                profile = Profile(
                    alias="sample",
                    kind="custom",
                    provider="curio",
                    purpose="api_key",
                    protocol=proto,
                    endpoint_id="a" * 32,
                    base_url="https://api.example.invalid",
                    models=[Model(id="test")],
                )
            else:
                profile = Profile(
                    alias="sample",
                    kind="api_key",
                    provider="deepseek-official",
                    purpose="api_key",
                )
            op = Operation("sample", "dsh", program, profile, None, False, lambda: None)
            secret = synthetic.secret
            if proto == "oauth":
                result = await dsh.login(op, synthetic.present, None)
                assert synthetic.task
                await synthetic.task
                assert (
                    result.secret
                    and result.identity
                    and result.balance
                    and result.balance["amount"] == "0.23"
                )
                op = replace(
                    op, profile=profile.model_copy(update={"identity": result.identity})
                )
                secret = result.secret
            catalog = await dsh.inspect(op, secret)
            assert catalog.models
            op = replace(
                op, profile=op.profile.model_copy(update={"models": catalog.models})
            )
            model = catalog.models[0]
            output = []
            await dsh.generate(
                op,
                secret,
                Turn(
                    model, None, False, "Reply OK", output.append, lambda *_: None, None
                ),
            )
            assert "".join(output).strip() == "OK"
            print(proto or "official API key", "passed", flush=True)
            if proto in {"openai_chat", "anthropic_messages"}:
                synthetic.mode = "attachment"
                result = await dsh.verify(op, secret, model.id, True, False)
                assert result.read and result.text
                print(proto, "read passed", flush=True)
                synthetic.mode = ""
            if not proto:
                synthetic.mode = "combined"
                result = await dsh.verify(op, secret, model.id, True, True)
                assert result.text and result.read_search and synthetic.searches == 1, (
                    result,
                    synthetic.used,
                )
                print("combined read and search passed", flush=True)
                synthetic.mode = "interrupt"
                async with asyncio.timeout(55):
                    try:
                        await dsh.generate(
                            op,
                            secret,
                            Turn(
                                model,
                                None,
                                False,
                                "One request",
                                output.append,
                                lambda *_: None,
                                None,
                            ),
                        )
                    except Fault:
                        pass
                    else:
                        raise AssertionError("interruption must fail the turn")
                assert synthetic.interrupted == 1
                print("no paid retry after interruption passed", flush=True)
                synthetic.mode = ""


def exercise_api(client, view):
    synth = Synthetic()
    with patch.object(egress, "exchange", synth.exchange):

        def request(method, path, body=None, version=None, *, library=None):
            result = call(
                client,
                view,
                method,
                path,
                body,
                version=version,
                **({"X-Library-Id": library} if library else {}),
            )
            assert result.status_code == 200, (
                path,
                result.status_code,
                result.json().get("code"),
            )
            assert synth.secret not in result.text
            return result.json()

        policy = request("GET", "/admin/policy")
        request("PATCH", "/admin/harnesses/dsh", {"enabled": True}, policy["revision"])
        library = request("GET", "/projects")["library_id"]
        page = request("GET", "/connection/dsh", library=library)
        if not page["enabled"]:
            page = request(
                "PATCH",
                "/connection/dsh/activation",
                {"enabled": True},
                page["revision"],
                library=library,
            )
        assert page["key_supported"]
        page = request(
            "POST",
            "/connection/dsh/connections",
            {"kind": "api_key", "alias": "demo", "key": synth.secret},
            page["revision"],
            library=library,
        )
        connection = page["connections"][0]
        assert connection["models"]
        caps = request("GET", "/capabilities", library=library)
        dsh_caps = next(h for h in caps["harnesses"] if h["harness_id"] == "dsh")
        model = dsh_caps["models"][0]["id"]
        result = request(
            "POST",
            "/connection/dsh/models/verify",
            {"confirmed": True, "read": False, "search": False, "model": model},
            connection["revision"],
            library=library,
        )
        assert result["text"]
    print("authenticated API and encrypted workspace passed", flush=True)


def check(tmp, entry):
    codes = []
    app = application(tmp, display_setup=codes.append)
    keys = tmp / "keys"
    keys.mkdir(mode=0o700)
    with (
        patch.dict(os.environ, {"CURIO_VAULT_KEY_FILE": str(keys / "master.json")}),
        browser(app) as client,
    ):
        service = app.state.gateway.programs

        async def probe(p):
            print("program captured, probing", flush=True)
            version = await probe_program(p)
            print("probe successful", flush=True)
            return version

        service.probe = probe
        password = secrets.token_urlsafe(30)
        view = initialize(client, codes.pop(), password)
        started = time.monotonic()
        result = call(client, view, "PATCH", "/connection/dsh/program", {"path": entry})
        print(f"dsh selection {time.monotonic() - started:.3f}s", flush=True)
        assert result.status_code == 200, (
            result.status_code,
            result.json().get("code"),
        )
        program = service.get("dsh")
        assert program and program.executable.is_relative_to(tmp)
        assert qualified_here(program), "Unqualified dsh test combination"
        # A separate sensitive action starts after installation. Reconfirm as
        # the same device, without extending the program-selection deadline.
        confirmed = call(client, view, "POST", "/auth/reauth", {"password": password})
        assert confirmed.status_code == 200
        exercise_api(client, confirmed.json())
        asyncio.run(scenario(program))
        asyncio.run(controlled_tool(program))


async def controlled_tool(program):
    """The extension must forward only declared operations to the runtime MCP endpoint."""
    from reviewed_program import answer_script, controlled

    profile = Profile(
        alias="sample",
        kind="custom",
        provider="curio",
        purpose="api_key",
        protocol="openai_chat",
        endpoint_id="a" * 32,
        base_url="https://api.example.invalid",
        models=[Model(id="test")],
    )
    ctx = Operation("sample", "dsh", program, profile, None, False, lambda: None)
    key = secrets.token_urlsafe()
    calls = []

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        data = json.loads(msg.body)
        calls.append(data["messages"])
        tool = None
        if len(calls) == 1:
            assert {t["function"]["name"] for t in data["tools"]} == {
                "mcp__runtime__execute_code",
                "mcp__runtime__delegate_task",
                "todo_write",
            }
            tool = (
                "todo_write",
                {"todos": [{"content": "calculate", "status": "in_progress"}]},
            )
        elif len(calls) == 2:
            tool = (
                "mcp__runtime__execute_code",
                {
                    "runtime": "python",
                    "code": answer_script("317*9"),
                },
            )
        yield sse(data["model"], False, "OK！", tool)

    with patch.object(egress, "exchange", exchange):
        models = (await dsh.inspect(ctx, key)).models
        assert models
        model = models[0]
        assert await controlled(ctx, key, model) == "OK！"
        assert len(calls) == 3 and "2853" in str(calls[-1][-1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry")
    with TemporaryDirectory() as folder:
        check(Path(folder), parser.parse_args().entry)

"""AC-56 macOS probe: real OpenCode ACP + stdio MCP, scripted loopback model."""

import asyncio
import json
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

TOOL = {
    "name": "send_message",
    "description": "Send to a referenced conversation. Only failures are reported. "
    "At most 3 automatic wakeups per 60 seconds per direction. Combine related messages.",
    "inputSchema": {
        "type": "object",
        "properties": {"to": {"type": "string"}, "content": {"type": "string"}},
        "required": ["to", "content"],
        "additionalProperties": False,
    },
}


LIST_TOOL = {
    "name": "list_references",
    "description": "List the current conversation's existing references. Use the returned ref as send_message.to. Read only.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def tool_result(params, reference_file):
    name = params.get("name")
    args = params.get("arguments", {})
    # Each lookup fixture is scoped to one synthetic sender. Re-read for revocation.
    refs = (
        json.loads(reference_file.read_text()) if reference_file is not None else None
    )
    if name == "list_references" and refs is not None and args == {}:
        text = json.dumps(refs, ensure_ascii=False)
    elif name == "send_message" and (
        refs is None or any(r["ref"] == args.get("to") for r in refs)
    ):
        text = "accepted locally"
    else:
        return {
            "isError": True,
            "content": [{"type": "text", "text": "Unknown tool or invalid reference"}],
        }
    return {"content": [{"type": "text", "text": text}]}


def mcp(log, reference_file=None):
    for line in sys.stdin:
        packet = json.loads(line)
        if "id" not in packet:
            continue
        params = packet.get("params", {})
        match packet["method"]:
            case "initialize":
                result = {
                    "protocolVersion": params["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "curio-probe", "version": "1"},
                }
            case "tools/list":
                result = {
                    "tools": [TOOL, LIST_TOOL] if reference_file is not None else [TOOL]
                }
            case "tools/call":
                # Record only the synthetic local fixture, before replying.
                with log.open("a") as out:
                    print(json.dumps(params), file=out)
                result = tool_result(params, reference_file)
            case _:
                result = {}
        print(
            json.dumps({"jsonrpc": "2.0", "id": packet["id"], "result": result}),
            flush=True,
        )


async def model(reader, writer):
    headers = await reader.readuntil(b"\r\n\r\n")
    length = next(
        int(x.split(b":", 1)[1])
        for x in headers.splitlines()
        if x.lower().startswith(b"content-length:")
    )
    data = json.loads(await reader.readexactly(length))
    messages = data["messages"]
    tools = [
        t["function"]
        for t in data.get("tools", [])
        if t["function"]["name"].endswith("send_message")
    ]
    if tools and messages[-1]["role"] == "user":
        text = json.dumps(messages[-1])
        target, content = ("B", "ping-56") if "start-56" in text else ("A", "pong-56")
        name = tools[0]["name"]
        call = {
            "index": 0,
            "type": "function",
            "id": "call_" + target,
            "function": {
                "name": name,
                "arguments": json.dumps({"to": target, "content": content}),
            },
        }
        delta, reason = {"tool_calls": [call]}, "tool_calls"
    else:
        delta, reason = {"content": "done"}, "stop"
    writer.write(
        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
    )
    for change, finish in [({"role": "assistant", **delta}, None), ({}, reason)]:
        event = {
            "id": "probe",
            "model": "local",
            "object": "chat.completion.chunk",
            "created": 1,
            "choices": [{"index": 0, "delta": change, "finish_reason": finish}],
        }
        writer.write(b"data: " + json.dumps(event).encode() + b"\n\n")
    writer.write(b"data: [DONE]\n\n")
    await writer.drain()
    writer.close()


async def exercise(proc, home):
    n = 0

    async def call(method, **params):
        nonlocal n
        n += 1
        print(method, flush=True)
        msg = {"jsonrpc": "2.0", "id": n, "method": method, "params": params}
        proc.stdin.write(json.dumps(msg).encode() + b"\n")
        await proc.stdin.drain()
        while line := await proc.stdout.readline():
            reply = json.loads(line)
            if "method" in reply:
                if "id" in reply:
                    raise RuntimeError("unexpected client request: " + reply["method"])
                continue
            if reply.get("id") == n:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]
        raise RuntimeError("OpenCode exited")

    log = home / "calls.jsonl"
    descriptor = {
        "name": "curio",
        "command": sys.executable,
        "args": ["-I", str(Path(__file__).resolve()), "--stdio", str(log)],
        "env": [],
    }
    init = await call("initialize", protocolVersion=1, clientCapabilities={})
    print(init.get("agentInfo"))
    sids = {}
    for label in ("A", "B"):
        state = await call(
            "session/new", cwd=str(home / "work"), mcpServers=[descriptor]
        )
        sids[label] = state["sessionId"]
        await call(
            "session/set_config_option",
            sessionId=sids[label],
            configId="model",
            value="fixture/local",
        )
    assert sids["A"] != sids["B"]
    prompt = "start-56. Contact reference B."
    for idx, (sender, recipient, body) in enumerate(
        [("A", "B", "ping-56"), ("B", "A", "pong-56")], 1
    ):
        reply = await call(
            "session/prompt",
            sessionId=sids[sender],
            prompt=[{"type": "text", "text": prompt}],
        )
        assert reply["stopReason"] == "end_turn", reply
        if not log.exists():
            raise RuntimeError("No MCP call received")
        records = [json.loads(x) for x in log.read_text().splitlines()]
        assert len(records) == idx
        data = records[-1]
        assert data["name"] == "send_message"
        assert data["arguments"] == {"to": recipient, "content": body}
        assert data["_meta"]["ai.opencode/sessionID"] == sids[sender]
        print(sender, "->", recipient, "native identity matched")
        prompt = f"From reference {sender}: {data['arguments']['content']}"


async def main(home):
    binary = shutil.which("opencode")
    if not binary or sys.platform != "darwin":
        raise SystemExit("Requires macOS sandbox-exec and OpenCode in PATH")
    (home / "work").mkdir()
    server = await asyncio.start_server(model, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    cfg = {
        "permissions": [
            {"action": "*", "effect": "deny", "resource": "*"},
            {"action": "curio_send_message", "resource": "*", "effect": "allow"},
        ],
        "update": "disable",
        "agents": {"title": {"disabled": True}},
        "warming": False,
        "share": "disabled",
        "snapshots": False,
        "providers": {
            "fixture": {
                "name": "Fixture",
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {
                    "baseURL": f"http://127.0.0.1:{port}/v1",
                    "apiKey": "fixture-only",
                },
                "models": {
                    "local": {
                        "name": "local",
                        "type": "chat",
                        "capabilities": {
                            "input": ["text"],
                            "output": ["text"],
                            "tools": True,
                        },
                    }
                },
            }
        },
    }
    env = {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "TMPDIR": str(home),
        "OPENCODE_CONFIG_CONTENT": json.dumps(cfg),
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_DISABLE_LSP": "1",
        "OPENCODE_DISABLE_FILEWATCHER": "1",
    }
    policy = '(version 1)(allow default)(deny network*)(allow network* (local ip "localhost:*") (remote ip "localhost:*") (local unix-socket) (remote unix-socket))'
    async with server:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/sandbox-exec",
            "-p",
            policy,
            binary,
            "acp",
            cwd=home / "work",
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=2**22,
            start_new_session=True,
        )
        try:
            await asyncio.wait_for(exercise(proc, home), timeout=30)
        finally:
            if proc.returncode is None:
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--stdio"]:
        mcp(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) == 4 else None)
    else:
        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(main(Path(folder).resolve()))

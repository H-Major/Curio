"""Optional end-to-end check with real programs and a loopback-only Responses stub."""

import asyncio
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import pytest
from test_reader_and_isolation import _put_blob

import codex
from attachments import BlobStore, ToolEnv
from codex_programs.manager import Programs
from codex_programs.models import Paths
from db import Settings
from reader_broker import ReaderBroker

native_cli = pytest.mark.skipif(
    not os.getenv("CURIOTREE_TEST_CODEX") or not os.getenv("CURIOTREE_TEST_CODEX_ACP"),
    reason="Set CURIOTREE_TEST_CODEX and CURIOTREE_TEST_CODEX_ACP for offline native tests",
)


@pytest.fixture
def offline_responses():
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run inside a loopback-only network namespace")
    key = "offline-" + uuid4().hex
    calls = []
    script = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            # Use SSE for this test even if the CLI prefers a WebSocket.
            self.send_response(426)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if (
                self.path != "/v1/responses"
                or self.headers.get("Authorization") != "Bearer " + key
            ):
                self.send_error(403)
                return
            calls.append(json.loads(body))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()

            def send(kind, **data):
                name = "response." + kind
                event = json.dumps({"type": name, **data})
                self.wfile.write(f"event: {name}\ndata: {event}\n\n".encode())
                self.wfile.flush()

            output = []
            response = {"id": "resp_local", "output": output, "status": "in_progress"}
            send("created", response=response)
            if script:
                step = script.pop(0)
                send("output_item.added", output_index=0, item=step)
                send("output_item.done", output_index=0, item=step)
                output.append(step)
                if step["type"] != "web_search_call":
                    response.update(status="completed")
                    send("completed", response=response)
                    return
            index = len(output)
            part = {"type": "output_text", "text": "", "annotations": []}
            item = {
                "id": "msg_local",
                "type": "message",
                "role": "assistant",
                "status": "in_progress",
                "content": [],
            }
            ref = {"item_id": item["id"], "output_index": index, "content_index": 0}
            send("output_item.added", output_index=index, item=item)
            send("content_part.added", **ref, part=part)
            for text in ["本地", "回环", "验证"]:
                time.sleep(0.1)
                send("output_text.delta", **ref, delta=text)
                part["text"] += text
            send("output_text.done", **ref, text=part["text"])
            send("content_part.done", **ref, part=part)
            item.update(status="completed", content=[part])
            send("output_item.done", output_index=index, item=item)
            output.append(item)
            response.update(
                status="completed",
                usage={"input_tokens": 120, "output_tokens": 9, "total_tokens": 129},
            )
            send("completed", response=response)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", key, calls, script
        finally:
            server.shutdown()
            worker.join(timeout=2)


@native_cli
async def test_verified_codex_stream(tmp_path, monkeypatch, offline_responses):
    await verify_stream(tmp_path, monkeypatch, offline_responses)


@native_cli
async def test_native_reader_and_web_search(tmp_path, monkeypatch, offline_responses):
    """Exercise real MCP discovery and reading, then replay a hosted search event."""
    _, _, calls, script = offline_responses
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    await broker.start()
    try:
        if not broker.ready:
            pytest.skip("Requires the isolated attachment reader")
        marker = uuid4().hex
        blob = _put_blob(store, "txt", marker.encode())
        token = broker.register_run("run", "branch", 1, [blob])
        script.extend(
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
                    "namespace": "mcp__curiotree_attachments",
                    "name": "read_attachment",
                    "status": "completed",
                    "arguments": json.dumps({"attachment_id": blob.attachment_id}),
                },
                {
                    "type": "web_search_call",
                    "id": "ws_local",
                    "status": "completed",
                    "action": {"type": "search", "query": "Python documentation"},
                },
            ]
        )
        activity = await verify_stream(
            tmp_path,
            monkeypatch,
            offline_responses,
            reader=broker.mcp_server_config(token),
        )
        assert not script
        assert any(t["type"] == "web_search" for t in calls[0]["tools"])
        assert any(
            item["type"] == "tool_search_output" and "read_attachment" in str(item)
            for item in calls[1]["input"]
        )
        assert any(
            item["type"] == "function_call_output" and marker in str(item)
            for item in calls[2]["input"]
        )
        assert activity == ["attachment", None, "search", None]
    finally:
        await broker.close()


async def verify_stream(tmp_path, monkeypatch, offline_responses, *, reader=None):
    url, key, calls, _ = offline_responses
    search = reader is not None
    for name in os.environ.copy():
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty"))
    program = Programs(tmp_path)
    await program.set_paths(
        Paths(
            codex_path=os.environ["CURIOTREE_TEST_CODEX"],
            acp_adapter_path=os.environ["CURIOTREE_TEST_CODEX_ACP"],
        )
    )
    original = codex.environment

    def environment(*args):
        env = original(*args)
        assert env["CODEX_PATH"] == program.selection.command()[0]
        config = json.loads(env["CODEX_CONFIG"])
        assert config["sandbox_mode"] == "read-only"
        assert config["web_search"] == ("live" if search else "disabled")
        env["OPENAI_BASE_URL"] = url
        env["CODEX_CONFIG"] = json.dumps({**config, "openai_base_url": url})
        return env

    monkeypatch.setattr(codex, "environment", environment)
    provider = codex.CodexAcpProvider()
    provider.selection = program.selection
    provider.auth_file = provider.app_auth_file = tmp_path / "synthetic.json"
    provider.auth_file.write_text(json.dumps({"OPENAI_API_KEY": key}))
    try:
        caps = await provider.check({"search_enabled": search})
        assert (
            caps["auth_status"] == "authenticated"
            and caps["connection_status"] == "connected"
        )
        model = "gpt-5.5" if reader else caps["default_model"]
        if reader and model not in {m["id"] for m in caps["models"]}:
            pytest.skip("The offline tool discovery fixture requires GPT-5.5")
        option = next(m for m in caps["models"] if m["id"] == model)
        effort = option["efforts"][0]["value"] if option["efforts"] else None
        sid = await provider.open(search, mcp_servers=[reader] if reader else [])
        chunks = []
        activity = []
        await asyncio.wait_for(
            provider.generate(
                sid,
                model,
                effort,
                "本地测试",
                chunks.append,
                lambda *_: None,
                None,
                activity=activity.append,
            ),
            45,
        )
        assert chunks == ["本地", "回环", "验证"]
        if not reader:
            assert len(calls) == 1 and not calls[0].get("tools")
        await provider.release(sid)
        return activity
    finally:
        await provider.close()

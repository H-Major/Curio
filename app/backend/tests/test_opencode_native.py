"""Opt-in ACP integration with a loopback-only synthetic Chat Completions service.

Run with CURIOTREE_TEST_OPENCODE=/absolute/path/to/opencode. This never uses an
existing OpenCode profile or an external inference endpoint.
"""

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_api import Browser
from test_opencode import KEY, ROOT, caps, default, send, tree

from opencode.models import PROVIDERS
from opencode.provider import OpenCodeAcpProvider
from opencode.routes import Connect, make_profile

BINARY = os.getenv("CURIOTREE_TEST_OPENCODE")
pytestmark = pytest.mark.skipif(
    not BINARY, reason="Set CURIOTREE_TEST_OPENCODE for the real CLI"
)


@pytest.mark.parametrize("source", ["free", "console", *PROVIDERS])
async def test_native_offline_catalog(tmp_path, source):
    """Verify representative ACP options without spending quota or sending a prompt."""
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run in a loopback-only network namespace for synthetic Key checks")
    service = OpenCodeAcpProvider(tmp_path)
    await service.detect(BINARY)
    profile, key = make_profile(
        Connect.model_validate(
            {
                "kind": "provider" if source in PROVIDERS else source,
                "provider": source if source in PROVIDERS else "",
                "key": None if source == "free" else KEY,
            }
        )
    )
    c = service.connection(profile)
    try:
        c.configure()
        if key:
            await c.connect_key(key)
        await c.check()
        assert KEY not in json.dumps(c.models)
        sources = {m["source"] for m in c.models.values()}
        if source == "free":
            assert sources == {"free"}
            assert all(m["billing"] == "free" for m in c.models.values())
        elif source == "console":
            assert {"go", "zen"} <= sources
        else:
            assert sources == {"provider"}
            assert all(
                m["native_id"].startswith(source + "/") for m in c.models.values()
            )
        client, sid = await c.open()
        checked = set()
        for m in c.models.values():
            for effort in [e["value"] for e in m["efforts"]] or [None]:
                if (m["source"], effort) not in checked:
                    await client.select(sid, m["native_id"], effort)
                    checked.add((m["source"], effort))
    finally:
        await c.dispose()
    assert not c.runtime.directory.exists()


@pytest.fixture
def upstream():
    requests = []
    wait = threading.Event()
    slow = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-length"])))
            requests.append(
                (body, self.headers.get("Authorization") == "Bearer " + KEY)
            )
            last = json.dumps(body["messages"][-1], ensure_ascii=False)
            for code in (401, 402, 429):
                if str(code) in last:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    if code == 429:
                        self.send_header("Retry-After", "2")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"error": {"message": "synthetic " + KEY}}).encode()
                    )
                    return
            if "暂停" in last:
                slow.set()
                wait.wait(timeout=30)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                for text in ["中文", "回答", ""]:
                    chunk = {
                        "id": "chatcmpl-fixture",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "test-model",
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"role": "assistant", "content": text},
                                "finish_reason": None if text else "stop",
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 24,
                            "completion_tokens": 4,
                            "total_tokens": 28,
                        },
                    }
                    self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # An intentionally cancelled request.

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests, slow
        finally:
            wait.set()
            server.shutdown()
            thread.join()


def result(ui, accepted):
    end = time.monotonic() + 65
    while time.monotonic() < end:
        row = ui.get("runs/" + accepted["run_id"])
        if row["status"] not in ("queued", "running", "cancelling"):
            assert KEY not in json.dumps(row)
            return row
        time.sleep(0.1)
    raise AssertionError("native ACP turn timed out")


def test_native_chat_and_failures(tmp_path, upstream):
    url, requests, slow = upstream
    assert BINARY and Path(BINARY).is_absolute()
    profile = {"kind": "custom", "base_url": url, "model_id": "test-model"}
    with Browser(tmp_path) as ui:
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        ui.post(ROOT + "/connect", dict(**profile, key=KEY), 200)
        m = caps(ui)["models"][0]
        default(ui, m).raise_for_status()
        a, b = tree(ui), tree(ui)
        waiting = send(ui, a, "暂停直到取消")
        assert slow.wait(timeout=45)
        assert result(ui, send(ui, b, "/init"))["text"] == "中文回答"
        ui.post("runs/" + waiting["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
        assert result(ui, waiting)["status"] == "cancelled"
        assert result(ui, send(ui, b, "继续"))["text"] == "中文回答"
        assert len(requests) == 3
        assert all(
            keyed and body["model"] == "test-model" and not body.get("tools")
            for body, keyed in requests
        )
        history = json.dumps(requests[-1][0]["messages"], ensure_ascii=False)
        assert "/init" in history and "暂停" not in history

        switch = ROOT + "/connections/" + m["connection_id"] + "/activation"
        ui.http.patch(switch, json={"enabled": False}).raise_for_status()
        assert not caps(ui)["models"]
        assert send(ui, b, "停用", 503)["code"] == "OPENCODE_UNAVAILABLE"
        assert len(requests) == 3
        ui.http.patch(switch, json={"enabled": True}).raise_for_status()
        assert caps(ui)["models"][0]["id"] == m["id"]
        assert result(ui, send(ui, b, "恢复后继续"))["text"] == "中文回答"
        assert len(requests) == 4 and requests[-1][1]

        for code, expected in (
            (401, "OPENCODE_AUTH"),
            (402, "OPENCODE_BALANCE"),
            (429, "OPENCODE_LIMIT"),
        ):
            before = len(requests)
            row = result(ui, send(ui, tree(ui), str(code)))
            assert row["error"]["code"] == expected
            assert len(requests) == before + 1
        assert KEY not in json.dumps(ui.get(ROOT))
        assert KEY not in json.dumps(caps(ui))

    with Browser(tmp_path) as ui:
        assert caps(ui)["models"][0]["id"] == m["id"]
        assert result(ui, send(ui, b, "重启后继续"))["text"] == "中文回答"
        ui.post(ROOT + "/connect", dict(**profile, replace_id=m["connection_id"]), 200)
        changed = caps(ui)["models"][0]
        assert m["id"] != changed["id"]
        assert send(ui, b, "继续", 409)["code"] == "OPENCODE_CHANGED"
        default(ui, changed).raise_for_status()
        assert result(ui, send(ui, tree(ui), "免密服务"))["text"] == "中文回答"
        assert not requests[-1][1]

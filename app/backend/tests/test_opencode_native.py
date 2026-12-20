"""Opt-in ACP integration with a loopback-only synthetic Chat Completions service.

Run with CURIOTREE_TEST_OPENCODE=/absolute/path/to/opencode. This never uses an
existing OpenCode profile or an external inference endpoint.
"""

import io
import json
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import SecretStr
from test_api import WS, Browser, subscribe
from test_attachments_api import ClientHelper
from test_opencode import KEY, REMOTE, ROOT, caps, default, send, set_lan, tree

from opencode.models import PROVIDERS
from opencode.provider import OpenCodeAcpProvider
from opencode.routes import Connect, make_profile

BINARY = os.getenv("CURIOTREE_TEST_OPENCODE")
pytestmark = pytest.mark.skipif(
    not BINARY, reason="Set CURIOTREE_TEST_OPENCODE for the real CLI"
)


def tool_names(body):
    return [tool["function"]["name"] for tool in body.get("tools", [])]


def tool_request(message):
    if message["role"] == "tool" and "CT_LOOKUP_PUBLIC_DOCS" in str(message):
        return "websearch", {"query": "Python standard library documentation"}
    if message["role"] != "user":
        return None
    text = json.dumps(message, ensure_ascii=False)
    if "TEST_SEARCH" in text:
        return "websearch", {"query": "Python standard library documentation"}
    if "TEST_READ" in text:
        aid = re.search(r"TEST_READ:([0-9a-f-]+)", text) or re.search(
            r"- id=([0-9a-f-]+)", text
        )
        assert aid
        return "curiotree_read_attachment", {
            "attachment_id": aid[1],
            "ocr": "TEST_OCR" in text,
        }
    return None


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


@pytest.fixture(autouse=True)
def channels(monkeypatch):
    from native_loopback import install

    from opencode import runtime

    yield from install(monkeypatch, runtime)


@pytest.fixture
def upstream(channels):
    requests = []
    concurrent = threading.Barrier(2, timeout=30)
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
            if "TEST_CONCURRENT" in last:
                concurrent.wait()
            for code in (401, 402, 429):
                if f"TEST_ERROR_{code}" in last:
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
            if "解除等待" in last:
                wait.set()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                call = tool_request(body["messages"][-1])
                if call:
                    tool = {
                        "index": 0,
                        "id": f"call_{len(requests)}",
                        "type": "function",
                        "function": {"name": call[0], "arguments": json.dumps(call[1])},
                    }
                    for delta in [{"role": "assistant", "tool_calls": [tool]}, {}]:
                        chunk = {
                            "id": "chatcmpl-tool",
                            "object": "chat.completion.chunk",
                            "created": 1,
                            "model": "test-model",
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": delta,
                                    "finish_reason": None if delta else "tool_calls",
                                }
                            ],
                        }
                        self.wfile.write(
                            b"data: " + json.dumps(chunk).encode() + b"\n\n"
                        )
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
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
        channels(server)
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


async def test_native_provider_import(tmp_path, upstream, monkeypatch):
    """Use a synthetic OpenCode installation as the source, never a personal DB."""
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run with loopback only")
    url, requests, _ = upstream
    service = OpenCodeAcpProvider(tmp_path / "source")
    await service.detect(BINARY)
    profile, key = make_profile(
        Connect(kind="custom", base_url=url, model_id="test-model", key=SecretStr(KEY))
    )
    c = service.connection(profile)
    c.configure()
    await c.connect_key(key)
    data = c.runtime.directory / "data"
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(cfg))
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("OPENCODE_DB", str(data / "opencode.db"))
    assert (data / "opencode.db").is_file()
    entry = {
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": url},
        "models": {"test-model": {}, "another": {}},
    }
    (cfg / "opencode.json").write_text(json.dumps({"providers": {"ct-custom": entry}}))
    app = tmp_path / "destination"
    with Browser(app) as ui:
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        [choice] = ui.post(ROOT + "/local-providers", {}, 200)
        assert choice["method"] == "key" and KEY not in json.dumps(choice)
        state = ui.post(ROOT + "/import", {"id": choice["id"]}, 200)
        assert not requests and KEY not in json.dumps(state)
        assert {m["native_id"] for m in caps(ui)["models"]} == {
            "ct-custom/test-model",
            "ct-custom/another",
        }
        model = next(
            m for m in caps(ui)["models"] if m["native_id"].endswith("/test-model")
        )
        default(ui, model).raise_for_status()
    await c.dispose()
    with Browser(app) as ui:
        assert result(ui, send(ui, tree(ui), "继续"))["text"] == "中文回答"
        assert len(requests) == 1 and requests[0][1]


def test_native_effort_selection_and_overrides(tmp_path, upstream, monkeypatch):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run with loopback only")
    url, requests, _ = upstream
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.delenv("OPENCODE_DB", raising=False)
    entry = {
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": url},
        "models": {
            "test-model": {
                "variants": [
                    {
                        "id": "fast",
                        "settings": {"reasoningEffort": "low", "apiKey": KEY},
                    },
                    {"id": "deep", "body": {"reasoning_effort": "high", "other": KEY}},
                ],
            },
            "another": {},
        },
    }
    (cfg / "opencode.json").write_text(json.dumps({"providers": {"test": entry}}))
    with Browser(tmp_path / "app") as ui:
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        [choice] = ui.post(ROOT + "/local-providers", {}, 200)
        ui.post(ROOT + "/import", {"id": choice["id"]}, 200)
        models = {m["native_id"].split("/")[1]: m for m in caps(ui)["models"]}
        m, other = models["test-model"], models["another"]
        assert [o["value"] for o in m["efforts"]] == ["default", "fast", "deep"]
        default(ui, m, {m["connection_id"]: [other["id"]]}).raise_for_status()
        b = tree(ui)

        def verify(model, effort, expected):
            accepted = send(
                ui, b, "测试 " + str(effort), model=model["id"], effort=effort
            )
            assert result(ui, accepted)["text"] == "中文回答"
            body = requests[-1][0]
            assert body["model"] == model["native_id"].split("/")[1]
            assert body.get("reasoning_effort") == expected and KEY not in json.dumps(
                body
            )

        verify(m, "deep", "high")
        verify(m, "default", None)
        for level in ("low", "medium", "high", "xhigh", "max", None):
            verify(other, level, level)
        path = ROOT + "/connections/" + m["connection_id"] + "/efforts"
        ui.http.patch(
            path, json={"model": m["id"], "efforts": ["default", "fast", "max"]}
        ).raise_for_status()
        verify(m, "fast", "low")
        verify(m, "max", "max")
        ui.http.patch(path, json={"model": m["id"], "efforts": None}).raise_for_status()
        verify(m, "deep", "high")


def test_native_import_console_and_oauth(tmp_path, monkeypatch):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        pytest.skip("Run with loopback only")
    data = tmp_path / "opencode"
    data.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.delenv("OPENCODE_DB", raising=False)
    (data / "auth.json").write_text(
        json.dumps(
            {
                "opencode": {"type": "api", "key": KEY},
                "openai": {
                    "type": "oauth",
                    "access": KEY,
                    "refresh": KEY,
                    "expires": int(time.time() * 1000) + 3600000,
                },
            }
        )
    )
    with Browser(tmp_path / "app") as ui:
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        for candidate in ui.post(ROOT + "/local-providers", {}, 200):
            state = ui.post(ROOT + "/import", {"id": candidate["id"]}, 200)
            assert KEY not in json.dumps(state)
        assert {c["method"] for c in ui.get(ROOT)["connections"]} == {"oauth", "key"}
        assert {m["source"] for m in caps(ui)["models"]} >= {"provider", "go", "zen"}


def test_native_desktop_choice(tmp_path, upstream, monkeypatch):
    """Set CURIOTREE_TEST_OPENCODE to Desktop's resources/opencode-cli[.exe]."""
    from opencode import desktop, runtime

    assert BINARY
    binary = Path(BINARY).resolve()
    if not desktop.is_sidecar(binary):
        pytest.skip("requires the OpenCode desktop bundle")
    folder = binary.parents[2 if sys.platform == "darwin" else 1]
    monkeypatch.setattr(runtime, "cli_entries", lambda _: [])
    if folder not in desktop.roots():
        monkeypatch.setattr(desktop, "roots", lambda: [folder])
    monkeypatch.setenv("OPENCODE_DB", str(tmp_path / "personal.db"))
    url, requests, _ = upstream
    with Browser(tmp_path) as ui:
        state = ui.post(ROOT + "/check", {}, 200)
        candidate = state["desktop_candidate"]
        assert candidate and Path(candidate["path"]) == binary
        assert not state["version"] and not state["installing"]
        chosen = (
            ui.http.patch(
                ROOT + "/program", json={"candidate_id": candidate["candidate_id"]}
            )
            .raise_for_status()
            .json()
        )
        assert chosen["program_source"] == "desktop" and not chosen["enabled"]
        assert not chosen["connections"] and not requests
        ui.post(
            ROOT + "/connect",
            {"kind": "custom", "base_url": url, "model_id": "test-model", "key": KEY},
            200,
        )
        default(ui, caps(ui)["models"][0]).raise_for_status()
        branch = tree(ui)
        assert result(ui, send(ui, branch, "桌面端"))["text"] == "中文回答"
    with Browser(tmp_path) as ui:
        assert ui.get(ROOT)["program_source"] == "desktop"
        assert result(ui, send(ui, branch, "重启"))["text"] == "中文回答"
    assert len(requests) == 2 and all(keyed for _, keyed in requests)
    assert not (tmp_path / "personal.db").exists()
    assert not (tmp_path / "opencode-home/releases").exists()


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
            keyed
            and body["model"] == "test-model"
            and tool_names(body) == ["websearch"]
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
            row = result(ui, send(ui, tree(ui), f"TEST_ERROR_{code}"))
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


def upload_data(ui, branch, name, data):
    draft = ui.post(
        f"branches/{branch}/drafts", {"kind": "question", "anchor": None}, 201
    )
    did = draft["draft_id"]
    upload, rev = ClientHelper.upload_file(ui, did, name, data)
    aid = upload["attachment"]["attachment_id"]
    return {
        "draft_id": did,
        "draft_revision": rev,
        "attachment_ids": [aid],
        "focus_attachment_ids": [aid],
    }


def ocr_fixture(fmt):
    image = Image.new("RGB", (510, 108), "white")
    ImageDraw.Draw(image).text((18, 15), "CURIO 8527", font_size=60, fill="black")
    buf = io.BytesIO()
    image.save(buf, format=fmt)
    return buf.getvalue()


def tool_activities(ws, turn, row):
    activities = []
    while True:
        event = ws.receive_json()
        if event["type"] == "run.status" and event["run_id"] == turn["run_id"]:
            activities.append(event["tool_activity"])
            if event["status"] == row["status"]:
                return activities


@pytest.mark.parametrize("mode", ["auto", "off"])
def test_native_restricted_tools(tmp_path, upstream, mode):
    url, requests, _ = upstream
    with Browser(tmp_path) as ui:
        ui.http.patch("security/sandbox", json={"mode": mode}).raise_for_status()
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        ui.post(
            ROOT + "/connect",
            {"kind": "custom", "base_url": url, "model_id": "test-model"},
            200,
        )
        default(ui, caps(ui)["models"][0]).raise_for_status()
        branch = tree(ui)
        assert result(ui, send(ui, branch, "开"))["status"] == "completed"
        assert tool_names(requests[-1][0]) == ["websearch"]
        ui.http.patch("settings", json={"search_enabled": False}).raise_for_status()
        assert result(ui, send(ui, branch, "关"))["status"] == "completed"
        assert not tool_names(requests[-1][0])
        ui.http.patch("settings", json={"search_enabled": True}).raise_for_status()
        branch = tree(ui)
        marker = "CURIO_TOKEN_DEMO"
        with ui.http.websocket_connect(WS) as ws:
            subscribe(ws, branch)
            turn = send(
                ui,
                branch,
                "TEST_READ",
                **upload_data(ui, branch, "notes.txt", marker.encode()),
            )
            row = result(ui, turn)
            activities = tool_activities(ws, turn, row)
            assert "attachment" in activities and "search" not in activities
            assert activities[-1] is None
        assert row["status"] == "completed", (row, [tool_names(b) for b, _ in requests])
        both = {"curiotree_read_attachment", "websearch"}
        assert set(tool_names(requests[-1][0])) == both
        assert marker in json.dumps(requests[-1][0]["messages"][-1], ensure_ascii=False)
        assert ui.branch(branch)["turns"][-1]["answer_versions"][0]["search_enabled"]
        broker = ui.app.state.broker
        assert not broker._grants_by_token and not broker._native_sessions
        # Inherit the first answer's source material without submitting another file.
        child = ui.post(
            f"branches/{branch}/children",
            {
                "harness_id": "opencode",
                "question": "TEST_READ",
                "title": "读取继承资料",
                "revision": ui.branch(branch)["revision"],
                "anchor": {
                    "message_version_id": turn["answer_version_id"],
                    "start_offset": 0,
                    "end_offset": 2,
                    "exact_text": "中文",
                    "prefix": "",
                    "suffix": "回答",
                    "normalization_version": 1,
                },
            },
        )
        accepted = ui.wait("requests/" + child["request_id"])
        assert accepted["status"] == "ready", accepted
        completed = result(ui, accepted)
        assert completed["status"] == "completed"
        assert ui.branch(accepted["branch_id"])["turns"][0]["answer_versions"][0][
            "search_enabled"
        ]
        assert set(tool_names(requests[-1][0])) == both
        assert marker in str(requests[-1][0]["messages"][-1])
        ui.http.patch("settings", json={"search_enabled": False}).raise_for_status()
        regen = ui.regen(
            {
                "question_message_id": completed["message_id"],
                "answer_version_id": completed["answer_version_id"],
            }
        )
        assert result(ui, regen)["status"] == "completed"
        assert tool_names(requests[-1][0]) == ["curiotree_read_attachment"]
        assert marker in str(requests[-1][0]["messages"][-1])
        ui.http.patch("settings", json={"search_enabled": True}).raise_for_status()
        if caps(ui)["files"]["ocr_ready"]:
            for fmt in (
                ["png", "pdf"]
                if broker.tool_env.pdftoppm and broker.tool_env.pdf_ready
                else ["png"]
            ):
                target = tree(ui)
                data = upload_data(ui, target, f"scan.{fmt}", ocr_fixture(fmt))
                turn = send(ui, target, "TEST_READ TEST_OCR", **data)
                assert result(ui, turn)["status"] == "completed"
                content = str(requests[-1][0]["messages"][-1])
                assert "ocr_used" in content and "8527" in content
        if {name for _, name in socket.if_nameindex()} == {"lo"}:
            # Request a search only after the model receives the file contents.
            target = tree(ui)
            data = upload_data(ui, target, "notes.txt", b"CT_LOOKUP_PUBLIC_DOCS")
            with ui.http.websocket_connect(WS) as ws:
                subscribe(ws, target)
                attempt = send(ui, target, "TEST_READ", **data)
                row = result(ui, attempt)
                assert row["error"] and row["error"]["code"] == "SEARCH_UNAVAILABLE", (
                    row
                )
                seen = tool_activities(ws, attempt, row)
                assert seen.index("attachment") < seen.index("search")
                assert seen[-1] is None
            assert not broker._grants_by_token and not broker._native_sessions
            attempt = send(ui, tree(ui), "TEST_SEARCH")
            row = result(ui, attempt)
            assert row["error"] and row["error"]["code"] == "SEARCH_UNAVAILABLE", row
            # Turning search off also limits a manual retry of an older request.
            ui.http.patch("settings", json={"search_enabled": False}).raise_for_status()
            retry = ui.post("runs/" + attempt["run_id"] + "/retry")
            row = result(ui, retry)
            assert not ui.branch(attempt["branch_id"])["turns"][-1]["answer_versions"][
                -1
            ]["search_enabled"]
            assert not tool_names(requests[-1][0])
            assert row["error"] and row["error"]["code"] == "PERMISSION_DENIED", row


@pytest.mark.parametrize("mode", ["auto", "off"])
def test_native_attachment_isolation(tmp_path, upstream, mode):
    url, requests, _ = upstream
    with Browser(tmp_path) as ui:
        ui.http.patch("security/sandbox", json={"mode": mode}).raise_for_status()
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        ui.post(
            ROOT + "/connect",
            {"kind": "custom", "base_url": url, "model_id": "test-model"},
            200,
        )
        default(ui, caps(ui)["models"][0]).raise_for_status()
        a, b = tree(ui), tree(ui)
        left = upload_data(ui, a, "same.txt", b"ONLY_LEFT_612")
        right = upload_data(ui, b, "same.txt", b"ONLY_RIGHT_913")
        # Both sessions have a live grant when each asks for the other's file ID.
        one = send(
            ui, a, "TEST_CONCURRENT TEST_READ:" + right["attachment_ids"][0], **left
        )
        two = send(
            ui, b, "TEST_CONCURRENT TEST_READ:" + left["attachment_ids"][0], **right
        )
        for turn in (one, two):
            row = result(ui, turn)
            assert row["status"] == "completed", row
        assert len(requests) == 4
        history = json.dumps(requests, ensure_ascii=False)
        assert "ONLY_" not in history
        assert history.count("目标附件不在本轮授权范围内") == 2
        assert "CURIOTREE_READER" not in history and str(tmp_path) not in history
        # Reuse both sessions with fresh per-turn grants, this time for their own IDs.
        one = send(ui, a, "TEST_CONCURRENT TEST_READ left")
        two = send(ui, b, "TEST_CONCURRENT TEST_READ right")
        assert result(ui, one)["status"] == result(ui, two)["status"] == "completed"
        responses = [
            body for body, _ in requests[4:] if body["messages"][-1]["role"] == "tool"
        ]
        assert len(responses) == 2
        for body in responses:
            text = json.dumps(body)
            assert ("ONLY_LEFT_612" in text) == ("TEST_READ left" in text)
            assert ("ONLY_RIGHT_913" in text) == ("TEST_READ right" in text)
            assert set(tool_names(body)) == {"curiotree_read_attachment", "websearch"}
        broker = ui.app.state.broker
        assert not broker._native_sessions and not broker._grants_by_token


def test_native_policy_handover(tmp_path, upstream, monkeypatch):
    """HS-05. Old, direct and re-sandboxed generations share only one identity."""
    url, requests, slow = upstream
    path = "security/sandbox"
    # An ambient profile and API key must have no effect on the private client.
    monkeypatch.setenv("OPENCODE_DB", str(tmp_path / "foreign.db"))
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "foreign.json"))
    monkeypatch.setenv("OPENAI_API_KEY", "not-the-account")
    with Browser(tmp_path) as ui:
        if ui.get(path)["component"]["status"] != "ready":
            pytest.skip("requires an available system sandbox")
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        ui.post(
            ROOT + "/connect",
            {"kind": "custom", "base_url": url, "model_id": "test-model", "key": KEY},
            200,
        )
        model = caps(ui)["models"][0]
        default(ui, model).raise_for_status()
        set_lan(ui, model)
        a, b = tree(ui), tree(ui)
        ui.http.headers.update(REMOTE)
        old = send(ui, a, "暂停等待新进程")
        del ui.http.headers["X-Curio-Remote"]
        assert slow.wait(timeout=35)
        status = ui.http.patch(path, json={"mode": "off"}).raise_for_status().json()
        first = status["harnesses"][0]
        assert first["sandbox_tasks"] == 1 and first["next_run"] == "direct"
        assert first["sandbox_processes"] >= 1
        ui.http.headers.update(REMOTE)
        assert send(ui, b, "禁止发送", 403)["code"] == "PERMISSION_DENIED"
        del ui.http.headers["X-Curio-Remote"]
        assert result(ui, send(ui, b, "直接运行"))["text"] == "中文回答"
        assert ui.get(path)["harnesses"][0]["direct_processes"] >= 1
        ui.http.patch(path, json={"mode": "auto"}).raise_for_status()
        assert ui.get(path)["harnesses"][0]["sandbox_tasks"] == 1
        ui.http.headers.update(REMOTE)
        assert result(ui, send(ui, b, "解除等待"))["text"] == "中文回答"
        del ui.http.headers["X-Curio-Remote"]
        assert result(ui, old)["text"] == "中文回答"
        assert ui.get(path)["harnesses"][0]["sandbox_tasks"] == 0
        assert len(requests) == 3 and all(auth for _, auth in requests)
        assert "直接运行" in json.dumps(requests[-1][0], ensure_ascii=False)
        assert not (tmp_path / "foreign.db").exists()


def test_native_missing_sandbox_is_local_only(tmp_path, upstream, monkeypatch):
    from sandbox import policy
    from sandbox.models import Component

    url, requests, _ = upstream
    monkeypatch.setattr(
        policy,
        "inspect_host",
        lambda platform, root: Component(
            name=policy.component_name(platform), status="missing"
        ),
    )
    monkeypatch.setattr("reader_broker._probe_bwrap", lambda _: False)
    with Browser(tmp_path) as ui:
        assert ui.get("security/sandbox")["mode"] == "auto"
        ui.http.patch(ROOT + "/program", json={"path": BINARY}).raise_for_status()
        ui.post(
            ROOT + "/connect",
            {"kind": "custom", "base_url": url, "model_id": "test-model", "key": KEY},
            200,
        )
        model = caps(ui)["models"][0]
        assert not caps(ui)["files"]["enabled"]
        default(ui, model).raise_for_status()
        set_lan(ui, model)
        branch = tree(ui)
        first = send(ui, branch, "本机缺少沙箱")
        assert result(ui, first)["text"] == "中文回答"
        state = ui.get("security/sandbox")
        assert state["harnesses"][0]["direct_processes"] == 1
        assert state["installation"]["stage"] == "idle"
        ui.http.headers.update(REMOTE)
        assert ui.regen(first, 403)["code"] == "PERMISSION_DENIED"
        assert send(ui, branch, "拒绝新任务", 403)["code"] == "PERMISSION_DENIED"
        assert len(requests) == 1

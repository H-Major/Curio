"""Optional real agy ACP tests. Empty identity, local fake Gemini API, synthetic file."""

import asyncio
import hashlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from antigravity_cli import runtime
from antigravity_cli.client import Client
from attachments import BlobStore, ToolEnv
from db import Fault, Settings, uid
from reader_broker import AuthorizedBlob, ReaderBroker
from sandbox.policy import Sandbox

AGY = os.getenv("CURIOTREE_TEST_AGY")
pytestmark = pytest.mark.skipif(
    not AGY, reason="Set CURIOTREE_TEST_AGY to an official CLI for loopback tests"
)
TEST_KEY = "ct-test-only"
FILE_MARKER = "READ_ONLY_123"
SEARCH_MARKER = "SEARCH_DONE_456"


@pytest.fixture(autouse=True)
def channels(monkeypatch):
    from native_loopback import install

    from antigravity_cli import runtime

    yield from install(monkeypatch, runtime)


@pytest.fixture
def upstream(monkeypatch, channels):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            tools = {
                tool["name"]
                for group in req.get("tools", [])
                for tool in group.get("functionDeclarations", [])
            }
            last = str(req["contents"][-1])
            seen.append((tools, last))
            if not tools:
                part = {"text": SEARCH_MARKER if "stream" not in self.path else "title"}
            elif "CT_DENIED" in last and "functionResponse" not in last:
                part = {
                    "functionCall": {"name": "manage_task", "args": {"Action": "list"}}
                }
            elif (
                "CT_READ:" in last or "这是一次工具检查" in last
            ) and "functionResponse" not in last:
                match = re.search(r"(?:CT_READ:|#ct-file/)([a-f0-9-]+)", last)
                assert match
                part = {
                    "functionCall": {
                        "name": "call_mcp_tool",
                        "args": {
                            "ServerName": "curiotree",
                            "ToolName": "read_attachment",
                            "Arguments": {"attachment_id": match[1]},
                        },
                    }
                }
            elif (
                FILE_MARKER in last or "2023-10-02" in last or "CT_SEARCH_ONLY" in last
            ) and "search_web" in tools:
                part = {
                    "functionCall": {
                        "name": "search_web",
                        "args": {"query": "Python library docs"},
                    }
                }
            elif "这是一次工具检查" in str(req["contents"]):
                contents = str(req["contents"])
                code = re.search(r"资料编号 ([0-9a-f]{12})", contents)
                ref = re.search(r"#ct-file/[a-f0-9-]+", contents)
                assert code and ref and SEARCH_MARKER in last
                part = {
                    "text": f"{code[1]} 2023-10-02 [记录]({ref[0]}?line_start=1&line_end=2) 2024-10-07 [官方](https://www.python.org/downloads/release/python-3130/)"
                }
            else:
                part = {"text": "中文回答"}
            data = json.dumps(
                {
                    "candidates": [
                        {
                            "content": {"parts": [part], "role": "model"},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 100,
                        "candidatesTokenCount": 7,
                        "totalTokenCount": 107,
                    },
                }
            )
            self.send_response(200)
            if "stream" in self.path:
                self.send_header("Content-Type", "text/event-stream")
                data = "data: " + data + "\n\n"
            else:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    channels(server)
    endpoint = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(
        runtime,
        "environment",
        lambda: {
            "LANG": "C.UTF-8",
            "GOOGLE_GEMINI_BASE_URL": endpoint,
            "HTTP_PROXY": "http://127.0.0.1:0",
            "HTTPS_PROXY": "http://127.0.0.1:0",
            "NO_PROXY": "127.0.0.1,localhost",
        },
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield seen
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


async def target_for(tmp_path):
    assert AGY
    target = Sandbox(tmp_path).register("antigravity")
    await target.select(Path(AGY))
    ver = (await runtime.Runtime(target).output("--version")).decode().strip()
    return target, ver


@pytest.mark.parametrize(
    "search,read", [(False, False), (True, False), (False, True), (True, True)]
)
async def test_native_attachments_and_search(tmp_path, upstream, search, read):
    target, ver = await target_for(tmp_path)
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    await broker.start()
    if read and not broker.ready:
        await broker.close()
        pytest.skip("Requires isolated reader")
    aid = uid()
    content = FILE_MARKER.encode()
    store.object_path(aid).write_bytes(content)
    token = broker.register_run(
        "run",
        "branch",
        1,
        [
            AuthorizedBlob(
                aid, aid, hashlib.sha256(content).hexdigest(), "txt", "available"
            )
        ],
    )
    client = Client(
        runtime.Runtime(
            target,
            api_key=TEST_KEY,
            search=search,
            reader=broker.sock_path if read else None,
        ),
        ver,
    )
    try:
        async with asyncio.timeout(35):
            await client.open(token if read else None)
            models = await client.models()
            active = models[0]
            answer = []
            changes = []

            async def deny():
                return False

            await client.generate(
                active["native_id"],
                active["efforts"][0]["value"] if active["efforts"] else None,
                f"CT_READ:{aid}" if read else "CT_SEARCH_ONLY" if search else "text",
                answer.append,
                lambda *_: None,
                deny,
                lambda: None,
                changes.append,
            )
            assert "".join(answer) == "中文回答"
            expected = {"manage_task"}
            if read:
                expected.update({"call_mcp_tool", "list_resources", "read_resource"})
            if search:
                expected.add("search_web")
            assert all(t == expected for t, _ in upstream if t)
            assert any(t for t, _ in upstream)
            assert ("attachment" in changes) == read
            assert ("search" in changes) == search
            assert any(FILE_MARKER in text for _, text in upstream) == read
            assert any(SEARCH_MARKER in text for _, text in upstream) == search
    finally:
        broker.revoke_run("run")
        await client.close()
        await broker.close()
    assert not target.processes


async def test_no_prompt_after_configuration_loss(tmp_path, upstream, monkeypatch):
    target, ver = await target_for(tmp_path)
    monkeypatch.setattr("antigravity_cli.client.AGENT", "missing")
    client = Client(runtime.Runtime(target, api_key=TEST_KEY), ver)
    try:
        with pytest.raises(Fault) as err:
            await client.open()
        assert err.value.code == "ANTIGRAVITY_ISOLATION"
        assert not upstream
    finally:
        await client.close()


@pytest.mark.parametrize("direct", [True, False])
async def test_internal_task_is_denied(tmp_path, upstream, direct):
    target, ver = await target_for(tmp_path)
    if direct:
        target.owner.preferences.mode = "off"
        target.invalidate()
    client = Client(runtime.Runtime(target, api_key=TEST_KEY), ver)
    try:
        async with asyncio.timeout(35):
            await client.open()
            active = (await client.models())[0]
            answer = []

            async def deny():
                return False

            with pytest.raises(Fault, match="PERMISSION_DENIED"):
                await client.generate(
                    active["native_id"],
                    active["efforts"][0]["value"] if active["efforts"] else None,
                    "CT_DENIED",
                    answer.append,
                    lambda *_: None,
                    deny,
                    lambda: None,
                    None,
                )
            assert not answer and not client.alive
    finally:
        await client.close()


def test_full_api_verification_and_private_reader(tmp_path, upstream, monkeypatch):
    from test_api import Browser
    from test_attachments_api import ClientHelper

    from antigravity_cli import programs

    class UploadBrowser(Browser, ClientHelper):
        pass

    assert AGY
    binary = Path(AGY)
    path = "connection/antigravity"
    monkeypatch.setattr(programs, "entries", lambda: [binary])
    with UploadBrowser(tmp_path) as ui:
        state = ui.get(path)
        assert state["candidates"], state["error"]
        if not state["reader_ready"]:
            pytest.skip("No isolated reader")
        ui.http.patch(
            path + "/program",
            json={"candidate_id": state["candidates"][0]["candidate_id"]},
        ).raise_for_status()
        state = ui.post(path + "/connections", {"alias": "Demo", "key": TEST_KEY}, 200)
        assert state["connections"][0]["count"] and not upstream

        def model():
            return next(
                c
                for c in ui.get("capabilities")["harnesses"]
                if c["harness_id"] == "antigravity"
            )["models"][0]

        m = model()
        assert not m["search_available"] and not m["files"]["readable_extensions"]
        request = {"model": m["id"], "search": True, "read": True}
        ui.post(path + "/models/verify", {**request, "confirmed": False}, 422)
        assert not upstream
        checked = ui.post(path + "/models/verify", {**request, "confirmed": True}, 200)
        assert checked == {"read": True, "search": True}
        assert (
            "txt" in model()["files"]["readable_extensions"]
            and model()["search_available"]
        )
        service = ui.app.state.antigravity_versions.service
        assert not service.bindings
        combo = {
            "model": m["id"],
            "effort": m["efforts"][0]["value"] if m["efforts"] else None,
        }
        branch = ui.root()
        ui.http.patch(
            f"branches/{branch}/preferences",
            json={"harness_id": "antigravity", "preference_revision": 1, **combo},
        ).raise_for_status()
        did = ui.post(f"branches/{branch}/drafts", {"kind": "question"}, 201)[
            "draft_id"
        ]
        uploaded, revision = ui.upload_file(did, "example.txt", FILE_MARKER.encode())
        aid = uploaded["attachment"]["attachment_id"]
        first = ui.post(
            f"branches/{branch}/questions",
            {
                **combo,
                "question": "CT_READ:" + aid,
                "tip_version_id": None,
                "draft_id": did,
                "draft_revision": revision,
                "attachment_ids": [aid],
                "focus_attachment_ids": [aid],
            },
        )

        def wait(result):
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                run = ui.get("runs/" + result["run_id"])
                if run["status"] not in ("queued", "running", "preparing"):
                    assert run["status"] == "completed", run.get("error")
                    return
                time.sleep(0.1)
            pytest.fail("native timeout")

        wait(first)
        assert any(FILE_MARKER in last for _, last in upstream)
        assert any(SEARCH_MARKER in last for _, last in upstream)
        assert service.broker and not service.broker._grants_by_token
        ui.http.patch("settings", json={"search_enabled": False}).raise_for_status()
        upstream.clear()
        next_turn = ui.post(
            f"branches/{branch}/questions",
            {
                **combo,
                "question": "CT_READ:" + aid,
                "tip_version_id": ui.branch(branch)["current_tip_version_id"],
            },
        )
        wait(next_turn)
        assert any(FILE_MARKER in last for _, last in upstream)
        assert all("search_web" not in tools for tools, _ in upstream)
        assert not service.broker._grants_by_token
        upstream.clear()
        confirmed = {**request, "confirmed": True}
        ui.post(path + "/models/verify", confirmed, 409)
        assert not upstream
        ui.http.patch("settings", json={"search_enabled": True}).raise_for_status()
        from antigravity_cli import verification

        monkeypatch.setattr(verification, "question", lambda *_: "no tool evidence")
        error = ui.post(path + "/models/verify", confirmed, 422)
        assert error["code"] == "ANTIGRAVITY_TOOLS"
        assert (
            not model()["search_available"]
            and not model()["files"]["readable_extensions"]
        )
        assert not service.broker._grants_by_token


def test_independent_login_start_cancel_never_reuses_or_saves(
    tmp_path, upstream, monkeypatch
):
    from test_api import Browser

    from antigravity_cli import programs

    assert AGY
    binary = Path(AGY)
    path = "connection/antigravity"
    monkeypatch.setattr(programs, "entries", lambda: [binary])
    with Browser(tmp_path) as ui:
        state = ui.get(path)
        assert state["candidates"]
        ui.http.patch(
            path + "/program",
            json={"candidate_id": state["candidates"][0]["candidate_id"]},
        ).raise_for_status()
        if not state["private_login"]:
            ui.post(path + "/login/start", {"alias": "test"}, 409)
            return
        service = ui.app.state.antigravity_versions.service
        before = service.settings.model_dump()
        started = ui.http.post(path + "/login/start", json={"alias": "test"})
        assert started.status_code == 200, started.json().get("code")
        pending = started.json()["login"]
        assert pending["state"] == "pending" and pending["url"].startswith(
            "https://accounts.google.com/o/oauth2/"
        )
        folder = service.root / "logins" / pending["login_id"]
        assert folder.exists()
        cleared = ui.http.delete(path + "/login").raise_for_status().json()
        assert not folder.exists() and not cleared["login"]["url"] and not upstream
        assert service.settings.model_dump() == before and not service.target.processes

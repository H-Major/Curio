"""Opt-in native ACP smoke with temporary HOME, synthetic keys and loopback inference."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest
from check_isolated_codex import sse as responses
from check_isolated_dsh import sse as messages
from check_isolated_opencode import completion
from test_isolated_antigravity import reply
from test_personal_chat import scenario

import answer_files
from acp_proxy import managed
from acp_proxy.history import Attempt, CannotResume
from attachments import BlobStore, ToolEnv
from db import Settings, uid
from development import host
from harness_plugins import experience
from isolation import egress
from isolation.driver import Driver
from reader_broker import ReaderBroker


def binary(variable):
    return Path(os.environ["CURIO_TEST_" + variable]).resolve(strict=True)


def cli(h):
    program = SimpleNamespace(
        harness_id=h,
        fingerprint="same",
        executable=binary(h.upper()),
        version="test",
        accepted=lambda: True,
    )
    if h == "codex":
        program.node = binary("NODE")
        program.acp = binary("CODEX_ACP")
        program.acp_version = "2.14.1"
    elif h == "dsh":
        program.electron = False
        program.script = binary("DSH_SCRIPT")
        program.node = program.executable
        program.dependencies = (program.script.parents[1],)
        program.wheel_package = None
    elif h == "antigravity":
        program.version = os.getenv("CURIO_TEST_AGY_VERSION", "1.6.3")
    return program


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    for directory, file in (
        (".codex", "AGENTS.md"),
        (".config/opencode", "AGENTS.md"),
        (".gemini", "GEMINI.md"),
        (".dsh", "cordis.patch.yml"),
    ):
        folder = tmp_path / directory
        folder.mkdir(parents=True)
        text = "personal-marker"
        if directory == ".dsh":
            text = (
                "- id: system-prompt\n  config:\n    personaSuffix: personal-marker\n"
            )
        (folder / file).write_text(text, encoding="utf-8")
    clean = {
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
        "NO_PROXY": "127.0.0.1,localhost",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "XDG_CONFIG_HOME": str(tmp_path / ".config"),
        "XDG_DATA_HOME": str(tmp_path / ".local/share"),
        "XDG_CACHE_HOME": str(tmp_path / ".cache"),
        "XDG_STATE_HOME": str(tmp_path / ".local/state"),
        "CODEX_HOME": str(tmp_path / ".codex"),
        "DSH_HOME": str(tmp_path / ".dsh"),
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
    }
    for name, value in clean.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(host, "environment", lambda: dict(clean))


@pytest.mark.parametrize("h", ["opencode", "codex", "dsh", "antigravity"])
async def test_real_demo_system(h, tmp_path, monkeypatch):
    program = cli(h)
    calls = []

    @asynccontextmanager
    async def simulated(ctx, service, method, msg):
        data = json.loads(msg.body)
        calls.append(data)
        if h == "opencode":
            yield completion("fixture", "OK")
        elif h == "codex":
            yield responses(None, "OK")
        elif h == "dsh":
            yield messages("fixture", False, "OK")
        else:
            raw = ("data: " + json.dumps(reply({"text": "OK"})) + "\n\n").encode()
            yield httpx.Response(
                200, content=raw, headers={"content-type": "text/event-stream"}
            )

    monkeypatch.setattr(egress, "exchange", simulated)
    ctx, secret, turn, workspace, stream = scenario(
        h,
        program,
        demo=True,
        endpoint=None if h == "antigravity" else "https://model.example.org/v1",
    )
    async with workspace:
        workspace.make()
        async with asyncio.timeout(34):
            await managed.generate(ctx, secret, turn)
    assert "OK" in "".join(stream)
    assert calls and all(
        json.dumps(body, ensure_ascii=False).count(experience.INSTRUCTIONS) == 1
        for body in calls
    )
    assert all("Synthetic question" in str(body) for body in calls)
    assert not any("personal-marker" in str(body) for body in calls)


@pytest.mark.parametrize("h", ["opencode", "codex", "dsh", "antigravity"])
@pytest.mark.parametrize("timeline", [False, True], ids=["profile", "timeline"])
async def test_real_personal_chat(h, tmp_path, monkeypatch, timeline):
    calls = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            if h == "opencode":
                assert self.headers.get("Authorization") == "Bearer " + secret["key"]
            if self.path.endswith("/chat/completions"):
                if h == "dsh":
                    raw = messages("fixture", False, "OK").content
                elif "Write fixture" in str(body["messages"]) and len(calls) == 4:
                    args = {"path": "outputs/example.txt", "content": "fixture result"}
                    raw = completion("fixture", tool=("write", args)).content
                else:
                    raw = completion("fixture", "OK").content
            elif self.path.endswith("/responses"):
                raw = responses(None, "OK").content
            elif "streamGenerateContent" in self.path:
                raw = ("data: " + json.dumps(reply({"text": "OK"})) + "\n\n").encode()
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    program = cli(h)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    service = Thread(target=server.serve_forever, daemon=True)
    service.start()
    URL = "http://127.0.0.1:" + str(server.server_port)
    if h == "antigravity":
        monkeypatch.setattr("isolation.antigravity.gemini.ORIGIN", URL)
    driver = Driver(None, None)

    async def verify(ctx, *, personal=False):
        assert personal and ctx.program is program

    monkeypatch.setattr(driver, "verify_program", verify)
    try:
        ctx, secret, turn, workspace, stream = scenario(
            h, program, endpoint=None if h == "antigravity" else URL + "/v1"
        )
        async with workspace:
            workspace.make()
            if timeline:
                from unittest.mock import AsyncMock

                from development.sessions import Development
                from development.worker import identity
                from timeline.reducer import Execution, current

                if h == "codex":
                    program.version = os.getenv("CURIO_TEST_CODEX_VERSION", "test")
                ticket = workspace.ticket
                ticket.run = ticket.request_id = uid()
                ticket.jobs = SimpleNamespace(
                    development=Development(),
                    cfg=SimpleNamespace(approval_timeout=30),
                    flush_ticket=AsyncMock(),
                )
                e = Execution(ticket, uid(), h)
                e.directory = {
                    "path": str(workspace.work),
                    "identity": identity(workspace.work),
                    "project_id": uid(),
                }
                token = current.set(e)
                try:
                    turn.owner_native = True
                    turn.delta = lambda text: (e.append(text), stream.append(text))
                    turn.replace = lambda text: (
                        e.replace(text),
                        stream.__setitem__(slice(None), [text]),
                    )
                    async with asyncio.timeout(34):
                        await driver.generate(ctx, secret, turn)
                    # agy also generates a title. Only the actual question
                    # has the native tools, the two upstream purposes are distinct.
                    questions = [
                        b
                        for b in calls
                        if "conversation title generator"
                        not in str(b.get("systemInstruction"))
                    ]
                    assert "OK" in e.text and len(questions) == 1 and e.trace
                    assert len(calls) == 1 or (h == "antigravity" and len(calls) == 2)
                    assert not any(
                        experience.INSTRUCTIONS in str(body) for body in calls
                    )
                    return
                finally:
                    current.reset(token)
            if h == "opencode":
                cfg = Settings(data=tmp_path / "reader")
                broker = ReaderBroker(BlobStore(cfg), ToolEnv.detect(cfg))
                await broker.start()
                try:
                    first = turn
                    if broker.ready:
                        first = replace(
                            turn,
                            broker=broker,
                            token=broker.register_run("run", "branch", 1, []),
                            reader=broker.sock_path,
                            target=replace(turn.target, read=True),
                        )
                        workspace.ticket.targets = [first.target]
                    async with asyncio.timeout(34):
                        await driver.generate(ctx, secret, first)
                finally:
                    workspace.ticket.targets = [turn.target]
                    await broker.close()
            else:
                async with asyncio.timeout(34):
                    await driver.generate(ctx, secret, turn)
            assert "OK" in "".join(stream)
            assert any("Synthetic question" in str(body) for body in calls)
            if h == "opencode":
                assert turn.native.completed
                assert turn.native.state
            assert any("personal-marker" in str(body) for body in calls)
            assert not any(experience.INSTRUCTIONS in str(body) for body in calls)
        if h == "opencode":
            assert len(calls) == 1
            for fork in (False, True):
                native = Attempt(source=turn.native.completed, state=turn.native.state)
                if fork:
                    native.source = await managed.fork(
                        ctx,
                        turn.model,
                        None,
                        native.source,
                        native.state,
                        SimpleNamespace(native=native, request_id=uid()),
                    )
                    assert (
                        native.source
                        and native.source.session != turn.native.completed.session
                    )
                async with answer_files.Workspace(
                    workspace.jobs, workspace.ticket
                ) as follow:
                    follow.make()
                    fresh = replace(
                        turn, native=native, prompt="Fork" if fork else "Follow-up"
                    )
                    async with asyncio.timeout(35):
                        await driver.generate(ctx, secret, fresh)
                    assert len(calls) == (3 if fork else 2)
                    assert "Synthetic question" in str(calls[-1])
                    assert fresh.prompt in str(calls[-1])
                    if fork:
                        assert "Follow-up" not in str(calls[-1])
            async with answer_files.Workspace(
                workspace.jobs, workspace.ticket
            ) as files:
                files.make()
                fresh = replace(turn, native=Attempt(), prompt="Write fixture")
                async with asyncio.timeout(35):
                    await driver.generate(ctx, secret, fresh)
                assert len(calls) == 5
                assert (files.out / "example.txt").read_text() == "fixture result"
                assert fresh.native.state is None
            (tmp_path / ".config/opencode/AGENTS.md").write_text("changed-profile")
            native = Attempt(source=turn.native.completed, state=turn.native.state)
            async with answer_files.Workspace(
                workspace.jobs, workspace.ticket
            ) as edited:
                edited.make()
                with pytest.raises(CannotResume):
                    await driver.generate(ctx, secret, replace(turn, native=native))
                assert not native.delivered and len(calls) == 5
    finally:
        server.shutdown()
        service.join()
        server.server_close()

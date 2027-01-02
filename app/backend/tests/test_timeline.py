"""AC-58. Real scheduler, SQLite, HTTP reads and controlled native updates."""

import asyncio
import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError
from test_api import ui as browser_fixture
from test_attachments_api import make_gif_bytes

from db import uid
from harness_plugins.codex.development import CodexTraceAdapter
from timeline import runtime
from timeline.contracts import Batch

ui = browser_fixture


@pytest.mark.parametrize("mime", ["image/png", "image/gif"], ids=["png", "gif"])
def test_inline_image_and_reconnect(ui, monkeypatch, mime):
    if mime == "image/gif":
        raw = make_gif_bytes()
    else:
        pixels = io.BytesIO()
        Image.new("RGB", (640, 320), "#137870").save(pixels, "PNG")
        raw = pixels.getvalue()
    image = {
        "type": "image",
        "data": base64.b64encode(raw).decode(),
        "mimeType": mime,
    }

    async def stream(prompt, delta, usage, sid, approve):
        e = runtime.current.get()
        assert e
        await runtime.directory(e)
        trace = runtime.trace_for(e)
        trace.configure(adapter=CodexTraceAdapter())
        await runtime.before_prompt()
        delta("甲🔥")
        packet = {
            "sessionUpdate": "tool_call",
            "toolCallId": "cmd",
            "name": "exec_command",
            "title": "检查页面",
            "kind": "execute",
            "status": "in_progress",
        }
        trace.observe_update(packet)
        trace.observe_update(packet)
        await runtime.flush(e)
        trace.observe_update(
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "cmd",
                "_meta": {"terminal_exit": {"exit_code": 0}},
                "content": [{"type": "content", "content": image}],
            }
        )
        delta("\n\n乙")
        await asyncio.sleep(0.05)

    monkeypatch.setattr(ui.agent, "stream", stream)
    branch = ui.root()
    run = ui.ask(branch, "go")["run_id"]
    url = f"executions/{run}"
    snap = ui.get(url + "/timeline")
    assert [i["kind"] for i in snap["items"]] == ["text", "tool", "image", "text"]
    first, tool, preview, last = snap["items"]
    assert first["range"] == {"start_cp": 0, "end_cp": 2}
    assert tool["body"]["state"] == "completed" and tool["body"]["exit_code"] == 0
    assert 0 <= tool["body"]["start_ms"] <= tool["body"]["end_ms"] <= snap["head"]["duration_ms"]
    assert last["body"]["text"] == "\n\n乙" and last["range"]["start_cp"] == 2
    assert preview["parent_item_id"] == tool["item_id"]
    assert preview["body"]["state"] == "available", preview
    assert snap["head"]["status"] == "completed" and not snap["head"]["ticking"]
    path = url + "/media/" + preview["body"]["media_id"]
    assert ui.http.get(path + "?variant=original").content == raw
    assert preview["body"]["mime"] == mime
    if mime == "image/gif":
        assert not preview["body"]["has_thumbnail"]
    else:
        assert Image.open(io.BytesIO(ui.http.get(path).content)).size == (480, 240)
    assert ui.http.get(path.replace(run, uid())).status_code == 404
    delta = ui.get(url + "/timeline?epoch=" + snap["epoch"] + "&after=0")
    assert delta["through"] == snap["cursor"]
    events = [
        c["body"]
        for b in delta["batches"]
        for c in b["changes"]
        if c.get("item_id") == tool["item_id"]
    ]
    assert events[0]["end_ms"] is None
    assert events[0]["start_ms"] == events[-1]["start_ms"]
    assert events[-1] == tool["body"]
    assert [b["from_cursor"] for b in delta["batches"]] == list(range(snap["cursor"]))
    assert (
        sum(
            c["type"] == "turn.finished" for b in delta["batches"] for c in b["changes"]
        )
        == 1
    )
    assert ui.get(url + "/timeline?epoch=" + uid() + "&after=2") == snap
    page = ui.get(f"branches/{branch}/sync")
    assert page["timeline_snapshots"][0] == snap
    assert page["auto_workspace"]["id"]
    for field, value in [("to_cursor", 2**53), ("from_cursor", True)]:
        with pytest.raises(ValidationError):
            Batch.model_validate(dict(delta["batches"][0], **{field: value}))
    backup = ui.post("backups", status=200)

    def expire(d):
        d.execute(
            "UPDATE timeline_media SET expires_at='2000-01-01' WHERE execution_id=?",
            run,
        )
        assert runtime.expire(d)
        assert not d.value(
            "SELECT original_id FROM timeline_media WHERE execution_id=?", run
        )

    ui.http.portal.call(ui.app.state.jobs.db.call, expire)
    assert ui.http.get(path).status_code == 404
    assert ui.get(url + "/timeline")["items"][2]["body"]["state"] == "expired"
    ui.post(f"backups/{backup['id']}/restore", {"confirm": True}, status=200)
    restored = ui.get(url + "/timeline")
    assert restored["items"] == snap["items"] and restored["epoch"] != snap["epoch"]
    assert ui.http.get(path + "?variant=original").content == raw


def test_protocol_examples():
    import re

    doc = (
        Path(__file__).resolve().parents[3]
        / "docs/系统设计/专题设计/Harness公共事件协议.md"
    )
    batches = [
        Batch.model_validate(json.loads(example))
        for example in re.findall(r"```json\n(.*?)```", doc.read_text(), re.DOTALL)
    ]
    assert len(batches) == 2 and batches[0].to_cursor == batches[1].from_cursor


def test_oversized_batch_and_recovery(ui, monkeypatch):
    async def stream(prompt, delta, usage, sid, approve):
        delta("答" * 6000)
        e = runtime.current.get()
        assert e
        await runtime.flush(e)
        e.job(uid(), "独立终端")

    monkeypatch.setattr(ui.agent, "stream", stream)
    branch = ui.root()
    run = ui.ask(branch, "go")["run_id"]
    url = f"executions/{run}/timeline"
    snap = ui.get(url)
    assert snap["head"]["background_count"] == 1 and not snap["head"]["ticking"]
    assert ui.get(url + "?epoch=" + snap["epoch"] + "&after=0")["mode"] == "snapshot"
    from timeline.store import recover

    ui.http.portal.call(ui.app.state.jobs.db.call, recover)
    restored = ui.get(url)
    assert restored["head"]["background_count"] == 0
    assert restored["items"][-1]["body"]["state"] == "interrupted"
    assert restored["head"]["status"] == "completed"
    assert restored["head"]["duration_ms"] == snap["head"]["duration_ms"]


def test_child_session_same_call_id_does_not_change_root():
    from types import SimpleNamespace

    from development.sessions import Trace
    from harness_plugins.opencode.delivery import Jobs
    from timeline.reducer import Execution

    e = Execution(SimpleNamespace(run=uid()), uid(), "opencode")
    trace = Trace("project")
    trace.execution = e
    trace.observe_update(
        {
            "sessionUpdate": "tool_call",
            "kind": "other",
            "toolCallId": "same",
            "name": "task",
            "status": "in_progress",
        }
    )
    jobs = Jobs(None)
    info = jobs.child(
        {
            "toolCallId": "same",
            "name": "task",
            "rawOutput": {"metadata": {"sessionID": "child"}},
        }
    )
    assert info
    e.child(*info)
    packet = {
        "sessionUpdate": "tool_call",
        "kind": "read",
        "toolCallId": "same",
        "name": "read",
        "status": "completed",
    }
    e.observe_child("unrelated", packet)
    e.observe_child("child", packet)
    e.observe_child(
        "child",
        {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "private"},
        },
    )
    root, child, step = e.items.values()
    assert step["parent_item_id"] == child["item_id"] and step["agent_id"]
    assert (
        root["body"]["state"] == "in_progress" and step["body"]["state"] == "completed"
    )
    assert not e.text


def test_paged_timeline_preserves_an_early_running_command(ui, monkeypatch):
    from timeline import store

    active_page = None

    async def stream(prompt, delta, usage, sid, approve):
        nonlocal active_page
        e = runtime.current.get()
        assert e
        await runtime.directory(e)
        trace = runtime.trace_for(e)
        await runtime.before_prompt()
        trace.observe_update(
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "first",
                "kind": "execute",
                "title": "First command",
                "status": "in_progress",
            }
        )
        for index in range(205):
            trace.observe_update(
                {
                    "sessionUpdate": "tool_call",
                    "toolCallId": str(index),
                    "kind": "read",
                    "status": "completed",
                }
            )
        await runtime.flush(e)
        active_page = await e.ticket.jobs.db.read(
            lambda d: store.snapshot(d, d.get("timeline_executions", e.id))
        )
        trace.observe_update(
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "first",
                "status": "completed",
                "rawOutput": {"exit_code": 0},
            }
        )
        delta("Done")

    monkeypatch.setattr(ui.agent, "stream", stream)
    run = ui.ask(ui.root(), "paginate")["run_id"]
    assert active_page and active_page["before"] is not None
    assert active_page["items"][0]["body"]["state"] == "in_progress"
    assert active_page["items"][0]["body"]["label"] == "First command"
    path = f"executions/{run}/timeline"
    page = ui.get(path)
    items = page["items"]
    while page["before"] is not None:
        page = ui.get(f"{path}?epoch={page['epoch']}&before={page['before']}")
        items = page["items"] + items

    assert len(items) == len({i["item_id"] for i in items}) == 207
    first = items[0]["body"]
    assert {k: first[k] for k in ("label", "kind", "state", "exit_code")} == {
        "label": "First command",
        "kind": "execute",
        "state": "completed",
        "exit_code": 0,
    }


def test_clock_pauses_and_ends_only_once(monkeypatch):
    from timeline import lifecycle

    clock = [0.0]
    monkeypatch.setattr(lifecycle, "monotonic", lambda: clock[0])
    state = lifecycle.Lifetime()
    clock[0] = 20.0
    state.move("starting")
    state.move("active")
    clock[0] = 21.0
    state.move("waiting_user")
    clock[0] = 100.0
    assert not state.fields()["ticking"] and state.fields()["duration_ms"] == 1000
    state.move("active")
    clock[0] = 102.0
    state.move("ended")
    clock[0] = 120.0
    state.move("active")
    assert state.fields()["duration_ms"] == 3000 and not state.fields()["ticking"]


@pytest.mark.parametrize("committed", [False, True])
def test_terminal_write_failure_never_replays_prompt(ui, monkeypatch, committed):
    import sqlite3

    import commands

    db = ui.app.state.jobs.db
    original = db.transact
    injected = False

    async def transact(fn, *args, write=True):
        nonlocal injected
        if fn is commands.finish and not injected:
            injected = True
            if committed:
                await original(fn, *args, write=write)
            else:

                def rollback(d):
                    fn(d, *args)
                    raise sqlite3.OperationalError("synthetic failure")

                return await original(rollback)
            raise sqlite3.OperationalError("synthetic lost receipt")
        return await original(fn, *args, write=write)

    monkeypatch.setattr(db, "transact", transact)
    run = ui.ask(ui.root(), "test")["run_id"]
    assert injected and len(ui.agent.calls) == 1
    snap = ui.get(f"executions/{run}/timeline")
    assert snap["head"]["status"] == "completed" and not snap["head"]["ticking"]
    assert snap["items"][-1]["body"] == {
        "channel": "assistant",
        "text": ui.agent.response,
        "closed": True,
    }

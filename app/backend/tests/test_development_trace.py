"""Targeted tests for structured ACP run traces, 4 harness adapters, and summary fallback."""

from __future__ import annotations

import asyncio
import json

import pytest

from development.bindings import remember_model
from development.sessions import Trace
from development.trace import TraceCollector, expired_snapshot
from harness_plugins.antigravity.development import AntigravityTraceAdapter
from harness_plugins.codex.development import CodexTraceAdapter
from harness_plugins.dsh.development import DshTraceAdapter
from harness_plugins.opencode.development import OpenCodeTraceAdapter


def test_codex_adapter_streams_terminal_deltas_and_reclassifies_mcp():
    cwd = "/work/proj"
    c = TraceCollector(cwd=cwd, harness="Codex", adapter=CodexTraceAdapter())
    c.observe_update({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "\n\n"}})
    c.observe_update({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "Inspecting code"}})
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "c_read",
        "name": "exec_command",
        "kind": "read",
        "title": "Read file '/work/proj/src/hello.py'",
        "status": "in_progress",
        "locations": [{"path": "/work/proj/src/hello.py"}],
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "c_read",
        "status": "completed",
        "rawOutput": {"exit_code": 0},
        "_meta": {"terminal_output_delta": {"data": "line1\nline2\n", "terminal_id": "c_read"}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "c_stream",
        "name": "exec_command",
        "kind": "execute",
        "title": "run test",
        "status": "in_progress",
        "rawInput": {"command": "/bin/bash -lc 'echo BBB; exit 7'", "cwd": cwd},
        "_meta": {"terminal_info": {"cwd": cwd, "terminal_id": "c_stream"}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "c_stream",
        "_meta": {"terminal_output_delta": {"data": "BBB\n", "terminal_id": "c_stream"}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "c_stream",
        "_meta": {"terminal_output_delta": {"data": "CCC\n", "terminal_id": "c_stream"}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "c_stream",
        "status": "failed",
        "_meta": {"terminal_exit": {"exit_code": 7, "signal": None, "terminal_id": "c_stream"}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "c_mcp",
        "kind": "execute",
        "title": "curio-attachments: read_attachment",
        "status": "completed",
        "rawInput": {"server": "curio-attachments", "tool": "read_attachment"},
    })
    c.finish()
    snap = c.snapshot(active=False)
    assert snap["thought"] == "Inspecting code"
    read_step, exec_step, mcp_step = snap["steps"]
    assert read_step["kind"] == "read"
    assert read_step["title"] == "Read file 'src/hello.py'"
    assert read_step["locations"] == [{"path": "src/hello.py"}]
    assert read_step["output"] == "line1\nline2\n"
    assert exec_step["command"] == "echo BBB; exit 7"
    assert exec_step["output"] == "BBB\nCCC\n"
    assert exec_step["exit_code"] == 7
    assert exec_step["status"] == "failed"
    assert mcp_step["kind"] == "read"
    assert snap["summary"]["failed_steps"] == 1
    assert snap["summary"]["read_count"] == 2
    assert snap["summary"]["execute_count"] == 1


def test_opencode_adapter_normalizes_exit_write_diff_and_locations():
    cwd = "/work/proj"
    c = TraceCollector(cwd=cwd, harness="OpenCode", adapter=OpenCodeTraceAdapter())
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "oc_grep",
        "name": "grep",
        "title": "grep",
        "kind": "search",
        "status": "pending",
        "locations": [],
        "rawInput": {},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_grep",
        "status": "in_progress",
        "rawInput": {"pattern": "old_value"},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_grep",
        "status": "completed",
        "rawOutput": {"metadata": {"matches": 3, "truncated": False}},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "oc_write",
        "name": "write",
        "title": "write",
        "kind": "edit",
        "status": "pending",
        "locations": [],
        "rawInput": {},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_write",
        "status": "in_progress",
        "locations": [{"path": "/work/proj/src/created.py"}],
        "rawInput": {"path": "/work/proj/src/created.py", "content": "print(1)\nprint(2)\n"},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_write",
        "status": "completed",
        "locations": [{"path": "/work/proj/src/created.py"}],
        "content": [{"type": "content", "content": {"type": "text", "text": "Created file successfully: src/created.py"}}],
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "oc_fail",
        "name": "shell",
        "title": "shell",
        "kind": "execute",
        "status": "pending",
        "locations": [{"path": cwd}],
        "rawInput": {"cwd": cwd},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_fail",
        "status": "in_progress",
        "rawInput": {"command": "exit 7", "cwd": cwd},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "oc_fail",
        "status": "completed",
        "locations": [{"path": cwd}],
        "content": [
            {"type": "content", "content": {"type": "text", "text": "boom\n"}},
            {"type": "content", "content": {"type": "text", "text": "Exit code: 7"}},
        ],
        "rawOutput": {"metadata": {"status": "completed", "exit": 7}},
    })
    c.finish()
    snap = c.snapshot(active=False)
    grep_step, write_step, fail_step = snap["steps"]
    assert grep_step["title"] == "old_value"
    assert grep_step["subtitle"] == "3 处匹配"
    assert write_step["title"] == "src/created.py"
    assert write_step["additions"] == 2 and write_step["deletions"] == 0
    assert write_step["diffs"][0]["created"] is True
    assert fail_step["status"] == "failed"
    assert fail_step["exit_code"] == 7
    assert fail_step["locations"] == []
    assert fail_step["output"] == "boom\n"
    assert snap["summary"]["files"] == [{"path": "src/created.py", "additions": 2, "deletions": 0, "created": True}]


def test_antigravity_adapter_handles_steps_regression_exit_and_daemon():
    cwd = "/work/proj"
    c = TraceCollector(cwd=cwd, harness="Antigravity", adapter=AntigravityTraceAdapter())
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "u1",
        "name": "update_steps",
        "kind": "other",
        "status": "completed",
        "rawInput": {"steps": [{"title": "Inspect", "status": "done"}, {"title": "Test", "status": "in_progress"}]},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "r1",
        "name": "run_command",
        "kind": "execute",
        "status": "in_progress",
        "title": "echo fail; exit 7",
        "rawInput": {"CommandLine": "echo fail; exit 7", "toolSummary": "Run check", "WaitMsBeforeAsync": 3000},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "r1",
        "name": "run_command",
        "status": "pending",
        "rawInput": {"CommandLine": "echo fail; exit 7", "toolSummary": "Run check"},
    })
    assert c.snapshot(active=True)["steps"][0]["status"] == "pending"
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "r1",
        "name": "run_command",
        "status": "completed",
        "rawOutput": {"output": "Command exited with code 7.\n\nCommand output:\nerr\r\nout\r\n", "exit_code": 7},
        "content": [{"type": "content", "content": {"type": "text", "text": "Command exited with code 7.\n\nCommand output:\nerr\r\nout\r\n"}}],
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "d1",
        "name": "run_command",
        "kind": "execute",
        "status": "completed",
        "rawInput": {"CommandLine": "npm run dev", "IsDaemon": True, "toolSummary": "Start dev server"},
    })
    snap = c.snapshot(active=False)
    assert snap["plan"] == [
        {"content": "Inspect", "status": "completed"},
        {"content": "Test", "status": "in_progress"},
    ]
    assert len(snap["steps"]) == 2
    cmd_step, daemon_step = snap["steps"]
    assert cmd_step["title"] == "Run check"
    assert cmd_step["status"] == "failed"
    assert cmd_step["exit_code"] == 7
    assert cmd_step["output"] == "err\nout\n"
    assert daemon_step["kind"] == "background"
    assert daemon_step["is_daemon"] is True


def test_dsh_adapter_projects_kinds_diffs_patch_plan_and_exit_code():
    cwd = "/work/proj"
    c = TraceCollector(cwd=cwd, harness="DeepSeek Harness", adapter=DshTraceAdapter())
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "t1",
        "title": "todo_write",
        "kind": "other",
        "status": "completed",
        "rawInput": {"todos": [{"content": "Edit code", "status": "completed"}]},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "e1",
        "title": "edit",
        "kind": "other",
        "status": "in_progress",
        "rawInput": {"file_path": "/work/proj/src/a.py", "old_string": "a = 1", "new_string": "a = 2\nb = 3"},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "e1",
        "status": "completed",
        "content": [{"type": "content", "content": {"type": "text", "text": "The file /work/proj/src/a.py has been updated successfully."}}],
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "p1",
        "title": "apply_patch",
        "kind": "other",
        "status": "completed",
        "rawInput": {"input": "*** Begin Patch\n*** Update File: src/b.py\n@@\n-old\n+new1\n+new2\n*** End Patch"},
    })
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "b1",
        "title": "bash",
        "kind": "other",
        "status": "in_progress",
        "rawInput": {"description": "Run tests", "command": "pytest"},
    })
    c.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "b1",
        "status": "completed",
        "content": [{"type": "content", "content": {"type": "text", "text": "FAILED\n[stderr]\nboom\n[exit code: 7]"}}],
    })
    c.observe_update({"sessionUpdate": "cn.curio/delivery", "results": [{"id": "job-1", "failed": True}]})
    snap = c.snapshot(active=False)
    assert snap["plan"] == [{"content": "Edit code", "status": "completed"}]
    edit_step, patch_step, bash_step = snap["steps"]
    assert edit_step["kind"] == "edit" and edit_step["title"] == "src/a.py"
    assert edit_step["additions"] == 2 and edit_step["deletions"] == 1
    assert patch_step["kind"] == "edit" and patch_step["title"] == "src/b.py"
    assert patch_step["additions"] == 2 and patch_step["deletions"] == 1
    assert bash_step["kind"] == "execute" and bash_step["title"] == "Run tests"
    assert bash_step["command"] == "pytest"
    assert bash_step["status"] == "failed" and bash_step["exit_code"] == 7
    assert "[exit code: 7]" not in bash_step["output"]
    assert any(n["code"] == "DELIVERY_FAILED" for n in snap["notices"])


def test_generic_fifth_harness_works_without_adapter():
    cwd = "/work/proj"
    c = TraceCollector(cwd=cwd, harness="CustomHarness", adapter=None)
    c.observe_update({"sessionUpdate": "plan", "entries": [{"content": "Do X", "priority": "high", "status": "in_progress"}]})
    c.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "x1",
        "kind": "edit",
        "title": "Edit",
        "status": "completed",
        "content": [{"type": "diff", "path": "/work/proj/app.py", "oldText": "x=1\n", "newText": "x=2\ny=3\n"}],
    })
    snap = c.snapshot(active=False)
    assert snap["plan"] == [{"content": "Do X", "priority": "high", "status": "in_progress"}]
    assert snap["steps"][0]["additions"] == 2 and snap["steps"][0]["deletions"] == 1
    assert snap["summary"]["files"][0]["path"] == "app.py"


def test_denied_edit_is_not_a_changed_file():
    trace = TraceCollector(cwd="/work")
    trace.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "write",
        "kind": "edit",
        "status": "pending",
        "locations": [{"path": "/work/proposed.txt"}],
        "content": [{"type": "diff", "path": "/work/proposed.txt", "newText": "proposal"}],
    })
    assert not trace.summary(active=True)["files"]
    trace.observe_update({
        "sessionUpdate": "tool_call_update",
        "toolCallId": "write",
        "status": "cancelled",
    })
    trace.finish()
    assert not trace.persistent_summary()["files"]


@pytest.mark.asyncio
async def test_permission_between_polls_is_visible_without_opening_details():
    trace = Trace("proj-1")
    first = await trace.read_events(0, False)
    pending = asyncio.create_task(trace.ask("Write file", [{"id": "once"}]))
    try:
        await asyncio.sleep(0)
        async with asyncio.timeout(1):
            asked = await trace.read_events(0, True, first["version"])
            trace.reply(asked["questions"][0]["id"], "once")
            assert await pending == "once"
            answered = await trace.read_events(0, True, asked["version"])
            assert not answered["questions"]
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.asyncio
async def test_trace_read_events_versioning_and_persisted_expired_summary():
    trace = Trace("proj-1")
    trace.configure(harness="OpenCode", cwd="/work/app")
    trace.set_model("gpt-5")
    trace.observe_update({
        "sessionUpdate": "tool_call",
        "toolCallId": "e1",
        "kind": "edit",
        "title": "src/main.ts",
        "status": "completed",
        "content": [{"type": "diff", "path": "/work/app/src/main.ts", "oldText": "a\n", "newText": "a\nb\n"}],
    })
    first = await trace.read_events(0, False, None)
    assert first["snapshot"] is not None
    v1 = first["version"]
    second = await trace.read_events(first["cursor"], False, v1)
    assert second["snapshot"] is None and second["version"] == v1
    trace.finish()
    third = await trace.read_events(first["cursor"], False, v1)
    assert third["done"] is True and third["snapshot"] is not None

    # Persist lightweight summary through bindings.remember_model and verify expired reconstruction.
    saved = {"development": {"id": "d1", "path": "/work/app"}}
    written = {}

    class FakeDb:
        def one(self, sql, run_id):
            return {"id": "req-1", "execution_json": json.dumps(saved)}

        def update(self, table, rid, **cols):
            written.update(cols)

    remember_model(
        FakeDb(),
        {
            "id": "run-1",
            "development_model": "gpt-5",
            "development_summary": trace.persistent_summary(),
        },
    )
    persisted = json.loads(written["execution_json"])["development"]
    assert "output" not in json.dumps(persisted)
    expired = expired_snapshot(persisted)
    assert expired["expired"] is True
    assert expired["summary"]["total_steps"] == 1
    assert expired["summary"]["files"] == [{"path": "src/main.ts", "additions": 1, "deletions": 0, "created": False}]
    assert expired["meta"]["model"] == "gpt-5"


def test_windows_tool_locations_use_project_relative_paths():
    from development.trace import relative_path, relativize_title

    cwd = r"D:\项目 A"
    assert TraceCollector(cwd=cwd).meta["directory"] == "项目 A"
    assert relative_path("d:/项目 A/src/file", cwd) == "src/file"
    assert relative_path("D:/项目 AB/file", cwd) == "D:/项目 AB/file"
    assert relativize_title(r"Read D:\项目 A\file", cwd) == "Read file"

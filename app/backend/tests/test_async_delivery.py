"""NH-11. Realistic native receipts, independent of any installed CLI."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import answer_files
from acp_proxy.steering import METHOD, Window, current
from antigravity_cli.client import Client as AntigravityClient
from db import Fault
from development.acp import Conversation
from development.sessions import Trace
from harness_plugins.antigravity.development import Commands, prepare
from harness_plugins.codex.development import Terminals
from harness_plugins.dsh.development import Jobs as DshJobs
from harness_plugins.opencode.delivery import Jobs as OpenCodeJobs


@pytest.mark.parametrize("version", ["1.6.2", "99.0.0"])
@pytest.mark.parametrize("managed", [True, False], ids=["managed", "development"])
async def test_antigravity_steers_active_session_across_versions(version, managed):
    queues = SimpleNamespace(channels={}, deliveries={})
    jobs = SimpleNamespace(runs={}, followups=queues)
    ticket = SimpleNamespace(jobs=jobs, run="run", check=lambda: None)
    window = Window(ticket, None, None, None, 4096, 0, 0)
    window.managed = managed
    blocks = [{"type": "text", "text": "change direction"}]

    async def steer():
        active = queues.channels[ticket.run]
        return await active.client.call(
            METHOD, sessionId=active.client.session, operationId="one", prompt=blocks
        )

    token = current.set(window)
    try:
        if managed:

            async def prompt(*, session_id, prompt):
                assert session_id == "live"
                # The adapter still needs evidence of the new model input.
                assert await steer() == {"outcome": "uncertain"}
                return SimpleNamespace(stop_reason="end_turn")

            send = AsyncMock(return_value={"stopReason": "end_turn"})
            client = AntigravityClient(SimpleNamespace(), version)
            client.conn = SimpleNamespace(
                prompt=prompt, _conn=SimpleNamespace(send_request=send)
            )
            client.sid = "live"
            client.select = AsyncMock()
            client.confirm = ticket.check
            await client.generate(
                "model", None, "start", None, None, None, ticket.check, None
            )
            send.assert_awaited_once_with(
                "session/prompt", {"sessionId": "live", "prompt": blocks}
            )
        else:
            launch = SimpleNamespace(
                program=SimpleNamespace(version=version),
                command=["agy"],
                approval_mode="manual",
                binding=None,
            )
            prepare(launch)
            conversation = Conversation(launch, {}, ticket.check, None, None, None)
            conversation.sid = "live"
            conversation.generating = True
            conversation.call = AsyncMock(return_value={"stopReason": "end_turn"})
            async with conversation.live_window({"agentInfo": {"version": version}}):
                assert await steer() == {"outcome": "accepted"}
            conversation.call.assert_awaited_once_with(
                "session/prompt", sessionId="live", prompt=blocks
            )
        assert not queues.channels
    finally:
        current.reset(token)


def test_terminal_and_daemon_are_different_dependencies():
    commands = Commands()
    for key, daemon in (("service", True), ("command", False)):
        commands.observe(
            {
                "toolCallId": key,
                "name": "run_command",
                "rawInput": {"IsDaemon": daemon},
                "status": "in_progress",
            }
        )
    assert commands.pending == {"command"}
    commands.after_prompt = True
    commands.observe(
        {"toolCallId": "command", "status": "completed", "rawOutput": {"exit_code": 7}}
    )
    assert commands.failed and not commands.pending

    terminals = Terminals()
    terminals.observe(
        {"toolCallId": "one", "status": "in_progress", "_meta": {"terminal_info": {}}}
    )
    terminals.after_prompt = True
    terminals.observe(
        {"toolCallId": "one", "_meta": {"terminal_output_delta": {"data": "ok"}}}
    )
    assert terminals.pending == {"one"}
    terminals.observe(
        {"toolCallId": "one", "_meta": {"terminal_exit": {"exit_code": 0}}}
    )
    assert not terminals.pending and not terminals.failed


def test_jobs_wait_for_their_own_results():
    jobs = DshJobs()
    for key in ("first", "last", "first"):
        jobs.observe({"sessionUpdate": "cn.curio/delivery", "started": key})
    jobs.after_prompt = True
    jobs.observe({"sessionUpdate": "usage_update"})
    jobs.observe(
        {
            "sessionUpdate": "cn.curio/delivery",
            "results": [{"id": "last", "failed": True}],
        }
    )
    assert jobs.pending == {"first"}
    jobs.observe({"sessionUpdate": "cn.curio/delivery", "started": "last"})
    jobs.observe(
        {
            "sessionUpdate": "cn.curio/delivery",
            "results": [{"id": "first", "failed": False}],
        }
    )
    assert not jobs.pending and jobs.failed


def test_native_idle_must_follow_the_job_and_text_must_arrive():
    jobs = OpenCodeJobs(None)
    jobs.observe(
        {
            "sessionUpdate": "tool_call_update",
            "status": "completed",
            "rawOutput": {
                "metadata": {
                    "toolCalls": [
                        {"metadata": {"jobID": "image"}},
                        {"metadata": {"shellID": "sh", "status": "running"}},
                    ]
                }
            },
        }
    )
    idle = {"type": "idle", "outcome": "succeeded"}
    image = {"type": "synthetic", "metadata": {"jobID": "image", "state": "completed"}}
    shell = {
        "type": "synthetic",
        "metadata": {"jobID": "sh", "state": "completed", "exit": 7},
    }
    text = {"type": "text", "text": "finished"}
    reply = {"type": "assistant", "id": "response", "content": [text]}
    jobs.reconcile([image, idle])
    jobs.reconcile([idle, reply, image])
    assert jobs.pending == {"image", "sh"}
    jobs.observe(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "response",
            "content": text,
        }
    )
    jobs.reconcile([idle, reply, image, {"type": "user"}, shell])
    assert jobs.pending == {"sh"}
    jobs.reconcile([idle, reply, shell, image])
    assert not jobs.pending and jobs.failed


@pytest.mark.parametrize("mode", ["cancel", "disconnect"])
async def test_wait_is_owned_by_the_original_invocation(mode, monkeypatch):
    jobs = Terminals()
    jobs.start("unfinished")
    jobs.after_prompt = True
    ready = asyncio.Event()
    client = Conversation(
        SimpleNamespace(delivery=jobs), {}, ready.set, Trace("project"), None, None
    )
    client.sid = "session"
    stream = asyncio.StreamReader()
    monkeypatch.setattr(client, "proc", SimpleNamespace(stdout=stream), raising=False)
    client.reader = asyncio.create_task(client.receive())
    wait = asyncio.create_task(client.deliver())
    await asyncio.wait_for(ready.wait(), 1)
    if mode == "cancel":
        wait.cancel()
        with pytest.raises(asyncio.CancelledError):
            await wait
    else:
        stream.feed_eof()
        with pytest.raises(Fault, match="DEVELOPMENT_EXITED"):
            await wait
    assert not client.accepting()
    client.reader.cancel()
    await asyncio.gather(client.reader, return_exceptions=True)


async def test_progress_text_cannot_substitute_for_a_missing_output():
    async with answer_files.Workspace(SimpleNamespace(store=None), None) as workspace:
        workspace.private = False
        workspace.make()
        jobs = OpenCodeJobs(None)
        jobs.register(
            {"jobID": "one", "path": str(workspace.out / "missing")}, "generate_image"
        )
        jobs.finish("one")
        jobs.verify(workspace)
        with pytest.raises(Fault, match="DELIVERY_FAILED"):
            await workspace.collect({"partial_text": "submitted"})


def test_partial_delivery_keeps_valid_files_and_warns():
    workspace = answer_files.Workspace(SimpleNamespace(store=None), None)
    workspace.manifest["out"].append("image")
    workspace.items.append(
        ({"id": "image", "name": "result.png", "media_type": "image/png"}, "sha")
    )
    workspace.expected_outputs = {"result": "image/"}
    workspace.check_delivery()
    assert not workspace.warnings
    workspace.expected_outputs["other"] = "image/"
    workspace.check_delivery()
    assert workspace.warnings and workspace.manifest["out"] == ["image"]

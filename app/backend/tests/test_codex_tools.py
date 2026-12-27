"""Codex ACP tool status, approval and per-turn isolation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from acp.schema import ToolCallProgress, ToolCallStart

from codex import Client, CodexAcpProvider, _Turn
from db import Fault


def start(key, kind="search", title="Web search", **fields):
    return ToolCallStart.model_validate(
        dict(toolCallId=key, kind=kind, title=title, status="in_progress", **fields)
    )


def update(key, status="completed"):
    return ToolCallProgress.model_validate({"toolCallId": key, "status": status})


async def test_interleaved_tool_activity_and_errors_are_per_turn():
    client = Client(True, None)
    left, right = [], []
    client.callbacks["a"] = _Turn(Mock(), Mock(), None, "test", left.append)
    client.callbacks["b"] = _Turn(Mock(), Mock(), None, "test", right.append)
    reader = start(
        "shared",
        "execute",
        "curio-attachments: read_attachment",
        rawInput={"server": "curio-attachments", "tool": "read_attachment"},
    )
    await client.session_update("a", reader)
    await client.session_update("b", start("shared"))
    await client.session_update("a", start("search"))
    await client.session_update("a", update("shared", "in_progress"))
    await client.session_update("a", update("search"))
    await client.session_update("a", update("shared", "failed"))
    assert left == ["attachment", "search", "attachment", None]
    assert client.callbacks["a"].error is None
    assert right == ["search"]
    await client.session_update("b", update("shared", "failed"))
    assert right == ["search", None]
    assert client.callbacks["b"].error == "SEARCH_UNAVAILABLE"


async def test_attachment_status_without_search_never_grants_tool_permissions():
    client = Client(False, None)
    activity = []
    approve = AsyncMock(return_value=True)
    turn = _Turn(Mock(), Mock(), approve, "test", activity.append)
    client.callbacks["a"] = turn
    await client.session_update("a", start("search"))
    await client.session_update("a", start("unrelated", "read", "Read file"))
    reader = start("r", "execute", "curio-attachments: read_attachment")
    await client.session_update("a", reader)
    await client.session_update("a", update("r"))
    assert activity == ["attachment", None]
    options = [SimpleNamespace(kind="allow_once", option_id="once")]
    for call in (reader, start("search")):
        response = await client.request_permission(options, "a", call)
        assert response.outcome.outcome == "cancelled"
    approve.assert_not_awaited()
    assert turn.error == "PERMISSION_DENIED"


async def test_managed_attachment_request_reaches_decision_even_without_search():
    client = Client(False, None)
    approve = AsyncMock(side_effect=[False, True])
    invocation = SimpleNamespace(approval_mode="manual", reader=True)
    client.callbacks["a"] = _Turn(Mock(), Mock(), approve, "test", None, invocation=invocation)
    call = start("r", "execute", rawInput={"server": "curio-attachments", "tool": "read_attachment"})
    once = SimpleNamespace(kind="allow_once", option_id="once")
    always = SimpleNamespace(kind="allow_always", option_id="always")
    assert (await client.request_permission([once, always], "a", call)).outcome.outcome == "cancelled"
    approve.assert_awaited_with("attachment", False)
    allowed = await client.request_permission([always], "a", call)
    approve.assert_awaited_with("attachment", True)
    assert allowed.outcome.option_id == "always"


@pytest.mark.parametrize("mode", ["auto", "manual"])
async def test_codex_mcp_request_requires_active_call_in_same_prompt(mode):
    from acp.schema import ToolCallUpdate

    from isolation.codex import Session

    ctx = SimpleNamespace(
        program=SimpleNamespace(acp_version="2.14.1"),
        profile=SimpleNamespace(purpose="api_key"),
        authorize=Mock(),
    )
    client = Session(ctx, {}, None)
    client.sid = "active"
    client.channel.ready = True
    allowed = {"execute_code"}
    turn = SimpleNamespace(
        approval_mode=mode, reader=None, operation_names=lambda prefix: allowed
    )
    approve = AsyncMock(return_value=mode == "auto")
    client.callbacks["active"] = _Turn(
        Mock(), Mock(), approve, "model", None, invocation=turn
    )
    options = [
        SimpleNamespace(kind="allow_always", option_id="persistent"),
        SimpleNamespace(kind="allow_once", option_id="once"),
    ]

    async def observe(key, *, server="runtime", name="execute_code"):
        raw = {"server": server, "tool": name} if server else None
        event = start(key, "execute", "runtime: execute_code", rawInput=raw)
        await client.session_update("active", event)

    async def request(key, *, sid="active", marker=True):
        call = ToolCallUpdate.model_validate(
            {"toolCallId": key, "kind": "execute", "status": "pending"}
        )
        result = await client.request_permission(
            options, sid, call, is_mcp_tool_approval=marker
        )
        return result.outcome

    await observe("title", server=None)
    await observe("other", server="different")
    await observe("blocked", name="delegate_task")
    await observe("stale")
    await client.session_update("active", update("stale"))
    await observe("collision")
    await observe("collision")
    for key in ("title", "other", "blocked", "stale", "collision", "absent"):
        assert (await request(key)).outcome == "cancelled"
    await observe("live")
    assert (await request("live", sid="other")).outcome == "cancelled"
    assert (await request("live", marker=False)).outcome == "cancelled"
    approve.assert_not_awaited()
    outcome = await request("live")
    if mode == "auto":
        assert outcome.outcome == "selected" and outcome.option_id == "once"
    else:
        assert outcome.outcome == "cancelled"
    assert (await request("live")).outcome == "cancelled"
    approve.assert_awaited_once_with("execute_code", False)

    async def finish_during_approval(*args):
        await client.session_update("active", update("late", "failed"))
        return True

    await observe("late")
    approve.side_effect = finish_during_approval
    assert (await request("late")).outcome == "cancelled"
    assert approve.await_count == 2


async def test_only_current_web_search_can_receive_one_time_approval():
    client = Client(True, None)
    approve = AsyncMock(return_value=True)
    options = [SimpleNamespace(kind="allow_once", option_id="once")]
    client.callbacks["a"] = _Turn(Mock(), Mock(), approve, "test", None)
    accepted = await client.request_permission(options, "a", start("web"))
    assert accepted.outcome.outcome == "selected"
    for other in (
        start("local", name="shell"),
        start("reader", "execute"),
        start("spoof", rawInput={"server": "other", "tool": "web_search"}),
    ):
        denied = await client.request_permission(options, "a", other)
        assert denied.outcome.outcome == "cancelled"
    approve.assert_awaited_once()


@pytest.mark.parametrize("cancel", [False, True])
async def test_native_image_search_and_reader_cleanup(
    verified_programs, monkeypatch, tmp_path, cancel
):
    provider = CodexAcpProvider()
    provider.selection = verified_programs
    client = Client(True, provider)
    provider.clients[True] = client
    opts = [{"id": "model", "currentValue": "test"}]
    monkeypatch.setattr(provider, "switch", AsyncMock(return_value=opts))
    monkeypatch.setattr(provider, "validate", Mock())
    activity = []

    async def prompt(session_id, prompt):
        assert [block.type for block in prompt] == ["text", "image"]
        await client.session_update(session_id, start("s"))
        if cancel:
            raise asyncio.CancelledError
        await client.session_update(session_id, update("s", "failed"))
        return SimpleNamespace(stop_reason="end_turn")

    client.cwd = tmp_path
    client.conn = SimpleNamespace(
        prompt=prompt,
        cancel=AsyncMock(),
        new_session=AsyncMock(
            return_value=SimpleNamespace(
                session_id="a", model_dump=Mock(return_value={})
            )
        ),
    )
    load_client = AsyncMock(return_value=client)
    monkeypatch.setattr(provider, "client", load_client)
    reader = {"name": "curio-attachments", "command": "stub-reader"}
    sid = await provider.open(True, mcp_servers=[reader])
    load_client.assert_awaited_once_with(True)
    servers = client.conn.new_session.await_args.kwargs["mcp_servers"]
    assert [server.name for server in servers] == ["curio-attachments"]
    with pytest.raises(asyncio.CancelledError if cancel else Fault) as error:
        await provider.generate(
            sid,
            "test",
            None,
            "question",
            Mock(),
            Mock(),
            None,
            images=[{"mime_type": "image/png", "data": "AAAA"}],
            activity=activity.append,
        )
    if cancel:
        client.conn.cancel.assert_awaited_once_with(session_id="a")
    else:
        assert (
            isinstance(error.value, Fault) and error.value.code == "SEARCH_UNAVAILABLE"
        )
    assert not client.callbacks
    await client.session_update("a", start("late"))
    assert activity == ["search", None]

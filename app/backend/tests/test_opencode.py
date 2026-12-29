"""OpenCode tool, usage, endpoint and price contracts."""

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from db import Fault
from opencode import runtime
from opencode.client import Client
from opencode.models import GoUsage, endpoint, price
from opencode.runtime import Runtime, configuration


def test_manual_default_requests_native_writes_without_replacing_explicit_permissions(
    tmp_path,
):
    from development.provider import Launch
    from harness_plugins.opencode.development import prepare

    def environment(mode, **overrides):
        launch = Launch(tmp_path, "opencode", None, None, None)
        launch.env = {"XDG_CONFIG_HOME": str(tmp_path), **overrides}
        launch.approval_mode = mode
        prepare(launch)
        return launch.env

    assert "OPENCODE_CONFIG" not in environment("auto")
    config = Path(environment("manual")["OPENCODE_CONFIG"])
    rules = json.loads(config.read_text())["permissions"]
    assert {r["action"] for r in rules} == {"edit", "write", "apply_patch", "shell"}
    assert all(r["effect"] == "ask" for r in rules)
    assert (
        environment("manual", OPENCODE_CONFIG="custom")["OPENCODE_CONFIG"] == "custom"
    )
    user = tmp_path / "opencode" / "opencode.jsonc"
    user.parent.mkdir()
    user.write_text(
        '{"permissions":[{"action":"edit","resource":"*","effect":"deny"}]}'
    )
    assert "OPENCODE_CONFIG" not in environment("manual")


def test_tool_profiles_separate_config_and_limit_permissions(tmp_path):
    base = Runtime(Path("opencode"), tmp_path)
    paths = set()
    for tools in (
        frozenset(),
        frozenset({runtime.SEARCH}),
        frozenset({runtime.READER}),
        frozenset({runtime.SEARCH, runtime.READER}),
    ):
        paths.add(base.fork(tools, session=True).config_path)
        config = configuration({}, tools)
        agent = config["agents"]["curio"]
        assert config["permissions"] == agent["permissions"]
        assert {
            p["action"] for p in agent["permissions"] if p["effect"] == "allow"
        } == tools
        allowed = {
            (p["action"], p["resource"])
            for p in config["policies"]
            if p["effect"] == "allow"
        }
        expected = {("tool.use", f"{tool}:*") for tool in tools}
        if runtime.SEARCH in tools:
            expected.add(("websearch.use", "exa"))
            assert config["websearch"] == {"provider": "exa"}
            assert "Web search is unavailable" not in agent["system"]
        else:
            assert config["websearch"] is False
        if runtime.READER in tools:
            expected.add(("mcp.use", "curio"))
            assert runtime.READER in agent["system"]
        assert allowed == expected
    assert len(paths) == 4 and base.config_path not in paths
    with pytest.raises(Fault, match="OPENCODE_ISOLATION"):
        configuration({}, frozenset({runtime.SEARCH, "bash"}))


@pytest.mark.parametrize("rename", [True, False])
async def test_interleaved_tools_follow_call_ids(tmp_path, monkeypatch, rename):
    tools = frozenset({runtime.SEARCH, runtime.READER})
    client = Client(Runtime(Path("opencode"), tmp_path, tools))
    monkeypatch.setattr(client, "select", AsyncMock())
    activities = []

    async def emit(key, status, name=None):
        event = Mock()
        event.model_dump.return_value = {
            "sessionUpdate": "tool_call" if status == "pending" else "tool_call_update",
            "toolCallId": key,
            "status": status,
            "name": name,
        }
        await client.session_update("s", event)

    async def prompt(**kwargs):
        await emit("s1", "pending", runtime.SEARCH)
        await emit("a1", "pending", runtime.READER)
        await emit("s1", "in_progress")
        await emit("a1", "failed")
        assert activities == ["search", "attachment", "search"]
        assert not client.interrupted
        if rename:
            await emit("s1", "completed", runtime.READER)
        else:
            await emit("s1", "failed")
            assert activities[-1] is None
        return SimpleNamespace(stop_reason="end_turn")

    client.conn = SimpleNamespace(prompt=prompt, cancel=AsyncMock())
    with pytest.raises(
        Fault, match="PERMISSION_DENIED" if rename else "SEARCH_UNAVAILABLE"
    ):
        await client.generate(
            "s", "m", None, "text", Mock(), Mock(), Mock(), activity=activities.append
        )
    client.conn.cancel.assert_awaited_once_with(session_id="s")
    assert activities == ["search", "attachment", "search", None]
    assert not client.calls


@pytest.mark.parametrize(
    ("tool", "kind", "name"),
    [
        (None, "tool_call", runtime.SEARCH),
        (runtime.SEARCH, "tool_call", "webfetch"),
        (runtime.SEARCH, "tool_call", runtime.READER),
        (runtime.SEARCH, "tool_call_update", runtime.SEARCH),
        (runtime.READER, "tool_call", runtime.SEARCH),
        (runtime.READER, "tool_call", "bash"),
    ],
)
async def test_native_tool_attempt_interrupts_only_its_session(
    tmp_path, monkeypatch, tool, kind, name
):
    tools = frozenset({tool}) if tool else frozenset()
    client = Client(Runtime(Path("opencode"), tmp_path, tools))
    monkeypatch.setattr(client, "select", AsyncMock())
    cancel = AsyncMock()
    received = []

    async def prompt(**kwargs):
        event = Mock()
        event.model_dump.return_value = {
            "sessionUpdate": kind,
            "name": name,
            "toolCallId": "untrusted",
        }
        await client.session_update("blocked", event)
        assert "blocked" in client.interrupted
        decision = await client.request_permission("blocked")
        assert decision.outcome.outcome == "cancelled"
        event.model_dump.return_value = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "other"},
        }
        for sid in ("blocked", "second", "unknown"):
            await client.session_update(sid, event)
        return SimpleNamespace(stop_reason="end_turn")

    client.conn = SimpleNamespace(prompt=prompt, cancel=cancel)
    client.callbacks["second"] = (received.append, Mock(), None)
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await client.generate(
            "blocked", "model", None, "text", received.append, Mock(), Mock()
        )
    cancel.assert_awaited_once_with(session_id="blocked")
    assert received == ["other"]
    assert not client.interrupted and list(client.callbacks) == ["second"]


def test_go_missing_expired_and_zero(monkeypatch):
    usage = GoUsage()
    clock = [1000]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    usage.update(
        {
            "budgets": [{"limit": 10, "spent": 2, "resetsAt": 1005000}],
            "go": {
                "rolling": {"percent": 100, "resetsAt": 1005000},
                "weekly": {"percent": -2},
                "monthly": {"percent": 80.2, "resetsAt": 1010000},
            },
        }
    )
    q = usage.snapshot("opencode:1:go")
    assert usage.current_budgets()[0]["spent"] == 2
    assert q["five_hour_percent"] == 0 and q["week_percent"] is None
    assert q["monthly_percent"] == pytest.approx(19.8)
    assert usage.snapshot("opencode:1:zen")["monthly_percent"] is None
    clock[0] += 6
    q2 = usage.snapshot("opencode:1:go")
    assert usage.current_budgets() == []
    assert q2["five_hour_percent"] is None and q2["seq"] > q["seq"]


def test_strict_custom_endpoint_and_price():
    for bad in (
        "http://remote.com",
        "https://example.org?secret",
        "file:///local",
        "https://user:pass@host",
        "https://host/{file:abc}",
        "https://host\\evil",
    ):
        with pytest.raises(Fault):
            endpoint(bad)
    assert endpoint("http://localhost:1234/api/") == "http://localhost:1234/api"
    assert endpoint("https://EXAMPLE.org:443/V1/") == "https://example.org/V1"
    assert endpoint("http://[::1]:80/v1") == "http://[::1]/v1"
    assert price([{"input": 0}]) == "unknown"
    assert price([{"input": 0, "output": 0, "cache": {"read": 1}}]) == "paid"
    config = configuration({})
    assert config["agents"]["title"]["disabled"]
    assert all(x["effect"] == "deny" for x in config["permissions"])


@pytest.mark.parametrize(
    "message, expected",
    [
        ("model_not_found: model", "MODEL_UNAVAILABLE"),
        ("model is no longer available to new users", "MODEL_UNAVAILABLE"),
        ("entry refers to an agent", "MODEL_REQUIRES_AGENT"),
        ("input or output modality contain audio", "MODEL_REQUIRES_AUDIO"),
        ("No available route", "PROVIDER_NO_ROUTE"),
        ("tools is not supported in this model", "MODEL_TOOLS_UNSUPPORTED"),
        ("other detail", "PROVIDER_REQUEST_REJECTED"),
    ],
)
async def test_prompt_rejection_is_scoped_to_provider(message, expected):
    from acp_proxy.client import Client as Peer
    from opencode.client import prompt_error

    async def exchange(packet):
        return {
            "jsonrpc": "2.0",
            "id": packet["id"],
            "error": {
                "code": -32603,
                "message": message,
                "data": {"service": "session", "errorName": "provider.invalid-request"},
            },
        }

    peer = Peer(exchange, lambda: None, prompt_error=prompt_error)
    with pytest.raises(Fault, match=expected):
        await peer.call("session/prompt")
    with pytest.raises(Fault, match="HARNESS_PROTOCOL"):
        await peer.call("session/new")

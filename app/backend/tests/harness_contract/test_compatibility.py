"""AC-37. Exercise the common policies with an unrecognized plugin and real SDK parser."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from acp.schema import PromptResponse

from db import Fault, uid
from harness_plugins import activity as clock
from harness_plugins import agent
from harness_plugins.catalog import effort_fields
from harness_plugins.protocol import Answer, finish_reason, prompt_reason
from harness_plugins.registry import Registry
from harness_plugins.versions import comparable, observed
from isolation.decisions import check_turn, decide
from isolation.egress import Request
from isolation.opencode.network import Inference
from isolation.operations import DELEGATE, Channel, definitions
from isolation.stream_progress import StreamProgress
from isolation.turn import Turn, refusals
from opencode.models import catalog
from personal_connections.catalog import Directory, Observation
from personal_credentials import Model
from personal_credentials.safe import encode
from tool_activity import ToolActivity
from workspaces.tasks import Target


def test_default_and_resource_discovery(harness_spec):
    # The fifth plugin can adopt existing channels with declarations alone.
    spec = harness_spec
    program = SimpleNamespace(fingerprint=spec.id)
    row = {
        "id": "mode",
        "currentValue": "second",
        "options": [{"value": "first"}, {"value": "second"}],
    }
    baseline = agent.identity(program, [row])
    other = {**row, "options": [{"value": "second", "icon": "new"}, {"value": "first"}]}
    assert agent.identity(program, [other]) == baseline
    with pytest.raises(Fault, match="AGENT_CHANGED"):
        agent.confirm(
            baseline, agent.identity(program, [dict(row, currentValue="first")])
        )
    with pytest.raises(Fault, match="AGENT_CHANGED"):
        agent.identity(program, [dict(row, currentValue=None)])
    assert agent.identity(program, {}, fixed=True)
    choices = [{"value": f"档位 {i}", "name": f"级别 {i}"} for i in range(65)]
    native = Model(
        id="团队/模型 A:v2+test",
        agent=baseline,
        **effort_fields([{"options": choices + choices}], "档位 63"),
    )
    assert (
        len(native.efforts) == 65
        and native.effort_labels[native.efforts[-1]] == "级别 64"
    )
    assert native.default_effort == "档位 63"
    evidence = Observation().evidence(native)
    item = SimpleNamespace(kind="api_key")
    assert set(evidence.values()) == {"unknown"}
    access = decide(spec.resources, item, reader=True, execution=True)
    assert access.read == ("attachments" in spec.resources)
    assert access.read_search == ({"attachments", "search", "combined"} <= spec.resources)
    assert access.execution == ("execution" in spec.resources)
    assert access.delegation == ("delegation" in spec.resources)
    assert not decide(frozenset(), item, reader=True, execution=True).read
    assert not decide(spec.resources, item, reader=False).read
    assert not decide({"search"}, SimpleNamespace(kind="custom"), reader=True).search


def test_frozen_selection_cannot_switch_to_a_sibling_model(harness_spec, monkeypatch):
    spec = harness_spec
    monkeypatch.setattr("isolation.decisions.BUILTINS", Registry([spec]))
    owner, cid = uid(), uid()
    model = Model(id="group/a", agent="same", source="provider", billing="paid")
    sibling = model.model_copy(update={"id": "group/b"})
    connection = SimpleNamespace(
        connection_id=cid,
        identity_version=1,
        endpoint_id=None,
        execution_revision=2,
        models=[model, sibling],
    )
    ctx = SimpleNamespace(
        owner=owner,
        harness_id=spec.id,
        connection=connection,
        profile=connection,
        program=SimpleNamespace(fingerprint="p"),
    )
    target = Target(
        "answer",
        spec.id,
        spec.selection(owner, cid, model),
        1,
        1,
        cid,
        1,
        connection_revision=2,
        program_fingerprint="p",
        agent="same",
    )
    turn = Turn(model, None, False, "", None, None, None, target=target)
    check_turn(ctx, turn)
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        check_turn(ctx, replace(turn, model=sibling))


def test_opencode_incomplete_reference_price_conflicts_and_native_effort():
    profile = {
        "id": "c",
        "provider": "opencode",
        "method": "anonymous",
        "alias": "example",
    }
    base = {
        "providerID": "opencode",
        "enabled": True,
        "type": "chat",
        "cost": [{"input": 0, "output": 0}],
    }
    rows = [
        dict(base, id="conflict"),
        dict(base, id="conflict", cost=[{"input": 1, "output": 1}]),
        dict(
            base,
            id="partial",
            capabilities={"reasoning": {"effort": [{"id": "新 档", "name": "新选项"}]}},
        ),
        dict(
            base,
            id="known",
            capabilities={
                "input": ["text"],
                "output": ["text"],
                "reasoning": {"supported": False, "effort": ["off"]},
            },
        ),
        dict(base, id="image", capabilities={"output": ["image"]}),
    ]
    partial, known = catalog(profile, rows).values()
    assert partial["catalog_status"] == "unconfirmed"
    assert partial["efforts"][-1] == {"value": "新 档", "label": "新选项"}
    assert known["catalog_status"] == "listed" and not known["efforts"]


async def test_only_protocol_completion_advances_assistant_text():
    class ACP:
        calls = 0

        async def prompt(self):
            self.calls += 1
            return PromptResponse.model_validate(
                {"stopReason": "stop", "icon": "extra"}
            )

    client = ACP()
    finish_reason(await prompt_reason(client))
    assert client.calls == 1
    for reason, error in [
        ("length", "OUTPUT_INCOMPLETE"),
        ("max_turn_requests", "OUTPUT_INCOMPLETE"),
        ("cancelled", "HARNESS_CANCELLED"),
        ("refusal", "MODEL_REFUSED"),
        ("tool_use", "UNCONFIRMED_COMPLETION"),
        ("future", "UNCONFIRMED_COMPLETION"),
        (None, "UNCONFIRMED_COMPLETION"),
    ]:
        with pytest.raises(Fault, match=error):
            finish_reason(reason)
    answer = Answer(lambda _: None, lambda _: None)
    answer.delta("OK！")
    answer.check()
    answer.replace(" ")
    with pytest.raises(Fault, match="EMPTY_RESPONSE"):
        answer.check()


def test_version_identity_is_lossless_and_unambiguous():
    assert observed(b"cli v1.2.3-beta.2+build.7", "cli") == "1.2.3-beta.2+build.7"
    assert (
        observed(b'{"name":"cli","version":"preview-git8","icon":"new"}', "cli")
        == "preview-git8"
    )
    assert comparable("preview-git8") is None
    for output in (
        b"other 1.2",
        b"1.2\n2.1",
        b'{"version":"1","version":"2"}',
        b"cli ../1",
    ):
        with pytest.raises(ValueError):
            observed(output, "cli")


async def test_monotonic_progress_and_stale_events(monkeypatch):
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    with pytest.raises(Fault, match="RUN_IDLE_TIMEOUT"):
        async with clock.watch(clock.INITIALIZE, "HARNESS_INIT_TIMEOUT") as run:
            now += 60
            clock.progress("session")
            now += 60
            clock.generating()
            stream = StreamProgress()
            frame = b""
            for seq in range(4):
                now += clock.IDLE - 1
                frame = encode(
                    {
                        "type": "response.reasoning_summary_text.delta",
                        "delta": "x",
                        "sequence_number": seq,
                    }
                )
                stream.feed(b"data: " + frame[:8])
                stream.feed(frame[8:] + b"\n\n")
                assert run.last_progress == now
            assert now - run.started > 1800
            activity = ToolActivity()
            activity.start("a", "search", "search")
            activity.finish("a")
            last = run.last_progress
            now += 5
            activity.start("a", "search", "search")
            activity.finish("a")
            stream.feed(
                b"data: "
                + frame
                + b'\n: heartbeat\ndata: {"type":"log.delta","delta":"x"}\n'
            )
            assert last == run.last_progress
            now = last + clock.IDLE
            run.progress("late")
            assert last == run.last_progress
            for _ in range(3):
                await asyncio.sleep(0)
    assert clock.current() is None


async def test_deadlines_wait_only_for_the_controlled_dependency(monkeypatch):
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as parent:
        with clock.waiting():
            now += clock.IDLE + 1
            assert parent.timer.when() is None
        for seconds, code in [
            (clock.CONNECT, "NETWORK_TIMEOUT"),
            (clock.INITIALIZE, "HARNESS_INIT_TIMEOUT"),
            (clock.IDLE, "RUN_IDLE_TIMEOUT"),
        ]:
            with pytest.raises(Fault, match=code):
                async with clock.watch(seconds, code, dependent=True) as child:
                    now += seconds - 1
                    parent.progress("sibling")
                    now += 2
                    assert child.last_progress == child.started
                    for _ in range(3):
                        await asyncio.sleep(0)
            assert not parent.closed and parent.timer.when() == now + clock.IDLE
        with pytest.raises(Fault, match="HARNESS_INIT_TIMEOUT"):
            async with clock.watch(clock.INITIALIZE, "HARNESS_INIT_TIMEOUT"):
                now += clock.INITIALIZE
                clock.generating()
        with pytest.raises(asyncio.CancelledError):
            async with clock.watch(clock.PAIR, "TOOL_AUTH_TIMEOUT"):
                raise asyncio.CancelledError
        assert clock.current() is parent


def test_network_limits_are_rolling_and_shared(monkeypatch):
    now = 0
    monkeypatch.setattr(clock, "time", SimpleNamespace(monotonic=lambda: now))
    shared = clock.Resources()
    for _ in range(192):
        assert shared.enter()
        shared.leave()
    assert not shared.enter()
    assert shared.limits_hit == {"connection_rate"}
    now += 60
    assert all(shared.enter() for _ in range(6))
    assert not shared.enter()
    assert shared.limits_hit == {"connection_rate", "connection_concurrency"}


async def test_approval_is_correlated_even_if_out_of_order(monkeypatch):
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    bridge = Inference.__new__(Inference)
    bridge.ctx = SimpleNamespace(authorize=lambda: None)
    bridge.turn = SimpleNamespace(search=True)
    bridge.active = True
    bridge.permits, bridge.counts, bridge.completed, bridge.ready = (
        {},
        {},
        set(),
        asyncio.Event(),
    )

    def request(args):
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "traceId": "private",
            "params": {
                "name": "web_search_exa",
                "arguments": {"query": "public", **args},
            },
        }
        return Request("POST", "/mcp", "", {}, encode(body))

    for count in (1, 8, 10, 50, None):
        args = {} if count is None else {"numResults": count}
        req = request(args)
        pending = asyncio.create_task(bridge.request_search(req))
        await asyncio.sleep(0)
        now += 6
        bridge.permit(str(count), {"query": "public", **args})
        assert b"private" not in (await pending).body
        with pytest.raises(Fault):
            bridge.search(req)
    bridge.permit("first", {"query": "public", "numResults": 8})
    for count in (True, 0, "8", 8.0, 51, 10):
        with pytest.raises(Fault):
            bridge.search(request({"numResults": count}))
    bridge.permit("second", {"query": "public", "numResults": 8})
    with pytest.raises(Fault):
        bridge.search(request({"numResults": 8}))
    with pytest.raises(Fault, match="TOOL_AUTH_TIMEOUT"):
        pending = asyncio.create_task(
            bridge.request_search(request({"query": "other"}))
        )
        await asyncio.sleep(0)
        now += clock.PAIR
        await pending


async def test_older_evidence_cannot_override_newer_observations(monkeypatch):
    index = Directory()
    key = ("sample", "connection", b"key")
    turn = Turn(Model(id="chosen"), None, True, "", None, None, None, token="example")
    handle = refusals(turn, read="new_reader", search="new_search")
    assert handle
    for status, code, tool in [
        (429, "unsupported_tool", "new_reader"),
        (404, "unknown", None),
        (400, "unsupported_tool", "different"),
    ]:
        handle(status, encode({"error": {"code": code, "tool": tool}}))
    assert not turn.feedback.error and not turn.results
    handle(
        422,
        encode(
            {"error": {"code": "unsupported_tool_combination", "tool": "read_search"}}
        ),
    )
    assert turn.results == {"read_search": "unsupported"}
    index.observe(key, order=2, results=turn.results, observed=True)
    index.observe(key, order=1, rejected=True, results={"read_search": "supported"})
    assert not index.facts[key].rejected
    assert index.facts[key].evidence(turn.model) == {
        "read": "unknown",
        "search": "unknown",
        "read_search": "unsupported",
    }
    handle(404, encode({"error": {"code": "model_not_found", "model": "other"}}))
    assert not turn.feedback.denied
    handle(404, encode({"error": {"code": "model_not_found", "model": "chosen"}}))
    assert turn.feedback.denied
    monkeypatch.setattr("personal_connections.catalog.OBSERVATION_BYTES", 1024)
    refused = (*key[:2], b"refused")
    index.observe(refused, rejected=True)
    index.observe((*key[:2], b"expired"), observed=True)
    index.observe((*key[:2], b"other"), observed=True)
    assert (*key[:2], b"expired") not in index.facts
    assert index.facts[refused].rejected
    assert index.facts[key].evidence(turn.model)["read_search"] == "unsupported"

    c = SimpleNamespace(
        connection_id="connection",
        execution_revision=1,
        identity_version=1,
        identity=None,
        endpoint_id=None,
        kind="key",
        provider="p",
        purpose="api_key",
    )
    index.publish("sample", c, "bin", None, [turn.model], 500)
    assert refused not in index.facts
    assert index.facts[key].evidence(turn.model)["read_search"] == "unknown"
    index.agent_changed("sample", c, "bin", None, turn.model)
    assert index.entries[key[:2]].stale
    fresh = turn.model.model_copy(update={"agent": "new"})
    index.publish("sample", c, "bin", None, [fresh], 500)
    index.agent_changed("sample", c, "bin", None, turn.model)
    assert not index.entries[key[:2]].stale


async def test_child_cannot_change_authority_or_reuse_calls():
    target = Target("answer", "sample", "chosen", 1, 1, agent="opaque", delegation=True)
    turn = Turn(
        Model(id="chosen"),
        "thinking",
        False,
        "private",
        None,
        None,
        None,
        target=target,
    )

    async def messaging(name, args):
        return {"isError": False, "content": [{"type": "text", "text": name}]}

    assert "send_message" not in definitions(turn)
    turn.messaging = messaging
    assert not definitions(replace(turn, private=True))
    assert not definitions(replace(turn, target=replace(target, purpose="summary")))
    children = []

    async def dispatch(child, check):
        check()
        assert (
            child.target is target
            and child.model is turn.model
            and child.effort == turn.effort
        )
        assert child.prompt == "subtask" and not child.images and child.token is None
        assert child.messaging is None
        assert "send_message" not in definitions(child)
        children.append(child)
        child.delta("answer")

    channel = Channel(
        SimpleNamespace(authorize=lambda: None), turn, dispatch, definitions(turn)
    )
    turn.operations = channel
    async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT") as active:
        active.resources.execution_group = object()
        for field in ("model", "target", "search", "attachments", "effort", "program"):
            with pytest.raises(Fault, match="PERMISSION_DENIED"):
                await channel.call(1, DELEGATE, {"task": "subtask", field: "outside"})
        listing = await channel.call(2, "list_references", {})
        assert listing["content"][0]["text"] == "list_references"
        with pytest.raises(Fault):
            await channel.call(
                3, "send_message", {"to": "test", "content": "ping", "from": "other"}
            )
        sent = await channel.call(3, "send_message", {"to": "test", "content": "ping"})
        assert sent["content"][0]["text"] == "send_message"
        with pytest.raises(Fault):
            await channel.call(3, "send_message", {"to": "test", "content": "ping"})
        result = await channel.call(1, DELEGATE, {"task": "subtask"})
        assert not result["isError"] and result["content"][0]["text"] == "answer"
        with pytest.raises(Fault):
            await channel.call(1, DELEGATE, {"task": "subtask"})
        channel.closed = True
        with pytest.raises(Fault):
            await channel.call(2, DELEGATE, {"task": "subtask"})
    assert len(children) == 1

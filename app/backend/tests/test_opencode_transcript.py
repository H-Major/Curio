"""MU-07. Only the authorized prompt and newly completed tool results can leave a turn."""

from types import SimpleNamespace

import pytest

from db import Fault
from isolation.opencode.transcript import Transcript

CHAT = "/v1/chat/completions"
RESPONSES = "/v1/responses"
MESSAGES = "/v1/messages"
GOOGLE = "/v1beta/interactions"
QUESTION = "问答\n原创问题"


def initial(path, text=QUESTION):
    if path == GOOGLE:
        return {"type": "user_input", "content": [{"type": "text", "text": text}]}
    return {"role": "user", "content": text}


def exchange(path, identifier, *, tool="websearch", output="summary", reply_id=None):
    key = reply_id or identifier
    call = {"id": identifier, "name": tool}
    if path == CHAT:
        return [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": identifier,
                        "type": "function",
                        "function": {"name": tool, "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": key, "content": output},
        ]
    if path == MESSAGES:
        return [
            {
                "role": "assistant",
                "content": [{"type": "tool_use", **call, "input": {}}],
            },
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": key, "content": output}
                ],
            },
        ]
    if path == GOOGLE:
        return [
            {"type": "function_call", **call, "arguments": {}},
            {"type": "function_result", "name": tool, "call_id": key, "result": output},
        ]
    return [
        {
            "type": "function_call",
            "call_id": identifier,
            "name": tool,
            "arguments": "{}",
        },
        {"type": "function_call_output", "call_id": key, "output": output},
    ]


@pytest.mark.parametrize("path", [CHAT, RESPONSES, MESSAGES, GOOGLE])
def test_only_new_paired_results_may_extend_the_original_question(path):
    scope = SimpleNamespace(prompt=QUESTION, token=None, search=True)
    history = Transcript()
    user = initial(path)
    pair = exchange(path, "a")
    more = exchange(path, "b")
    field = "messages" if path in (CHAT, MESSAGES) else "input"

    def send(records):
        history.accept({field: records}, path, scope)

    for invalid in (
        [],
        [initial(path, QUESTION + "!")],
        [user, *pair],
        [initial(path, "")],
    ):
        with pytest.raises(Fault):
            send(invalid)
    send([user])
    switched = RESPONSES if path != RESPONSES else CHAT
    other = "input" if switched == RESPONSES else "messages"
    with pytest.raises(Fault):
        history.accept(
            {other: [initial(switched), *exchange(switched, "a")]}, switched, scope
        )
    for invalid in (
        [user],
        [user, user],
        [user, pair[1]],
        [user, pair[0]],
        [user, *exchange(path, "a", reply_id="b")],
        [user, *exchange(path, "a", tool="shell")],
        [user, *exchange(path, "a", tool="curio_read_attachment")],
        [user, *pair, *pair],
        [user, *pair, user],
    ):
        with pytest.raises(Fault):
            send(invalid)
    send([user, *pair])
    for invalid in (
        [user, *pair],
        [user, *more],
        [user, *more, *pair],
        [user, *exchange(path, "a", output="edited"), *more],
        [initial(path, "wrong"), *pair, *more],
    ):
        with pytest.raises(Fault):
            send(invalid)
    send([user, *pair, *more])
    with pytest.raises(Fault):
        send([user, *pair, *more])
    continued = [user, *pair, *more]
    for i in range(62):
        continued.extend(exchange(path, str(i)))
        send(continued)
    assert history.rounds == 65
    with pytest.raises(Fault):
        send(continued)


def test_literal_commands_and_single_inference_without_tools():
    scope = SimpleNamespace(prompt=" /explain", token=None, search=False)
    bound = Transcript()
    user = initial(CHAT, "用户输入（按原文处理）\n" + scope.prompt)
    for invalid in (
        {"messages": [initial(CHAT, scope.prompt)]},
        {"messages": [user], "input": [user]},
    ):
        with pytest.raises(Fault):
            bound.accept(invalid, CHAT, scope)
    bound.accept({"messages": [user]}, CHAT, scope)
    for body in (
        {"messages": [user], "seed": 123},
        {"messages": [user, *exchange(CHAT, "a")]},
    ):
        with pytest.raises(Fault):
            bound.accept(body, CHAT, scope)
    assert bound.rounds == 1


def test_only_registered_guidance_can_extend_a_live_transcript():
    from acp_proxy.steering import Window

    ticket = SimpleNamespace(jobs=SimpleNamespace(runs={}), run="r", check=lambda: None)
    window = Window(ticket, None, None, None, 4096, 0, 0)
    scope = SimpleNamespace(prompt=QUESTION, token=None, search=False, steering=window)
    history = Transcript()
    items = [initial(CHAT)]

    def step(*extra):
        history.accept({"messages": [*items, *extra]}, CHAT, scope)

    step()
    for text in ("supplement", "corrected"):
        window.pending = [{"type": "text", "text": text}]
        with pytest.raises(Fault):
            step(initial(CHAT, text + " with extra"))
        with pytest.raises(Fault):
            step(initial(CHAT, "other"), initial(CHAT, text))
        items.extend([{"role": "assistant", "content": "partial"}, initial(CHAT, text)])
        step()
        assert window.pending is None
        with pytest.raises(Fault):
            step(initial(CHAT, text))


def test_openai_chat_route_requires_declared_tool_free_model():
    from isolation.egress import Request
    from isolation.opencode.network import Inference
    from isolation.turn import Turn
    from personal_credentials.safe import encode

    profile = SimpleNamespace(provider="openai", kind="provider", purpose="api_key")
    ctx = SimpleNamespace(profile=profile, authorize=lambda: None)
    model = SimpleNamespace(id="openai/example", source="provider", function_tools=False)
    turn = Turn(model, None, False, QUESTION, None, None, None)
    route = Inference(ctx, {"type": "api", "key": "fixture"}, turn)
    route.active = True
    body = {"model": "example", "stream": True, "messages": [initial(CHAT)]}
    request = Request("POST", CHAT, "", {}, encode(body))
    for supported in (True, None):
        model.function_tools = supported
        with pytest.raises(Fault):
            route.call(request)
    model.function_tools = False
    assert route.call(request).path == CHAT

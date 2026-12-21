"""Offline management, capability and authorization checks. All identities are synthetic."""

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yaml

from dsh_cli import imports, programs
from dsh_cli.client import Client, Stream
from dsh_cli.profiles import Route
from dsh_cli.runtime import READ, SEARCH
from dsh_cli.verification import evidence

@pytest.mark.parametrize(
    "url",
    [
        "http://example.net",
        "https://a:b@example.net",
        "https://example.net?key=test",
        "https://example.net/v1/messages",
        "http://169.254.169.254",
        "http://127.0.0.1/../other",
    ],
)
def test_invalid_endpoints(url):
    with pytest.raises(ValueError):
        Route.model_validate(
            {
                "kind": "custom",
                "base_url": url,
                "protocol": "openai_chat",
                "models": [{"id": "demo"}],
            }
        )


@pytest.mark.parametrize("bad", ["a: 1\na: 2", "a: &a 1\nb: *a", "a: !unsafe text"])
def test_static_yaml(tmp_path, bad):
    p = tmp_path / "config"
    p.write_text(bad)
    with pytest.raises((ValueError, yaml.YAMLError)):
        imports.read(p)


def test_stream_corrections_and_tool_evidence():
    events = []
    stream = Stream(events.append, lambda text: events.append(("replace", text)))
    for key in ["first", "second"]:
        stream.event({"event": "start", "id": key})
        fragment = {"event": "delta", "id": key, "index": 1, "text": key}
        stream.event(fragment)
        stream.event(fragment)
        stream.event({"event": "end", "id": key, "committed": key == "second"})
    stream.committed = "answer"
    stream.finish()
    assert events == ["first", ("replace", ""), "second", ("replace", "answer")]
    text = "marker 2023-10-02 [文件](#ct-file/id?line_start=1&line_end=2) 2024-10-07 [来源](https://www.python.org/downloads/release/python-3130/)"
    assert not evidence("test", set(), text, "id", "marker").read
    check = evidence("test", {READ, SEARCH}, text, "id", "marker")
    assert check.read and check.search


@pytest.mark.parametrize(
    ("tool", "permitted"), [("bash", False), (SEARCH, False), (READ, True)]
)
async def test_grants_match_a_single_call(tool, permitted):
    sent = []
    client = Client(SimpleNamespace(reader=True, search=True))
    client.calls = {"1": (tool, {"attachment_id": "id"})}
    client.allowed = {}
    client.applied = set()
    client.callbacks = (None, AsyncMock(return_value=False), lambda: None, None)
    client.sid = "test"
    client.send = lambda **payload: sent.append(payload)
    msg = {
        "id": 4,
        "params": {
            "sessionId": "test",
            "toolCall": {"toolCallId": "1"},
            "options": [
                {"kind": "allow_once", "optionId": "ok"},
                {"kind": "reject_once", "optionId": "no"},
            ],
        },
    }
    await client.permission(msg)
    await client.permission(msg)
    assert [p["result"]["outcome"]["optionId"] for p in sent] == [
        "ok" if permitted else "no",
        "no",
    ]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop fixture")
def test_desktop_and_wrapper_share_fingerprint(tmp_path):
    root = tmp_path / "DeepSeek Harness"
    wrapper = root / "resources/runtime/cli/bin/dsh"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text(
        "ELECTRON_RUN_AS_NODE=1 app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
    )
    (root / "resources/app.asar").write_bytes(b"dummy")
    binary = root / "deepseek-harness"
    binary.write_bytes(b"dummy")
    binary.chmod(0o700)
    first = programs.layout(root)
    assert first.electron and first.current and programs.layout(wrapper) == first
    wrapper.write_text("unrecognized")
    assert not first.current
    with pytest.raises(ValueError):
        programs.layout(root)

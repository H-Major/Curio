"""Account Codex search capability and outbound request boundaries."""

from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from db import Fault
from isolation import codex, egress
from isolation.codex import capabilities
from isolation.codex.transport import API_PATH, Channel
from personal_connections import Operation
from personal_connections.catalog import Snapshot
from personal_credentials import Profile
from personal_credentials.safe import decode, encode


def record(name, **extra):
    return {
        "slug": name,
        "visibility": "list",
        "web_search_tool_type": "text_and_image",
        **extra,
    }


def test_bundled_search_requires_positive_unambiguous_web_evidence():
    rows = [
        record("standard", web_search_tool_type="text"),
        record("another", tool_mode="code_mode_only"),
        record("hidden", visibility="hide"),
        record("bad-type", web_search_tool_type=["text"]),
        record("unknown", tool_mode="future"),
        record("disabled", supports_search_tool=False),
        record("invalid", supports_search_tool=1),
        record("duplicate"),
        record("duplicate", web_search_tool_type=None),
        {
            "slug": "only-tool-discovery",
            "visibility": "list",
            "supports_search_tool": True,
        },
        None,
    ]
    for items in [rows, rows[::-1]]:
        catalog = capabilities.model_capabilities(encode({"models": items}))
        assert {
            k for k, v in catalog.items() if capabilities.Capability.SEARCH in v
        } == {
            "standard",
            "another",
        }


def test_read_and_image_require_independent_cli_evidence():
    flags = capabilities.Capability
    rows = [
        record(
            "read",
            input_modalities=["text"],
            supports_search_tool=True,
            web_search_tool_type=None,
        ),
        record("image", input_modalities=["text", "image"], supports_search_tool=False),
        record(
            "duplicate", input_modalities=["text", "image"], supports_search_tool=True
        ),
        record("duplicate"),
    ]
    assert capabilities.model_capabilities(encode({"models": rows})) == {
        "read": flags.READ,
        "image": flags.IMAGE,
        "duplicate": flags.NONE,
    }


def operation():
    return Operation(
        "owner",
        "codex",
        SimpleNamespace(
            harness_id="codex", executable="/bin/codex", fingerprint="build"
        ),
        Profile(alias="test", kind="codex", provider="openai", purpose="api_key"),
        None,
        False,
        lambda: None,
    )


async def test_catalog_intersects_personal_directory_acp_and_cli(monkeypatch):
    rows = [
        {"id": "new"},
        {"id": "only-account", "web_search_tool_type": "text"},
        {"id": "missing-acp"},
        {"id": "hidden", "visibility": "hide"},
        {"id": "hidden"},
        {"id": "denied", "supports_search_tool": False},
        {"id": "denied"},
        {"id": "gpt-5.5", "web_search_tool_type": "none"},
    ]

    @asynccontextmanager
    async def exchange(ctx, service, method, request):
        assert (method, request.path) == ("GET", "/v1/models")
        if (
            request.headers.get("if-none-match") == '"v1"'
            and rows[0].get("version") is None
        ):
            yield httpx.Response(304)
        else:
            yield httpx.Response(200, json={"data": rows}, headers={"etag": '"v1"'})

    names = ["new", "only-account", "denied", "hidden", "gpt-5.5", "only-acp"]
    select = AsyncMock()

    @asynccontextmanager
    async def worker(*args, catalog_route=None):
        assert catalog_route is None
        yield SimpleNamespace(
            opts=[{"id": "model", "options": [{"value": n} for n in names]}],
            select=select,
            supports_image=True,
        )

    async def output(self, plan, **kwargs):
        assert self.network is None and plan.command[1:] == [
            "debug",
            "models",
            "--bundled",
        ]
        assert not plan.outputs and codex.auth.credential_path() not in plan.files
        assert kwargs["timeout"] and kwargs["limit"]
        return encode(
            {
                "models": [
                    record(
                        n, input_modalities=["text", "image"], supports_search_tool=True
                    )
                    for n in (*names, "missing-acp")
                    if n != "only-account"
                ]
            }
        )

    monkeypatch.setattr(egress, "exchange", exchange)
    monkeypatch.setattr(codex, "worker", worker)
    monkeypatch.setattr(capabilities.Process, "output", output)
    secret = {"OPENAI_API_KEY": "synthetic"}
    first = operation()
    models = {m.id: m for m in await codex.catalog(first, secret)}
    assert set(models) == {"new", "only-account", "denied", "gpt-5.5"}
    assert {m.id for m in models.values() if m.search_available} == {"new"}
    assert models["new"].vision and models["new"].read_search_available
    assert (
        not models["only-account"].vision and not models["only-account"].read_available
    )
    assert models["only-account"].catalog_status == "unconfirmed"
    assert not models["only-account"].unavailable_tools
    assert set(models["denied"].unavailable_tools) == {"read", "search"}
    assert not models["denied"].read_available
    assert models["gpt-5.5"].read_available and models["gpt-5.5"].vision
    assert all(
        m.program_fingerprint == "build" and m.read_search_available == (m.id == "new")
        for m in models.values()
    )
    prior = Snapshot((), list(models.values()), 1, details=first.discovery.details)
    current = operation()
    current.discovery.resume(prior)
    select.reset_mock()
    assert await codex.catalog(current, secret) == list(models.values())
    select.assert_not_awaited()
    rows[0].update(version=2, web_search_tool_type=None)
    rows.pop()
    names.append("added")
    rows.append({"id": "added"})
    changed = operation()
    changed.discovery.resume(prior)
    updated = await codex.catalog(changed, secret)
    assert {m.id for m in updated} == {"new", "only-account", "denied", "added"}
    assert [call.args[0] for call in select.await_args_list] == ["new", "added"]
    assert not next(m for m in updated if m.id == "new").search_available


@pytest.mark.parametrize(
    "bad", [b"broken", b'{"models":[],"models":[]}', b'{"models":null}', TimeoutError()]
)
async def test_failed_local_check_does_not_grant_or_obscure_revocation(
    monkeypatch, bad
):
    ctx = operation()
    output = AsyncMock(return_value=bad)
    if isinstance(bad, Exception):
        output.side_effect = bad
    monkeypatch.setattr(capabilities.Process, "output", output)
    assert not await capabilities.bundled_capabilities(ctx)

    def revoke(*args, **kwargs):
        nonlocal revoked
        revoked = True
        raise TimeoutError

    def check():
        if revoked:
            raise Fault("PERMISSION_DENIED", 403)

    revoked = False
    output.side_effect = revoke
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await capabilities.bundled_capabilities(replace(ctx, authorize=check))


def test_wrapped_requests_reject_mixed_tools_forged_effort_and_replay():
    turn = SimpleNamespace(
        model=SimpleNamespace(id="new", search_available=True),
        reader=None,
        images=None,
        search=True,
        effort="high",
        prompt="test",
    )
    channel = Channel(operation(), {"OPENAI_API_KEY": "synthetic"}, turn)
    channel.ready = True
    declarations = {
        "type": "additional_tools",
        "role": "developer",
        "tools": [
            {"type": "namespace", "name": "functions", "tools": [{"name": "exec"}]}
        ],
    }
    prompt = {
        "type": "message",
        "role": "user",
        "content": [{"type": "input_text", "text": "test"}],
    }
    config = {"type": "configuration_update", "reasoning": {"effort": "high"}}

    def send(items, **fields):
        body = {
            "model": "new",
            "store": False,
            "stream": True,
            "reasoning": {"effort": "high"},
            "input": items,
        }
        return channel.dispatch(
            egress.Request("POST", API_PATH, "", {}, encode(body | fields))
        )

    for items in [
        [declarations | {"role": "user"}, prompt],
        [declarations | {"content": []}, prompt],
        [declarations, declarations, prompt],
        [prompt, declarations],
        [declarations, prompt, config | {"extra": True}],
        [declarations, prompt, config | {"reasoning": {"effort": "low"}}],
        [declarations, prompt, prompt],
        [declarations, prompt | {"content": []}],
    ]:
        with pytest.raises(Fault):
            send(items)
    with pytest.raises(Fault):
        send([declarations, prompt], tools=[{"type": "web_search"}])
    turn.reader, turn.token, turn.model.read_available = object(), None, True
    with pytest.raises(Fault):
        send([declarations, prompt])
    turn.reader = None
    turn.model.search_available = False
    with pytest.raises(Fault):
        send([declarations, prompt])
    turn.model.search_available = True
    result = decode(send([declarations, prompt, config]).body)
    assert result["input"] == [prompt]
    assert result["tools"] == [{"type": "web_search", "external_web_access": True}]
    with pytest.raises(Fault):
        send([declarations | {"id": "changed"}, prompt])
    channel = Channel(operation(), {"OPENAI_API_KEY": "synthetic"}, turn)
    channel.ready = True
    denied = send([prompt], tools=[{"type": "tool_search"}])
    assert isinstance(denied, egress.Local) and denied.status == 403
    assert channel.refusal and channel.refusal.code == "SEARCH_UNAVAILABLE"
    assert isinstance(send([declarations, prompt]), egress.Local)
    assert not channel.hashes

    channel = Channel(operation(), {"OPENAI_API_KEY": "synthetic"}, turn)
    channel.ready = True
    auxiliary = prompt | {"content": [{"type": "input_text", "text": "other"}]}
    assert isinstance(send([auxiliary], reasoning={"effort": "low"}), egress.Local)
    assert not channel.refusal and not channel.hashes
    denied = send(
        [declarations, prompt, config | {"reasoning": {"effort": "low"}}],
        reasoning={"effort": "low"},
    )
    assert isinstance(denied, egress.Local) and denied.status == 403
    assert channel.refusal and channel.refusal.code == "UNSUPPORTED_EFFORT"
    assert not channel.hashes

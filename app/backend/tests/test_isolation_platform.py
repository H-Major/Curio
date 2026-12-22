"""Exercise the account adapters with a different guest layout and no host CLI."""

from dataclasses import replace
from pathlib import PurePosixPath
from types import SimpleNamespace

import pytest

from account_programs import Program
from db import Fault
from harness_plugins.contracts import Component
from harness_plugins.contracts import Program as Declaration
from harness_plugins.registry import OPENCODE, Registry
from isolation import antigravity, compute, egress, platforms, process, resources
from isolation.codex import authorization
from isolation.dsh import runtime as dsh
from isolation.opencode import runtime as opencode
from isolation.platforms.contract import Layout, Target
from isolation.turn import Turn
from personal_credentials import Model, Profile

PATHS = Layout(
    home=PurePosixPath("/private"),
    data=PurePosixPath("/private/data"),
    work="/project",
    binaries=PurePosixPath("/tools"),
    packages=PurePosixPath("/packages"),
    reader=("reader", "bridge", "endpoint"),
    operations=("runner", "tool"),
    inputs="/inputs",
    suffix=".app",
)


@pytest.fixture
def recorded(monkeypatch):
    launches = []

    class Session:
        def __init__(self, check, abort, limit):
            self.check = check
            self.child = None
            self.closed = False

        async def start(self, plan, bindings, group):
            self.check()
            self.child = object()
            launches.append((plan, bindings, self))
            return self.child

        def kill(self):
            self.child = None

        async def close(self):
            self.closed = True

    platform = SimpleNamespace(
        machine=lambda: "synthetic",
        installed=lambda: True,
        target=Target("Example", "example-cpu", PATHS),
        new_session=Session,
    )
    monkeypatch.setattr(platforms, "current", lambda: platform)
    return launches


async def test_adapters_share_one_execution_interface(tmp_path, recorded):
    ctx = SimpleNamespace(
        authorize=lambda: None,
        denied_hosts=frozenset,
        profile=Profile(
            alias="demo", kind="provider", provider="deepseek", purpose="api_key"
        ),
        program=Program(
            "codex",
            tmp_path / "cli",
            node=tmp_path / "runtime",
            acp=tmp_path / "index.js",
        ),
    )
    plan = authorization.plan_for(ctx, acp=True)
    sandbox = process.Process(ctx.authorize)
    await sandbox.start(plan)
    await sandbox.close()
    assert plan.command == ["/tools/node.app", "/packages/acp.mjs"]
    assert plan.env["CODEX_PATH"] == "/tools/codex.app"
    assert plan.env["CODEX_HOME"] == "/private/.codex"

    ctx.program = Program("opencode", tmp_path / "opencode")
    sandbox = process.Process(ctx.authorize)
    await sandbox.start(opencode.plan(ctx))
    await sandbox.close()
    assert "/private/data/opencode/auth.json" in recorded[-1][0].files

    ctx.program = Program("antigravity", tmp_path / "agy")
    ctx.profile = Profile(
        alias="demo", kind="gemini_key", provider="google", purpose="api_key"
    )
    agent = antigravity.Runtime(ctx, "synthetic", None)
    await agent.start("acp")
    await agent.close()
    assert agent.cwd == PATHS.work and recorded[-1][0].command == [
        "/tools/agy.app",
        "acp",
    ]

    ctx.program = Program(
        "dsh",
        tmp_path / "node",
        node=tmp_path / "node",
        script=tmp_path / "tree/lib/bin.js",
        dependencies=(tmp_path / "tree",),
    )
    model = Model(id="example")
    ctx.profile = Profile(
        alias="demo",
        kind="custom",
        provider="curio",
        purpose="anonymous",
        endpoint_id="a" * 32,
        base_url="https://example.org/v1",
        protocol="openai_chat",
        models=[model],
    )
    turn = Turn(model, None, False, "", None, None, None)
    agent = dsh.Runtime(ctx, None, turn)
    await agent.start()
    await agent.close()
    plan, bindings, _ = recorded[-1]
    assert plan.command[:2] == ["/tools/node.app", "/packages/dsh/lib/bin.js"]
    assert (
        plan.command[-1] == "/private/patch.yml"
        and plan.env["DSH_HOME"] == "/private/dsh"
    )
    assert len(bindings) == 1 and bindings[0].hostname is None
    assert len(recorded) == 4 and all(session.closed for _, _, session in recorded)
    assert all(
        path.startswith("/private/") for plan, _, _ in recorded for path in plan.files
    )


async def test_new_program_uses_existing_platform(tmp_path, recorded, monkeypatch):
    declaration = Declaration(
        "sample", (Component("sample"),), environment=frozenset({"SAMPLE_CONFIG"})
    )
    spec = replace(OPENCODE, id="sample", program=declaration)
    monkeypatch.setattr(process, "BUILTINS", Registry([spec]))
    plan = process.image(Program(spec.id, tmp_path / "sample"))
    plan.env["SAMPLE_CONFIG"] = PATHS.private("sample.config")
    sandbox = process.Process(lambda: None)
    await sandbox.start(plan)
    await sandbox.close()
    assert recorded[0][0].command == ["/tools/sample.app"]
    assert recorded[0][0].env == {"SAMPLE_CONFIG": "/private/sample.config"}


async def test_authority_and_network_policy_precede_platform_launch(tmp_path, recorded):
    ctx = SimpleNamespace(
        authorize=lambda: None,
        denied_hosts=lambda: {"denied.example.org"},
        profile=SimpleNamespace(endpoint_id=None),
    )
    service = egress.Service("https://denied.example.org", lambda _: pytest.fail())
    network = egress.Network(ctx, {"http://127.0.0.1:1234": service})
    plan = process.image(Program("opencode", tmp_path / "program"))
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await process.Process(ctx.authorize, network).start(plan)
    assert network.closed
    plan.env["CODEX_HOME"] = "another-plugin"
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await process.Process(ctx.authorize).start(plan)
    assert not recorded


async def test_unregistered_host_has_no_fallback(monkeypatch):
    monkeypatch.setattr(platforms, "current", lambda: None)
    assert not process.machine() and not process.installed()
    assert not resources.available() and not compute.languages()
    sandbox = process.Process(lambda: None)
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await sandbox.start(process.Image(["program"]))
    assert sandbox.done and sandbox.session is None

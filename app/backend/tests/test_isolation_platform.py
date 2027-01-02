"""Exercise the account adapters with a different guest layout and no host CLI."""

from contextlib import nullcontext
from dataclasses import replace
from pathlib import PurePosixPath
from types import SimpleNamespace

import pytest

from account_programs import Program, dependency, project_review
from db import Fault
from harness_plugins.contracts import Component
from harness_plugins.contracts import Program as Declaration
from harness_plugins.registry import OPENCODE, Registry
from isolation import antigravity, compute, egress, platforms, process, resources
from isolation.codex import authorization
from isolation.dsh import runtime as dsh
from isolation.opencode import runtime as opencode
from isolation.platforms import catalog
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
    inputs="/parsed.json",
    attachments=PurePosixPath("/sources"),
    outputs=PurePosixPath("/results"),
    install="example-install",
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
        languages=lambda: ["python"],
        operations=lambda receive: nullcontext("example-ipc"),
    )
    monkeypatch.setattr(platforms, "current", lambda: platform)
    return launches


def test_managed_codex_verifies_the_effective_permission_preset(tmp_path, recorded):
    from isolation.codex import Session

    ctx = SimpleNamespace(
        authorize=lambda: None,
        profile=SimpleNamespace(purpose="api_key"),
        program=Program(
            "codex",
            tmp_path / "cli",
            node=tmp_path / "node",
            acp=tmp_path / "adapter.mjs",
            acp_version="2.14.1",
        ),
    )
    assert "INITIAL_AGENT_MODE" not in authorization.plan_for(ctx).env
    plan = authorization.plan_for(ctx, acp=True)
    plan.validate()
    assert plan.env["INITIAL_AGENT_MODE"] == "read-only"
    client = Session(ctx, {}, None)
    # An unavailable preset must not be replaced with the adapter default.
    client.opts = [{"id": "mode", "currentValue": "agent"}]
    with pytest.raises(Fault, match="AGENT_CHANGED"):
        client.confirm()
    client.opts = [{"id": "mode", "currentValue": "read-only"}]
    client.confirm()
    assert client.agent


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


async def test_unregistered_host_has_no_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(platforms, "current", lambda: None)
    assert not process.machine() and not process.installed()
    assert not resources.available() and not compute.languages()
    assert not dependency.approved() and not dependency.ensure(tmp_path, tmp_path)
    assert not project_review.local_review()
    with pytest.raises(Fault, match="PROGRAM_RUNTIME_REQUIRED"):
        dependency.location(tmp_path)
    sandbox = process.Process(lambda: None)
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await sandbox.start(process.Image(["program"]))
    assert sandbox.done and sandbox.session is None


def test_managed_runtime_needs_a_reviewed_package(tmp_path, recorded, monkeypatch):
    build = catalog.Build("x86_64", "sample-x64")
    monkeypatch.setitem(catalog.BUILDS, "synthetic", build)
    assert dependency.approved() is None
    reviewed = catalog.Runtime("24.0.1", "a" * 64, "node.sample")
    monkeypatch.setitem(catalog.NODE, build.package, reviewed)
    assert dependency.pin().version == reviewed.version
    assert dependency.location(tmp_path / "codex") == (
        tmp_path / "runtimes/node/sample-x64" / reviewed.digest / "node.sample"
    )
    assert catalog.runtime("linux") != reviewed
    # Even a registered peer must keep a matching architecture and package.
    monkeypatch.setitem(catalog.BUILDS, "wsl2", build)
    assert catalog.repository_hosts("linux", "x86_64") == ("linux",)


async def test_answer_uses_guest_layout(tmp_path, recorded, monkeypatch):
    import answer_files
    from isolation import operations

    turn = Turn(Model(id="example"), None, False, "answer", None, None, None)
    turn.target = SimpleNamespace(purpose="answer", execution=True, delegation=False)
    monkeypatch.setattr(resources, "group", lambda enabled: nullcontext(enabled))
    async with answer_files.Workspace(SimpleNamespace(store=None), None) as workspace:
        workspace.base = tmp_path
        async with operations.attach(None, turn, None):
            description = turn.operations.tools[operations.EXECUTE]["description"]
            for path in (PATHS.work, PATHS.attachments, PATHS.outputs, PATHS.install):
                assert str(path) in description and str(path) in turn.prompt
            assert PATHS.inputs in description and "outputs/" in turn.prompt


async def test_local_review_uses_only_private_endpoint(tmp_path, monkeypatch):
    import asyncio
    import sys

    if sys.platform != "linux":
        pytest.skip("Linux review service")
    from isolation.platforms.linux import supervisor

    directory = tmp_path / "review"
    directory.mkdir(mode=0o700)
    keys = tmp_path / "public.json"
    keys.write_text("{}")
    endpoint = directory / "review.sock"
    monkeypatch.setattr(supervisor, "LOCAL_KEYS", keys)
    monkeypatch.setattr(supervisor, "local_socket", lambda: endpoint)
    assert supervisor.local_review() is None
    async with await asyncio.start_unix_server(lambda *_: None, str(endpoint)):
        review = supervisor.local_review()
        assert review and review.keys == keys
        directory.chmod(0o755)
        assert supervisor.local_review() is None


@pytest.mark.parametrize(
    "system,cpu,release,expected",
    [
        ("linux", "x86_64", "generic", "linux"),
        ("linux", "x86_64", "microsoft-standard-WSL2", "wsl2"),
        ("linux", "aarch64", "generic", "linux-arm64"),
        ("linux", "arm64", "generic", "linux-arm64"),
        ("linux", "aarch64", "microsoft-standard-WSL2", None),
        ("darwin", "arm64", "generic", "macos-arm64"),
        ("darwin", "x86_64", "generic", None),
    ],
)
def test_posix_native_architectures(monkeypatch, system, cpu, release, expected):
    from isolation.platforms.linux import host

    monkeypatch.setattr(host, "sys", SimpleNamespace(platform=system))
    monkeypatch.setattr(
        host, "platform", SimpleNamespace(machine=lambda: cpu, release=lambda: release)
    )
    assert host.machine() == expected
    assert bool(catalog.runtime(host.machine())) == bool(expected)

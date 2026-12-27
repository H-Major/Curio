"""Opt-in AC-47 integration. Use pinned samples with no user profiles or paid models."""

import hashlib
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from account_programs import Program, inventory
from harness_plugins.registry import BUILTINS
from harness_versions import files, staging, storage
from harness_versions import metadata as md
from isolation import platforms
from isolation.platforms.windows import PLATFORM, host
from prepare_harnesses import read_catalog, recommendation

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="native Windows required"
)


# Test-only upstream pins. Not installation manifests or production permissions.
# https://pypi.org/pypi/deepseek-harness-runtime-bin/0.3.0rc2/json
DSH = md.Package(
    origin="pypi",
    version="0.3.0-rc.2",
    size=91234085,
    checksum="869fa6783aaf9034771276c6550729380be4cb2414c80a53f5443f076ee1884c",
    entry="6b8cc6498a7ba84b58d1042754ded337fab176374a2e4a4b6fe49775d38bdc39",
    mirror=False,
    wheel=md.Wheel(
        version="0.3.0rc2",
        location="08/8b/14c50463b89eb3da57555e471ed0a1051a85d4bb48da967fe6538f5c1082",
        tag="win_amd64",
        bridge=1,
        helpers={
            "deepseek-harness-sdk-runtime-win-x64-rg.exe": "f9dde63498b3193f098355dbec97af99dc4f6b8fa0df5ed04114a03012c042cb"
        },
    ),
)


# Google updater manifest windows_amd64.json. Use files.google_path to
# reproduce the fixed download URL from this version and build.
AGY = md.Package(
    origin="google",
    version="1.6.4",
    build="4620199824064512",
    size=335365632,
    checksum=(
        "23a63ac81eac53b55b62f41638b684a38c80a961a875999e71a14279e6e33858"
        "2264a270c1fa09871006522839c3af8dd1e22a980f14e6e6728c90fced14bb2c"
    ),
    entry="a96005a611213c9136a0d54c3b842076c2ee93ee7fd40455e24bd84da1203018",
    mirror=False,
)
UPSTREAM = {"dsh": (DSH, "CURIO_TEST_DSH"), "antigravity": (AGY, "CURIO_TEST_AGY")}


def upstream_sample(harness, tmp_path):
    package, variable = UPSTREAM[harness]
    archive = inventory.check_path(Path(os.environ[variable]), tmp_path, harness)
    item = files.Artifact(harness, package, "windows-x64")
    copy = tmp_path / "archive"
    inventory.copied(archive, copy, executable=False)
    folder = tmp_path / "unpacked"
    with copy.open("rb") as stream:
        assert item.valid(stream)
        stream.seek(0)
        staging.unpack(stream, folder, item)
    program = Program(
        harness,
        storage.executable(folder, harness),
        source="managed",
        version=package.version,
        fingerprint=package.entry,
        artifact_digest=package.entry,
        dependencies=tuple(folder / name for name in package.wheel.helpers)
        if package.wheel
        else (),
        wheel_package=package if package.wheel else None,
    )
    return replace(program, permits=lambda actual: actual == program)


@pytest.fixture
def candidate(monkeypatch, tmp_path):
    """Bind independent copies to the current manifest or an exact upstream pin."""
    if not __debug__ or not PLATFORM.installed():
        pytest.fail("Requires a verified native Windows test installation")
    if directory := os.getenv("CURIO_WINDOWS_SAMPLES"):
        assert DSH.wheel
        for key, name in {
            "CODEX": "codex.exe",
            "CODEX_ACP": "codex-acp.mjs",
            "OPENCODE": "opencode.exe",
            "AGY": "agy.exe",
            "DSH": DSH.wheel.filename,
        }.items():
            monkeypatch.setenv("CURIO_TEST_" + key, str(Path(directory) / name))
    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)

    def prepare(harness):
        if harness in UPSTREAM:
            return upstream_sample(harness, tmp_path)
        envelope = read_catalog(BUILTINS.require(harness).release)
        assert envelope.current(int(time.time()))
        release = recommendation(envelope, harness, "windows-x64")
        assert release

        def copy(key, var, filename):
            source = inventory.check_path(Path(os.environ[var]), tmp_path, key)
            target = tmp_path / filename
            inventory.copied(source, target, executable=key != "adapter")
            assert inventory.digest(target) == release.components()[key].entry
            return target

        cli = (
            copy("cli", "CURIO_TEST_CODEX", "codex.exe")
            if harness == "codex"
            else copy("opencode", "CURIO_TEST_OPENCODE", "opencode.exe")
        )
        paired = harness == "codex"
        return Program(
            harness,
            cli,
            version=release.program.version,
            acp_version=release.adapter.version if release.adapter else None,
            fingerprint=release.program.entry,
            node=host.node() if paired else None,
            acp=copy("adapter", "CURIO_TEST_CODEX_ACP", "adapter.mjs")
            if paired
            else None,
        )

    return prepare


async def test_opencode_read_search_and_delivery(candidate, monkeypatch, tmp_path):
    import check_isolated_opencode as cases

    program = candidate("opencode")
    with monkeypatch.context() as patch:
        await cases.test_custom_real_reader_and_search(
            program, patch, tmp_path / "read"
        )
    await cases.test_native_default_detached_code_and_scoped_delegation(
        program, monkeypatch
    )


async def test_opencode_checkpoint_and_fork(candidate, monkeypatch):
    """WIN-14 / NF-02. Use three fresh answer guests and an offline fork."""
    from types import SimpleNamespace

    import check_isolated_opencode as cases

    from acp_proxy import managed
    from acp_proxy.history import Attempt
    from db import uid
    from harness_plugins import activity as clock
    from isolation import egress
    from isolation.turn import Turn

    service = cases.Fixture()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    actor = service.session(candidate("opencode"), "custom", "reply")
    model = await cases.connect(actor)

    async def ask(text, attempt):
        parts = []
        turn = Turn(
            model,
            "default",
            False,
            text,
            parts.append,
            lambda *_: None,
            None,
            native=attempt,
        )
        # Use the same per-answer activity budget as the live Driver.
        async with clock.watch(clock.INITIALIZE, "HARNESS_INIT_TIMEOUT"):
            await managed.generate(actor.ctx, actor.secret, turn)
        assert "".join(parts) == "结果" + actor.text

    root = Attempt()
    await ask("initial-turn", root)
    assert root.completed and root.state
    await ask("parent-next", Attempt(source=root.completed, state=root.state))
    ticket = SimpleNamespace(native=Attempt(), request_id=uid())
    child = await managed.fork(
        actor.ctx, model, "default", root.completed, root.state, ticket
    )
    assert child and ticket.native.state and actor.calls == 2
    await ask("child-next", Attempt(source=child, state=ticket.native.state))
    histories = [
        [m["content"] for m in data["messages"] if m["role"] in ("user", "assistant")]
        for _, data in service.requests
    ]
    assert histories == [
        ["initial-turn"],
        ["initial-turn", "结果reply", "parent-next"],
        ["initial-turn", "结果reply", "child-next"],
    ]
    from isolation.platforms.native import scratch

    assert scratch.clean()


async def test_codex_cli_app_server_and_acp(candidate):
    from isolation.probe import probe_program

    program = candidate("codex")
    assert await probe_program(program) == program.version


async def test_codex_answer_and_delivery(candidate, monkeypatch, tmp_path):
    import check_isolated_codex as cases

    program = candidate("codex")
    monkeypatch.setattr(cases, "program", lambda: program)
    await cases.test_native_device_directory_rotation_ask(tmp_path, monkeypatch, False)
    await cases.test_native_runtime_tool_discovery(tmp_path, monkeypatch)


def _check_rotated_vault(instance, owner, connection, revision, expected):
    """Run in a fresh interpreter. Never print or pass the grant to the child."""
    from personal_credentials import Vault

    vault = Vault(instance, owner)
    (item,) = vault.list("codex").connections
    secret = vault.reveal(
        "codex",
        connection,
        expected_revision=revision,
        identity_version=item.identity_version,
        authorize=lambda actual: actual == item and actual.connection_id == connection,
    )
    if hashlib.sha256(secret["tokens"]["refresh_token"].encode()).digest() != expected:
        raise AssertionError("The persisted Codex grant did not rotate")


@pytest.mark.usefixtures("managed_model_calls")
async def test_codex_independent_rotation_and_restart(candidate, monkeypatch, tmp_path):
    import multiprocessing

    from account_client import application
    from check_isolated_accounts import ask, enable, subscribe
    from check_isolated_codex import Site
    from leased_client import Actor, accounts
    from test_identity_races import another_device, devices

    from account_programs import inventory
    from isolation import egress

    pair = candidate("codex")
    monkeypatch.setenv("CURIO_TEST_CODEX", str(pair.executable))
    monkeypatch.setenv("CURIO_TEST_CODEX_ACP", str(pair.acp))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setattr(inventory, "locations", lambda _h: ())
    monkeypatch.setattr("personal_connections.native.scan", lambda *_: ({}, 0))
    site = Site()
    monkeypatch.setattr(egress, "exchange", site.exchange)
    async with accounts(tmp_path, members=1) as (admin, actor):
        site.owner = actor.id
        page = await enable(admin, "codex", actor)
        saved = await subscribe(actor, page["revision"], admin, site)
        assert sum(path.endswith("/usercode") for _, _, path in site.calls) == 1
        assert saved["method"] == "oauth" and not site.received

    # The simulated directory rejected the original token once. Only the
    # normal login/check endpoints above may publish its replacement.
    reader = multiprocessing.get_context("spawn").Process(
        target=_check_rotated_vault,
        args=(
            tmp_path / "state",
            site.owner,
            saved["id"],
            saved["revision"],
            hashlib.sha256(site.rotating.encode()).digest(),
        ),
    )
    reader.start()
    try:
        reader.join(30)
        assert reader.exitcode == 0
    finally:
        if reader.is_alive():
            reader.kill()
            reader.join()
        reader.close()

    reopened = application(tmp_path)
    async with (
        reopened.router.lifespan_context(reopened),
        devices(reopened, 1) as (device,),
    ):
        await another_device(actor.device, device)
        again = await Actor(reopened, device).open()
        caps = await again.get("/capabilities")
        (model,) = next(
            h["models"] for h in caps["harnesses"] if h["harness_id"] == "codex"
        )
        assert model["connection_id"] == saved["id"]
        await ask(again, "codex", model, site.reply, "absent-" + site.reply)
    assert site.issued == 2 and len(site.received) == 1


async def test_dsh_wheel_and_acp(candidate):
    from isolation.probe import initialize_acp, probe_program
    from isolation.process import image, target

    program = candidate("dsh")
    assert await probe_program(program) == program.version
    plan = image(program)
    plan.env["DSH_HOME"] = target().paths.private("dsh")
    plan.command.extend(["--profile", "acp"])
    reply = await initialize_acp(plan)
    assert reply["agentInfo"]["name"] == "deepseek-harness-acp"


async def test_dsh_delivery(candidate, monkeypatch, tmp_path):
    import check_isolated_dsh as cases

    from isolation.platforms.native import scratch

    # Exercise the active native scratch layout, including a non-ASCII parent.
    parent = tmp_path / "隔离测试 工作目录"
    parent.mkdir()
    monkeypatch.setattr(scratch, "parent", lambda: parent)
    await cases.controlled_tool(candidate("dsh"))
    assert scratch.clean()
    assert not any(parent.iterdir())


async def test_dsh_key_read_search_and_interrupt(candidate):
    import check_isolated_dsh as cases

    # None selects the official API-key protocol against the in-memory upstream.
    await cases.scenario(candidate("dsh"), protocols=(None,))


async def test_agy_gemini_and_delivery(candidate, monkeypatch):
    import test_isolated_antigravity as cases

    from isolation.probe import probe_program

    program = candidate("antigravity")
    assert await probe_program(program) == program.version
    await cases.test_native_runtime_mcp_permissions(program, monkeypatch, "auto")


async def test_codex_attachment_and_search(candidate, monkeypatch, tmp_path):
    import check_isolated_codex as cases

    program = candidate("codex")
    monkeypatch.setattr(cases, "program", lambda: program)
    await cases.test_native_combined_private_attachment_search_and_image(
        tmp_path, monkeypatch, False, "gpt-6.3-astra"
    )


async def test_agy_two_accounts_and_search(candidate, monkeypatch):
    import test_isolated_antigravity as cases

    await cases.test_real_isolated_gemini_concurrent_accounts_and_tools(
        candidate("antigravity"), monkeypatch
    )


async def test_agy_google_login_rotation_and_tools(candidate, monkeypatch):
    import test_isolated_antigravity as cases

    await cases.test_real_google_subscription_login_rotation_and_tools(
        candidate("antigravity"), monkeypatch
    )

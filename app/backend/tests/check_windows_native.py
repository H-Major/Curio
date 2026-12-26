"""Opt-in AC-47 integration. Use signed samples with no user profiles or paid models."""

import os
import sys
import time
from pathlib import Path

import pytest

from account_programs import Program, inventory
from harness_plugins.registry import BUILTINS
from isolation import platforms
from isolation.platforms.windows import PLATFORM, host
from prepare_harnesses import read_catalog, recommendation

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="native Windows required"
)


@pytest.fixture
def candidate(monkeypatch, tmp_path):
    """Pin independent copies to the current installation manifest, for tests only."""
    if not __debug__ or not PLATFORM.installed():
        pytest.fail("Requires a verified native Windows test installation")
    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)

    def prepare(harness):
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


async def test_codex_cli_app_server_and_acp(candidate):
    from isolation.probe import probe_program

    program = candidate("codex")
    assert await probe_program(program) == program.version

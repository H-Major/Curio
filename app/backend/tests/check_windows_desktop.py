"""Opt-in AC-47 desktop sources. Disposable copies, no user profiles or live API."""

import asyncio
import sys
from dataclasses import replace
from types import SimpleNamespace

import check_isolated_codex
import check_isolated_dsh
import check_isolated_opencode
import pytest
from check_windows_native import candidate as candidate  # noqa: PLC0414 - shared pytest fixture

from account_programs import automatic, dsh_electron, inventory, selection
from account_programs.models import Program, Selection
from isolation.probe import probe_program

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="native Windows required"
)


def desktop_copy(harness, root):
    root.mkdir(mode=0o700)
    service = SimpleNamespace(instance=root, catalog={harness: None})
    key = selection.primary(harness)
    for entry, path, digest in automatic.candidates(service, harness, Selection()):
        if inventory.desktop_source(key, path):
            break
    else:
        pytest.fail(f"{harness}: no desktop installation found")
    pin = inventory.capture(root, root, entry, key, None, expected=digest)
    binary = inventory.validate_pin(root, root, key, pin, None)
    return Program(
        harness,
        binary,
        version=pin.version,
        artifact_digest=pin.digest,
        fingerprint=pin.digest,
        electron=pin.electron,
        dependencies=dsh_electron.dependencies(binary) if pin.electron else (),
    )


@pytest.mark.parametrize("harness", ["codex", "opencode", "dsh"])
async def test_desktop_session(harness, candidate, tmp_path, monkeypatch):
    program = await asyncio.to_thread(desktop_copy, harness, tmp_path / "desktop")
    if harness == "codex":
        pair = candidate("codex")
        program = replace(
            program, acp=pair.acp, acp_version=pair.acp_version, node=pair.node
        )
    actual = await probe_program(program)
    assert actual and (not program.version or program.version == actual)
    measured = replace(program, version=actual)
    # Authorize this copy only inside the synthetic, throwaway test process.
    selected = replace(measured, permits=lambda current: current == measured)
    if harness == "codex":
        monkeypatch.setattr(check_isolated_codex, "program", lambda: selected)
        await check_isolated_codex.test_native_device_directory_rotation_ask(
            tmp_path, monkeypatch, False
        )
    elif harness == "opencode":
        await check_isolated_opencode.test_custom_real_reader_and_search(
            selected, monkeypatch, tmp_path / "read"
        )
    else:
        await check_isolated_dsh.controlled_tool(selected)

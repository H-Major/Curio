"""CX-01..05/08. Program choice stays local and is never sourced from a backup."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from codex_programs import discovery, paths, probe
from codex_programs.manager import Programs
from codex_programs.models import Paths
from db import ROOT, Fault

ORIGIN = "http://127.0.0.1:8000"
BASE = "connection/codex"


def make_file(path: Path, content=b"native"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o700)
    return path


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """Mock platform discovery only. Use real file identities, settings and routing."""
    folder = tmp_path / "bin"
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "host"))
    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "legacy")
    monkeypatch.setattr(discovery, "EXPERIMENT", tmp_path / "experiment")
    monkeypatch.setattr(discovery, "cli_locations", lambda: [folder / paths.CLI])
    monkeypatch.setattr(discovery, "search_dirs", lambda: [folder])

    async def desktops():
        return []

    async def cli(path):
        if path.read_bytes().startswith(b"bad"):
            raise ValueError
        return "0.178.0"

    async def adapter(path):
        return "2.14.1", None

    monkeypatch.setattr(discovery, "desktops", desktops)
    monkeypatch.setattr(probe, "check_cli", cli)
    monkeypatch.setattr(probe, "check_adapter", adapter)
    return folder


def test_configuration_has_no_cli_install_or_callback_management():
    for platform, suffix in (("linux", "sh"), ("macos", "sh"), ("windows", "ps1")):
        folder = ROOT.parents[1] / "scripts" / platform
        setup = (folder / f"setup.{suffix}").read_text()
        dev = (folder / f"dev.{suffix}").read_text()
        assert "prepare_harnesses.py" in setup
        assert "@agentclientprotocol/codex-acp" not in setup
        for marker in (
            "@openai/codex",
            "opencode-ai",
            "ensure-codex-port",
            "codex --version",
        ):
            assert marker not in setup + dev


async def test_invalid_manual_keeps_old_pin_and_stale_candidate_never_switches(
    machine, tmp_path
):
    auto = make_file(machine / paths.CLI)
    manual = make_file(tmp_path / "已安装 的副本" / paths.CLI)
    service = Programs(tmp_path)
    await service.set_paths(Paths(codex_path=str(manual)))
    assert service.program.manual_path == str(manual)
    saved = service.settings.read_bytes()
    for bad in [
        "codex --version",
        "npx codex",
        "relative/path",
        str(tmp_path / "does not exist"),
        "bad\0name",
    ]:
        with pytest.raises(Fault) as error:
            await service.set_paths(Paths(codex_path=bad))
        assert error.value.status == 422 and service.settings.read_bytes() == saved
    manual.write_bytes(b"new version")
    assert service.selection.cli and not service.selection.cli.valid("cli")
    restarted = Programs(tmp_path)
    await restarted.check()
    assert not restarted.selection.cli and restarted.program.status == "changed"
    assert restarted.program.manual_path == str(manual)
    assert not restarted.state().installable and restarted.needed("cli") == []
    [first] = restarted.state().candidates
    assert first.path == str(auto.resolve()) and first.version == "0.178.0"
    auto.write_bytes(b"changed before clicking")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        await restarted.select(first.candidate_id)
    assert restarted.settings.read_bytes() == saved
    [second] = restarted.state().candidates
    assert first.candidate_id != second.candidate_id
    await restarted.select(second.candidate_id)
    assert restarted.program.manual_path == str(auto)
    assert not restarted.candidates
    await restarted.set_paths(Paths(codex_path=""))
    assert restarted.program.source == "path" and not restarted.program.manual_path
    assert str(auto) not in restarted.settings.read_text()


async def test_discovery_checks_identity_once_per_file_and_excludes_broken_candidates(
    machine, tmp_path, monkeypatch
):
    path = make_file(machine / paths.CLI, b"bad")
    valid = make_file(tmp_path / "other" / paths.CLI)
    checked = []

    async def cli(binary):
        checked.append(binary)
        if binary == path.resolve():
            raise TimeoutError
        return "1.0.0"

    monkeypatch.setattr(probe, "check_cli", cli)
    monkeypatch.setattr(discovery, "cli_locations", lambda: [path, path, valid])
    programs = Programs(tmp_path)
    await programs.check()
    assert checked == [path.resolve(), valid.resolve()]
    assert programs.program.status == "ready"
    assert programs.adapter.status == "missing" and not programs.needs_cli
    assert programs.needed("cli") == []
    assert [p.target for p in programs.needed("adapter")] == ["adapter"]
    assert not programs.settings.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="WSL path semantics")
async def test_wsl_rejects_interop_symlinks_scripts_and_pe_before_probe(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(paths, "WSL", True)
    monkeypatch.setenv("CODEX_HOME", "/mnt/c/Users/example/.codex")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "old")
    monkeypatch.setattr(discovery, "EXPERIMENT", tmp_path / "experiment")
    monkeypatch.setenv("PATH", os.pathsep.join(["/mnt/c/Windows", str(tmp_path), "."]))
    link = tmp_path / "codex"
    link.symlink_to("/mnt/c/codex.exe")
    nested = tmp_path / "again"
    nested.symlink_to(link)
    renamed = make_file(tmp_path / "renamed", b"MZ" + b"codex-cli" * 100)
    script = make_file(tmp_path / "script", b"#!/bin/sh\nexec /mnt/c/codex.exe")
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("foreign program executed")

    monkeypatch.setattr(probe, "run", forbidden)
    s = Programs(tmp_path)
    await s.check()
    assert s.needs_cli and not s.selection.valid()
    assert list(paths.search_dirs()) == [tmp_path]
    assert paths.host_codex_home() == tmp_path / ".codex"
    for candidate in (
        link,
        nested,
        Path("/mnt/d/cli/codex"),
        Path(r"C:\Codex\codex.exe"),
        renamed,
        script,
    ):
        for key in ("codex_path", "acp_adapter_path"):
            with pytest.raises(Fault) as rejected:
                await s.set_paths(Paths.model_validate({key: str(candidate)}))
            assert rejected.value.status == 422
    assert not calls


@pytest.mark.skipif(os.name == "nt", reason="POSIX npm shims")
async def test_npm_shim_resolves_native_entry_without_running_wrapper(
    tmp_path, machine
):
    module = tmp_path / "node_modules/@openai"
    script = make_file(module / "codex/bin/codex.js", b"#!/usr/bin/node\nthrow Error()")
    link = machine / "codex"
    machine.mkdir()
    link.symlink_to(script)
    path = make_file(
        module / f"codex-{paths.PACKAGE}/vendor" / paths.TRIPLE / "bin/codex"
    )
    found = await discovery.inspect(link, "cli", "path")
    assert found.command() == [str(path.resolve())]
    link.unlink()
    link.symlink_to(make_file(tmp_path / "other"))
    assert not found.valid("cli")


async def test_probe_waits_for_initialize_reply_before_ack_and_eof(tmp_path):
    # Fail if the probe sends the acknowledgement before receiving our result.
    script = """
import json, os, sys
assert os.environ['CODEX_HOME'] == os.getcwd()
assert os.environ['PATH'] == os.path.join(os.getcwd(), "no-external-programs")
assert os.environ['GIT_ALLOW_PROTOCOL'] == ""
assert 'OPENAI_API_KEY' not in os.environ
assert json.loads(sys.stdin.readline())['method'] == 'initialize'
print(json.dumps({'method': 'event'}), flush=True)
print(json.dumps({'id': 1, 'result': {'userAgent': 'test'}}), flush=True)
assert json.loads(sys.stdin.readline())['method'] == 'initialized'
assert sys.stdin.read() == ''
"""
    output = await probe.run(
        sys.executable,
        "-I",
        "-c",
        script,
        cwd=tmp_path,
        payload=b'{"id":1,"method":"initialize"}\n',
        initialize=True,
    )
    assert json.loads(output.splitlines()[1])["result"]["userAgent"] == "test"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
async def test_probe_releases_child_resources_after_parent_exit(tmp_path):
    import fcntl

    # A detached background command may keep a service descriptor open even
    # after the probe itself exits. Model that lifetime with a file lock.
    script = """
import fcntl, subprocess, sys
lock = open("probe.lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)
subprocess.Popen(
    [sys.executable, "-I", "-c", "import time; time.sleep(3)"],
    pass_fds=(lock.fileno(),), stdin=-3, stdout=-3, stderr=-3,
)
"""
    await probe.run(sys.executable, "-I", "-c", script, cwd=tmp_path)
    with (tmp_path / "probe.lock").open() as lock:
        async with asyncio.timeout(1):
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    await asyncio.sleep(0.01)


async def test_local_app_desktop_and_legacy_priority(machine, tmp_path, monkeypatch):
    program = Programs(tmp_path)
    outside = make_file(machine / paths.CLI)
    program.prefs.cli_release = "a" * 32
    app = make_file(
        discovery.release_entry(program.root, "cli", program.prefs.cli_release)
    )
    folder = tmp_path / "Desktop"
    desktop = make_file(next(discovery.desktop_entries(folder)))
    legacy = discovery.LEGACY / "@openai/codex/bin/codex.js"
    make_file(legacy)
    make_file(
        discovery.LEGACY
        / "@openai"
        / ("codex-" + paths.PACKAGE)
        / "vendor"
        / paths.TRIPLE
        / "bin"
        / paths.CLI
    )
    desktop_checks = []

    async def folders():
        return [folder]

    async def verify(path):
        desktop_checks.append(path)

    monkeypatch.setattr(discovery, "desktops", folders)
    monkeypatch.setattr(discovery, "verify_desktop", verify)
    for source, entry in (
        ("path", outside),
        ("app", app),
        ("desktop", desktop),
        ("legacy", legacy),
    ):
        await program.check()
        assert program.program.source == source
        assert not program.needs_cli and not program.state().installable
        if source == "desktop":
            assert desktop_checks == [desktop.resolve()]
            await program.set_paths(Paths(codex_path=str(folder)))
            assert program.program.manual_path == str(folder)
            assert program.program.path == str(desktop.resolve())
            await program.set_paths(Paths(codex_path=""))
        entry.unlink()
    await program.check()
    assert program.needs_cli


async def test_confirmation_rechecks_pin_and_keeps_selection_consistent(
    machine, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from codex_programs.models import Select
    from codex_programs.routes import Connection

    make_file(machine / paths.CLI)
    manual = make_file(tmp_path / "pin" / paths.CLI)
    service = Programs(tmp_path)
    await service.set_paths(Paths(codex_path=str(manual)))
    original = probe.check_cli

    async def unavailable(path):
        if path == manual.resolve():
            raise PermissionError
        return await original(path)

    monkeypatch.setattr(probe, "check_cli", unavailable)
    await service.check()
    assert not service.selection.cli
    [candidate] = service.state().candidates
    jobs = SimpleNamespace(
        stopping=False,
        gate=asyncio.Lock(),
        busy=lambda h: False,
        provider=SimpleNamespace(selection=service.selection),
    )

    async def sync_selection():
        assert jobs.gate.locked()
        jobs.provider.selection = service.selection

    page = Connection(service, jobs, SimpleNamespace(state="idle"), sync_selection)
    monkeypatch.setattr(probe, "check_cli", original)
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        await page.change(Select(candidate_id=candidate.candidate_id))
    assert jobs.provider.selection == service.selection
    assert service.selection.cli and service.selection.cli.entry == manual

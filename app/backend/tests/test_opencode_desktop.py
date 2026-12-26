"""OC-02. Desktop program selection is independent of provider configuration."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from codex_programs import paths
from db import Fault
from opencode import desktop, provider, runtime
from sandbox import policy
from sandbox.models import Component


def executable(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    magic = {"win32": b"MZ00", "darwin": b"\xcf\xfa\xed\xfe"}.get(
        sys.platform, b"\x7fELF"
    )
    path.write_bytes(magic + b"synthetic")
    path.chmod(0o700)
    return path


@pytest.fixture
def machine(tmp_path, monkeypatch):
    folder = tmp_path / "带空格的 安装目录" / "OpenCode.app"
    folder.mkdir(parents=True)
    binary = executable(desktop.resolve(folder))
    cli = tmp_path / "bin" / runtime.EXE
    monkeypatch.setattr(runtime, "cli_entries", lambda root: [cli])
    monkeypatch.setattr(desktop, "roots", lambda: [folder])
    machine = SimpleNamespace(
        folder=folder,
        binary=binary,
        cli=cli,
        verify=AsyncMock(),
        version=AsyncMock(return_value="2.5.1"),
        protocol=AsyncMock(),
    )
    monkeypatch.setattr(desktop, "verify", machine.verify)
    monkeypatch.setattr(runtime.Runtime, "version", machine.version)
    monkeypatch.setattr(provider, "check_protocol", machine.protocol)
    monkeypatch.setattr(policy, "host_platform", lambda: "linux")
    monkeypatch.setattr(
        policy, "inspect_host", lambda *_: Component(name="Bubblewrap", status="ready")
    )
    return machine


async def test_skip_incompatible_and_duplicate_cli_before_offering_desktop(
    tmp_path, machine, monkeypatch
):
    first = executable(machine.cli)
    second = executable(tmp_path / "bin2" / runtime.EXE)
    monkeypatch.setattr(runtime, "cli_entries", lambda root: [first, first, second])
    machine.version.side_effect = [Fault("OPENCODE_VERSION"), "2.6.0"]
    oc = provider.OpenCodeAcpProvider(tmp_path)
    await oc.check_program()
    assert oc.binary == second and oc.version == "2.6.0"
    assert not oc.desktop_candidate and not oc.program_error
    machine.verify.assert_not_awaited()
    machine.version.side_effect = [
        Fault("OPENCODE_VERSION"),
        Fault("OPENCODE_VERSION"),
        "2.5.1",
    ]
    await oc.check_program()
    assert oc.version is None and oc.desktop_candidate
    assert oc.desktop_candidate.version == "2.5.1"


async def test_background_recheck_of_updated_desktop_pauses_before_reuse(
    tmp_path, machine
):
    oc = provider.OpenCodeAcpProvider(tmp_path)
    oc.enabled = True
    oc.path = str(machine.folder)
    await oc.detect(oc.path)
    machine.binary.write_bytes(machine.binary.read_bytes() + b"replacement")
    await oc.recheck_program()
    assert not oc.version and oc.program_error == "PROGRAM_CHANGED"
    assert oc.desktop_candidate and oc.desktop_candidate.path == str(machine.binary)
    machine.protocol.assert_awaited_once()
    assert oc.caps["connection_status"] == "disconnected"


@pytest.mark.parametrize(
    "platform,app,relative,gui",
    [
        ("linux", "/opt/OpenCode", "resources/opencode-cli", "ai.opencode"),
        (
            "darwin",
            "/Applications/OpenCode.app",
            "Contents/Resources/opencode-cli",
            "Contents/MacOS/OpenCode",
        ),
        (
            "win32",
            "Programs/ai.opencode.desktop",
            "opencode-cli.exe",
            "opencode-desktop.exe",
        ),
        (
            "win32",
            "Programs/ai.opencode.desktop",
            "resources/opencode-cli.exe",
            "OpenCode.exe",
        ),
    ],
)
def test_packaging_and_launcher_resolution(
    tmp_path, monkeypatch, platform, app, relative, gui
):
    monkeypatch.setattr(paths, "WSL", False)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    expected = tmp_path / app if platform == "win32" else Path(app)
    assert expected in desktop.roots()
    folder = tmp_path / expected.name
    binary = executable(folder / relative)
    launcher = executable(folder / gui)
    for entry in (folder, launcher, binary):
        assert runtime.locate(tmp_path, str(entry)) == binary
    binary.unlink()
    assert runtime.locate(tmp_path, str(launcher)) is None
    if binary.parent != folder:
        binary.parent.rmdir()
    assert runtime.locate(tmp_path, str(launcher)) is None
    assert (
        runtime.locate(tmp_path, str(executable(folder / "OpenCode.AppImage"))) is None
    )


@pytest.mark.skipif(os.name == "nt", reason="WSL file paths")
def test_wsl_never_follows_windows_or_out_of_tree_resources(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "WSL", True)
    monkeypatch.setattr(sys, "platform", "linux")
    for invalid in (
        "/mnt/c/Programs/OpenCode",
        "C:\\OpenCode.exe",
        "/mnt/c/bin/opencode",
    ):
        assert runtime.locate(tmp_path, invalid) is None
    folder = tmp_path / "OpenCode"
    (folder / "resources").mkdir(parents=True)
    other = executable(tmp_path / "other")
    (folder / "resources/opencode-cli").symlink_to(other)
    assert runtime.locate(tmp_path, str(folder)) is None
    link = tmp_path / "desktop"
    link.symlink_to("/mnt/c/Programs/OpenCode")
    assert runtime.locate(tmp_path, str(link)) is None

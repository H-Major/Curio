"""OC-02. Desktop program selection is independent of provider configuration."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_api import Browser
from test_opencode import REMOTE, ROOT

from codex_programs import paths
from db import Fault
from opencode import desktop, provider, runtime
from sandbox import policy
from sandbox.models import Component

PROGRAM = ROOT + "/program"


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


def test_cli_wins_and_explicit_folder_can_be_cleared(tmp_path, machine):
    folder, binary, cli = machine.folder, machine.binary, machine.cli
    executable(cli)
    with Browser(tmp_path) as ui:
        state = ui.post(ROOT + "/check", {}, 200)
        assert state["program_source"] == "path" and state["program_path"] == str(cli)
        assert not state["path"] and not state["desktop_candidate"]
        machine.verify.assert_not_awaited()
        assert not (tmp_path / "opencode-home/connections.json").exists()
        chosen = (
            ui.http.patch(PROGRAM, json={"path": str(folder)}).raise_for_status().json()
        )
        assert chosen["program_source"] == "desktop" and chosen["program_path"] == str(
            binary
        )
        assert chosen["path"] == str(folder)
        assert (
            ui.http.patch(PROGRAM, json={"path": "opencode --version"}).status_code
            == 422
        )
        assert (
            ui.http.patch(PROGRAM, json={"path": str(tmp_path / "missing")}).status_code
            == 503
        )
        assert ui.get(ROOT)["program_path"] == str(binary)
        auto = ui.http.patch(PROGRAM, json={"path": ""}).raise_for_status().json()
        assert not auto["path"] and auto["program_path"] == str(cli)
        assert auto["program_source"] == "path"


def test_restore_forgets_custom_desktop_even_if_no_cli_exists(
    tmp_path, machine, monkeypatch
):
    monkeypatch.setattr(desktop, "roots", list)
    with Browser(tmp_path) as ui:
        ui.http.patch(
            PROGRAM, json={"path": str(machine.folder), "enabled": True}
        ).raise_for_status()
        oc = ui.app.state.jobs.resolve("opencode")
        assert oc.target.binary == machine.binary
        machine.verify.reset_mock()
        auto = ui.http.patch(PROGRAM, json={"path": ""}).raise_for_status().json()
        assert not auto["path"] and not auto["program_path"]
        assert auto["error"] == "OPENCODE_MISSING" and not auto["desktop_candidate"]
        assert oc.target.binary is None and oc.target.program_id is None
        assert not oc.desktop_identity
        machine.verify.assert_not_awaited()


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


def test_opt_in_survives_restart_and_is_external_and_local_only(tmp_path, machine):
    binary = machine.binary
    manifest = tmp_path / "opencode-home/connections.json"
    with Browser(tmp_path) as ui:
        assert not ui.get(ROOT)["desktop_candidate"]
        state = ui.post(ROOT + "/check", {}, 200)
        choice = state["desktop_candidate"]
        assert choice["path"] == str(binary) and choice["version"] == "2.5.1"
        assert (
            not manifest.exists() and not state["version"] and not state["installing"]
        )
        machine.protocol.assert_not_awaited()
        remote = ui.http.get(ROOT, headers=REMOTE).json()
        assert not remote["desktop_candidate"] and not remote["platform"]
        body = {"candidate_id": choice["candidate_id"]}
        assert ui.http.patch(PROGRAM, json=body, headers=REMOTE).status_code == 403
        assert (
            ui.http.patch(
                PROGRAM, json=body, headers={"origin": "https://invalid.test"}
            ).status_code
            == 403
        )
        assert (
            ui.http.patch(PROGRAM, json=body | {"path": str(binary)}).status_code == 422
        )
        assert (
            ui.http.patch(PROGRAM, json={"candidate_id": "0" * 64}).status_code == 409
        )
        assert ui.http.post(ROOT + "/connect", json={"kind": "free"}).status_code == 503
        assert not manifest.exists()
        state = ui.http.patch(PROGRAM, json=body).raise_for_status().json()
        assert state["program_source"] == "desktop" and state["program_path"] == str(
            binary
        )
        assert not state["enabled"] and state["connections"] == []
        assert not state["desktop_candidate"] and not state["install_version"]
        assert choice["candidate_id"] not in manifest.read_text(encoding="utf-8")
        machine.protocol.assert_awaited_once()
        assert ui.http.patch(PROGRAM, json=body).status_code == 409
        version = ui.get(ROOT + "/versions")
        assert version["current"]["opencode"] == {
            "source": "desktop",
            "version": "2.5.1",
            "managed": False,
            "revoked": None,
        }
        assert not version["update"] and not version["rollback"]
        remote = ui.http.get(ROOT, headers=REMOTE).json()
        assert not remote["program_source"] and not remote["program_path"]
        assert not remote["version"] and not remote["path"]
        assert str(binary) not in json.dumps(remote)
        ui.http.patch(PROGRAM, json={"enabled": True}).raise_for_status()
    with Browser(tmp_path) as ui:
        state = ui.get(ROOT)
        assert state["enabled"] and state["program_source"] == "desktop"
        assert state["program_path"] == str(binary)
        auto = ui.http.patch(PROGRAM, json={"path": ""}).raise_for_status().json()
        assert not auto["version"] and not auto["path"] and auto["desktop_candidate"]
        assert not json.loads(manifest.read_bytes())["desktop_identity"]
    assert not (tmp_path / "opencode-home/releases").exists()


def test_replaced_candidate_or_pin_requires_fresh_confirmation(tmp_path, machine):
    binary, cli = machine.binary, machine.cli
    with Browser(tmp_path) as ui:
        choice = ui.post(ROOT + "/check", {}, 200)["desktop_candidate"]
        binary.write_bytes(binary.read_bytes() + b"new build")
        stale = ui.http.patch(PROGRAM, json={"candidate_id": choice["candidate_id"]})
        assert stale.status_code == 409 and stale.json()["code"] == "PROGRAM_CHANGED"
        machine.protocol.assert_not_awaited()
        again = ui.post(ROOT + "/check", {}, 200)["desktop_candidate"]
        assert choice["candidate_id"] != again["candidate_id"]
        ui.http.patch(
            PROGRAM, json={"candidate_id": again["candidate_id"], "enabled": True}
        ).raise_for_status()
    executable(cli)
    binary.write_bytes(binary.read_bytes() + b"updated again")
    machine.protocol.reset_mock()
    with Browser(tmp_path) as ui:
        state = ui.get(ROOT)
        assert state["error"] == "PROGRAM_CHANGED" and not state["version"]
        assert state["desktop_candidate"]["path"] == str(binary)
        assert state["path"] == str(binary)
        machine.protocol.assert_not_awaited()
        binary.unlink()
        state = ui.post(ROOT + "/check", {}, 200)
        assert state["error"] == "OPENCODE_MISSING" and not state["desktop_candidate"]
        assert state["path"] == str(binary)
        assert ui.http.patch(PROGRAM, json={"path": ""}).json()["program_path"] == str(
            cli
        )


def test_bad_desktop_does_not_replace_an_active_program(tmp_path, machine, monkeypatch):
    folder, binary, cli = machine.folder, machine.binary, machine.cli
    executable(cli)
    with Browser(tmp_path) as ui:
        ui.post(ROOT + "/check", {}, 200)
        oc = ui.app.state.jobs.resolve("opencode")
        assert oc.target.binary == cli
        machine.protocol.side_effect = Fault("OPENCODE_ISOLATION", 503)
        failure = ui.http.patch(PROGRAM, json={"path": str(folder)})
        assert (
            failure.status_code == 503
            and failure.json()["code"] == "OPENCODE_ISOLATION"
        )
        assert oc.target.binary == cli and ui.get(ROOT)["program_source"] == "path"
        machine.protocol.side_effect = None
        monkeypatch.setattr(
            provider, "write_private", lambda *_: (_ for _ in ()).throw(OSError())
        )
        assert ui.http.patch(PROGRAM, json={"path": str(binary)}).status_code == 503
        assert oc.target.binary == cli and not oc.desktop_identity
        assert ui.get(ROOT)["program_source"] == "path"


def test_bad_signature_or_denied_version_never_reaches_profile(tmp_path, machine):
    folder, binary = machine.folder, machine.binary
    with Browser(tmp_path) as ui:
        machine.verify.side_effect = ValueError("signature")
        state = ui.post(ROOT + "/check", {}, 200)
        assert state["error"] == "OPENCODE_VERSION" and not state["desktop_candidate"]
        machine.version.assert_not_awaited()
        machine.verify.side_effect = None
        candidate = ui.post(ROOT + "/check", {}, 200)["desktop_candidate"]
        oc = ui.app.state.jobs.resolve("opencode")
        oc.catalog.denied["opencode", "2.5.1"] = "unavailable"
        assert not ui.get(ROOT)["desktop_candidate"]
        for body in (
            {"candidate_id": candidate["candidate_id"]},
            {"path": str(folder)},
        ):
            failure = ui.http.patch(PROGRAM, json=body)
            assert (
                failure.status_code == 422
                and failure.json()["code"] == "VERSION_REVOKED"
            )
        assert not ui.post(ROOT + "/check", {}, 200)["desktop_candidate"]
        machine.protocol.assert_not_awaited()
        binary.write_text("#!/bin/sh\nexit 0")
        assert not runtime.locate(tmp_path, str(folder))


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

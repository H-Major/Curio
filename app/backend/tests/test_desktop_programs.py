"""Credential-free account program discovery and capture using local desktop fixtures."""

import asyncio
import hashlib
import json
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_account_programs import native, program_site

from account_programs import automatic, inventory, selection
from account_programs.models import Selection
from codex_programs import discovery, paths
from db import Fault
from dsh_cli import programs
from opencode import desktop

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop layouts")


def test_discovery_is_lazy_and_manual_selections_stay_pinned(tmp_path, monkeypatch):
    instance = tmp_path / "state"
    cli = native(tmp_path, "bin/codex")
    sidecar = native(tmp_path, "Codex/resources/codex")
    scans = []

    async def roots():
        scans.append(1)
        return [sidecar.parents[1], sidecar.parents[1]]

    monkeypatch.setattr(discovery, "desktops", roots)
    link = tmp_path / "codex"
    link.symlink_to(sidecar)
    monkeypatch.setattr(discovery, "cli_locations", lambda: [link, cli])
    monkeypatch.setattr(paths, "search_dirs", list)
    service = SimpleNamespace(instance=instance, catalog={"codex": None})
    state = Selection()
    first = next(automatic.candidates(service, "codex", state))
    assert first[1] == cli and not scans
    rows = inventory.discover("codex", instance, None, "test")
    assert [r.path for r in rows if r.component == "cli"] == [str(cli), str(sidecar)]
    base = instance / "programs" / "codex"
    base.mkdir(parents=True)
    selection.capture(state, base, instance, cli, "cli", None, True)
    cli.unlink()
    assert not list(automatic.candidates(service, "codex", state))
    state.automatic_primary = True
    assert next(automatic.candidates(service, "codex", state))[1] == sidecar


def test_desktop_move_requires_automatic_selection_and_identical_files(
    tmp_path, monkeypatch
):
    from harness_plugins.codex import releases

    instance = tmp_path / "state"
    root = instance / "programs/codex"
    root.mkdir(parents=True)
    old = native(tmp_path, "first/Codex/resources/codex")
    moved = native(tmp_path, "second/Codex/resources/codex")
    state = Selection()
    selection.capture(state, root, instance, old, "cli", None, True)
    old.unlink()
    monkeypatch.setattr(discovery, "store_package", lambda path: path.parents[1])
    monkeypatch.setattr(releases, "desktop_locations", lambda: [moved.parents[1]])
    inventory.locate_primary(state, "cli", instance)
    assert state.pins["cli"].location == str(old)

    state.automatic_primary = True
    moved.chmod(0o700)
    with moved.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        inventory.locate_primary(state, "cli", instance)
    assert state.pins["cli"].location == str(old)


def test_unusable_desktop_does_not_hide_next_one(tmp_path, monkeypatch):
    old = native(tmp_path, "old/resources/opencode-cli")
    current = native(tmp_path, "new/opencode-cli")
    current.chmod(0o700)
    with current.open("ab") as stream:
        stream.write(b"OPENCODE_DB OPENCODE_PASSWORD")
    bad = tmp_path / "link"
    bad.mkdir()
    (bad / "opencode-cli").symlink_to(current)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(paths, "search_dirs", list)
    monkeypatch.setattr(desktop, "roots", lambda: [old.parents[1], bad, current.parent])
    rows = inventory.discover("opencode", tmp_path / "instance", None, "test")
    assert [r.path for r in rows] == [str(current)]


def desktop_app(root, extra=None):
    native(root, "deepseek-harness")
    folder = root / "resources"
    wrapper = folder / "runtime/cli/bin/dsh"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text("ELECTRON_RUN_AS_NODE=1 dsh-desktop-host/lib/cli.js")
    manifest = {
        "schemaVersion": 1,
        "platform": sys.platform,
        "arch": paths.ARCH,
        "release": {"version": "0.3.0-rc.4"},
        "files": [],
    }
    prefix = "node_modules/@deepseek-ai/"
    data = {
        prefix + "dsh/package.json": json.dumps(
            {
                "name": "@deepseek-ai/dsh",
                "version": "0.3.0-rc.4",
                "bin": {"dsh": "lib/bin.js"},
            }
        ).encode(),
        prefix + "dsh/lib/bin.js": b"cli",
        prefix + "dsh-acp-app/cordis.patch.yml": b"acp",
        prefix + "dsh-base/cordis.patch.yml": b"base",
        prefix + "dsh-desktop-host/lib/cli.js": b"not CLI",
        "node_modules/example/unpacked.js": b"dependency",
    }
    if extra:
        data.update(extra)
    tree = {"files": {}}
    body = bytearray()

    def add(name, content):
        current = tree
        for part in name.split("/"):
            current = current.setdefault("files", {}).setdefault(part, {})
        current["size"] = len(content)
        if name.endswith("unpacked.js"):
            other = folder / "app.asar.unpacked/dsh" / name
            other.parent.mkdir(parents=True)
            other.write_bytes(content)
            current["unpacked"] = True
        else:
            current["offset"] = str(len(body))
            body.extend(content)

    for name, content in data.items():
        add(name, content)
        manifest["files"].append(
            {
                "path": name,
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    add("desktop-runtime.json", json.dumps(manifest).encode())
    header = json.dumps({"files": {"dsh": tree}}).encode()
    size = (len(header) + 3) & ~3
    archive = folder / "app.asar"
    archive.write_bytes(
        struct.pack("<4I", 4, size + 8, size + 4, len(header))
        + header.ljust(size, b"\0")
        + body
    )
    return archive, wrapper


def test_desktop_capture_uses_private_npm_tree(tmp_path, monkeypatch):
    with program_site(tmp_path, monkeypatch) as site:
        check_capture(tmp_path, site, monkeypatch)


def check_capture(tmp_path, site, monkeypatch):
    send, service, _, _ = site
    app = tmp_path / "DeepSeek Harness"
    archive, wrapper = desktop_app(app)
    node = native(tmp_path, "node")
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    monkeypatch.setattr(paths, "search_dirs", lambda: [wrapper.parent])
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(programs, "desktop_roots", lambda: [app])
    candidates = send("POST", "/admin/harnesses/dsh/program/check")["candidates"]
    assert len(candidates) == 1 and candidates[0]["path"] == str(archive)
    assert candidates[0]["desktop"]
    send(
        "PATCH",
        "/connection/dsh/program",
        {"candidate_id": candidates[0]["candidate_id"]},
        v2=True,
    )
    program = service.get("dsh")
    assert program and program.node != node and program.script.read_bytes() == b"cli"
    (tree,) = program.dependencies
    assert not (tree / "node_modules/@deepseek-ai/dsh-desktop-host").exists()
    assert not tree.is_relative_to(app)
    dep = Path("node_modules/example/unpacked.js")
    assert (tree / dep).read_bytes() == b"dependency"
    (archive.parent / "app.asar.unpacked/dsh" / dep).write_bytes(b"unexpected")
    assert asyncio.run(service.verify("dsh")) is None


@pytest.mark.parametrize(
    "bad",
    [
        "../outside.js",
        "node_modules/../../outside.js",
        "node_modules/pkg/auth.json",
        "node_modules/link:stream.js",
    ],
)
def test_desktop_rejects_untrusted_manifest(tmp_path, bad):
    root = tmp_path / "app"
    desktop_app(root, {bad: b"not a package"})
    with pytest.raises((Fault, ValueError)):
        inventory.resolve(root, "dsh", tmp_path / "instance", None)


def test_electron_payload_is_an_independent_windows_combination(tmp_path, monkeypatch):
    from account_programs import Program, dsh_electron, execution, local_copy
    from isolation import process

    monkeypatch.setattr(
        paths, "WSL", False
    )  # Local ELF with the fixture Windows basename.
    exe = native(tmp_path, "source/dsh.exe")
    deps = dsh_electron.dependencies(exe)
    for dep in deps:
        dep.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        dep.write_bytes(dep.name.encode())
        dep.chmod(0o400)
    program = Program(
        "dsh",
        exe,
        dependencies=deps,
        electron=True,
        version="0.3.0-rc.4",
        artifact_digest=dsh_electron.digest(exe, snapshot=True),
    )
    assert execution.combo(program, "linux") is None
    data = local_copy.description(program, "windows")
    assert execution.Combo.model_validate(data["combo"]).layout == "electron"
    folder = tmp_path / "runner"
    destinations = local_copy.paths(folder, data)
    for role, name, path in local_copy.entries(program):
        assert not name
        inventory.copied(path, destinations[role], role == "cli")
    restored = local_copy.restore(folder, data, "windows")
    image = process.image(restored)
    image.validate()
    assert image.env["ELECTRON_RUN_AS_NODE"] == "1"
    assert image.command[-1].endswith(dsh_electron.SCRIPT)
    assert all(p.is_relative_to(folder) for p in image.mounts.values())
    assert set(image.mounts.values()) == {restored.executable, *restored.dependencies}
    extra = restored.executable.with_name("another.dll")
    extra.touch()
    with pytest.raises(Fault):
        local_copy.restore(folder, data, "windows")
    extra.unlink()
    dep = restored.dependencies[-1]
    dep.chmod(0o600)
    dep.write_bytes(b"changed")
    dep.chmod(0o400)
    with pytest.raises(Fault):
        local_copy.restore(folder, data, "windows")

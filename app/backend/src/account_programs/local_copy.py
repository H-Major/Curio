"""Transfer only selected execution files to the independent runner over its private channel."""

import asyncio
import os
from pathlib import Path

from codex_programs import discovery
from db import require
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation.platforms.catalog import runtime

from . import codex_bundle, dsh_electron, helpers, inventory
from .execution import Combo, combo
from .models import Program

MISMATCH = "PROGRAM_CHANGED"


def description(program, machine):
    data = {
        "combo": combo(program, machine),
        "wheel": program.wheel_package.model_dump() if program.wheel_package else None,
        "javascript": bool(program.acp and program.acp.suffix == ".js"),
    }
    if discovery.bundled_cli(program.executable):
        data["codex_bundle"] = True
    return data


def paths(folder, data):
    spec = BUILTINS.require(data["combo"]["harness_id"])
    layout = data["combo"]["layout"]
    name = spec.program.binary_name or spec.id
    if os.name == "nt" and not name.lower().endswith(".exe"):
        name += ".exe"
    files = {"cli": folder / name}
    if data.get("codex_bundle"):
        entry = folder / discovery.MACOS_CLI
        require(
            discovery.bundled_cli(entry)
            and spec.id == "codex"
            and data["combo"]["machine"] == "macos-arm64"
            and layout == "npm_pair",
            MISMATCH,
        )
        files = codex_bundle.members(entry)
    if layout == "electron":
        return dict(dsh_electron.members(folder / "desktop/dsh.exe"))
    if layout == "desktop_sdk":
        files["cli"] = folder / spec.id
    if layout == "npm_tree":
        files["cli"] = folder / "node_modules/@deepseek-ai/dsh"
    if layout in ("npm_tree", "npm_pair", "desktop_sdk"):
        node = runtime(data["combo"]["machine"])
        require(node is not None, MISMATCH)
        assert node
        files["runtime"] = folder / node.filename
    if layout == "npm_pair":
        files["adapter"] = folder / ("index.js" if data["javascript"] else "codex-acp")
    if layout == "wheel":
        for part in data["combo"]["components"]:
            if part["role"] == "helper":
                files[part["name"]] = folder / part["name"]
    return files


def entries(program):
    if discovery.bundled_cli(program.executable):
        for role, path in codex_bundle.members(program.executable).items():
            yield role, "", path
    elif program.electron:
        require(dsh_electron.valid(program), MISMATCH)
        for role, path in dsh_electron.members(program.executable):
            yield role, "", path
    elif program.script:
        (tree,) = program.dependencies
        sdk = BUILTINS.require(program.harness_id).program.sdk
        if sdk:
            members = []
            sdk(tree, snapshot=True, members=members)
            for name in members:
                yield "cli", name.as_posix(), tree / name
            yield "runtime", "", program.node
            return
        for name, _ in inventory.npm_files(tree, snapshot=True):
            yield "cli", name.as_posix(), tree / name
    else:
        yield "cli", "", program.executable
        for helper in program.dependencies:
            yield helper.name, "", helper
    if program.node:
        yield "runtime", "", program.node
    if program.acp:
        yield "adapter", "", program.acp


async def upload(writer, program):
    await upload_files(writer, await asyncio.to_thread(lambda: list(entries(program))))


async def upload_files(writer, files):
    loop = asyncio.get_running_loop()
    for role, name, path in files:
        info = inventory.regular(path)
        stamp = inventory.stamp(info)
        with inventory.read_file(path, stamp) as stream:
            await helpers.send(
                writer, {"role": role, "name": name, "size": info.st_size}
            )
            if info.st_size:
                written = await loop.sendfile(
                    writer.transport, stream, count=info.st_size
                )
                require(written == info.st_size, MISMATCH)
            require(inventory.stamp(os.fstat(stream.fileno())) == stamp, MISMATCH)
    await helpers.send(writer, {})


async def receive(reader, folder, data):
    await receive_files(
        reader,
        paths(folder, data),
        data["combo"]["layout"] in ("npm_tree", "desktop_sdk"),
    )


async def receive_files(reader, files, npm_tree=False):
    remaining = 3 * inventory.MAX_BYTES
    for _ in range(65540):
        part = await helpers.receive(reader)
        if part == {}:
            return
        role, name, size = part["role"], part["name"], part["size"]
        target = files[role]
        tree = role == "cli" and npm_tree
        require(
            type(size) is int
            and 0 <= size <= min(remaining, inventory.MAX_BYTES)
            and isinstance(name, str)
            and tree == bool(name),
            MISMATCH,
        )
        remaining -= size
        if tree:
            relative = Path(name)
            require(
                not relative.is_absolute()
                and ".." not in relative.parts
                and len(relative.parts) < 48,
                MISMATCH,
            )
            target = target / relative
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with target.open("xb") as dest:
            while size:
                chunk = await reader.readexactly(min(size, 1024**2))
                dest.write(chunk)
                size -= len(chunk)
        metadata = "signature" in files and role in codex_bundle.METADATA_ROLES
        target.chmod(0o400 if tree or metadata or target.suffix == ".js" else 0o500)
    raise ValueError("too many files")


def restore(folder, data, machine):
    """Rebuild the identity from the receiver's own files before every probe."""
    target = Combo.model_validate(data["combo"])
    files = paths(folder, data)
    entry = files["cli"]
    node = files.get("runtime")
    adapter = files.get("adapter")
    spec = BUILTINS.require(target.harness_id)
    tree = target.layout in ("npm_tree", "desktop_sdk")
    wheel = md.Package.model_validate(data["wheel"]) if data["wheel"] else None
    require(bool(wheel) == (target.layout == "wheel"), MISMATCH)
    deps = ()
    electron = target.layout == "electron"
    if electron:
        deps = dsh_electron.dependencies(entry)
    if wheel:
        require(wheel.wheel is not None, MISMATCH)
        assert wheel.wheel
        deps = tuple(entry.parent / name for name in wheel.wheel.helpers)
        require(
            all(
                inventory.digest(path, snapshot=True) == wheel.wheel.helpers[path.name]
                for path in deps
            ),
            MISMATCH,
        )
    if electron:
        digest = dsh_electron.digest(entry, snapshot=True)
    elif spec.program.sdk:
        digest = spec.program.sdk(entry, snapshot=True)[1]
    else:
        digest = inventory.digest(entry, tree, snapshot=True)
    p = Program(
        target.harness_id,
        node if tree and node else entry,
        version=target.cli_version,
        fingerprint=md.digest(data["combo"]),
        source="managed" if wheel else "host",
        acp=adapter,
        node=node,
        script=entry / spec.program.script_entry if tree else None,
        acp_version=next(
            (c.version for c in target.components if c.role == "adapter"), None
        ),
        dependencies=(entry,) if tree else deps,
        electron=electron,
        artifact_digest=digest,
        runtime_digest=inventory.digest(node, snapshot=True) if node else None,
        adapter_digest=inventory.digest(adapter, snapshot=True) if adapter else None,
        wheel_package=wheel,
    )
    require(combo(p, machine) == data["combo"], MISMATCH)
    if discovery.bundled_cli(entry):
        inventory.verify_desktop("cli", entry)
    return p

"""Validate the dsh ASAR index without invoking the desktop launcher.

Windows keeps a fixed Electron payload. On Unix, project the bundled ordinary
CLI into the same approved npm tree as a standalone installation.
"""

import asyncio
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

from codex_programs import paths, probe
from db import require
from harness_plugins import versions
from harness_versions import metadata as md
from windows_files import component

from . import npm_payload
from .host_files import INVALID, MAX_BYTES, checked_parent, read_file, regular, stamp

CLI = "node_modules/@deepseek-ai/dsh/"
WRAPPER = "dsh.cmd" if os.name == "nt" else "dsh"
MAX_INDEX = 16 * 1024**2


def archive(path):
    return path.name == "app.asar" and path.parent.name.lower() == "resources"


def recognized(path):
    return (
        archive(path)
        or path.parts[-4:] == ("runtime", "cli", "bin", WRAPPER)
        or path.name in ("DeepSeek Harness", "DeepSeek Harness.exe", "deepseek-harness")
        or (
            path.is_dir() and path.parts[-3:] != ("node_modules", "@deepseek-ai", "dsh")
        )
    )


def source(entry: Path) -> Path:
    if archive(entry):
        return entry
    if entry.is_dir():
        resources = entry / (
            "Contents/Resources" if sys.platform == "darwin" else "resources"
        )
    elif entry.name == WRAPPER:
        resources = entry.parents[3]
    else:
        resources = entry.parent / "resources"
    path = resources / "app.asar"
    require(archive(path) and paths.local_path(path) == path, INVALID, 422)
    return path


def installation(path):
    from dsh_cli import programs

    root = path.parents[2 if sys.platform == "darwin" else 1]
    files = programs.desktop_files(root)
    require(files[1] == path, INVALID, 422)
    for file in files:
        regular(file)
        checked_parent(file.parent, managed=False)
    probe.native(files[0])
    return root, files[0]


def verify(path):
    from dsh_cli.programs import desktop_signature

    if sys.platform in ("win32", "darwin"):
        asyncio.run(desktop_signature(*installation(path)))


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), INVALID, 422)
    return obj


def _index(stream, length):
    # Electron ASAR contains two Chromium pickles followed by raw file data.
    prefix, size, payload, count = struct.unpack("<4I", stream.read(16))
    require(
        prefix == 4
        and size == payload + 4
        and payload == 4 + ((count + 3) & ~3)
        and 0 < count <= MAX_INDEX
        and 8 + size <= length,
        INVALID,
        422,
    )
    header = json.loads(stream.read(count).decode(), object_pairs_hook=_unique)
    return header["files"]["dsh"]["files"], 8 + size


def _content(stream, archive, start, length, files, name, size):
    item = {"files": files}
    for part in name.split("/"):
        item = item["files"][part]
        require("link" not in item, INVALID, 422)
    require(
        type(size) is int and 0 <= size <= 64 * 1024**2 and item["size"] == size,
        INVALID,
        422,
    )
    if item.get("unpacked") is True:
        external = archive.with_name("app.asar.unpacked") / "dsh" / name
        require(
            paths.local_path(external) == external and "offset" not in item,
            INVALID,
            422,
        )
        checked_parent(external.parent, managed=False)
        info = regular(external)
        require(info.st_size == size, INVALID, 422)
        with read_file(external, stamp(info)) as part:
            data = part.read(size + 1)
            require(stamp(os.fstat(part.fileno())) == stamp(info), "PROGRAM_CHANGED")
    else:
        offset = int(item["offset"])
        require(0 <= offset <= length - start - size, INVALID, 422)
        stream.seek(start + offset)
        data = stream.read(size)
    require(len(data) == size, "PROGRAM_CHANGED")
    return data


def _relative(name):
    if name == "package.json":  # Desktop runtime manifest, not the CLI package.
        return None
    # Validate the original manifest string before joining any host paths.
    parts = name.split("/")
    require(
        1 < len(parts) < 48
        and parts[0] == "node_modules"
        and all(component(p) and p not in (".", "..") for p in parts),
        INVALID,
        422,
    )
    if name.startswith(CLI):
        name = name[len(CLI) :]
        if name != "package.json" and not name.startswith("lib/"):
            return None
    elif name.startswith(
        (
            "node_modules/@deepseek-ai/dsh-desktop-host/",
            "node_modules/@deepseek-ai/dsh-experimental-inspector/lib/devtools/",
        )
    ):
        return None
    if any(p.startswith(".") for p in parts) and name != npm_payload.MANIFEST:
        return None
    relative = Path(name)
    return relative if npm_payload.included(relative) else None


def _ordered(entries):
    # Match inventory.npm_files: files ascending, then child directories LIFO.
    children = {}
    for path, sha in entries.items():
        folder = path.parent
        children.setdefault(folder, {})[path.name] = sha
        while folder.parts:
            parent = children.setdefault(folder.parent, {})
            require(parent.setdefault(folder.name, None) is None, INVALID, 422)
            folder = folder.parent
    stack = [Path()]
    while stack:
        folder = stack.pop()
        for name, sha in sorted(children[folder].items()):
            if sha is None:
                stack.append(folder / name)
            else:
                yield (folder / name).as_posix(), sha


def _project(binary, path, stream, length, target):
    files, start = _index(stream, length)
    size = files["desktop-runtime.json"]["size"]
    require(0 < size <= MAX_INDEX, INVALID, 422)
    raw = _content(stream, path, start, length, files, "desktop-runtime.json", size)
    manifest = json.loads(raw.decode(), object_pairs_hook=_unique)
    version = manifest["release"]["version"]
    require(
        manifest["schemaVersion"] == 1
        and manifest["platform"] == sys.platform
        and manifest["arch"] == paths.ARCH
        and versions.valid(version)
        and isinstance(manifest["files"], list)
        and len(manifest["files"]) <= 65536,
        INVALID,
        422,
    )
    if sys.platform == "win32":
        from . import dsh_electron

        require(target is None, INVALID, 422)
        # Windows uses the signed Electron host. Check the actual CLI metadata
        # before accepting the complete installation digest.
        records = {r["path"]: r for r in manifest["files"]}
        require(len(records) == len(manifest["files"]), INVALID, 422)
        for name in ("package.json", *npm_payload.REQUIRED):
            key = name if name.startswith("node_modules/") else CLI + name
            record = records[key]
            data = _content(stream, path, start, length, files, key, record["bytes"])
            require(hashlib.sha256(data).hexdigest() == record["sha256"], INVALID, 422)
            if name == "package.json":
                package = md.strict_json(data)
                npm_payload.check_package(package)
                require(package["version"] == version, INVALID, 422)
        return dsh_electron.digest(binary, manifest=records), version

    entries = {}
    budget = MAX_BYTES
    for record in manifest["files"]:
        name = record["path"]
        relative = _relative(name)
        if relative is None:
            continue
        size = record["bytes"]
        require(
            type(size) is int and 0 <= size <= budget and relative not in entries,
            INVALID,
            422,
        )
        budget -= size
        data = _content(stream, path, start, length, files, name, size)
        sha = hashlib.sha256(data).hexdigest()
        require(sha == record["sha256"], INVALID, 422)
        if relative == Path("package.json"):
            package = md.strict_json(data)
            npm_payload.check_package(package)
            require(package["version"] == version, INVALID, 422)
        entries[relative] = sha
        if target is not None:
            dest = target / relative
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(data)
                out.flush()
                if os.name == "posix":
                    os.fchmod(out.fileno(), 0o400)
                os.fsync(out.fileno())
    require(
        all(Path(p) in entries for p in ("package.json", *npm_payload.REQUIRED)),
        INVALID,
        422,
    )
    return md.digest(list(_ordered(entries))), version


def project(path: Path, target: Path | None = None):
    try:
        _, binary = installation(path)
        info = regular(path)
        with read_file(path, stamp(info)) as stream:
            result = _project(binary, path, stream, info.st_size, target)
            require(
                stamp(os.fstat(stream.fileno())) == stamp(info) == stamp(regular(path)),
                "PROGRAM_CHANGED",
            )
            return result
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        struct.error,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("invalid desktop runtime") from exc

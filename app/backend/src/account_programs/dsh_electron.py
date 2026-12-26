"""Fixed Windows Desktop payload. Never run the GUI, shell wrapper or an arbitrary DLL."""

from pathlib import Path

from codex_programs import paths, probe
from db import require
from harness_versions import metadata as md
from private_files import is_link
from windows_files import io_path

from . import dsh_desktop, host_files
from .host_files import INVALID

ARCHIVE = "resources/app.asar"
MODULES = ARCHIVE + ".unpacked/dsh/node_modules/"
SCRIPT = ARCHIVE + "/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js"

# Electron resolves these package manifests outside the archive during ACP
# startup. Keep a closed set so the receiver can rebuild exactly the same tree.
_PACKAGES = (
    "@deepseek-ai/libreoffice-kit-win32-x64",
    "@deepseek-ai/libreoffice-kit",
    "@deepseek-ai/dsh-session-log-export/node_modules/fflate",
    "@koromix/koffi-win32-x64",
    "@swc/helpers",
    "base64-js",
    "brotli",
    "clone",
    "dfa",
    "fast-deep-equal",
    "fflate",
    "fontkit",
    "koffi",
    "pako",
    "restructure",
    "saxes",
    "tiny-inflate",
    "unicode-properties",
    "unicode-trie",
    "xmlchars",
)
_EXTERNAL = (
    *(f"{name}/package.json" for name in _PACKAGES),
    "koffi/index.cjs",
    "koffi/index.js",
    "koffi/indirect.cjs",
    "koffi/indirect.js",
    "koffi/src/koffi/index.js",
    "koffi/src/koffi/index.cjs",
    "koffi/src/koffi/indirect.cjs",
    "koffi/src/koffi/indirect.js",
    "koffi/src/koffi/src/static.cjs",
    "koffi/src/koffi/src/static.js",
    "koffi/src/koffi/src/trampolines.cjs",
    "@koromix/koffi-win32-x64/index.js",
    "@koromix/koffi-win32-x64/win32_x64/koffi.node",
    "node-addon-require-builtin-win32-x64-msvc/prebuilt/win32-x64-msvc-napi-v9.node",
    "fast-deep-equal/index.js",
    "fast-deep-equal/es6/index.js",
    *(
        f"{folder}/{name}"
        for folder in (
            "fflate",
            "@deepseek-ai/dsh-session-log-export/node_modules/fflate",
        )
        for name in (
            "esm/index.mjs",
            "lib/index.cjs",
            "lib/node.cjs",
            "lib/node-worker.cjs",
        )
    ),
)
PARTS = (
    "icudtl.dat",
    "ffmpeg.dll",
    "v8_context_snapshot.bin",
    "snapshot_blob.bin",
    ARCHIVE,
    *(MODULES + name for name in _EXTERNAL),
)


def dependencies(binary: Path):
    return tuple(binary.parent / name for name in PARTS)


def valid(program):
    return (
        program.harness_id == "dsh"
        and program.electron
        and not any(
            (
                program.node,
                program.acp,
                program.script,
                program.wheel_package,
                program.runtime_digest,
                program.adapter_digest,
                program.acp_version,
            )
        )
        and program.dependencies == dependencies(program.executable)
    )


def launch(folder):
    return ["--expose-internals", str(folder / SCRIPT)]


def members(binary):
    yield "cli", binary
    yield from zip(PARTS, dependencies(binary), strict=True)


def digest(binary, *, snapshot=False, manifest=None):
    from . import inventory

    probe.native(binary)
    hashes = []
    remaining = host_files.MAX_BYTES
    for name, path in members(binary):
        require(paths.local_path(path) == path, INVALID, 422)
        host_files.checked_parent(path.parent, managed=snapshot)
        remaining -= host_files.regular(path).st_size
        require(remaining >= 0, INVALID, 422)
        sha = inventory.digest(path, snapshot=snapshot)
        if manifest is not None and name.startswith(MODULES):
            record = manifest["node_modules/" + name.removeprefix(MODULES)]
            require(record["sha256"] == sha, INVALID, 422)
        hashes.append((name, sha))
    if snapshot:
        # Electron and the Windows DLL loader can also consult adjacent files.
        expected = {path for _, path in members(binary)}
        folders = {
            parent
            for path in expected
            for parent in path.parents
            if parent.is_relative_to(binary.parent)
        }
        for folder in folders:
            for member in io_path(folder).iterdir():
                path = folder / member.name
                require(
                    not is_link(member) and (path in expected or path in folders),
                    INVALID,
                    422,
                )
    return md.digest(hashes)


def source(archive):
    _, binary = dsh_desktop.installation(archive)
    return binary


def capture(archive, target):
    for (name, source_path), (_, dest) in zip(
        members(source(archive)), members(target), strict=True
    ):
        require(paths.local_path(source_path) == source_path, INVALID, 422)
        host_files.copied(source_path, dest, name == "cli")

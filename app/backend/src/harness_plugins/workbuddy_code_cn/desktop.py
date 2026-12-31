"""Locate a CN installation and project only its in-process Node SDK."""

import asyncio
import base64
import hashlib
import os
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

from account_programs import host_files, inventory
from account_programs.host_files import INVALID
from codex_programs import paths, probe
from db import require
from harness_plugins.versions import valid
from harness_versions import metadata as md
from windows_files import io_path, pin_tree

from .spec import NAME

SDK = Path("node_modules/@tencent-ai/agent-harness")
GENIE = Path("extensions/genie")
PRODUCT = Path("product.json")
BRIDGE = Path(__file__).with_name("bridge.mjs")
REQUIRED = {SDK / "package.json", SDK / "lib/public.js", SDK / "cli/server.cjs"}
PUBLISHER = "Tencent Technology (Shenzhen) Company Limited"
LINUX_NAMES = (
    "buddycn",
    "codebuddycn",
    "codebuddy-cn",
    "workbuddy-code-cn",
    "workbuddycodecn",
    NAME,
)


def roots():
    if sys.platform == "win32":
        from windows_files import installed_apps

        for suffix in (" (User)", ""):
            yield from installed_apps(NAME + suffix)
        for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432"):
            if base := os.getenv(var):
                yield Path(base) / ("Programs" if var == "LOCALAPPDATA" else "") / NAME
    elif sys.platform == "darwin":
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            for name in (NAME, "CodeBuddy CN"):
                yield folder / (name + ".app")
    elif sys.platform == "linux":
        for folder in (
            Path("/opt"),
            Path("/usr/share"),
            Path("/usr/lib"),
            Path.home() / ".local/share",
        ):
            for name in LINUX_NAMES:
                yield folder / name
        for folder in paths.search_dirs():
            link = folder / "buddycn"
            if link.is_symlink():
                try:
                    target = paths.local_path(link)
                except (OSError, ValueError, RuntimeError):
                    continue
                yield (
                    target.parent.parent
                    if target.parent.name == "bin"
                    else target.parent
                )


def entry(root):
    if sys.platform == "darwin":
        return root / "Contents/Resources/app/product.json"
    return root / "resources/app/product.json"


def installed():
    for root in roots():
        yield entry(root)


def resolve(path):
    if path.name == "buddycn" and path.parent.name == "bin":
        manifest = entry(path.parents[1])
    elif path.name == PRODUCT.name:
        manifest = path
    elif path.is_dir():
        manifest = entry(path)
    elif path.parent.name == "MacOS":
        manifest = entry(path.parents[2])
    else:
        manifest = entry(path.parent)
    require(
        len(manifest.parents) >= 4
        and manifest.parent.name == "app"
        and manifest.parents[1].name.lower() == "resources"
        and manifest == paths.local_path(manifest),
        INVALID,
        422,
    )
    return manifest


def verify_source(manifest):
    root = manifest.parents[2]
    if sys.platform == "darwin":
        require(root.name == "Contents" and root.parent.suffix == ".app", INVALID, 422)
        asyncio.run(
            probe.run(
                "/usr/bin/codesign",
                "--verify",
                "--strict",
                '-R=anchor apple generic and certificate leaf[subject.CN] = "Developer ID Application: Tencent"*',
                root.parent,
                cwd=Path("/"),
            )
        )
    elif sys.platform == "win32":
        binary = root / (NAME + ".exe")
        probe.native(binary)
        from isolation.platforms.windows.host import powershell

        with tempfile.TemporaryDirectory() as temp:
            asyncio.run(
                probe.run(
                    powershell(),
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "$ErrorActionPreference='Stop';"
                    "$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine()));"
                    "$s=Get-AuthenticodeSignature -LiteralPath $p;"
                    "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false)"
                    f" -ne '{PUBLISHER}') {{exit 1}}",
                    cwd=Path(temp),
                    timeout=probe.AUTHENTICODE_TIMEOUT,
                    payload=base64.b64encode(str(binary).encode()) + b"\n",
                )
            )
    else:
        # Linux packages have no Authenticode equivalent. Check the native launcher.
        binary = next(
            (root / name for name in LINUX_NAMES if (root / name).is_file()),
            None,
        )
        require(binary and paths.local_path(binary) == binary, INVALID, 422)
        assert binary is not None
        probe.native(binary)


def _files(base, snapshot):
    stack = [Path("node_modules")]
    count = 0
    while stack:
        rel = stack.pop()
        folder = base / rel
        host_files.checked_parent(folder, managed=snapshot)
        with os.scandir(folder) as entries:
            found = False
            for item in entries:
                count += 1
                child = rel / item.name
                require(count <= 65536 and len(child.parts) < 48, INVALID, 422)
                if item.name.startswith(".") or child in (SDK / "docs", SDK / "bin"):
                    require(not snapshot, INVALID, 422)
                    continue
                require(
                    not item.is_symlink() and not host_files.indirect(base / child),
                    INVALID,
                    422,
                )
                if item.is_dir(follow_symlinks=False):
                    stack.append(child)
                elif child.suffix.lower() in {
                    ".js",
                    ".mjs",
                    ".cjs",
                    ".json",
                    ".node",
                    ".wasm",
                }:
                    yield child
                else:
                    require(not snapshot, INVALID, 422)
                    continue
                found = True
            require(found or not snapshot, INVALID, 422)


def project_sdk(path, *, target=None, snapshot=False, members=None):
    """Use the same path/content digest for discovery, copy and verification."""
    if snapshot:
        base, manifest = path, path / PRODUCT
        host_files.checked_parent(base, managed=True)
        require(
            set(os.listdir(base))
            == {"bridge.mjs", "product.json", "ide.json", "node_modules"},
            INVALID,
            422,
        )
    else:
        manifest = resolve(path)
        base = manifest.parent / GENIE / "harness"
        require(paths.local_path(base) == base, INVALID, 422)
        for folder in (manifest.parent, base.parent.parent, base.parent, base):
            host_files.checked_parent(folder, managed=False)
    meta = inventory.read_metadata(manifest)
    require(
        isinstance(meta, dict)
        and meta.get("applicationName") == "buddycn"
        and meta.get("urlProtocol") == "codebuddycn",
        INVALID,
        422,
    )
    version = meta.get("genieVersion")
    require(valid(version), INVALID, 422)
    files = {name: base / name for name in _files(base, snapshot)}
    require(REQUIRED <= files.keys(), INVALID, 422)
    package = inventory.read_metadata(base / SDK / "package.json")
    require(
        isinstance(package, dict)
        and package.get("name") == "@tencent-ai/agent-harness",
        INVALID,
        422,
    )
    files[PRODUCT] = manifest
    files[Path("ide.json")] = base / "ide.json" if snapshot else base.parent / PRODUCT
    files[Path("bridge.mjs")] = base / "bridge.mjs" if snapshot else BRIDGE
    hashes = []
    remaining = host_files.MAX_BYTES
    with pin_tree() if os.name == "nt" else nullcontext(None) as reader:
        for name in sorted(files, key=lambda n: n.as_posix()):
            file = files[name]
            info = host_files.regular(file)
            if snapshot and os.name == "posix":
                require(
                    info.st_uid == os.getuid() and not info.st_mode & 0o222,
                    INVALID,
                    422,
                )
            remaining -= info.st_size
            require(remaining >= 0, INVALID, 422)
            expected = host_files.stamp(info)
            with (
                reader(file) if reader else host_files.read_file(file, expected) as src
            ):
                require(
                    host_files.stamp(os.fstat(src.fileno())) == expected,
                    "PROGRAM_CHANGED",
                )
                digest = hashlib.sha256()
                dest = io_path(target / name) if target else None
                if dest:
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with dest.open("xb") if dest else nullcontext(None) as out:
                    while chunk := src.read(1024 * 1024):
                        digest.update(chunk)
                        if out:
                            out.write(chunk)
                    require(
                        src.tell() == info.st_size
                        and host_files.stamp(os.fstat(src.fileno())) == expected,
                        "PROGRAM_CHANGED",
                    )
                if dest:
                    dest.chmod(0o400)
            require(
                host_files.stamp(host_files.regular(file)) == expected,
                "PROGRAM_CHANGED",
            )
            hashes.append((name.as_posix(), digest.hexdigest()))
            if members is not None:
                members.append(name)
    return manifest, md.digest(hashes), version

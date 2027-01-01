"""Resolve recognized dsh layouts without executing shell wrappers or desktop GUIs."""

import asyncio
import base64
import json
import os
import re
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from codex_programs.paths import (
    allowed,
    fingerprint,
    local_path,
    safe_file,
    search_dirs,
    windows_npm_dirs,
)
from codex_programs.probe import AUTHENTICODE_TIMEOUT, native, node_runtime, run
from db import Fault, require
from harness_plugins import versions as observed_versions
from harness_versions import storage
from local_programs import Target

from .client import Client
from .profiles import HARNESS, MISSING, VERSION, Route, Selection, digest
from .runtime import BRIDGE, Runtime

DESKTOP = "DeepSeek Harness"
BIN = "dsh.cmd" if os.name == "nt" else "dsh"
NODE = "node.exe" if os.name == "nt" else "node"
PACKAGE = "node_modules/@deepseek-ai/dsh"


def desktop_roots():
    if sys.platform == "win32":
        from windows_files import installed_apps

        for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432"):
            if base := os.getenv(key):
                yield (
                    Path(base) / ("Programs" if key == "LOCALAPPDATA" else "") / DESKTOP
                )
        yield from installed_apps(DESKTOP)
    elif sys.platform == "darwin":
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            yield folder / (DESKTOP + ".app")
    else:
        yield Path("/opt/DeepSeek Harness")
        yield Path("/opt/deepseek-harness")


def nvm_node_dirs():
    """Find local Node version prefixes without loading an interactive shell."""
    if os.name == "nt":
        return
    default = Path.home() / ".nvm"
    configured = os.getenv("NVM_DIR")
    for root in dict.fromkeys((Path(configured) if configured else default, default)):
        with suppress(OSError, RuntimeError, ValueError):
            versions = local_path(root / "versions/node")
            for prefix in sorted(versions.glob("v*"), reverse=True):
                if allowed(prefix):
                    yield prefix


def entries():
    home = Path.home()
    dirs = [
        *search_dirs(),
        home / ".local/bin",
        Path("/usr/local/bin"),
        Path("/opt/homebrew/bin"),
    ]
    dirs.extend(prefix / "bin" for prefix in nvm_node_dirs())
    dirs.extend(windows_npm_dirs())
    for d in dict.fromkeys(dirs):
        yield d / BIN
        yield d.parent / "lib" / PACKAGE / "lib/bin.js"
        yield d / PACKAGE / "lib/bin.js"
        for lib in [
            d.parent / "Lib/site-packages",
            *d.parent.glob("lib/python*/site-packages"),
        ]:
            yield from (lib / "deepseek_harness_runtime/runtime").glob(
                "deepseek-harness-sdk-runtime-*"
            )
    yield from desktop_roots()


def stamp(files):
    return digest([fingerprint(p) for p in files] + [fingerprint(BRIDGE)])


@dataclass(frozen=True)
class Candidate:
    binary: Path
    script: Path | None
    path: Path
    source: Literal["app", "desktop", "cli"]
    mounts: tuple[Path, ...]
    files: tuple[Path, ...]
    key: str
    version: str = ""
    managed: object = None

    @property
    def electron(self):
        return self.source == "desktop"

    @property
    def current(self):
        try:
            return stamp(self.files) == self.key
        except (OSError, ValueError, RuntimeError):
            return False

    def selection(self):
        return Selection(path=str(self.path), source=self.source, fingerprint=self.key)

    def public(self):
        return {
            "candidate_id": self.key,
            "path": str(self.path),
            "version": self.version,
            "source": "managed" if self.managed else self.source,
            "usable": True,
            "reason": None,
        }


def desktop_files(path: Path):
    resources = path / (
        "Contents/Resources" if sys.platform == "darwin" else "resources"
    )
    exe = path / (
        "Contents/MacOS/DeepSeek Harness"
        if sys.platform == "darwin"
        else "DeepSeek Harness.exe"
        if os.name == "nt"
        else "deepseek-harness"
    )
    binary = safe_file(exe)
    asar = safe_file(resources / "app.asar", executable=False)
    wrapper = safe_file(resources / "runtime/cli/bin" / BIN, executable=False)
    if (
        asar.parent != resources
        or binary != exe
        or wrapper != resources / "runtime/cli/bin" / BIN
        or wrapper.stat().st_size > 16384
    ):
        raise ValueError
    content = wrapper.read_text(encoding="utf8").replace("\\", "/")
    if (
        "ELECTRON_RUN_AS_NODE" not in content
        or "dsh-desktop-host/lib/cli.js" not in content
    ):
        raise ValueError
    return binary, asar, wrapper


def layout(entry: Path, managed=None):
    path = local_path(entry)
    if not path.exists():
        raise FileNotFoundError
    if (
        path.is_file()
        and path.parent.name == "bin"
        and path.parent.parent.name == "cli"
        and path.parents[2].name == "runtime"
    ):
        path = path.parents[4]
        if path.name == "Contents":
            path = path.parent
    if path.name in (DESKTOP, DESKTOP + ".exe", "deepseek-harness") and path.is_file():
        path = path.parent
    if path.is_dir() and (path / "lib/bin.js").is_file():
        path = path / "lib/bin.js"
    if path.is_dir():
        files = desktop_files(path)
        binary, asar, _ = files
        script = asar / "dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
        return Candidate(binary, script, path, "desktop", (path,), files, stamp(files))
    if path.name.lower() == "dsh.cmd":
        path = path.parent / PACKAGE / "lib/bin.js"
    if path.name == "bin.js" and path.parent.parent.as_posix().endswith("/" + PACKAGE):
        script = safe_file(path, executable=False)
        folder = script.parent.parent
        manifest = safe_file(folder / "package.json", executable=False)
        meta = json.loads(manifest.read_bytes())
        if (
            meta.get("name") != "@deepseek-ai/dsh"
            or meta.get("bin", {}).get("dsh") != "lib/bin.js"
        ):
            raise ValueError
        runtime = folder.parents[2]
        adjacent = (
            runtime.parent / "bin" / NODE if runtime.name == "lib" else runtime / NODE
        )
        binary = safe_file(adjacent) if adjacent.exists() else node_runtime()
        native(binary)
        files = (
            binary,
            manifest,
            script,
            safe_file(
                folder / "node_modules/@deepseek-ai/dsh-base/cordis.patch.yml",
                executable=False,
            ),
            safe_file(
                folder / "node_modules/@deepseek-ai/dsh-acp-app/cordis.patch.yml",
                executable=False,
            ),
        )
        return Candidate(
            binary, script, path, "cli", (binary, folder), files, stamp(files)
        )
    if managed or re.fullmatch(
        r"deepseek-harness-sdk-runtime-(?:linux|darwin|win32)-(?:x64|arm64)(?:\.exe)?",
        path.name,
    ):
        binary = safe_file(path)
        native(
            binary,
            b"@deepseek-ai/dsh-acp-app",
            b"@deepseek-ai/dsh-llm-pi-ai",
            b"@deepseek-ai/dsh-deepseek-account",
        )
        files = (
            binary,
            *(
                safe_file(p)
                for p in sorted(binary.parent.glob(binary.stem + "-*"))
                if re.fullmatch(
                    re.escape(binary.stem)
                    + r"-(?:rg|sandbox|sandbox-helper)(?:\.exe)?",
                    p.name,
                )
            ),
        )
        return Candidate(
            binary,
            None,
            path,
            "app" if managed else "cli",
            files,
            files,
            stamp(files),
            managed=managed,
        )
    raise ValueError("unrecognized dsh")


async def desktop_signature(path, binary):
    if os.name == "nt":
        from isolation.platforms.windows.host import powershell as host

        with tempfile.TemporaryDirectory() as tmp:
            await run(
                host(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop';$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine()));"
                "$s=Get-AuthenticodeSignature -LiteralPath $p;"
                "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false) -ne 'Hangzhou DeepSeek Artificial Intelligence Co., Ltd.') {exit 1}",
                cwd=Path(tmp),
                timeout=AUTHENTICODE_TIMEOUT,
                payload=base64.b64encode(str(binary).encode()) + b"\n",
            )
    elif sys.platform == "darwin":
        await run(
            "/usr/bin/codesign",
            "--verify",
            "--strict",
            "-R=anchor apple generic",
            path,
            cwd=Path("/"),
        )


async def probe(entry, owner, catalog, managed=None):
    try:
        c = await asyncio.to_thread(layout, entry, managed)
        if c.electron:
            await desktop_signature(c.path, c.binary)
        target = Target(owner, HARNESS)
        await target.select(c.binary)
        async with asyncio.timeout(40):
            runtime = Runtime(target, c, Route(kind="api_key"))
            try:
                proc = await runtime.start(version=True)
                output, _ = await proc.communicate()
                require(proc.returncode == 0, VERSION, 422)
                version = (
                    managed.package.version
                    if managed
                    else observed_versions.observed(output, "dsh")
                )
                require(
                    (HARNESS, version) not in catalog.denied, "VERSION_REVOKED", 503
                )
            finally:
                await runtime.close()
            client = Client(Runtime(target, c, Route(kind="api_key")))
            try:
                await client.open()
            finally:
                await client.close()
            require(c.current, "PROGRAM_CHANGED", 409)
            return replace(c, version=version)
    except Fault:
        raise
    except FileNotFoundError:
        raise Fault(MISSING, 422) from None
    except TimeoutError:
        raise Fault("PROGRAM_TIMEOUT", 503) from None
    except Exception:  # noqa: BLE001 - sanitize probe output
        raise Fault(VERSION, 422) from None


async def discover(root, settings, owner, catalog):
    paths = []
    issue = MISSING
    if file := settings.history.current.files.get(HARNESS):
        try:
            await storage.verify_files(root, catalog, {HARNESS: file})
            paths.append((storage.entry(root, HARNESS, file.directory), file))
        except Fault as exc:
            issue = exc.code
    if settings.selection and settings.selection.source != "app":
        paths.append((Path(settings.selection.path), None))
    paths.extend(
        (path, None) for path in await asyncio.to_thread(lambda: list(entries()))
    )
    found = {}
    for path, managed in paths:
        try:
            info = await asyncio.to_thread(layout, path, managed)
            if info.key in found:
                continue
            result = await probe(path, owner, catalog, managed)
            found[result.key] = result
        except Fault as exc:
            issue = exc.code
        except (OSError, ValueError, RuntimeError, AttributeError):
            pass
    return dict(sorted(found.items(), key=lambda kv: kv[1].electron)), issue

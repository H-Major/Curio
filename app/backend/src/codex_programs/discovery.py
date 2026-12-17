"""Find executable candidates without invoking launch scripts or opening a desktop app."""

import asyncio
import base64
import os
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from db import ROOT, Fault

from . import probe
from .models import Component, Origin, Pin, Preferences, Target
from .paths import (
    CLI,
    PACKAGE,
    TRIPLE,
    allowed,
    fingerprint,
    local_path,
    safe_file,
    search_dirs,
    unchanged,
)

NPM_ADAPTER = Path("@agentclientprotocol/codex-acp/dist/index.js")
LEGACY = ROOT / "node_modules"
EXPERIMENT = ROOT.parents[1] / "experiments/acp-verify/node_modules"


def release_entry(root: Path, target: Target, release: str) -> Path:
    package = root / "releases" / release / "package"
    if target == "adapter":
        return package / "dist/index.js"
    return package / "vendor" / TRIPLE / "bin" / CLI


def desktop_entries(folder: Path):
    if sys.platform == "darwin":
        yield folder / "Contents/Resources/codex"
    elif sys.platform == "win32":
        yield folder / "app/resources/codex.exe"
        yield folder / "resources/codex.exe"
    else:
        yield folder / "resources/codex"
        yield folder / "resources/bin/codex"


async def desktops():
    if sys.platform == "win32":
        ps = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        # Only registered packages of the current Windows user. No admin access,
        # recursion into WindowsApps or version-specific installation path.
        command = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "Get-AppxPackage -Name OpenAI.Codex | Where-Object {"
            "$_.PackageFamilyName -eq 'OpenAI.Codex_2p2nqsd0c76g0' -and $_.Status -eq 'Ok'"
            "} | ForEach-Object { $_.InstallLocation }"
        )
        with tempfile.TemporaryDirectory() as temp:
            raw = await probe.run(
                ps, "-NoProfile", "-NonInteractive", "-Command", command, cwd=Path(temp)
            )
        return [
            Path(s.strip()) for s in raw.decode("utf-8-sig").splitlines() if s.strip()
        ]
    if sys.platform == "darwin":
        return [
            base / name
            for base in (Path("/Applications"), Path.home() / "Applications")
            for name in ("Codex.app", "ChatGPT.app")
        ]
    roots = [
        base / name
        for base in (Path("/usr/lib"), Path("/opt"))
        for name in ("chatgpt", "codex", "ChatGPT", "Codex")
    ]
    for name in ("chatgpt", "codex"):
        listing = Path(f"/var/lib/dpkg/info/{name}.list")
        if allowed(listing) and listing.is_file():
            roots.extend(
                Path(line).parent.parent
                for line in listing.read_text().splitlines()
                if line.endswith("/resources/codex") and line.startswith("/")
            )
    return list(dict.fromkeys(roots))


async def verify_desktop(path: Path):
    if sys.platform == "darwin":
        app = next((parent for parent in path.parents if parent.suffix == ".app"), None)
        if app is None:
            raise ValueError
        await probe.run(
            "/usr/bin/codesign",
            "--verify",
            "--strict",
            "-R",
            'anchor apple generic and certificate leaf[subject.O] = "OpenAI"*',
            app,
            cwd=Path("/"),
        )
    elif sys.platform == "win32":
        # The file is inside the registered, signed OpenAI package; even a
        # separately selected application folder must carry the correct signature.
        ps = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        with tempfile.TemporaryDirectory() as temp:
            await probe.run(
                ps,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine()));"
                "$s=Get-AuthenticodeSignature -LiteralPath $p;"
                "if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'OpenAI'){exit 1}",
                cwd=Path(temp),
                payload=base64.b64encode(str(path).encode()) + b"\n",
            )


def npm_native(wrapper: Path) -> Path:
    # Recognize layout, never trust or evaluate the shim's contents.
    if wrapper.name == "codex.js" and wrapper.parent.name == "bin":
        base = wrapper.parent.parent
    elif wrapper.name.lower() in ("codex.cmd", "codex.ps1", "codex"):
        modules = (
            wrapper.parent.parent
            if wrapper.parent.name == ".bin"
            else wrapper.parent / "node_modules"
        )
        base = modules / "@openai/codex"
    else:
        raise ValueError
    if base.name != "codex" or base.parent.name != "@openai":
        raise ValueError
    package = f"codex-{PACKAGE}"
    for prefix in (
        base / "node_modules/@openai" / package,
        base.parent / package,
        base,
    ):
        for folder in ("bin", "codex"):
            actual = local_path(prefix / "vendor" / TRIPLE / folder / CLI)
            if actual.is_file():
                return actual
    raise FileNotFoundError


def resolve(entry: Path, target: Target) -> Path:
    path = local_path(entry)
    if target == "cli" and path.is_dir():
        for candidate in desktop_entries(path):
            if allowed(candidate) and candidate.is_file():
                return safe_file(candidate)
        raise FileNotFoundError
    if not path.is_file():
        raise FileNotFoundError
    if target == "cli":
        with path.open("rb") as stream:
            shim = entry.name == "codex" and stream.read(2) == b"#!"
        if path.suffix.lower() in {".cmd", ".ps1", ".js"} or shim:
            path = npm_native(path)
    if target == "adapter" and path.name.lower() in {"codex-acp.cmd", "codex-acp.ps1"}:
        folder = path.parent
        path = (
            folder.parent if folder.name == ".bin" else folder / "node_modules"
        ) / NPM_ADAPTER
    return safe_file(path, executable=path.suffix.lower() not in (".js", ".mjs"))


@dataclass(frozen=True)
class Program:
    entry: Path
    path: Path
    source: Origin
    version: str
    identity: str
    node: Path | None = None
    node_id: str = ""

    def valid(self, target: Target) -> bool:
        try:
            return (
                unchanged(self.path, self.identity)
                and resolve(self.entry, target) == self.path
                and (not self.node or unchanged(self.node, self.node_id))
            )
        except (OSError, RuntimeError, ValueError):
            return False

    def command(self):
        return [str(self.node), str(self.path)] if self.node else [str(self.path)]

    def pin(self):
        return Pin(path=str(self.entry), identity=self.identity)

    def component(self, pin: Pin | None, pending: str):
        return Component(
            status="ready",
            path=str(self.path),
            source=self.source,
            version=self.version,
            manual_path=pin.path if pin else "",
            pending_path=pending,
        )


async def inspect(
    entry: Path, target: Target, source: Origin, *, expected="", seen=None
) -> Program:
    path = resolve(entry, target)
    identity = fingerprint(path)
    if expected and identity != expected:
        raise Fault("PROGRAM_CHANGED")
    if seen is not None:
        if identity in seen:
            raise FileNotFoundError
        seen.add(identity)
    node = None
    if target == "cli":
        if (
            source == "desktop"
            or any(p.suffix == ".app" for p in path.parents)
            or path.parent.name.lower() == "resources"
        ):
            await verify_desktop(path)
        version = await probe.check_cli(path)
    else:
        version, node = await probe.check_adapter(path)
    found = Program(
        entry, path, source, version, identity, node, fingerprint(node) if node else ""
    )
    if not found.valid(target):
        raise Fault("PROGRAM_CHANGED")
    return found


def cli_locations():
    dirs = [*search_dirs(), Path.home() / ".local/bin"]
    if sys.platform == "darwin":
        dirs.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    if sys.platform == "win32":
        dirs.extend(
            [
                Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/OpenAI/Codex/bin",
                Path(os.environ.get("APPDATA", "")) / "npm",
            ]
        )
    for folder in dict.fromkeys(dirs):
        if not allowed(folder):
            continue
        yield folder / CLI
        if sys.platform == "win32":
            yield folder / "codex.cmd"


async def locations(root: Path, prefs: Preferences, target: Target):
    if target == "cli":
        for path in cli_locations():
            yield path, "path"
        if prefs.cli_release:
            yield release_entry(root, target, prefs.cli_release), "app"
        with suppress(*PROBE_ERRORS):
            for folder in await desktops():
                for path in desktop_entries(folder):
                    yield path, "desktop"
        yield LEGACY / "@openai/codex/bin/codex.js", "legacy"
    else:
        for folder in search_dirs():
            for name in (
                ("codex-acp.exe", "codex-acp.cmd")
                if os.name == "nt"
                else ("codex-acp",)
            ):
                yield folder / name, "path"
        if prefs.adapter_release:
            yield release_entry(root, target, prefs.adapter_release), "app"
        yield LEGACY / NPM_ADAPTER, "legacy"
        yield EXPERIMENT / NPM_ADAPTER, "experiment"


def failure(exc: Exception, pin: Pin | None = None, pending="") -> Component:
    c = Component(manual_path=pin.path if pin else "", pending_path=pending)
    if isinstance(exc, TimeoutError):
        c.status, c.error = "timeout", "PROGRAM_TIMEOUT"
    elif isinstance(exc, Fault) and exc.code == "PROGRAM_CHANGED":
        c.status, c.error = "changed", exc.code
    elif isinstance(exc, PermissionError):
        c.status, c.error = "restricted", "PROGRAM_PERMISSION"
    elif not isinstance(exc, FileNotFoundError):
        c.status, c.error = "incompatible", "PROGRAM_INCOMPATIBLE"
    return c


PROBE_ERRORS = (OSError, ValueError, Fault, RuntimeError)


@dataclass
class Result:
    selected: Program | None
    status: Component
    alternatives: list[Program]


async def discover(root: Path, prefs: Preferences, target: Target) -> Result:
    pin = prefs.cli if target == "cli" else prefs.adapter
    pending = prefs.pending_cli if target == "cli" else prefs.pending_adapter
    invalid = Component(pending_path=pending)
    seen: set[str] = set()
    if pin:
        try:
            program = await inspect(
                Path(pin.path), target, "manual", expected=pin.identity, seen=seen
            )
            return Result(program, program.component(pin, pending), [])
        except PROBE_ERRORS as exc:
            invalid = failure(exc, pin, pending)
        if target == "adapter":
            return Result(None, invalid, [])
    alternatives = []
    try:
        async with asyncio.timeout(15):
            async for entry, source in locations(root, prefs, target):
                try:
                    program = await inspect(entry, target, source, seen=seen)
                except FileNotFoundError:
                    continue
                except PROBE_ERRORS as exc:
                    if not pin and invalid.status == "missing":
                        invalid = failure(exc, pending=pending)
                    continue
                if not pin:
                    return Result(program, program.component(None, pending), [])
                alternatives.append(program)
    except PROBE_ERRORS as exc:
        if not pin:
            invalid = failure(exc, pending=pending)
    return Result(None, invalid, alternatives)

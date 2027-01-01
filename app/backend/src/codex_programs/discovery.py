"""Find executable candidates without invoking launch scripts or opening a desktop app."""

import asyncio
import base64
import os
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from app_paths import packaged
from db import ROOT, Fault, require
from harness_versions import storage
from harness_versions.catalog import Catalog
from harness_versions.models import File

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
    windows_npm_dirs,
)

NPM_ADAPTER = Path("@agentclientprotocol/codex-acp/dist/index.js")
MACOS_CLI = Path("CodexCLI.app/Contents/MacOS/codex")
LEGACY = ROOT / "node_modules"
EXPERIMENT = ROOT.parents[1] / "experiments/acp-verify/node_modules"


def release_entry(root: Path, target: Target, release: str) -> Path:
    return storage.entry(root, target, release)


def bundled_cli(path: Path) -> bool:
    return (
        sys.platform == "darwin"
        and path.parts[-len(MACOS_CLI.parts) :] == MACOS_CLI.parts
    )


def desktop_entries(folder: Path):
    if sys.platform == "darwin":
        yield folder / "Contents/Resources/codex-cli" / MACOS_CLI
        yield folder / "Contents/Resources/codex"
    elif sys.platform == "win32":
        yield folder / "app/resources/codex.exe"
        yield folder / "resources/codex.exe"
    else:
        yield folder / "resources/codex"
        yield folder / "resources/bin/codex"


def store_package(path: Path) -> Path | None:
    """Only the two known binaries in the Store package's native layout."""
    if (
        isinstance(path, PureWindowsPath)
        and path.name in ("codex.exe", "codex-code-mode-host.exe")
        and path.parts[-3:-1] == ("app", "resources")
        and len(path.parts) in (6, 7)
        and path.parents[3].parts[1:]
        in (("WindowsApps",), ("Program Files", "WindowsApps"))
        and path.parents[2].name.startswith("OpenAI.Codex_")
        and path.parents[2].name.endswith("__2p2nqsd0c76g0")
    ):
        return path.parents[2]
    return None


def registered_root(folder: Path) -> Path:
    """A Store app installed on another drive can have one package junction."""
    local_path(folder.parent)
    if folder.is_junction():
        from windows_files import checked

        checked(folder)
        target = Path(os.readlink(folder).removeprefix("\\\\?\\"))
        if (
            target.parts[1:] != ("WindowsApps", folder.name)
            or folder.parent.name != "WindowsApps"
            or not folder.name.startswith("OpenAI.Codex_")
            or not folder.name.endswith("__2p2nqsd0c76g0")
        ):
            raise ValueError("unexpected package location")
        folder = target
    return local_path(folder)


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
        roots = []
        for line in raw.decode("utf-8-sig").splitlines():
            with suppress(OSError, RuntimeError, ValueError):
                roots.append(registered_root(Path(line.strip())))
        return roots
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
            '=anchor apple generic and certificate leaf[subject.O] = "OpenAI"*',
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
                timeout=probe.AUTHENTICODE_TIMEOUT,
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
            if (
                allowed(candidate)
                and local_path(candidate) == candidate
                and candidate.is_file()
            ):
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
    managed: File | None = None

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

    def component(self, pin: Pin | None):
        return Component(
            status="ready",
            path=str(self.path),
            source=self.source,
            version=self.version,
            manual_path=pin.path if pin else "",
        )


async def inspect(
    entry: Path,
    target: Target,
    source: Origin,
    *,
    expected="",
    seen=None,
    catalog: Catalog | None = None,
    managed: File | None = None,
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
    if managed and catalog and (target, managed.package.version) in catalog.denied:
        # Retain the blocked selection for recovery without starting it.
        return Program(
            entry, path, source, managed.package.version, identity, managed=managed
        )
    if target == "cli":
        if (
            source == "desktop"
            or any(p.suffix == ".app" for p in path.parents)
            or path.parent.name.lower() == "resources"
        ):
            await verify_desktop(path)
        if managed:
            version = await probe.check_cli(path, managed_version=managed.package.version)
        else:
            version = await probe.check_cli(path)
    else:
        if catalog and path.suffix.lower() in {".js", ".mjs"}:
            entries = {
                r.adapter.entry: r.adapter.version
                for r in catalog.known("codex")
                if r.adapter
            }
            if managed:
                entries[managed.package.entry] = managed.package.version
            version, node = await probe.check_adapter(path, entries)
        else:
            version, node = await probe.check_adapter(path)
    found = Program(
        entry,
        path,
        source,
        managed.package.version if managed else version,
        identity,
        node,
        fingerprint(node) if node else "",
        managed,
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
                *windows_npm_dirs(),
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
        if not packaged():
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
        if not packaged():
            yield LEGACY / NPM_ADAPTER, "legacy"
            yield EXPERIMENT / NPM_ADAPTER, "experiment"


def failure(exc: Exception, pin: Pin | None = None) -> Component:
    c = Component(manual_path=pin.path if pin else "")
    if isinstance(exc, TimeoutError):
        c.status, c.error = "timeout", "PROGRAM_TIMEOUT"
    elif isinstance(exc, Fault) and exc.code in {
        "INSTALL_INTEGRITY",
        "PROGRAM_CHANGED",
    }:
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


async def discover(
    root: Path, prefs: Preferences, target: Target, catalog: Catalog | None = None
) -> Result:
    pin = prefs.cli if target == "cli" else prefs.adapter
    invalid = Component()
    seen: set[str] = set()
    stored = prefs.history.current.files.get(target)
    if (
        not pin
        and catalog
        and stored
        and (target, stored.package.version) in catalog.denied
    ):
        # Keep the explicitly blocked installation selected. Discovering a new
        # executable on PATH is not consent to switch programs.
        try:
            verified = await asyncio.to_thread(
                storage.identify, root, catalog, target, stored.directory
            )
            require(verified == stored, "INSTALL_INTEGRITY", 503)
            program = await inspect(
                release_entry(root, target, stored.directory),
                target,
                "app",
                catalog=catalog,
                managed=stored,
            )
            return Result(program, program.component(None), [])
        except PROBE_ERRORS as exc:
            return Result(None, failure(exc), [])
    if pin:
        try:
            program = await inspect(
                Path(pin.path),
                target,
                "manual",
                expected=pin.identity,
                seen=seen,
                catalog=catalog,
            )
            return Result(program, program.component(pin), [])
        except PROBE_ERRORS as exc:
            invalid = failure(exc, pin)
        if target == "adapter":
            return Result(None, invalid, [])
    alternatives = []
    try:
        async with asyncio.timeout(15):
            async for entry, source in locations(root, prefs, target):
                try:
                    verified = None
                    if source == "app" and catalog:
                        directory = (
                            prefs.cli_release
                            if target == "cli"
                            else prefs.adapter_release
                        )
                        assert directory
                        verified = await asyncio.to_thread(
                            storage.identify, root, catalog, target, directory
                        )
                        recorded = prefs.history.current.files.get(target)
                        if recorded and recorded.directory == directory:
                            require(recorded == verified, "INSTALL_INTEGRITY", 503)
                    program = await inspect(
                        entry,
                        target,
                        source,
                        seen=seen,
                        catalog=catalog,
                        managed=verified,
                    )
                except FileNotFoundError:
                    continue
                except PROBE_ERRORS as exc:
                    if not pin and invalid.status == "missing":
                        invalid = failure(exc)
                    continue
                if not pin:
                    return Result(program, program.component(None), [])
                if not catalog or (target, program.version) not in catalog.denied:
                    alternatives.append(program)
    except PROBE_ERRORS as exc:
        if not pin:
            invalid = failure(exc)
    return Result(None, invalid, alternatives)

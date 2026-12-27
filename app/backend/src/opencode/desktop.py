"""Find the native CLI shipped with OpenCode Desktop. Never launch the GUI."""

import asyncio
import base64
import os
import sys
import tempfile
from pathlib import Path

from codex_programs import probe
from codex_programs.paths import local_path


def roots():
    """Stable installation roots, not old versioned copies in Electron's cache."""
    if sys.platform == "win32":
        for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432"):
            if base := os.environ.get(key):
                folder = Path(base)
                if key == "LOCALAPPDATA":
                    folder /= "Programs"
                for name in ("ai.opencode.desktop", "@opencodedesktop", "OpenCode"):
                    yield folder / name
        if base := os.environ.get("LOCALAPPDATA"):
            yield Path(base) / "OpenCode"
        if os.name == "nt":
            from windows_files import installed_apps

            yield from installed_apps("OpenCode")
    elif sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            yield base / "OpenCode.app"
    elif sys.platform == "linux":
        for folder in (
            "/opt/OpenCode",
            "/opt/opencode",
            "/usr/lib/opencode",
            "/usr/lib/opencode-desktop",
        ):
            yield Path(folder)


def is_sidecar(path: Path) -> bool:
    return path.name.lower() == (
        "opencode-cli.exe" if sys.platform == "win32" else "opencode-cli"
    )


def resolve(entry: Path) -> Path:
    """Accept an app directory, its launcher or a direct CLI path."""
    entry = local_path(entry)
    if entry.is_dir():
        folder = entry
    elif not entry.is_file():
        raise FileNotFoundError
    elif entry.suffix.lower() == ".appimage" or entry.name.lower().startswith(
        ("opencode-desktop-", "opencode setup")
    ):
        # A self-mounting bundle or installer is not an independently callable CLI.
        raise ValueError("select the extracted OpenCode folder")
    elif entry.parent.name == "MacOS" and entry.parent.parent.name == "Contents":
        folder = entry.parents[2]
    elif entry.name in (
        "OpenCode",
        "OpenCode.exe",
        "ai.opencode",
        "opencode-desktop",
        "opencode-desktop.exe",
    ) or (
        entry.name.lower() == "opencode.exe"
        and (
            entry.parent.name.lower() in ("ai.opencode.desktop", "@opencodedesktop")
            or (entry.parent / "resources").is_dir()
        )
    ):
        folder = entry.parent
    else:
        return entry
    if sys.platform == "darwin":
        program = folder / "Contents/Resources/opencode-cli"
        if local_path(program) == program and not program.is_file():
            alternative = folder / "Contents/MacOS/opencode-cli"
            if local_path(alternative) == alternative and alternative.is_file():
                program = alternative
    else:
        name = "opencode-cli.exe" if sys.platform == "win32" else "opencode-cli"
        # Rune (2.6+) ships the CLI beside the launcher. Electron used resources/.
        program = folder / name
        if local_path(program) != program:
            raise ValueError("unexpected desktop resource link")
        if not program.is_file():
            program = folder / "resources" / name
    if local_path(program) != program:
        raise ValueError("unexpected desktop resource link")
    return program


async def verify(binary: Path):
    # Check the actual executable, not the GUI name or opencode-cli.version.
    await asyncio.to_thread(probe.native, binary, b"OPENCODE_PASSWORD", b"OPENCODE_DB")
    if sys.platform == "darwin":
        await probe.run(
            "/usr/bin/codesign",
            "--verify",
            "--strict",
            '-R=anchor apple generic and certificate leaf[subject.OU] = "5NZ4Q7NXJ4"',
            binary,
            cwd=Path("/"),
        )
    elif sys.platform == "win32":
        from isolation.platforms.windows.host import powershell as host

        with tempfile.TemporaryDirectory() as temp:
            await probe.run(
                host(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop';"
                "$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine()));"
                "$s=Get-AuthenticodeSignature -LiteralPath $p;"
                "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false) "
                "-notin @('Anomaly Innovations, Inc https://anoma.ly/', 'Anomaly Innovations, Inc.')) {exit 1}",
                cwd=Path(temp),
                timeout=probe.AUTHENTICODE_TIMEOUT,
                payload=base64.b64encode(str(binary).encode()) + b"\n",
            )

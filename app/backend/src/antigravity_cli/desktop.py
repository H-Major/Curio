"""Advisory desktop detection only. Never launch a GUI or import its data."""

import os
import plistlib
import shlex
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from xml.parsers.expat import ExpatError

from codex_programs import paths

ERRORS = (OSError, ValueError, RuntimeError)


def executable(path: Path) -> bool:
    with suppress(*ERRORS):
        target = paths.local_path(path)
        return target.is_file() and os.access(target, os.X_OK)
    return False


def windows():
    for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if root := os.getenv(key):
            for parent in (Path(root), Path(root) / "Programs"):
                for name in ("Antigravity", "Google Antigravity", "Google/Antigravity"):
                    yield parent / name / "Antigravity.exe"

    from windows_files import installed_apps

    for name in ("Antigravity", "Google Antigravity"):
        for folder in installed_apps(name):
            yield folder / "Antigravity.exe"


def mac_apps():
    for root in (Path("/Applications"), Path.home() / "Applications"):
        yield root / "Antigravity.app"
    with suppress(OSError, subprocess.TimeoutExpired):
        result = subprocess.run(
            [
                "/usr/bin/mdfind",
                'kMDItemCFBundleIdentifier == "com.google.antigravity"',
            ],
            capture_output=True,
            timeout=1,
            check=False,
        )
        for line in result.stdout.splitlines():
            yield Path(os.fsdecode(line))


def mac():
    for app in mac_apps():
        with suppress(*ERRORS, plistlib.InvalidFileException, ExpatError, TypeError):
            contents = app / "Contents"
            plist = contents / "Info.plist"
            if not plist.is_file():
                continue
            with plist.open("rb") as stream:
                info = plistlib.loads(stream.read(256 * 1024))
            if (
                isinstance(info, dict)
                and info.get("CFBundleIdentifier") == "com.google.antigravity"
            ):
                name = info.get("CFBundleExecutable")
                if isinstance(name, str) and Path(name).name == name:
                    yield contents / "MacOS" / name


def linux_entry(path: Path):
    name = path.name.lower()
    return name in ("antigravity-app", "antigravity") or (
        name.startswith("antigravity") and name.endswith(".appimage")
    )


def package_entries(records: Path):
    # Package records are hints. Ignore removed packages and stale paths.
    for record in records.glob("antigravity*.list"):
        with suppress(*ERRORS):
            if record.is_file():
                with record.open("rb") as stream:
                    for line in stream.read(1024**2).decode().splitlines():
                        path = Path(line)
                        if path.is_absolute() and linux_entry(path):
                            yield path


def linux():
    home = Path.home()
    for root in (
        Path("/opt"),
        Path("/opt/google"),
        Path("/usr/lib"),
        Path("/usr/share"),
        Path("/usr/local"),
        home / ".local",
        home / ".local/opt",
        home / "Applications",
        home / "opt",
        home,
    ):
        for name in ("Antigravity", "antigravity", "antigravity-app"):
            yield root / name / "antigravity-app"
        yield root / "Antigravity.AppImage"
    for folder in paths.search_dirs():
        yield folder / "antigravity-app"
        yield folder / "Antigravity.AppImage"
    yield from package_entries(Path("/var/lib/dpkg/info"))
    data = os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for root in [os.getenv("XDG_DATA_HOME") or home / ".local/share", *data.split(":")]:
        with suppress(*ERRORS):
            folder = paths.local_path(Path(root) / "applications")
            for launcher in folder.glob("*[Aa]ntigravity*.desktop"):
                with suppress(*ERRORS, IndexError):
                    file = paths.local_path(launcher)
                    if not file.is_file():
                        continue
                    with file.open("rb") as stream:
                        lines = stream.read(65536).decode().splitlines()
                    for line in lines:
                        if line.startswith("Exec="):
                            path = Path(shlex.split(line[5:])[0])
                            if linux_entry(path):
                                if path.is_absolute():
                                    yield path
                                elif path.parent == Path("."):
                                    for directory in paths.search_dirs():
                                        yield directory / path
                            break


def detected():
    with suppress(*ERRORS):
        locations = {"win32": windows, "darwin": mac, "linux": linux}.get(sys.platform)
        return bool(locations and any(map(executable, locations())))
    return False

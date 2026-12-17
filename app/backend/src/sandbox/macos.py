"""Signed App Sandbox helper for macOS. Never replace or re-sign a user's CLI."""

import asyncio
import os
import plistlib
import re
import subprocess
import tempfile
from pathlib import Path

from db import Fault, require

from . import bundled
from .models import Component, Installation
from .policy import LaunchFailure
from .process import launch as start_process
from .process import stop

BUNDLE = Path(__file__).resolve().parents[2] / "components" / "macos"
PROGRAMS = ("BookmarkSender", "CurioTreeSandbox")


def helper(root: Path) -> Path:
    return root / "sandbox-components" / "macos"


def verify(directory: Path) -> bool:
    """Match both signed binaries to the application distribution's manifest."""
    try:
        if not bundled.matches(BUNDLE, directory, PROGRAMS):
            return False
        team = None
        for program in PROGRAMS:
            path = directory / program
            if not os.access(path, os.X_OK):
                return False
            subprocess.run(
                [
                    "/usr/bin/codesign",
                    "--verify",
                    "--strict",
                    '-R=anchor apple generic and identifier "app.curiotree.'
                    + program
                    + '"',
                    str(path),
                ],
                check=True,
                capture_output=True,
                timeout=5,
            )
            result = subprocess.run(
                [
                    "/usr/bin/codesign",
                    "-d",
                    "--verbose=4",
                    "--entitlements",
                    ":-",
                    str(path),
                ],
                capture_output=True,
                timeout=5,
                check=True,
            )
            identity = re.search(
                rb"^TeamIdentifier=([A-Z0-9]{10})$", result.stderr, re.MULTILINE
            )
            if not identity or (team and team != identity[1]):
                return False
            team = identity[1]
            entitlements = plistlib.loads(result.stdout) if result.stdout else {}
            expected = (
                plistlib.loads(
                    (Path(__file__).parent / "darwin/Sandbox.entitlements").read_bytes()
                )
                if program == "CurioTreeSandbox"
                else {}
            )
            if entitlements != expected:
                return False
        return True
    except (
        OSError,
        ValueError,
        plistlib.InvalidFileException,
        subprocess.SubprocessError,
    ):
        return False


def command(directory: Path, binary: Path, argv, env, home, data=None):
    # Give the child implicit security-scoped bookmarks only for its temporary
    # workspace and its own account. The negative fixture is deliberately outside.
    private = home.parent / ("." + home.name + "-private")
    private.touch(mode=0o600, exist_ok=False)
    env["CT_DENY"] = str(private)
    env["CT_WORKSPACE"] = str(home)
    if data:
        env["CT_DATABASE"] = str(data.resolve())
    return [str(directory / PROGRAMS[0]), str(binary), *argv]


def exercise(directory: Path, root: Path, binary: Path | None = None) -> bool:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as td:
        home = Path(td).resolve()
        (home / "work").mkdir()
        env = {
            "HOME": str(home),
            "PATH": str(home / "bin"),
            "TMPDIR": str(home),
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
        }
        args = command(
            directory,
            binary or Path("/usr/bin/test"),
            ["--version" if binary else "--ct-probe"],
            env,
            home,
        )
        try:
            result = subprocess.run(
                args,
                env=env,
                cwd=home,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            if binary and result.stdout != b"CT-FAILED\n":
                # The marker precedes exec. An error after that point can be
                # a program failure and is not permission to run it directly.
                require(
                    result.stdout.startswith(b"CT-SANDBOX\n")
                    and result.returncode == 0,
                    "OPENCODE_ISOLATION",
                    503,
                )
            return bool(
                result.returncode == 0
                and result.stdout.startswith(b"CT-SANDBOX\n")
                and (binary or (home / "work/ready").read_text() == "yes")
            )
        finally:
            Path(env["CT_DENY"]).unlink(missing_ok=True)


def compatible(root: Path, binary: Path):
    directory = helper(root) if helper(root).is_dir() else BUNDLE
    require(verify(directory), "OPENCODE_ISOLATION", 503)
    return exercise(directory, root, binary)


def probe(root: Path) -> Component:
    installed = helper(root)
    if not installed.exists() and not BUNDLE.exists():
        return Component(
            name="App Sandbox", status="incompatible", reason="PROGRAM_INCOMPATIBLE"
        )
    directory = installed if installed.is_dir() else BUNDLE
    if not verify(directory):
        return Component(name="App Sandbox", status="error", reason="SIGNATURE_FAILED")
    if not exercise(directory, root):
        return Component(
            name="App Sandbox", status="restricted", reason="SYSTEM_RESTRICTED"
        )
    if directory == BUNDLE:
        return Component(name="App Sandbox", status="missing", installable=True)
    return Component(name="App Sandbox", status="ready")


def install(root: Path, progress: Installation):
    bundled.install(
        BUNDLE,
        helper(root),
        PROGRAMS,
        verify,
        lambda path: exercise(path, root),
        progress,
    )


async def launch(root, binary, argv, env, home, data):
    if data:
        # No writable policy file is granted to the sandbox.
        config = Path(env.pop("OPENCODE_CONFIG"))
        env["OPENCODE_CONFIG_CONTENT"] = config.read_text(encoding="utf-8")
        config.unlink()
    cmd = command(helper(root), binary, argv, env, home, data)
    proc = None
    try:
        proc = await start_process(cmd, env, home)
        assert proc.stdout
        marker = await asyncio.wait_for(proc.stdout.readline(), 10)
        if marker == b"CT-FAILED\n":
            raise LaunchFailure()
        if marker != b"CT-SANDBOX\n":
            raise Fault("OPENCODE_ISOLATION", 503)
        return proc
    except BaseException:
        await stop(proc)
        raise
    finally:
        Path(env["CT_DENY"]).unlink(missing_ok=True)

"""System-owned installation and authorization for the fixed sandbox component."""

import asyncio
import os
import re
import shutil
from pathlib import Path

from db import Fault, require

from .models import Installation, Source
from .policy import Sandbox

# No shell, browser-supplied arguments, paths, or repository changes.
MANAGERS = {
    "apt-get": [
        "--yes",
        "--no-remove",
        "--no-install-recommends",
        "install",
        "bubblewrap",
    ],
    "dnf": ["--assumeyes", "install", "bubblewrap"],
    "zypper": ["--non-interactive", "install", "bubblewrap"],
    "pacman": ["--noconfirm", "-S", "--needed", "bubblewrap"],
    "apk": ["add", "bubblewrap"],
}


def system_binary(name):
    return shutil.which(name, path="/usr/bin:/bin:/usr/sbin:/sbin")


def manager():
    for name in MANAGERS:
        program = system_binary(name)
        if program:
            return name, program
    return None


POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


def wsl_distribution():
    name = os.environ.get("WSL_DISTRO_NAME", "")
    if (
        re.fullmatch(r"[a-zA-Z0-9._-]+", name)
        and Path("/mnt/c/Windows/System32/wsl.exe").is_file()
        and Path(POWERSHELL).is_file()
    ):
        return name
    return None


def terminal_program():
    if os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"):
        return system_binary("x-terminal-emulator")
    return None


def unavailable():
    if not manager():
        return "INSTALL_UNSUPPORTED"
    if os.geteuid() == 0:
        return "INSTALL_AUTH_UNAVAILABLE"
    if system_binary("pkexec"):
        return None
    if system_binary("sudo") and (wsl_distribution() or terminal_program()):
        return None
    return "INSTALL_AUTH_UNAVAILABLE"


async def authorize(command: list[str], progress: Installation):
    """Only the distribution package manager is elevated. Never pipe a password."""
    progress.cancellable = False
    progress.stage = "authorizing"
    pkexec = system_binary("pkexec")
    sudo = system_binary("sudo")
    terminal = terminal_program()
    wsl = wsl_distribution()
    if os.geteuid() == 0:
        raise Fault("INSTALL_AUTH_UNAVAILABLE", 503)
    elif sudo and wsl:
        # WSLg often has no polkit agent. A visible OS terminal handles sudo;
        # neither the application nor its HTTP client can submit credentials.
        args = ["-d", wsl, "--exec", sudo, "--", *command]
        require(
            all(re.fullmatch(r"[a-zA-Z0-9._:/=+-]+", arg) for arg in args),
            "INSTALL_UNSUPPORTED",
            503,
        )
        command = [
            POWERSHELL,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$p = Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\\wsl.exe') "
            + "-ArgumentList '"
            + " ".join(args)
            + "' -PassThru -Wait; exit $p.ExitCode",
        ]
    elif pkexec:
        command = [pkexec, "--disable-internal-agent", *command]
    elif terminal and sudo:
        command = [terminal, "-e", sudo, "--", *command]
    else:
        raise Fault("INSTALL_AUTH_UNAVAILABLE", 503)
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd="/",
        env={
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            **{
                k: v
                for k, v in os.environ.items()
                if k
                in {
                    "DISPLAY",
                    "WAYLAND_DISPLAY",
                    "XAUTHORITY",
                    "LANG",
                    "XDG_RUNTIME_DIR",
                    "DBUS_SESSION_BUS_ADDRESS",
                    "WSL_INTEROP",
                }
            },
        },
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    result = await proc.wait()
    require(result != 126, "INSTALL_DENIED", 503)
    require(result != 127, "INSTALL_AUTH_UNAVAILABLE", 503)
    require(result == 0, "INSTALL_FAILED", 503)


async def install(
    service: Sandbox, source: Source, progress: Installation, *, guard=None
):
    if service.platform == "windows":
        from . import windows

        progress.stage = "verifying"
        progress.source = "bundled"
        await asyncio.to_thread(windows.configure, service.path.parent, progress)
    elif service.platform == "macos":
        from . import macos

        progress.stage = "verifying"
        progress.source = "bundled"
        await asyncio.to_thread(macos.install, service.path.parent, progress)
    elif service.platform in ("linux", "wsl2"):
        selected = manager()
        if not selected:
            raise Fault("INSTALL_UNSUPPORTED", 503)
        name, program = selected
        command = [program, *MANAGERS[name]]
        if name == "apt-get":
            from .debian import package, serve

            candidate = await asyncio.to_thread(package)
            if candidate:
                async with serve(
                    candidate, service.path.parent, source, progress
                ) as proxy:
                    if guard:
                        guard()
                    await authorize([program, "-o", proxy, *MANAGERS[name]], progress)
                return
        progress.source = "system"
        if guard:
            guard()
        await authorize(command, progress)
    else:
        raise Fault("INSTALL_UNSUPPORTED", 503)

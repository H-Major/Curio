"""Validated Linux host tools and private filesystem layout."""

import os
import platform
import signal
import stat
import sys
from contextlib import suppress
from pathlib import Path, PurePosixPath

from sandbox.linux import executable

from ..catalog import LINUX_X64
from ..contract import Layout, Target

HERE = Path(__file__).resolve().parent
PYTHON = "/opt/runtime/bin/python3"
HOME = "/home/ct"
WORK = "/work"
MCP = (PYTHON, "/opt/reader.py", "/run/reader")
SYSTEMD = "/usr/bin/systemd-run"
target = Target(
    system="Linux",
    device_model=LINUX_X64.package,
    paths=Layout(
        home=PurePosixPath(HOME),
        data=PurePosixPath(HOME, ".local/share"),
        work=WORK,
        binaries=PurePosixPath("/bin"),
        packages=PurePosixPath("/opt"),
        reader=MCP,
        operations=(PYTHON, "-ISB", "/opt/operations.py"),
        inputs="/inputs.json",
        attachments=PurePosixPath("/inputs"),
        outputs=PurePosixPath("/outputs"),
        install="python3 -m pip install",
    ),
)


def machine():
    if sys.platform != "linux" or platform.machine() != LINUX_X64.arch:
        return None
    return "wsl2" if "microsoft" in platform.release().lower() else "linux"


def trusted_file(path):
    try:
        item = Path(path).resolve(strict=True)
        return (
            item.is_file()
            and os.access(item, os.X_OK)
            and all(
                p.stat().st_uid == 0 and not p.stat().st_mode & 0o022
                for p in [item, *item.parents]
            )
            and not item.stat().st_mode & (stat.S_ISUID | stat.S_ISGID)
        )
    except OSError:
        return False


def installed():
    bwrap = executable()
    return bool(
        machine()
        and os.getuid() != 0
        and bwrap
        and trusted_file(bwrap)
        and trusted_file(SYSTEMD)
        and Path(f"/run/user/{os.getuid()}/bus").is_socket()
        and Path("/sys/fs/cgroup/cgroup.controllers").is_file()
        and Path("/lib/x86_64-linux-gnu/libseccomp.so.2").is_file()
    )


def load_identity(context, pem):
    """The private TLS key never touches a persistent file."""
    with os.fdopen(os.memfd_create("ephemeral", os.MFD_CLOEXEC), "wb") as fp:
        fp.write(pem)
        fp.flush()
        context.load_cert_chain(f"/proc/self/fd/{fp.fileno()}")


def kill(proc):
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)


def limit_exit(status):
    return status in (-9, -24, -25, 137, 152, 153)


def environment():
    return {
        "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
    }

"""Validated POSIX host tools and private filesystem layout."""

import os
import platform
import stat
import sys
import tempfile
from pathlib import Path

from . import ipc

sweep = ipc.sweep


def machine():
    if sys.platform == "darwin":
        return "macos-arm64" if platform.machine().lower() == "arm64" else None
    if sys.platform != "linux":
        return None
    if platform.machine().lower() in ("aarch64", "arm64"):
        return "linux-arm64" if "microsoft" not in platform.release().lower() else None
    if platform.machine() != "x86_64":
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
    return bool(machine() and os.getuid() != 0 and Path(sys.executable).is_file())


def load_identity(context, pem):
    with tempfile.NamedTemporaryFile() as stream:
        stream.write(pem)
        stream.flush()
        context.load_cert_chain(stream.name)


def limit_exit(status):
    return status in (-9, -24, -25, 137, 152, 153)

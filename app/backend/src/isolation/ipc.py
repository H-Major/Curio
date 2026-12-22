"""Temporary handshake sockets. Never stage credentials in these directories."""

import os
import re
import stat
import sys
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

ROOT = Path("/tmp")
MARKER = ".curio-ipc-v1"
NAMES = re.compile(r"(?:hosts|nsswitch|parent|operations|service(?:[1-9]|1[0-2]))")
# Only the disposable acceptance interpreter sets this, before starting any work.
NAMESPACE = ""


def acceptance_namespace(folder: Path):
    if not re.fullmatch("run-[0-9a-f]{32}", folder.name):
        raise ValueError("invalid exercise")
    return "hq-" + folder.name[4:] + "-"


def scope_name():
    return f"curio-{NAMESPACE}{uuid4().hex}.scope"


def prefix(namespace=None):
    return f"ct-ipc-{os.getuid()}-{NAMESPACE if namespace is None else namespace}"


@contextmanager
def handshake():
    with tempfile.TemporaryDirectory(
        prefix=f"{prefix()}{os.getpid()}-", dir=ROOT
    ) as folder:
        root = Path(folder)
        (root / MARKER).touch(mode=0o600, exist_ok=False)
        yield root


def abandoned(root, pid):
    if pid <= 0:
        return
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pass
    else:
        return
    # Only our private, marked, dead-owner handshakes. Do not follow a link
    # or recurse into anything, including directories created by other apps.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            return
        marker = os.stat(MARKER, dir_fd=fd, follow_symlinks=False)
        if (
            marker.st_uid != os.getuid()
            or not stat.S_ISREG(marker.st_mode)
            or marker.st_nlink != 1
            or marker.st_size
        ):
            return
        entries = set(os.listdir(fd))
        entries.remove(MARKER)
        for name in entries:
            if not NAMES.fullmatch(name):
                return
            item = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if item.st_uid != os.getuid() or not (
                stat.S_ISSOCK(item.st_mode) or stat.S_ISREG(item.st_mode)
            ):
                return
        for name in entries:
            os.unlink(name, dir_fd=fd)
        os.unlink(MARKER, dir_fd=fd)
        if os.path.samestat(info, root.lstat()):
            root.rmdir()
    finally:
        os.close(fd)


def sweep(namespace=None):
    if sys.platform != "linux":
        return
    pattern = re.compile(prefix(namespace) + r"([1-9][0-9]{0,7})-[0-9a-z_]{8}")
    with os.scandir(ROOT) as entries:
        for entry in entries:
            match = pattern.fullmatch(entry.name)
            if match:
                with suppress(OSError, KeyError):
                    abandoned(Path(entry.path), int(match[1]))

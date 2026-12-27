"""Recover only marked, private native runtime folders left by a dead owner."""

import os
import re
import secrets
import shutil
import stat
import tempfile
from contextlib import suppress
from pathlib import Path

from private_files import is_link

MARK = ".curio-runtime-v1"
NAME = re.compile(r"curio-(?:run|read|compute)-([1-9][0-9]{0,9})-([0-9a-f]{32})")


def parent():
    # Keep POSIX socket addresses short, including inside a deep instance.
    return Path(tempfile.gettempdir() if os.name == "nt" else "/tmp")


def path(kind):
    return parent() / f"curio-{kind}-{os.getpid()}-{secrets.token_hex(16)}"


def initialize(root):
    root.mkdir(mode=0o700)
    try:
        with (root / MARK).open("x", encoding="ascii") as marker:
            marker.write(root.name)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def remove(root):
    def readonly(function, name, error):
        if os.name != "nt" or not isinstance(error, PermissionError):
            raise error
        # Windows read-only attributes can prevent deleting a staged copy.
        file = Path(name)
        info = file.lstat()
        if is_link(file) or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
            raise error
        file.chmod(0o600)
        function(name)

    with suppress(OSError):
        shutil.rmtree(root, onexc=readonly)


def dead(pid):
    if os.name == "nt":
        from importlib import import_module

        api = import_module("win32api")
        try:
            api.OpenProcess(0x1000, False, pid).Close()
        except api.error as exc:
            return exc.winerror == 87
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
    return False


def sweep():
    from identity.storage import StorageError, require_owned

    for root in parent().glob("curio-*-*-*"):
        if not (match := NAME.fullmatch(root.name)):
            continue
        with suppress(OSError, OverflowError, StorageError):
            if not dead(int(match[1])):
                continue
            require_owned(root)
            info = root.lstat()
            if not stat.S_ISDIR(info.st_mode) or (
                os.name != "nt" and info.st_mode & 0o077
            ):
                continue
            marker = root / MARK
            require_owned(marker)
            tag = marker.lstat()
            if (
                stat.S_ISREG(tag.st_mode)
                and tag.st_nlink == 1
                and tag.st_size == len(root.name)
                and marker.read_bytes() == root.name.encode()
                and os.path.samestat(info, root.lstat())
            ):
                remove(root)


def clean():
    return not any(
        NAME.fullmatch(root.name) and (root / MARK).is_file()
        for root in parent().glob(f"curio-*-{os.getpid()}-*")
    )

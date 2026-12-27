"""Recover only marked, private native runtime folders left by a dead owner."""

import os
import re
import secrets
import shutil
import stat
import tempfile
import time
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
        if (
            is_link(file)
            or info.st_nlink != 1
            or not stat.S_ISREG(info.st_mode)
            or not info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        ):
            raise error
        file.chmod(0o600)
        function(name)

    with suppress(OSError, ValueError):
        if os.name != "nt":
            shutil.rmtree(root)
            return
        from windows_files import extended

        # Even a short TEMP can contain a wheel tree deeper than MAX_PATH.
        root = extended(root)
        # Closing a Job can finish before the last CLI releases its DLLs or
        # database. Never retry against a different directory at the same path.
        original = root.lstat()
        for delay in (0, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8):
            if delay:
                time.sleep(delay)
            if is_link(root) or not os.path.samestat(original, root.lstat()):
                return
            try:
                shutil.rmtree(root, onexc=readonly)
                return
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 145):
                    return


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

"""Local Windows paths. Check drive type before inspecting any path component."""

import os
import re
from contextlib import ExitStack, contextmanager
from importlib import import_module
from pathlib import Path, PureWindowsPath


def component(name: str) -> bool:
    return bool(
        name
        and not name.endswith((" ", "."))
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and not PureWindowsPath(name).is_reserved()
    )


def local(path: PureWindowsPath) -> bool:
    # Reject UNC, device namespaces and drive-relative paths before any I/O.
    if not re.fullmatch(r"[A-Za-z]:\\", path.anchor) or not all(
        component(name) for name in path.parts[1:]
    ):
        return False
    return import_module("win32file").GetDriveType(path.anchor) == 3  # DRIVE_FIXED


def checked(path: Path):
    if not local(PureWindowsPath(path)):
        raise ValueError("Expected a local path")


def _pin(stack, path, directory):
    api = import_module("win32file")
    # Pin every parent against rename/replacement. Deny writers on the leaf.
    flags = 0x00200000 | (0x02000000 if directory else 0)
    handle = api.CreateFile(
        str(path),
        0x80 if directory else api.GENERIC_READ,
        api.FILE_SHARE_READ | (api.FILE_SHARE_WRITE if directory else 0),
        None,
        api.OPEN_EXISTING,
        flags,
        None,
    )
    stack.callback(handle.Close)
    info = api.GetFileInformationByHandle(handle)
    if (
        info[0] & 0x400
        or bool(info[0] & 0x10) != directory
        or (not directory and info[7] != 1)
    ):
        raise ValueError("Unexpected file type or link")
    return handle


@contextmanager
def pinned(path: Path, *, directory=False):
    """Retain no-delete handles while the caller uses the verified path."""
    checked(path)
    api = import_module("pywintypes")
    with ExitStack() as stack:
        try:
            for parent in reversed(path.parents):
                if parent.name:
                    _pin(stack, parent, True)
            handle = _pin(stack, path, directory)
        except api.error as exc:
            if exc.winerror in (2, 3):
                raise FileNotFoundError(str(path)) from None
            raise PermissionError("Cannot pin local file") from None
        yield handle


def open_regular(path: Path):
    """Transfer a pinned read handle to the CRT without reopening the name."""
    with pinned(path) as handle:
        fd = import_module("msvcrt").open_osfhandle(
            int(handle),
            os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0),
        )
        handle.Detach()
        return fd


def publish(temp: Path, path: Path):
    """The file has already been flushed. Request write-through on replacement."""
    if temp.parent != path.parent:
        raise ValueError("Unexpected staging directory")
    api = import_module("win32file")
    with pinned(path.parent, directory=True):
        try:
            api.MoveFileEx(str(temp), str(path), 0x1 | 0x8)
        except import_module("pywintypes").error as exc:
            raise OSError("Cannot commit Windows file") from exc

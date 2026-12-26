"""Native file operations for program discovery and verified snapshot imports.

These run before a program may execute. Reading a candidate never grants it
permission to run on the host.
"""

import os
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

from db import require
from private_files import is_link
from windows_files import io_path

from . import projection

INVALID = "PROGRAM_INCOMPATIBLE"
MAX_BYTES = 1024**3
EXE = ".exe" if os.name == "nt" else ""
SCRIPT_SUFFIXES = (".cmd",) if os.name == "nt" else ()
USE_PROJECTION = os.name == "posix"


def reserved(path: Path) -> bool:
    return os.name == "posix" and path.parts[1:2] in {
        ("proc",),
        ("dev",),
        ("sys",),
        ("run",),
    }


def indirect(path: Path) -> bool:
    return os.name == "nt" and is_link(path)


def regular(path: Path):
    path = io_path(path)
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and not indirect(path)
        and info.st_nlink == 1
        and info.st_size <= MAX_BYTES,
        INVALID,
        422,
    )
    if os.name == "posix":
        require(
            info.st_uid in (0, os.getuid()) and not info.st_mode & 0o6022,
            "PROGRAM_PERMISSION",
            422,
        )
    return info


def stamp(info):
    if os.name == "nt":
        # CPython infers executable bits from the *name* only on stat(path).
        # The CRT's fstat also reports a different legacy ctime. Use the same
        # volume, file ID, birth and modification times for both observations.
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode & ~0o111,
            info.st_nlink,
            info.st_birthtime_ns,
            info.st_mtime_ns,
            info.st_size,
        )
    return projection.identity(info)


def checked_parent(path: Path, *, managed: bool):
    path = io_path(path)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not is_link(path), INVALID, 422)
    if os.name == "nt" and managed:
        from identity.storage import require_owned

        require_owned(path)
    if os.name == "posix":
        require(
            (info.st_uid == os.getuid() or (not managed and info.st_uid == 0))
            and not info.st_mode & 0o022,
            "PROGRAM_PERMISSION",
            422,
        )


def checked_tree(root: Path, target: Path):
    checked_parent(root.parent, managed=True)
    checked_parent(root, managed=True)
    for part in target.parent.relative_to(root).parts:
        root /= part
        checked_parent(root, managed=True)


def read_file(path, identity):
    # Never follow a leaf link swapped in after lstat, or block on a FIFO.
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    if os.name == "nt":
        from windows_files import open_regular

        package = None
        if (
            path.name in ("codex.exe", "codex-code-mode-host.exe")
            and path.parts[-3:-1] == ("app", "resources")
            and len(path.parts) in (6, 7)
            and path.parents[3].parts[1:]
            in (("WindowsApps",), ("Program Files", "WindowsApps"))
            and path.parents[2].name.startswith("OpenAI.Codex_")
            and path.parents[2].name.endswith("__2p2nqsd0c76g0")
        ):
            package = path.parents[2]
        fd = open_regular(path, package=package)
    else:
        fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        require(
            stat.S_ISREG(opened.st_mode) and stamp(opened) == identity,
            "PROGRAM_CHANGED",
        )
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def snapshot_digest(path: Path) -> str:
    info = regular(path)
    require(
        info.st_uid == os.getuid() and not info.st_mode & 0o222,
        "PROGRAM_PERMISSION",
        422,
    )
    result = projection.rehash(str(path), stamp(info))
    require(stamp(regular(path)) == stamp(info), "PROGRAM_CHANGED")
    return result.hex()


def seal(root: Path, path: Path):
    """Only called on newly unpacked binaries, never the user's original."""
    if os.name == "posix":
        checked_tree(root, path)
        info = regular(path)
        require(info.st_uid == os.getuid(), "INSTALL_INTEGRITY", 503)
        with read_file(path, stamp(info)) as stream:
            os.fchmod(stream.fileno(), 0o500 if info.st_mode & 0o111 else 0o400)


def write_copy(handles, source, target, executable, expected):
    info = regular(source)
    require(expected is None or stamp(info) == expected, "PROGRAM_CHANGED")
    expected = stamp(info)
    target = io_path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with read_file(source, expected) as stream:
        out = handles.enter_context(target.open("xb"))
        remaining = info.st_size
        while chunk := stream.read(min(1024**2, remaining + 1)):
            remaining -= len(chunk)
            require(remaining >= 0, "PROGRAM_CHANGED")
            out.write(chunk)
        require(
            remaining == 0 and stamp(os.fstat(stream.fileno())) == expected,
            "PROGRAM_CHANGED",
        )
        out.flush()
        if os.name == "posix":
            os.fchmod(out.fileno(), 0o500 if executable else 0o400)
        return out.fileno()


def copied(source: Path, target: Path, executable=True, *, expected=None):
    with ExitStack() as handles:
        fd = write_copy(handles, source, target, executable, expected)
        os.fsync(fd)
    if os.name != "posix":
        io_path(target).chmod(0o500 if executable else 0o400)


def batch_limit():
    if sys.platform != "linux":
        return 1
    import resource

    soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if soft == resource.RLIM_INFINITY:
        return 64
    used = len(os.listdir("/proc/self/fd"))
    # Re-evaluate between batches. Preserve at least seven eighths of spare
    # descriptors for live operations and leave room for cleanup on failure.
    require(soft - used >= 16, "VERSION_BUSY")
    return max(1, min(64, (soft - used) // 8))


def protect_key(fd: int, path: Path):
    if os.name == "nt":
        from identity.storage import require_owned

        require_owned(path)
    else:
        os.fchmod(fd, 0o600)


def sync_directory(directory: Path):
    fd = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_snapshot(folder: Path):
    if sys.platform != "linux":
        return

    def failed(error):
        raise error

    # Sync only the imported subtree and its two private parent entries.
    for directory, _, _ in os.walk(folder, topdown=False, onerror=failed):
        sync_directory(Path(directory))
    sync_directory(folder.parent)
    sync_directory(folder.parent.parent)

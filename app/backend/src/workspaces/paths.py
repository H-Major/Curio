"""Filesystem boundaries shared by enrollment, verified installation and erasure."""

import hashlib
import os
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from db import canonical_id, require
from identity.storage import require_owned
from private_files import is_link


def validate(value):
    require(value, "WORKSPACE_UNAVAILABLE", 503)


def identity(raw: str) -> str:
    require(canonical_id(raw), "PERMISSION_DENIED", 403)
    return raw


def directory(path: Path, *, create=False, private=True, boundary=False) -> Path:
    validate(".." not in path.parts and not any(is_link(p) for p in path.parents))
    if create and not os.path.lexists(path):
        path.mkdir(mode=0o700)
    validate(not is_link(path))
    info = path.lstat()
    validate(
        stat.S_ISDIR(info.st_mode)
        and (boundary or info.st_dev == path.parent.stat().st_dev)
    )
    require_owned(path)
    if os.name != "nt" and private:
        validate(not info.st_mode & 0o077)
    return path


def file(path: Path):
    validate(not is_link(path))
    info = path.lstat()
    validate(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_dev == path.parent.stat().st_dev
    )
    require_owned(path)
    return info


def users(root: Path, *, create=False) -> Path:
    return directory(root / "users", create=create)


def home(root: Path, user_id: str) -> Path:
    return directory(users(root) / identity(user_id))


def walk(path: Path) -> Iterator[Path]:
    """Reject links, devices, cross-filesystem grafts, sockets and hard links."""
    yield directory(path, private=False)
    for child in sorted(path.iterdir()):
        validate(not is_link(child))
        if stat.S_ISDIR(child.lstat().st_mode):
            yield from walk(child)
        else:
            file(child)
            yield child


def contents(path: Path) -> Iterator[Path]:
    for child in walk(path):
        if child.is_file():
            yield child


def tree_io(path: Path) -> Path:
    """Open an internal tree whose descendants may exceed the Win32 path limit."""
    if os.name == "nt":
        from windows_files import extended

        # Validate the ordinary local path before producing the internal name.
        return extended(path)
    return path


def check_tree(path: Path):
    for _ in contents(tree_io(path)):
        pass


def sync(path: Path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def sync_tree(path: Path):
    for item in reversed(list(walk(tree_io(path)))):
        sync(item)


@contextmanager
def reader(path: Path):
    expected = file(path)
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(fd, "rb") as stream:
        validate(os.path.samestat(expected, os.fstat(stream.fileno())))
        yield stream
        after = file(path)
        validate(
            os.path.samestat(expected, after)
            and expected.st_size == after.st_size
            and expected.st_mtime_ns == after.st_mtime_ns
        )


def checksum(path: Path) -> str:
    with reader(path) as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def copy_file(source: Path, target: Path):
    with reader(source) as src, target.open("xb") as dst:
        if os.name != "nt":
            target.chmod(0o600)
        shutil.copyfileobj(src, dst, 1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
    validate(checksum(source) == checksum(target))


def remove_tree(path: Path):
    target = tree_io(path)
    if os.path.lexists(target):
        check_tree(path)

        def retry(fn, name, error):
            # Read-only attachment objects on Windows.
            if isinstance(error, PermissionError) and fn in (os.unlink, os.remove):
                file(Path(name))
                os.chmod(name, 0o600)
                fn(name)
            else:
                raise error

        shutil.rmtree(target, onexc=retry)
        validate(not os.path.lexists(target))
        sync(path.parent)

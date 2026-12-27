"""File primitives shared by the offline operator and the single service process."""

import json
import os
import stat
import tempfile
import threading
from functools import wraps
from pathlib import Path
from uuid import UUID

from identity.storage import require_owned
from private_files import is_link

# SystemStore holds the interprocess lock. Inside one process all disk CAS
# operations (including first-use key creation) are short synchronous sections.
gate = threading.RLock()


class VaultError(RuntimeError):
    def __init__(self, code: str = "VAULT_UNAVAILABLE"):
        self.code = code
        super().__init__(code)


def check(ok, code="VAULT_UNAVAILABLE"):
    if not ok:
        raise VaultError(code)


def protected(func):
    """Do not propagate validation inputs, storage paths or library exceptions."""

    @wraps(func)
    def call(*args, **kwargs):
        try:
            with gate:
                return func(*args, **kwargs)
        except VaultError:
            raise
        except Exception:  # noqa: BLE001 - keep secrets out of errors
            raise VaultError() from None

    return call


def owner(value: str):
    check(str(UUID(value)) == value)
    return value


def check_path(path: Path):
    check(path.is_absolute() and ".." not in path.parts)
    check(not any(is_link(part) for part in (*path.parents, path)))


def directory(path: Path, *, create=False, private=True):
    check_path(path)
    if create and not path.exists():
        path.mkdir(mode=0o700)
    require_owned(path)
    mode = path.lstat().st_mode
    check(stat.S_ISDIR(mode))
    check(os.name == "nt" or not mode & (0o077 if private else 0o022))
    return path


def regular(path: Path, *, private=True):
    check_path(path)
    info = path.lstat()
    require_owned(path)
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    check(os.name == "nt" or not info.st_mode & (0o077 if private else 0o022))
    return info


def read(path: Path, *, private=True, limit=16 * 1024**2, allow_empty=False) -> bytes:
    info = regular(path, private=private)
    minimum = 0 if allow_empty and not private else 1
    check(minimum <= info.st_size <= limit)
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(fd, "rb") as f:
        check(os.path.samestat(os.fstat(fd), info))
        value = f.read(info.st_size + 1)
        check(len(value) == info.st_size)
        return value


def encode(obj) -> bytes:
    return json.dumps(
        obj, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def decode(raw: str | bytes):
    return json.loads(raw, object_pairs_hook=_unique)


def sync(directory: Path):
    if os.name != "nt":
        fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write(path: Path, data, *, new=False):
    """Durably install private JSON, never overwrite a file on first use."""
    content = encode(data)
    check(len(content) <= 16 * 1024**2)
    directory(path.parent)
    check_path(path)
    if path.exists():
        regular(path)
        check(not new)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    temp = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as f:
            regular(temp)
            check(f.write(content) == len(content))
            f.flush()
            os.fsync(fd)
        if new:
            os.link(temp, path)
            temp.unlink()
        else:
            temp.replace(path)
        sync(path.parent)
    finally:
        temp.unlink(missing_ok=True)

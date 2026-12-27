"""A canonical, uncompressed tar stream inside age. No plaintext archive on disk."""

import hashlib
import io
import os
import shutil
import stat
import tarfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path, PurePosixPath, PureWindowsPath

from personal_credentials.safe import check
from workspaces import paths

# Only current account data. An old migration source may contain plaintext
# legacy credentials. Never recursively capture a deployment or user home.
age = import_module("pyrage")
FILES = (".identity.lock", ".identity.secret", "public-domains.json", "system.sqlite3")
TREES = ("credential-system", "programs", "users")
_BLOCK = 1024 * 1024


def entries(root: Path, *, checkpointed=True):
    for name in FILES:
        path = root / name
        if name != "public-domains.json" or os.path.lexists(path):
            paths.file(path)
            yield path
    for name in TREES:
        folder = root / name
        if name == "users" or os.path.lexists(folder):
            for path in paths.walk(folder):
                # The exclusive freeze has checkpointed these databases.
                if checkpointed and path.name.endswith(("-wal", "-shm")):
                    db = path.with_name(path.name[:-4])
                    if db == root / "credential-system/nonce.sqlite3" or (
                        db.name == "learning.sqlite3"
                        and db.parent.parent == root / "users"
                    ):
                        check(path.name.endswith("-shm") or not path.stat().st_size)
                        continue
                yield path


def member(name: str, *, directory: bool):
    posix = PurePosixPath(name)
    check(
        len(name.encode("utf-8")) <= 4096
        and posix.parts
        and not posix.is_absolute()
        and str(posix) == name
        and ".." not in posix.parts
        and not any(c in name for c in ("\\", ":", "\0"))
        and all(
            not part.endswith((".", " ")) and not PureWindowsPath(part).is_reserved()
            for part in posix.parts
        )
        and (
            (not directory and name in FILES)
            or (posix.parts[0] in TREES and (directory or len(posix.parts) > 1))
        )
    )
    return posix.parts


class Summary(io.BufferedIOBase):
    """Hash exactly the tar stream sent to the offline custodian."""

    def __init__(self, stream=None, *, limit=None):
        super().__init__()
        self.limit = limit
        self.digest = hashlib.sha256()
        self.length = 0
        self.stream = stream

    def write(self, data):
        self.digest.update(data)
        self.length += len(data)
        check(self.limit is None or self.length <= self.limit)
        if self.stream is not None:
            check(self.stream.write(data) == len(data))
        return len(data)

    def result(self):
        return {"sha256": self.digest.hexdigest(), "length": self.length}


def pack(root: Path, pipe=None, *, seal: bytes | None = None):
    root = paths.tree_io(root)
    summary = Summary(pipe)
    with tarfile.open(mode="w|", fileobj=summary, bufsize=_BLOCK) as archive:
        for path in entries(root):
            info = path.lstat()
            directory = stat.S_ISDIR(info.st_mode)
            name = path.relative_to(root).as_posix()
            member(name, directory=directory)
            item = tarfile.TarInfo(name)
            item.mode = info.st_mode & 0o700
            check(item.mode & 0o400 and not info.st_mode & 0o7000)
            if directory:
                check(item.mode & 0o100)
                item.type = tarfile.DIRTYPE
                archive.addfile(item)
            elif name == ".identity.lock" and seal is not None:
                # On Windows the owning handle holds a mandatory byte lock.
                item.size = len(seal)
                check(item.size == info.st_size)
                archive.addfile(item, io.BytesIO(seal))
            else:
                item.size = info.st_size
                with paths.reader(path) as source:
                    archive.addfile(item, source)
    return summary.result()


def unpack(pipe, root: Path, limit: int):
    # No extractall. Never honor ownership, devices, links, extended
    # permissions, absolute paths or implicit/duplicate parent entries.
    root = paths.tree_io(root)
    directories = []
    with tarfile.open(mode="r|", fileobj=pipe, bufsize=_BLOCK) as archive:
        for item in archive:
            check(
                item.type in (tarfile.REGTYPE, tarfile.DIRTYPE) and not item.issparse()
            )
            check(0 <= item.size <= limit and 0 <= item.mode <= 0o700)
            check(item.mode == item.mode & 0o700 and item.mode & 0o400)
            parts = member(item.name, directory=item.isdir())
            dest = root.joinpath(*parts)
            check(dest.is_relative_to(root) and dest != root)
            paths.directory(dest.parent, private=False)
            if item.isdir():
                check(not item.size and item.mode & 0o100)
                dest.mkdir(mode=0o700)
                directories.append((dest, item.mode))
                continue
            limit -= item.size
            stream = archive.extractfile(item)
            check(stream is not None)
            assert stream is not None
            with stream, dest.open("xb") as output:
                shutil.copyfileobj(stream, output, _BLOCK)
                output.flush()
                check(output.tell() == item.size)
                dest.chmod(item.mode)
                os.fsync(output.fileno())
    # age verifies the end of the encrypted stream. A tar end marker alone
    # cannot stand in for successful authenticated decryption.
    while pipe.read(_BLOCK):
        pass
    for folder, mode in reversed(directories):
        folder.chmod(mode)
        paths.sync(folder)
    paths.sync(root)


@contextmanager
def channel():
    first, second = os.pipe()
    with os.fdopen(first, "rb") as reader, os.fdopen(second, "wb") as writer:
        yield reader, writer


def encrypt(root: Path, output, recipient, seal: bytes):
    # Closing either side on failure unblocks the peer before joining it.
    with ThreadPoolExecutor(1) as pool, channel() as (reader, writer):

        def produce():
            with writer:
                return pack(root, writer, seal=seal)

        pending = pool.submit(produce)
        with reader:
            age.encrypt_io(reader, output, [recipient])
        return pending.result()


def decrypt(source, root: Path, key, limit: int):
    with ThreadPoolExecutor(1) as pool, channel() as (reader, writer):

        def produce():
            with writer:
                age.decrypt_io(source, writer, [key])

        pending = pool.submit(produce)
        with reader:
            unpack(reader, root, limit)
        pending.result()

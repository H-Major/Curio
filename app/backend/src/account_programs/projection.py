"""Reusable enumeration of one reviewed npm source and its private copy.

The cache removes repeated pathlib / metadata serialization for thousands of
entries. It never substitutes a timestamp for the SHA-256 of executable data.
"""

import hashlib
import os
import stat
from itertools import islice
from operator import attrgetter
from pathlib import Path

from db import require

from .qualification import DSH_TREE

identity = attrgetter(
    "st_dev",
    "st_ino",
    "st_mode",
    "st_nlink",
    "st_uid",
    "st_gid",
    "st_ctime_ns",
    "st_mtime_ns",
    "st_size",
)


def rehash(path: str, expected) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        require(identity(os.fstat(fd)) == expected, "PROGRAM_CHANGED")
        size = expected[-1]
        sha = hashlib.sha256()
        remaining = size
        while chunk := os.read(fd, min(1024**2, remaining + 1)):
            remaining -= len(chunk)
            require(remaining >= 0, "PROGRAM_CHANGED")
            sha.update(chunk)
        require(
            remaining == 0 and identity(os.fstat(fd)) == expected,
            "PROGRAM_CHANGED",
        )
        return sha.digest()
    finally:
        os.close(fd)


class Projection:
    def __init__(self, base: Path, snapshot: bool):
        self.base = base
        self.snapshot = snapshot
        self.directories: list[tuple[str, tuple, frozenset[str]]] = []
        self.excluded: list[tuple[str, tuple]] = []
        self.files: list[tuple[str, tuple, bytes]] = []

    def directory(self, path, before, entries):
        require(
            stat.S_ISDIR(before.st_mode)
            and (
                before.st_uid == os.getuid()
                or (not self.snapshot and before.st_uid == 0)
            )
            and not before.st_mode & 0o022
            and identity(path.lstat()) == identity(before),
            "PROGRAM_PERMISSION",
            422,
        )
        self.directories.append(
            (str(path), identity(before), frozenset(entry.name for entry in entries))
        )

    def exclude(self, entry):
        # An excluded non-directory must not turn into a traversable directory.
        self.excluded.append((entry.path, identity(entry.stat(follow_symlinks=False))))

    def file(self, path, info):
        if self.snapshot:
            require(
                info.st_uid == os.getuid() and not info.st_mode & 0o222,
                "PROGRAM_PERMISSION",
                422,
            )
        expected = identity(info)
        checksum = rehash(str(path), expected)
        self.files.append((str(path), expected, checksum))
        return checksum.hex()

    def matches(self):
        # Scan every directory, including empty directories. Bound new entries
        # even when the directory was concurrently replaced.
        for path, expected, names in self.directories:
            if identity(os.lstat(path)) != expected:
                return False
            with os.scandir(path) as entries:
                if frozenset(e.name for e in islice(entries, len(names) + 1)) != names:
                    return False
        for path, expected in self.excluded:
            if identity(os.lstat(path)) != expected:
                return False
        for path, expected, checksum in self.files:
            if identity(os.lstat(path)) != expected:
                return False
            require(rehash(path, expected) == checksum, "PROGRAM_CHANGED")
        return True


# Publish only after complete enumeration and exact qualification of the tree.
# Concurrent readers hold a stable reference even if an import replaces it.
_reviewed: dict[bool, Projection] = {}


def cached(path: Path, snapshot: bool) -> str | None:
    tree = _reviewed.get(snapshot)
    if tree and tree.base == path and tree.matches():
        return DSH_TREE
    return None


def remember(tree: Projection, digest: str):
    if digest == DSH_TREE:
        _reviewed[tree.snapshot] = tree


def copy_plan(source: Path, digest: str):
    """The copy still compares every opened file and rehashes the destination."""
    tree = _reviewed.get(False)
    if tree and tree.base == source and digest == DSH_TREE:
        return (
            (Path(path).relative_to(source), expected)
            for path, expected, _ in tree.files
        )
    return None

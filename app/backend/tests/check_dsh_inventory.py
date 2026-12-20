"""Measure the qualified npm projection in a disposable, isolated test home.

Pass the reviewed dsh bin.js (or its bin/dsh symlink) as the sole argument.
Only reads the distribution. No user settings, subprocess or network access.
"""

import hashlib
import os
import sys
import time
from operator import attrgetter
from pathlib import Path

from account_programs.inventory import digest, npm_files
from account_programs.qualification import DSH_TREE

stamp = attrgetter(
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


def elapsed(stage, start):
    now = time.monotonic()
    print(f"{stage}: {now - start:.3f}s", flush=True)
    return now


def benchmark(path: Path):
    start = time.monotonic()
    assert digest(path, True) == DSH_TREE
    start = elapsed("cold", start)
    assert digest(path, True) == DSH_TREE
    start = elapsed("recheck", start)
    files = [
        (str(path / r), stamp((path / r).lstat()), bytes.fromhex(d))
        for r, d in npm_files(path)
    ]
    directories = {os.path.dirname(filename) for filename, _, _ in files}
    folders = [(p, stamp(os.lstat(p)), frozenset(os.listdir(p))) for p in directories]
    start = elapsed("read approved file list", start)
    for filename, metadata, names in folders:
        assert stamp(os.lstat(filename)) == metadata
        assert frozenset(os.listdir(filename)) == names
    start = elapsed("compare directories", start)
    for filename, metadata, _ in files:
        assert stamp(os.lstat(filename)) == metadata
    start = elapsed("compare files", start)
    for filename, metadata, checksum in files:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            assert stamp(os.fstat(fd)) == metadata
            sha = hashlib.sha256()
            while chunk := os.read(fd, min(1024**2, metadata[-1] + 1)):
                sha.update(chunk)
            assert sha.digest() == checksum
            assert stamp(os.fstat(fd)) == metadata
        finally:
            os.close(fd)
    elapsed("reread and hash", start)


if __name__ == "__main__":
    benchmark(Path(sys.argv[1]).resolve(strict=True).parent.parent)

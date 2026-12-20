"""Offline assertions for a stopped synthetic instance. This is not a restore tool."""

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from db import ROOT, migrate

BASELINE = "1df33f6ecd97d2a910fea8e622cc20e24f44b447"
SOURCE_DIGEST = "ff640422541b139e94710416229b04e7d5be97f7f9e71757bed6bcd15ee27a20"


def manifest(root):
    """Include paths outside the migration allowlist, key files and empty folders."""
    assert root.is_dir() and not root.is_symlink()
    result = {}
    for p in sorted(root.rglob("*")):
        info = p.lstat()
        name = p.relative_to(root).as_posix()
        if stat.S_ISDIR(info.st_mode):
            result[name + "/"] = None
            continue
        assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        with p.open("rb") as stream:
            result[name] = (
                info.st_size,
                hashlib.file_digest(stream, "sha256").digest(),
                # In the oldest backup format mtime is the creation date.
                info.st_mtime_ns if p.parent.name == "backups" else None,
            )
    return result


def duplicate(source, destination, expected):
    """Never merge with an existing destination, even if it looks empty."""
    assert manifest(source) == expected
    shutil.copytree(source, destination)
    assert manifest(destination) == manifest(source) == expected
    return destination


@contextmanager
def inspect_db(path):
    # Private scratch so SQLite can rebuild shared memory without ever writing
    # to the offline evidence. immutable=1 would ignore committed WAL pages.
    with tempfile.TemporaryDirectory() as scratch:
        probe = Path(scratch) / path.name
        for suffix in ("", "-wal", "-journal"):
            item = path.with_name(path.name + suffix)
            if not suffix or item.exists():
                shutil.copyfile(item, probe.with_name(probe.name + suffix))
        with closing(sqlite3.connect(probe.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            yield db


def receipt(db):
    """Independent key / row digest for each table, before any business writes."""
    names = db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    result = {}
    for (name,) in names:
        assert name.isidentifier()
        columns = db.execute(f'PRAGMA table_info("{name}")').fetchall()
        key = [v[0] for v in sorted(columns, key=lambda col: col[5]) if v[5]]
        assert key
        rows = db.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
        keys = sorted([tuple(row[i] for i in key) for row in rows])
        result[name] = (
            len(rows),
            hashlib.sha256(json.dumps(keys).encode()).digest(),
            hashlib.sha256(json.dumps(rows).encode()).digest(),
        )
    return result


def historical_program(root, env):
    """Extract only the pinned former DB layer. A shallow checkout must fail here."""

    def git(*args):
        return subprocess.check_output(
            ["git", "--no-replace-objects", *args], cwd=ROOT, env=env, timeout=20
        )

    listing = git(
        "ls-tree",
        "-r",
        "--name-only",
        BASELINE,
        "--",
        "alembic.ini",
        "src/db.py",
        "src/selectable.py",
        "migrations",
    )
    check = hashlib.sha256()
    payload = {}
    for name in sorted(listing.decode().splitlines()):
        if name.endswith((".py", ".ini")):
            data = git("cat-file", "blob", BASELINE + ":app/backend/" + name)
            check.update(name.encode() + b"\0")
            check.update(hashlib.sha256(data).digest())
            payload[name] = data
    if check.hexdigest() != SOURCE_DIGEST:
        raise RuntimeError("Legacy migration source digest mismatch")
    for name, data in payload.items():
        destination = root / name
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination.write_bytes(data)


def legacy_probe(offline, path, *, reject):
    """Run the old startup migration gate only against a disposable DB copy."""
    with tempfile.TemporaryDirectory(dir=offline.parent) as directory:
        root = Path(directory)
        probe = root / "learning.sqlite3"
        for suffix in ("", "-wal", "-journal"):
            item = path.with_name(path.name + suffix)
            if not suffix or item.exists():
                shutil.copyfile(item, probe.with_name(probe.name + suffix))
        historical = os.environ.get("CURIOTREE_TEST_CUTOVER_0210") == "1"
        if historical:
            env = {
                key: os.environ[key]
                for key in ("PATH", "SYSTEMROOT")
                if key in os.environ
            }
            env.update(
                HOME=directory,
                USERPROFILE=directory,
                XDG_DATA_HOME=directory,
                TMPDIR=directory,
                TEMP=directory,
                TMP=directory,
                GIT_NO_LAZY_FETCH="1",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_ALLOW_PROTOCOL="",
            )
            historical_program(root, env)
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    PROBE,
                    "reject" if reject else "open",
                ],
                cwd=root,
                env=env,
                check=True,
                timeout=30,
            )
        elif reject:
            try:
                migrate(probe)
            except RuntimeError as exc:
                assert "Workspace owner mismatch" in str(exc)
            else:
                raise AssertionError("Compatibility path accepted an owned DB")
        else:
            migrate(probe)
        if reject:
            assert probe.read_bytes() == path.read_bytes()
            assert not probe.with_suffix(".sqlite3.pre-migration").exists()
            assert not probe.with_suffix(".sqlite3-wal").exists()
        else:
            with closing(sqlite3.connect(probe)) as db:
                assert db.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchall() == [("0012",)]
                if not historical:
                    db.execute("UPDATE drafts SET question='回退后旧版写入'")
                    db.commit()
            with inspect_db(probe) as db:
                assert db.execute(
                    "SELECT DISTINCT question FROM drafts"
                ).fetchall() == [("回退后旧版写入",)]


PROBE = """
import asyncio
import sys
from pathlib import Path

root = Path.cwd()
sys.path.insert(0, str(root / "src"))
import db
assert Path(db.__file__).resolve() == root / "src/db.py"
try:
    db.migrate(root / "learning.sqlite3")
except RuntimeError as e:
    if sys.argv[1] != "reject" or str(e) != "Unknown learning database version":
        raise
else:
    if sys.argv[1] != "open":
        raise AssertionError("The old migrator accepted an owned database")

    async def old_writer():
        store = db.Database(db.Settings(data=root,provider="fake"))
        try:
            visible = await store.read(
                lambda q: q.value("SELECT count(*) FROM drafts WHERE question=?", "停写前最后一笔")
            )
            assert visible == 1
            await store.call(lambda q: q.execute("UPDATE drafts SET question=?", "回退后旧版写入"))
        finally:
            await store.engine.dispose()

    asyncio.run(old_writer())
"""

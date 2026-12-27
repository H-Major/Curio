"""MU-04 and MU-06 against local SQLite, immutable objects and a synthetic account data."""

import asyncio
import errno
import json
import os
import shutil
import threading
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest
from account_data import BLOB, sample_id, seed

from commands import recover
from db import Database, Fault, Settings, uid
from maintenance import (
    Backups,
)
from owned_library import prepare_library, verify_owner
from private_files import write_private
from project_export import connection


def personal(root, *, authorize=nullcontext):
    owner = uid()
    cfg = Settings(data=root / "users" / owner, owner_id=owner)
    prepare_library(cfg.path, owner)
    return Backups(cfg, authorize=authorize)


def ident(backups):
    return verify_owner(backups.path, backups.owner_id)


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


def payload(backups, *, pending=False):
    seed(backups.path, pending=pending)
    prepare_library(backups.path, backups.owner_id)


async def test_owned_backup_cleans_private_data_without_changing_live_preferences(
    tmp_path,
):
    b = personal(tmp_path)
    payload(b)
    with connection(b.path, write=True) as d:
        d.insert("settings", key="codex_auth", value_json='{"mode":"reuse"}')
        d.insert("settings", key="local_only", value_json='{"key":"SYNTHETIC_KEY"}')
        d.execute("update sessions set provider_session_id='SYNTHETIC_TOKEN'")
    (b.path.parent / "vault").mkdir()
    protected = b.path.parent / "vault" / "item"
    protected.write_bytes(b"unrelated")
    original = ident(b)
    op = b.create()
    assert op == b.list()[0]
    folder = b.folder / op["id"]
    assert set(snapshot(folder)) == {
        "learning.sqlite3",
        "manifest.json",
        "objects/" + sample_id("available"),
    }
    assert json.loads((folder / "manifest.json").read_bytes())["owner_id"] == b.owner_id
    assert b"SYNTHETIC" not in (folder / "learning.sqlite3").read_bytes()
    assert verify_owner(folder / "learning.sqlite3", b.owner_id) == original
    with connection(b.path) as d:
        assert d.value("select provider_session_id from sessions") == "SYNTHETIC_TOKEN"
        assert d.value("select count(*) from settings") == 3
    db = Database(b.cfg)
    try:
        from maintenance import preferences

        await db.call(preferences, {"approval_mode": "manual"})
        await b.restore(db, op["id"], recover)
        assert (await db.read(preferences))["approval_mode"] == "manual"
        assert await db.read(lambda d: d.value("select count(*) from settings")) == 1
        assert (
            await db.read(lambda d: d.value("select provider_session_id from sessions"))
            == ""
        )
        assert await db.read(lambda d: d.value("select count(*) from trees")) == 3
        assert protected.read_bytes() == b"unrelated" and ident(b) != original
    finally:
        await db.engine.dispose()


async def test_foreign_same_named_unregistered_and_mixed_manifests(tmp_path):
    a, b = personal(tmp_path), personal(tmp_path)
    i = a.create()["id"]
    db = Database(b.cfg)
    other = ident(b)
    try:
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        shutil.copytree(a.folder, b.folder, dirs_exist_ok=True)
        assert not b.list()
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        path = b.folder / i / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["owner_id"] = b.owner_id
        write_private(path, manifest)
        assert not b.list()
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            await b.restore(db, i, recover)
        assert ident(b) == other
        with pytest.raises(Fault):
            await a.restore(db, i, recover)
    finally:
        await db.engine.dispose()
@pytest.mark.parametrize(
    "bad", ["link", "hardlink", "missing", "extra", "hash", "bad_json", "bad_db"]
)
async def test_invalid_owned_bundle_is_never_installed(tmp_path, bad):
    b = personal(tmp_path)
    payload(b)
    i = b.create()["id"]
    backup = b.folder / i
    original = ident(b)
    obj = backup / "objects" / sample_id("available")
    dest = tmp_path / "protected"
    dest.write_bytes(BLOB)
    if bad in ("link", "hardlink", "missing"):
        # The fixture owns a separate immutable backup copy.
        assert obj.stat().st_nlink == 1
        obj.chmod(0o600)
        obj.unlink()
    if bad == "link":
        try:
            obj.symlink_to(dest)
        except OSError as exc:
            if os.name != "nt" or exc.winerror != 1314:
                raise
            # Without symlink privilege, exercise an NTFS directory junction
            # to a complete external object store. Keep its payload valid.
            outside = obj.parent.rename(tmp_path / "other-objects")
            dest = dest.rename(outside / obj.name)
            import_module("_winapi").CreateJunction(str(outside), str(obj.parent))
    if bad == "hardlink":
        obj.hardlink_to(dest)
    if bad == "extra":
        (backup / "learning.sqlite3-wal").write_bytes(b"extra")
    if bad == "hash":
        obj.chmod(0o600)
        obj.write_bytes(bytes(len(BLOB)))
    if bad == "bad_json":
        (backup / "manifest.json").write_bytes(b"bad")
    if bad == "bad_db":
        (backup / "learning.sqlite3").write_bytes(b"bad")
    db = Database(b.cfg)
    try:
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            await b.restore(db, i, recover)
        assert ident(b) == original
        assert dest.read_bytes() == BLOB
        assert b.store.object_path(sample_id("available")).read_bytes() == BLOB
        assert not b.journal_path.exists()
    finally:
        await db.engine.dispose()
        if obj.parent.is_junction():
            obj.parent.rmdir()


async def test_unsettled_deletion_blocked_before_backup_and_swap(tmp_path):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b, pending=True)
    library = ident(b)
    with pytest.raises(Fault, match="PENDING_DELETIONS"):
        b.create()
    db = Database(b.cfg)
    try:
        with pytest.raises(Fault, match="PENDING_DELETIONS"):
            await b.restore(db, i, recover)
    finally:
        await db.engine.dispose()
    assert ident(b) == library and len(b.list()) == 1
    assert b.store.leases.active_total() == 0


@pytest.mark.parametrize("when", ["before", "after", "missing"])
async def test_revoked_or_audit_failure_not_published(tmp_path, when):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b)
    library = ident(b)
    main = threading.get_ident()
    calls = []

    @contextmanager
    def authorize():
        assert threading.get_ident() != main
        calls.append("recheck")
        if when == "before":
            raise Fault("PERMISSION_DENIED", 403)
        yield
        calls.append("audit")
        raise Fault("AUDIT_UNAVAILABLE", 503)

    client = Backups(b.cfg, authorize=None if when == "missing" else authorize)
    db = Database(client.cfg)
    try:
        with pytest.raises(
            Fault, match="AUDIT_UNAVAILABLE" if when == "after" else "PERMISSION_DENIED"
        ):
            await asyncio.to_thread(client.create)
        assert b.list()[0]["id"] == i and len(b.list()) == 1
        with pytest.raises(
            Fault, match="AUDIT_UNAVAILABLE" if when == "after" else "PERMISSION_DENIED"
        ):
            await client.restore(db, i, recover)
        assert await db.read(lambda d: d.value("select count(*) from trees")) == 3
    finally:
        await db.engine.dispose()
    assert calls == (
        {"before": ["recheck"], "after": ["recheck", "audit"], "missing": []}[when] * 2
    )
    assert ident(b) == library
    assert b.store.object_path(sample_id("available")).read_bytes() == BLOB
    assert not b.journal_path.exists()


@pytest.mark.parametrize("phase", ["journal", "database", "objects_moved", "installed"])
async def test_crash_restarts_with_a_verified_pair(tmp_path, monkeypatch, phase):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b)
    original = ident(b)
    db = Database(b.cfg)
    assert b.owned
    stage = b.owned.stage
    original_objects = stage / "previous-objects"

    class PowerCut(Exception):
        pass

    def cut(self, target):
        target = Path(target)
        result = rename(self, target)
        if (phase == "objects_moved" and target == original_objects) or (
            phase == "installed" and target == b.store.objects_dir
        ):
            raise PowerCut
        return result

    def cut_db(self, target):
        target = Path(target)
        result = replace(self, target)
        if (phase == "journal" and target == b.journal_path) or (
            phase == "database" and target == b.path
        ):
            raise PowerCut
        return result

    replace, rename = Path.replace, Path.rename
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", cut_db)
        patch.setattr(Path, "rename", cut)
        # A hard termination does not run the process' finally block.
        patch.setattr(b.owned, "recover", lambda: None)
        with pytest.raises(PowerCut):
            await b.restore(db, i, recover)
    await db.engine.dispose()
    assert b.journal_path.exists()
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        b.list()
    restart = Backups(b.cfg)
    if phase == "installed":
        # An invalid rollback component blocks both startup and destruction
        # of the only remaining verified copy of the old library.
        blob = original_objects / sample_id("available")
        blob.chmod(0o600)
        blob.write_bytes(b"corrupt")
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            restart.recover_interrupted_restore()
        assert restart.journal_path.exists() and (stage / "previous.sqlite3").exists()
        blob.write_bytes(BLOB)
        record = json.loads(b.journal_path.read_bytes())
        write_private(b.journal_path, dict(record, owner_id=uid()))
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            restart.recover_interrupted_restore()
        assert restart.journal_path.exists()
        write_private(b.journal_path, record)
    restart.recover_interrupted_restore()
    restart.recover_interrupted_restore()
    assert ident(restart) == original
    assert restart.store.object_path(sample_id("available")).read_bytes() == BLOB
    assert not restart.journal_path.exists() and not stage.exists()


async def test_storage_failure_during_publication_or_swap_preserves_previous_state(
    tmp_path, monkeypatch
):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b)
    library = ident(b)
    db = Database(b.cfg)
    rename = Path.rename

    def full(self, target):
        target = Path(target)
        if target.parent == b.folder or (
            target == b.store.objects_dir and self.name == "objects"
        ):
            raise OSError(errno.ENOSPC, "simulated")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", full)
        with pytest.raises(Fault, match="STORAGE_FULL"):
            b.create()
        assert len(b.list()) == 1 and b.store.leases.active_total() == 0
        with pytest.raises(Fault, match="STORAGE_FULL"):
            await b.restore(db, i, recover)
    assert ident(b) == library
    assert b.store.object_path(sample_id("available")).read_bytes() == BLOB
    assert not b.journal_path.exists()
    assert await db.read(lambda d: d.value("select count(*) from trees")) == 3
    await db.engine.dispose()


def test_unowned_or_symlinked_live_root_cannot_publish(tmp_path):
    b = personal(tmp_path)
    target = tmp_path / "elsewhere"
    target.mkdir()
    b.folder.rmdir()
    if os.name == "nt":
        import_module("_winapi").CreateJunction(str(target), str(b.folder))
    else:
        b.folder.symlink_to(target, target_is_directory=True)
    try:
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            b.create()
        assert not list(target.iterdir())
    finally:
        if b.folder.is_junction():
            b.folder.rmdir()
        else:
            b.folder.unlink()
    b.folder.mkdir()
    with connection(b.path, write=True) as d:
        d.execute("update alembic_version set version_num='0012'")
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        b.create()
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        b.list()
    assert not list(b.folder.iterdir())


async def test_other_workspace_writes_while_restore_runs_and_revocation_wins(
    tmp_path, monkeypatch
):
    from records import create

    a, b = personal(tmp_path), personal(tmp_path)
    backup = a.create()["id"]
    first = Database(a.cfg)
    second = Database(b.cfg)
    owner_before, other_before = ident(a), ident(b)
    staged = threading.Event()
    resume = threading.Event()
    revoked = threading.Event()

    @contextmanager
    def authorize():
        if revoked.is_set():
            raise Fault("PERMISSION_DENIED", 403)
        yield

    selected = Backups(a.cfg, authorize=authorize)
    assert selected.owned
    original_stage = selected.owned._stage

    def hold(*args):
        result = original_stage(*args)
        staged.set()
        assert resume.wait(10)
        return result

    monkeypatch.setattr(selected.owned, "_stage", hold)
    task = asyncio.create_task(selected.restore(first, backup, recover))
    try:
        assert await asyncio.to_thread(staged.wait, 10)
        assert first.lock.locked() and not second.lock.locked()
        pid = await second.read(lambda d: d.value("select id from projects"))
        await second.call(create, pid, "另一账号写入", "fake")
        other = await asyncio.to_thread(b.create)
        assert other["tree_count"] == 1
        revoked.set()
        resume.set()
        with pytest.raises(Fault, match="PERMISSION_DENIED"):
            await task
        assert ident(a) == owner_before and ident(b) == other_before
        assert not await first.read(lambda d: d.value("select count(*) from trees"))
        assert (
            await second.read(lambda d: d.value("select title from trees"))
            == "另一账号写入"
        )
    finally:
        resume.set()
        await asyncio.gather(task, return_exceptions=True)
        await first.engine.dispose()
        await second.engine.dispose()

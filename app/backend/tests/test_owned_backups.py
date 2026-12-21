"""MU-04 and MU-06 against local SQLite, immutable objects and a synthetic legacy set."""

import asyncio
import errno
import json
import shutil
import threading
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from legacy_workspace import BLOB, REVISIONS, legacy_id, make_legacy, upgrade

from commands import recover
from db import Database, Fault, Settings, uid
from maintenance import (
    Backups,
    copy_db,
    import_legacy_backups,
    recover_legacy_restore,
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
        str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


def payload(backups, source, *, pending=False):
    original = make_legacy(source, pending_delete=pending, all_backups=False)
    copy_db(original, backups.path)
    shutil.copytree(source / "attachments", backups.store.root, dirs_exist_ok=True)
    prepare_library(backups.path, backups.owner_id)


async def test_upgrade_every_revision_once_and_restore_only_one_workspace(tmp_path):
    source = tmp_path / "frozen"
    make_legacy(source)
    before = snapshot(source)
    m, b = personal(tmp_path), personal(tmp_path)
    other = snapshot(b.path.parent)
    report = import_legacy_backups(source, m.path.parent, m.owner_id)
    assert report["count"] == len(REVISIONS)
    assert str(source) not in json.dumps(report)
    assert len(m.list()) == len(REVISIONS)
    assert all(
        row["format"] == "bundle_v2" and row["schema_version"] == "0014"
        for row in m.list()
    )
    assert not b.list()
    db = Database(m.cfg)
    original = ident(m)
    try:
        # Latest first: restoring 0001..3 must remove *all* restored objects.
        for version in reversed(REVISIONS):
            i = legacy_id("backup-" + version)
            record = report["sources"][i]
            digest = before[
                "backups/" + i + (".sqlite3" if version < "0004" else "/manifest.json")
            ]
            assert record["sha256"] == digest and record["schema_version"] == version
            assert (
                record["bundle_sha256"]
                == sha256((m.folder / i / "manifest.json").read_bytes()).hexdigest()
            )
            info = await m.restore(db, i, recover)
            assert info["tree_count"] == (3 if version == "0012" else 1)
            assert info["missing_count"] == (1 if version >= "0004" else 0)
            assert info["attachment_count"] == (2 if version >= "0004" else 0)
            if version >= "0004":
                assert m.store.object_path(legacy_id("available")).read_bytes() == BLOB
            else:
                assert not list(m.store.objects_dir.iterdir())
            assert (
                await db.read(
                    lambda d: d.value(
                        "select exact_text from anchors where id=?",
                        legacy_id("selection"),
                    )
                )
                == "🌳"
            )
            assert not await db.read(
                lambda d: d.value("select count(*) from catalog_commands")
            )
            assert original != ident(m)
            original = ident(m)
    finally:
        await db.engine.dispose()
    assert snapshot(source) == before
    assert snapshot(b.path.parent) == other
    assert not list(m.path.parent.rglob("*.pre-migration"))
    with pytest.raises(Fault):
        import_legacy_backups(source, m.path.parent, m.owner_id)


async def test_owned_backup_cleans_private_data_without_changing_live_preferences(
    tmp_path,
):
    b = personal(tmp_path)
    payload(b, tmp_path / "legacy")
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
        "objects/" + legacy_id("available"),
    }
    assert json.loads((folder / "manifest.json").read_bytes())["owner_id"] == b.owner_id
    assert b"SYNTHETIC" not in (folder / "learning.sqlite3").read_bytes()
    assert verify_owner(folder / "learning.sqlite3", b.owner_id) == original
    with connection(b.path) as d:
        assert d.value("select provider_session_id from sessions") == "SYNTHETIC_TOKEN"
        assert d.value("select count(*) from settings") == 3
    db = Database(b.cfg)
    try:
        await b.restore(db, op["id"], recover)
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
    source = tmp_path / "legacy"
    make_legacy(source, all_backups=False)
    import_legacy_backups(source, a.path.parent, a.owner_id)
    i = legacy_id("backup-0012")
    db = Database(b.cfg)
    other = ident(b)
    try:
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        shutil.copytree(source / "backups" / i, b.folder / i)
        assert not b.list()
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        shutil.rmtree(b.folder / i)
        shutil.copytree(a.folder, b.folder, dirs_exist_ok=True)
        assert not b.list()
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        path = b.folder / i / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["owner_id"] = b.owner_id
        write_private(path, manifest)
        assert not b.list()
        with pytest.raises(Fault, match="NOT_FOUND"):
            await b.restore(db, i, recover)
        # Even tampering with both owner fields cannot reassign the DB marker.
        marker = b.folder / ".legacy.json"
        records = json.loads(marker.read_bytes())
        records["owner_id"] = b.owner_id
        records["sources"][i]["bundle_sha256"] = sha256(path.read_bytes()).hexdigest()
        write_private(marker, records)
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            await b.restore(db, i, recover)
        assert ident(b) == other
        with pytest.raises(Fault):
            await a.restore(db, i, recover)
    finally:
        await db.engine.dispose()
    marker = a.folder / ".legacy.json"
    marker.unlink()
    assert not a.list()
    db = Database(a.cfg)
    try:
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            await a.restore(db, i, recover)
    finally:
        await db.engine.dispose()


@pytest.mark.parametrize(
    "bad", ["link", "hardlink", "missing", "extra", "hash", "bad_json", "bad_db"]
)
async def test_invalid_owned_bundle_is_never_installed(tmp_path, bad):
    b = personal(tmp_path)
    payload(b, tmp_path / "legacy")
    i = b.create()["id"]
    backup = b.folder / i
    original = ident(b)
    obj = backup / "objects" / legacy_id("available")
    dest = tmp_path / "protected"
    dest.write_bytes(BLOB)
    if bad == "link":
        obj.unlink()
        obj.symlink_to(dest)
    if bad == "hardlink":
        obj.unlink()
        obj.hardlink_to(dest)
    if bad == "missing":
        obj.unlink()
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
        assert b.store.object_path(legacy_id("available")).read_bytes() == BLOB
        assert not b.journal_path.exists()
    finally:
        await db.engine.dispose()


async def test_unsettled_deletion_blocked_before_backup_and_swap(tmp_path):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b, tmp_path / "legacy", pending=True)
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
    payload(b, tmp_path / "legacy")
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
    assert b.store.object_path(legacy_id("available")).read_bytes() == BLOB
    assert not b.journal_path.exists()


@pytest.mark.parametrize("phase", ["journal", "database", "objects_moved", "installed"])
async def test_crash_restarts_with_a_verified_pair(tmp_path, monkeypatch, phase):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b, tmp_path / "legacy")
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
        blob = original_objects / legacy_id("available")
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
    assert restart.store.object_path(legacy_id("available")).read_bytes() == BLOB
    assert not restart.journal_path.exists() and not stage.exists()


def test_legacy_journal_rebased_only_in_private_copy(tmp_path):
    frozen = tmp_path / "copy"
    original = tmp_path / "original"
    db = make_legacy(original, all_backups=False)
    rollback = db.with_suffix(".rollback")
    copy_db(db, rollback)
    objects = original / "attachments" / ".rollback-objects-test"
    shutil.copytree(original / "attachments" / "objects", objects)
    with connection(db, write=True) as d:
        d.execute("update catalog_state set library_id='partial'")
    (original / "attachments" / "objects" / legacy_id("available")).unlink()
    write_private(
        original / ".restore-journal.json",
        {"rollback_db": str(rollback), "rollback_objects": str(objects)},
    )
    shutil.copytree(original, frozen)
    before = snapshot(original)
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        recover_legacy_restore(original, original)
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        recover_legacy_restore(frozen, tmp_path / "wrong")
    assert snapshot(original) == before
    recover_legacy_restore(frozen, original)
    recover_legacy_restore(frozen, original)
    assert snapshot(original) == before
    with connection(frozen / "learning.sqlite3") as d:
        assert d.value("select library_id from catalog_state") != "partial"
    assert (
        frozen / "attachments" / "objects" / legacy_id("available")
    ).read_bytes() == BLOB
    assert not (frozen / ".restore-journal.json").exists()


def test_failed_legacy_conversion_never_publishes_partial_set(tmp_path, monkeypatch):
    b = personal(tmp_path)
    source = tmp_path / "legacy"
    make_legacy(source, all_backups=False)
    item = source / "backups" / legacy_id("backup-0012")
    blob = item / "objects" / legacy_id("available")
    blob.write_bytes(b"invalid")
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        import_legacy_backups(source, b.path.parent, b.owner_id)
    assert not list(b.folder.iterdir())
    blob.write_bytes(BLOB)
    before = snapshot(source)

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "simulated")

    with monkeypatch.context() as patch:
        patch.setattr("owned_backups.write_private", full)
        with pytest.raises(Fault, match="STORAGE_FULL") as error:
            import_legacy_backups(source, b.path.parent, b.owner_id)
        assert error.value.status == 507
    assert snapshot(source) == before
    assert not list(b.folder.iterdir())
    assert not list(b.path.parent.glob(".import-*"))
    assert import_legacy_backups(source, b.path.parent, b.owner_id)["count"] == 1


async def test_storage_failure_during_publication_or_swap_preserves_previous_state(
    tmp_path, monkeypatch
):
    b = personal(tmp_path)
    i = b.create()["id"]
    payload(b, tmp_path / "legacy")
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
    assert b.store.object_path(legacy_id("available")).read_bytes() == BLOB
    assert not b.journal_path.exists()
    assert await db.read(lambda d: d.value("select count(*) from trees")) == 3
    await db.engine.dispose()


def test_unowned_or_symlinked_live_root_cannot_publish(tmp_path):
    b = personal(tmp_path)
    target = tmp_path / "elsewhere"
    target.mkdir()
    b.folder.rmdir()
    b.folder.symlink_to(target, target_is_directory=True)
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        b.create()
    assert not list(target.iterdir())
    b.folder.unlink()
    b.folder.mkdir()
    source = make_legacy(tmp_path / "legacy", all_backups=False)
    copy_db(source, b.path)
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


def test_no_attachment_backup_survives_freezing_and_file_mtime_is_preserved(tmp_path):
    from workspaces.provision import freeze

    original = tmp_path / "single"
    original.mkdir(mode=0o700)
    old = Backups(Settings(data=original))
    upgrade(old.path, "0001")
    early = old.folder / (uid() + ".sqlite3")
    copy_db(old.path, early)
    upgrade(old.path, "0012")
    empty = old.create()
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir(mode=0o700)
    freeze(original, snapshot, 0)
    before = snapshot / "backups" / early.name
    assert before.stat().st_mtime_ns == early.stat().st_mtime_ns
    assert (snapshot / "backups" / empty["id"] / "objects").is_dir()
    b = personal(tmp_path)
    with pytest.raises(Fault, match="INVALID_BACKUP"):
        import_legacy_backups(snapshot, b.path.parent, uid())
    assert not list(b.folder.iterdir())
    result = import_legacy_backups(snapshot, b.path.parent, b.owner_id)
    assert result["count"] == 2
    items = {item["id"]: item for item in b.list()}
    assert all(item["attachment_count"] == 0 for item in items.values())
    assert (
        items[early.stem]["created_at"]
        == datetime.fromtimestamp(early.stat().st_mtime, UTC).isoformat()
    )
    assert items[empty["id"]]["created_at"] == empty["created_at"]

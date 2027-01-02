"""MU-04/06: immutable ownership, private copies and migration invariants."""

import asyncio
import json
import os
import sqlite3
from contextlib import closing

import pytest
from account_data import sample_id, seed

import owned_library
import records
from contracts import TreeDetail
from db import Database, Fault, Settings, migrate, uid
from owned_library import prepare_backup, prepare_library, verify_owner
from project_export import connection


def test_owner_must_come_from_service(tmp_path, monkeypatch):
    owner = uid()
    monkeypatch.setenv("CURIO_OWNER_ID", owner)
    cfg = Settings(data=tmp_path)
    assert cfg.owner_id is None
    explicit = Settings(data=tmp_path / owner, owner_id=owner)
    assert explicit.owner_id == owner
    assert "owner_id" not in explicit.model_dump()
    for invalid in ("", "not-an-id", owner.replace("-", ""), "../" + owner):
        with pytest.raises(RuntimeError):
            migrate(cfg.path, invalid)
        with pytest.raises(Fault):
            prepare_library(cfg.path, invalid)
    assert not cfg.path.exists()
    with pytest.raises(Fault):
        Database(cfg)
    migrate(cfg.path, owner)
    with pytest.raises(RuntimeError):
        migrate(cfg.path, uid())
    assert verify_owner(cfg.path, owner)


def test_settings_use_host_capacity_but_never_environment_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_WORKSPACE_CAPACITY", "2")
    monkeypatch.setenv("CURIO_DISK_RESERVE_BYTES", "512")
    monkeypatch.setenv("CURIO_USER_STORAGE_BYTES", "1024")
    monkeypatch.setenv("CURIO_OWNER_ID", uid())
    settings = Settings(data=tmp_path)
    assert (
        settings.workspace_capacity,
        settings.disk_reserve_bytes,
        settings.user_storage_bytes,
        settings.owner_id,
    ) == (2, 512, 1024, None)


def test_immutable_owner_even_with_replace_and_recursive_triggers_off(tmp_path):
    owner = uid()
    path = tmp_path / "learning.sqlite3"
    result = prepare_library(path, owner)
    assert result["source_version"] is None
    assert result["schema_version"] == owned_library.VERSION
    assert result["owner_id"] == owner
    assert prepare_library(path, owner)["library_id"] == result["library_id"]
    assert list(tmp_path.iterdir()) == [path]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA recursive_triggers=OFF")
        assert db.execute("SELECT title FROM projects").fetchall() == [("默认项目",)]
        for sql in (
            "UPDATE catalog_state SET owner_id='other'",
            "UPDATE catalog_state SET id=2",
            "DELETE FROM catalog_state",
            "INSERT OR REPLACE INTO catalog_state VALUES(1,lower(hex(randomblob(18))),1,lower(hex(randomblob(18))))",
            "INSERT INTO catalog_state SELECT * FROM catalog_state WHERE true ON CONFLICT(id) DO UPDATE SET owner_id='replacement'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)
    assert verify_owner(path, owner) == result["library_id"]
    old = path.read_bytes()
    with pytest.raises(Fault):
        prepare_library(path, uid(), restore=True)
    with pytest.raises(Fault):
        prepare_backup(path, uid())
    assert old == path.read_bytes()


async def test_owner_verified_on_every_physical_open_and_no_implicit_db(tmp_path):
    a, b = uid(), uid()
    config = Settings(data=tmp_path / "users" / a, owner_id=a)
    path = config.path
    with pytest.raises(Fault):
        Database(config.model_copy(update={"owner_id": b}))
    database = Database(config)
    with pytest.raises(Fault):
        await database.read(lambda d: d.value("select count(*) from settings"))
    assert not path.exists()
    prepare_library(path, a)
    assert (
        await database.read(lambda d: d.value("SELECT owner_id FROM catalog_state"))
        == a
    )
    await database.engine.dispose()
    other = tmp_path / "other.sqlite3"
    prepare_library(other, b)
    other.replace(path)
    with pytest.raises(Fault):
        await database.read(lambda d: d.value("SELECT owner_id FROM catalog_state"))
    await database.engine.dispose()
    with pytest.raises(Fault):
        Database(config.model_copy(update={"owner_id": None}))


async def test_concurrent_migrations_have_independent_contexts(tmp_path):
    owners = [uid() for _ in range(10)]
    paths = [tmp_path / key / "learning.sqlite3" for key in owners]
    results = await asyncio.gather(
        *(
            asyncio.to_thread(prepare_library, p, k)
            for p, k in zip(paths, owners, strict=True)
        )
    )
    assert len({r["library_id"] for r in results}) == len(results)
    assert [verify_owner(p, k) for p, k in zip(paths, owners, strict=True)] == [
        r["library_id"] for r in results
    ]






def test_backup_no_native_bearer_or_task_authorizations(tmp_path):
    path = tmp_path / "temp.sqlite3"
    owner = uid()
    prepare_library(path,owner)
    seed(path)
    report = prepare_library(path, owner)
    execution = {
        "harness_id": "codex",
        "combo": ["example", None, 0],
        "connection_id": uid(),
        "authorization": "never-reuse-this",
    }
    with connection(path, write=True) as d:
        d.update(
            "sessions",
            sample_id("session"),
            provider_session_id="never-reuse-this",
            state="active",
        )
        d.update(
            "requests", sample_id("regenerate"), execution_json=json.dumps(execution)
        )
        d.insert("settings", key="legacy", value_json=json.dumps("never-reuse-this"))
    backup = prepare_backup(path, owner)
    assert report["library_id"] == backup["library_id"]
    assert b"never-reuse-this" not in path.read_bytes()
    with connection(path) as d:
        saved = json.loads(d.get("requests", sample_id("regenerate"))["execution_json"])
        assert saved["connection_id"] == execution["connection_id"]
    restored = prepare_library(path, owner, restore=True)
    assert restored["library_id"] != report["library_id"]


def test_verify_owner_reads_wal(tmp_path):
    owner = uid()
    path = tmp_path / "library"
    prepare_library(path, owner)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        key = uid()
        db.execute("UPDATE catalog_state SET library_id=?", (key,))
        db.commit()
        before = path.read_bytes()
        assert verify_owner(path, owner) == key
        assert path.read_bytes() == before


def test_migration_integrity_mismatch_rolls_back_content(tmp_path, monkeypatch):
    path = tmp_path / "learning.sqlite3"
    owner = uid()
    prepare_library(path, owner)
    original = owned_library._clean

    def faulty(d, **args):
        original(d, **args)
        d.execute("UPDATE projects SET title='损坏'")

    monkeypatch.setattr(owned_library, "_clean", faulty)
    with pytest.raises(Fault):
        prepare_library(path, owner)
    with connection(path) as d:
        assert d.value("SELECT title FROM projects") == "默认项目"




@pytest.mark.parametrize(
    "damage",
    ["revision", "trigger", "fake_trigger", "file", "directory", "hardlink", "sidecar"],
)
def test_corrupt_or_aliased_library_cannot_be_claimed(tmp_path, damage):
    path = tmp_path / "learning.sqlite3"
    owner = uid()
    prepare_library(path, owner)
    if damage == "file":
        path.write_bytes(b"")
    elif damage == "revision":
        with connection(path, write=True) as d:
            d.execute("UPDATE alembic_version SET version_num='0012'")
    elif damage in ("trigger", "fake_trigger"):
        with connection(path, write=True) as d:
            d.execute("DROP TRIGGER keep_catalog")
            if damage == "fake_trigger":
                d.execute(
                    "CREATE TRIGGER keep_catalog BEFORE DELETE ON catalog_state BEGIN SELECT 1; END"
                )
    elif damage == "directory":
        path.unlink()
        path.mkdir()
    elif damage == "sidecar" and os.name == "posix":
        (tmp_path / "learning.sqlite3-shm").symlink_to(tmp_path / "missing")
    else:
        (tmp_path / "outside").hardlink_to(path)
    with pytest.raises(Fault):
        verify_owner(path, owner)
    with pytest.raises(Fault):
        prepare_library(path, uid(), restore=True)


def test_icon_colors_upgrade_once_and_survive_backup(tmp_path):
    from alembic import command
    from alembic.config import Config

    from chat_groups import ARCHIVED_CHATS, GROUPS
    from db import ROOT

    owner = uid()
    path = tmp_path / "old.sqlite3"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(path=path, owner_id=owner, staged=True)
    command.upgrade(cfg, "0019")
    seed(path)
    with connection(path, write=True) as d:
        for pid in GROUPS:
            archived = pid == ARCHIVED_CHATS
            d.insert(
                "projects",
                id=pid,
                title="已归档聊天" if archived else "聊天",
                title_key=pid,
                position=d.value("SELECT count(*) FROM projects"),
                state="archived" if archived else "active",
                archived_at="2026-12-10T00:00:00+00:00" if archived else None,
                created_at="2026-12-10T00:00:00+00:00",
                updated_at="2026-12-10T00:00:00+00:00",
            )
        before = d.rows("SELECT * FROM projects ORDER BY position")
        for row in before:
            row.pop("title_key")
    assert prepare_library(path, owner)["source_version"] == "0019"
    with connection(path, write=True) as d:
        rows = d.rows("SELECT * FROM projects ORDER BY position")
        colors = {row["id"]: row.pop("icon_color") for row in rows}
        assert rows == before
        for pid in GROUPS:
            assert colors.pop(pid) is None
        assert len(set(colors.values())) == 2
        assert all(c.startswith("#") and len(c) == 7 for c in colors.values())
        colors[sample_id("archive")] = "#ABCDEF"
        d.update("projects", sample_id("archive"), icon_color="#ABCDEF")
    assert prepare_backup(path, owner)["schema_version"] == owned_library.VERSION
    prepare_library(path, owner, restore=True)
    with connection(path) as d:
        assert (
            dict(
                d.execute(
                    "SELECT id,icon_color FROM projects WHERE icon_color IS NOT NULL"
                ).all()
            )
            == colors
        )


@pytest.mark.parametrize("source", ["0021", "0022", "0023", "0024", "0025"])
def test_timeline_and_mail_survive_staged_upgrade(tmp_path, source):
    from alembic import command
    from alembic.config import Config

    from db import ROOT

    owner = uid()
    path = tmp_path / "old.sqlite3"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(path=path, owner_id=owner, staged=True)
    command.upgrade(cfg, source)
    seed(path)
    workspace = uid()
    with connection(path, write=True) as d:
        if source != "0021":
            d.insert(
                "timeline_workspaces",
                id=workspace,
                branch_id=sample_id("root"),
                device_id="test-device",
                origin="auto",
                generation=1,
                is_current=True,
                created_at="2027-01-01T00:00:00Z",
            )
        library = d.value("SELECT library_id FROM catalog_state")
        d.insert(
            "session_receipts",
            source="local",
            id=uid(),
            target="known",
            decision="accepted",
        )
    report = prepare_library(path, owner)
    assert report["source_version"] == source
    assert report["schema_version"] == owned_library.VERSION
    with connection(path) as d:
        assert d.value("SELECT library_id FROM catalog_state") == library
        assert d.value("SELECT decision FROM session_receipts") == "accepted"
        assert d.value("SELECT count(*) FROM timeline_executions") == 0
        assert d.value("SELECT count(*) FROM queue_items") == 0
        assert d.value("SELECT id FROM timeline_workspaces") == (
            workspace if source != "0021" else None
        )
        detail = TreeDetail.model_validate(records.tree(d, sample_id("tree")))
        assert all(not row.todo for row in detail.branches)
    with connection(path, write=True) as d:
        root = sample_id("root")
        result = records.set_todo(d, root, True)
        repeat = records.set_todo(d, root, True)
        assert repeat["catalog_revision"] == result["catalog_revision"]
        detail = TreeDetail.model_validate(records.tree(d, sample_id("tree")))
        assert [row.id for row in detail.branches if row.todo] == [root]
    prepare_backup(path, owner)
    prepare_library(path, owner, restore=True)
    with connection(path) as d:
        assert d.get("branches", sample_id("root"))["todo"] == 1

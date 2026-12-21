"""MU-04/06: immutable ownership, private copies and migration invariants."""

import asyncio
import json
import os
import sqlite3
from contextlib import closing

import pytest
from legacy_workspace import REVISIONS, committed_wal, legacy_id, make_legacy

import owned_library
from db import Database, Fault, Settings, migrate, uid
from maintenance import copy_db
from owned_library import prepare_backup, prepare_library, verify_owner
from project_export import connection


def test_owner_must_come_from_service(tmp_path, monkeypatch):
    owner = uid()
    monkeypatch.setenv("CURIOTREE_OWNER_ID", owner)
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
    migrate(cfg.path)
    with connection(cfg.path) as d:
        assert d.value("SELECT version_num FROM alembic_version") == "0012"
    with pytest.raises(Fault):
        verify_owner(cfg.path, owner)
    migrate(cfg.path, owner)
    with pytest.raises(RuntimeError):
        migrate(cfg.path)
    with pytest.raises(RuntimeError):
        migrate(cfg.path, uid())
    assert verify_owner(cfg.path, owner)


def test_settings_use_host_capacity_but_never_environment_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIOTREE_WORKSPACE_CAPACITY", "2")
    monkeypatch.setenv("CURIOTREE_DISK_RESERVE_BYTES", "512")
    monkeypatch.setenv("CURIOTREE_USER_STORAGE_BYTES", "1024")
    monkeypatch.setenv("CURIOTREE_OWNER_ID", uid())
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
    assert result["schema_version"] == "0014"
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
    unowned = Database(config.model_copy(update={"owner_id": None}))
    with pytest.raises(Fault):
        await unowned.read(lambda d: d.value("SELECT owner_id FROM catalog_state"))
    await unowned.engine.dispose()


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


def test_legacy_conversion_preserves_identity_relations_and_user_content(tmp_path):
    old = make_legacy(tmp_path / "source", all_backups=False)
    target = tmp_path / "staged.sqlite3"
    account = uid()
    with committed_wal(old):
        copy_db(old, target)
    with connection(target) as d:
        catalog = d.one("SELECT * FROM catalog_state")
        positions = d.rows("SELECT id,position,project_id,state FROM trees ORDER BY id")
    result = prepare_library(target, account)
    assert result["source_version"] == "0012"
    assert result["library_id"] != catalog["library_id"]
    assert result["tables"]["drafts"]["count"] == 2
    assert "历史问题" not in json.dumps(result, ensure_ascii=False)
    assert not (tmp_path / "staged.sqlite3.pre-migration").exists()
    with connection(target) as d:
        assert d.value("PRAGMA integrity_check") == "ok"
        assert not d.rows("PRAGMA foreign_key_check")
        assert (
            d.value("SELECT catalog_revision FROM catalog_state")
            == catalog["catalog_revision"]
        )
        assert (
            d.rows("SELECT id,position,project_id,state FROM trees ORDER BY id")
            == positions
        )
        assert d.get("projects", legacy_id("archive"))["state"] == "archived"
        assert d.get("drafts", legacy_id("draft"))["question"] == "仅在预写日志"
        assert d.get("drafts", legacy_id("locked"))["preparing_request_id"] is None
        assert d.get("requests", legacy_id("children"))["state"] == "failed"
        assert d.get("anchors", legacy_id("answer"))["anchor_kind"] == "answer"
        assert d.get("anchors", legacy_id("selection"))["exact_text"] == "🌳"
        run = d.get("runs", legacy_id("run"))
        assert (run["status"], run["partial_text"]) == ("interrupted", "未写完的回答")
        old_session = d.get("sessions", legacy_id("session"))
        assert (
            old_session["state"] == "stale" and not old_session["provider_session_id"]
        )
        assert d.get("attachment_blobs", legacy_id("missing"))["state"] == "missing"
        assert d.value("SELECT count(*) FROM settings") == 1
        prefs = json.loads(
            d.value("SELECT value_json FROM settings WHERE key='global'")
        )
        assert (
            prefs["response_verbosity"] == "detailed"
            and prefs["search_enabled"] is False
        )
        assert (
            legacy_id("opencode")
            in prefs["harness_preferences"]["opencode"]["default"]["model"]
        )
    for raw in (
        b"codex_auth",
        b"/legacy/cli",
        b"/legacy/adapter",
        b"lan_access_enabled",
        b"future_preference",
        legacy_id("native-session").encode(),
    ):
        assert raw not in target.read_bytes()
    assert b"/legacy/cli" in old.read_bytes()
    with pytest.raises(Fault) as pending:
        prepare_backup(target, account)
    assert pending.value.code == "PENDING_DELETIONS"


def test_all_supported_legacy_revisions(tmp_path):
    root = tmp_path / "old"
    make_legacy(root)
    owner = uid()
    for rev in REVISIONS:
        src = root / "backups" / legacy_id("backup-" + rev)
        src = src / "learning.sqlite3" if rev >= "0004" else src.with_suffix(".sqlite3")
        target = tmp_path / rev
        copy_db(src, target)
        result = prepare_library(target, owner, restore=True)
        assert result["source_version"] == rev
        assert result["library_id"] == verify_owner(target, owner)
        with connection(target) as d:
            assert d.get("anchors", legacy_id("selection"))["exact_text"] == "🌳"
            assert (
                d.get("message_versions", legacy_id("assistant-v1"))["body"]
                == "第一段🌳回答"
            )
            assert d.value("SELECT count(*) FROM draft_focus") == int(rev >= "0004")


def test_backup_no_native_bearer_or_task_authorizations(tmp_path):
    path = tmp_path / "temp.sqlite3"
    owner = uid()
    old = make_legacy(tmp_path / "source", pending_delete=False, all_backups=False)
    copy_db(old, path)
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
            legacy_id("session"),
            provider_session_id="never-reuse-this",
            state="active",
        )
        d.update(
            "requests", legacy_id("regenerate"), execution_json=json.dumps(execution)
        )
        d.insert("settings", key="legacy", value_json=json.dumps("never-reuse-this"))
    backup = prepare_backup(path, owner)
    assert report["library_id"] == backup["library_id"]
    assert b"never-reuse-this" not in path.read_bytes()
    with connection(path) as d:
        saved = json.loads(d.get("requests", legacy_id("regenerate"))["execution_json"])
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


def test_pre_0012_loss_detected_before_ownership_is_assigned(tmp_path, monkeypatch):
    root = tmp_path / "source"
    make_legacy(root)
    staged = tmp_path / "staged.sqlite3"
    copy_db(root / "backups" / legacy_id("backup-0004") / "learning.sqlite3", staged)

    def dropping_focus(path, **kwargs):
        migrate(path, **kwargs)
        with connection(path, write=True) as d:
            d.execute("DELETE FROM draft_focus")

    monkeypatch.setattr(owned_library, "migrate", dropping_focus)
    with pytest.raises(Fault):
        prepare_library(staged, uid())
    with connection(staged) as d:
        assert d.value("SELECT version_num FROM alembic_version") == "0012"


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

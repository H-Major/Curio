"""HP-03 and HP-05. Exercise pre-plugin DBs through the real migration chains."""

import json
import sqlite3
from contextlib import closing, nullcontext
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

import owned_library
import records
from commands import recover
from db import MIGRATION_LOCK, ROOT, Database, Fault, Settings, now, uid
from identity.storage import SystemStore, sync_harnesses
from maintenance import Backups
from personal_credentials import Connection, Manifest, Model
from private_files import write_private
from project_export import connection
from workspaces import paths, upgrade


def old_library(path: Path, owner: str, settings: dict) -> str:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(path=path, owner_id=owner, staged=True)
    with MIGRATION_LOCK:
        command.upgrade(cfg, "0013")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("INSERT INTO settings VALUES('global',?)", (json.dumps(settings),))
        db.commit()
    return owned_library.verify_owner(path, owner, allow_legacy=True)


def preferences(path):
    with connection(path) as d:
        return json.loads(d.value("SELECT value_json FROM settings WHERE key='global'"))


def test_hp03_registration_reseed_and_disable(tmp_path, harness_spec):
    h = harness_spec.id
    with closing(SystemStore(tmp_path).open()) as site, site.transaction() as db:
        sync_harnesses(db, (h,))
        select = "SELECT enabled,revision,program_state FROM harness_policy WHERE harness_id=?"
        assert tuple(db.execute(select, (h,)).fetchone()) == (0, 1, None)
        db.execute(
            "UPDATE harness_policy SET enabled=1,program_state='{}' WHERE harness_id=?",
            (h,),
        )
        sync_harnesses(db, (h,))
        assert tuple(db.execute(select, (h,)).fetchone()) == (1, 1, "{}")
        sync_harnesses(db, ())
        sync_harnesses(db, ())
        sync_harnesses(db, (h,))
        assert tuple(db.execute(select, (h,)).fetchone()) == (0, 2, "{}")


def test_hp03_old_and_current_preference_projection(tmp_path, harness_spec):
    owner, h = uid(), harness_spec.id
    path = tmp_path / "old.sqlite3"
    old = {
        "model": "top",
        "effort": "strong",
        "hidden_models": ["x", "x"],
        "last_root_harness_id": h,
        "search_enabled": False,
        "auxiliary_model": "aux",
        "harness_preferences": {
            h: {"model": "other", "effort": None, "hidden_models": ["y", "y"]}
        },
        "branch_summary": {"harness_id": h, "model": "y"},
    }
    original = old_library(path, owner, old)
    with pytest.raises(Fault):
        owned_library.prepare_library(path, uid())
    with pytest.raises(Fault):
        owned_library.verify_owner(path, owner)
    report = owned_library.prepare_library(path, owner)
    assert report["source_version"] == "0013" and report["library_id"] == original
    result = preferences(path)
    assert result["settings_revision"] == 1 and result["preferences_version"] == 2
    assert not result["first_use_confirmed"] and not result["search_enabled"]
    assert result["last_root_harness_id"] == h
    assert result["branch_summary"] == {"harness_id": h, "model": "y", "effort": None}
    assert result["title_config"] == {
        "harness_id": "codex",
        "model": "aux",
        "effort": None,
    }
    assert result["harness_preferences"]["codex"] == {
        "default": {"model": "top", "effort": "strong"},
        "hidden_models": ["x"],
    }
    if h != "codex":
        assert result["harness_preferences"][h] == {
            "default": {"model": "other", "effort": None},
            "hidden_models": ["y"],
        }
    assert owned_library.prepare_library(path, owner)["preferences_conversion"] is None
    assert preferences(path) == result


def config(tmp_path):
    owner = uid()
    return owner, Settings(
        owner_id=owner,
        data=tmp_path / "users" / owner,
        provider="registered",
        disk_reserve_bytes=1,
    )


def test_hp03_upgrade_uses_offline_disabled_connections_and_wal(tmp_path):
    owner, cfg = config(tmp_path)
    cids = [uid() for _ in range(4)]

    def key(i, m):
        return f"oc:{cids[i]}:provider:provider:test/{m}"

    selected = {cids[0]: [key(0, "A")], cids[1]: [], cids[3]: []}
    old = {
        "harness_preferences": {
            "opencode": {
                "model": key(0, "A"),
                "effort": None,
                "visible_models": selected,
            }
        }
    }
    original = old_library(cfg.path, owner, {})
    with closing(sqlite3.connect(cfg.path)) as db:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("UPDATE settings SET value_json=?", (json.dumps(old),))
        db.execute(
            "INSERT INTO catalog_commands VALUES('key','digest','create_tree','target',1,'now',NULL)"
        )
        db.commit()
    assert Path(str(cfg.path) + "-wal").stat().st_size
    manifest = Manifest(
        owner_id=owner,
        harness_id="opencode",
        enabled=False,
        connections=[
            Connection(
                connection_id=cid,
                alias="offline",
                kind="provider",
                provider="test",
                purpose="anonymous",
                enabled=False,
                models=[
                    Model(id=f"test/{m}", source="provider", billing="provider")
                    for m in "AB"
                ],
            )
            for cid in cids[:3]
        ],
    )
    write_private(
        cfg.data / "connections" / "opencode" / "connections.json",
        manifest.model_dump(),
    )
    upgrade.upgrade_registered(cfg)
    upgrade.upgrade_registered(cfg)
    assert owned_library.verify_owner(cfg.path, owner) == original
    with connection(cfg.path) as d:
        assert d.value("SELECT payload_hash FROM catalog_commands") == "digest"
    data = preferences(cfg.path)["harness_preferences"]["opencode"]
    assert data["default"]["model"] == key(0, "A")
    assert set(data["hidden_models"]) == {key(0, "B"), key(1, "A"), key(1, "B")}
    assert (
        json.loads((cfg.data / upgrade.REPORT).read_bytes())["unresolved_connections"]
        == 1
    )


@pytest.mark.parametrize("after", [False, True])
def test_hp03_publish_resume(tmp_path, monkeypatch, after):
    owner, cfg = config(tmp_path)
    original = old_library(cfg.path, owner, {"model": "legacy"})
    replace = Path.replace

    def interrupt(path, destination):
        if destination == cfg.path:
            if after:
                replace(path, destination)
            raise OSError("simulated process exit")
        return replace(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError):
            upgrade.upgrade_registered(cfg)
    stage = cfg.data / upgrade.STAGE
    assert (stage / "ready.json").exists()
    assert (
        owned_library.verify_owner(stage / "source.sqlite3", owner, allow_legacy=True)
        == original
    )
    upgrade.upgrade_registered(cfg)
    assert owned_library.verify_owner(cfg.path, owner) == original
    assert (
        preferences(cfg.path)["harness_preferences"]["codex"]["default"]["model"]
        == "legacy"
    )
    assert not stage.exists()


def test_hp03_disk_and_integrity_failures_do_not_publish(tmp_path):
    owner, cfg = config(tmp_path)
    library = old_library(cfg.path, owner, {})
    before = paths.checksum(cfg.path)
    with pytest.raises(Fault, match="STORAGE_LIMIT"):
        upgrade.upgrade_registered(
            cfg.model_copy(update={"disk_reserve_bytes": 10**30})
        )
    assert paths.checksum(cfg.path) == before
    stage = cfg.data / upgrade.STAGE
    upgrade._stage(cfg, owner, library, stage)
    with (stage / "target.sqlite3").open("ab") as stream:
        stream.write(b"bad")
    with pytest.raises(Fault):
        upgrade.upgrade_registered(cfg)
    assert paths.checksum(cfg.path) == paths.checksum(stage / "source.sqlite3")
    assert (stage / "ready.json").exists()


async def test_hp03_restore_original_0013_bundle_preserves_source(tmp_path, caplog):
    owner, cfg = config(tmp_path)
    before = owned_library.prepare_library(cfg.path, owner)["library_id"]
    backups = Backups(cfg, authorize=nullcontext)
    bid = uid()
    directory = backups.folder / bid
    (directory / "objects").mkdir(parents=True, mode=0o700)
    path = directory / "learning.sqlite3"
    cid = uid()
    source = old_library(
        path,
        owner,
        {
            "model": "last-year",
            "harness_preferences": {
                "opencode": {"model": None, "effort": None, "visible_models": {cid: []}}
            },
        },
    )
    digest = sha256(path.read_bytes()).hexdigest()
    write_private(
        directory / "manifest.json",
        {
            "owner_id": owner,
            "format": "bundle_v2",
            "schema_version": "0013",
            "created_at": now(),
            "db": {
                "file": path.name,
                "sha256": digest,
                "size_bytes": path.stat().st_size,
            },
            "blobs": [],
            "missing_blob_ids": [],
        },
    )
    assert backups.list()[0]["schema_version"] == "0013"
    db = Database(cfg)
    try:
        await backups.restore(db, bid, recover)
        assert owned_library.verify_owner(cfg.path, owner) not in (before, source)
        assert (
            preferences(cfg.path)["harness_preferences"]["codex"]["default"]["model"]
            == "last-year"
        )
        assert paths.checksum(path) == digest
        assert "无法还原旧目录的连接数 1" in caplog.text and cid not in caplog.text
        assert backups.create()["schema_version"] == owned_library.VERSION
    finally:
        await db.engine.dispose()


def test_hp05_pending_root_guards(tmp_path):
    owner, cfg = config(tmp_path)
    owned_library.prepare_library(cfg.path, owner)
    with connection(cfg.path, write=True) as d:
        project = d.value("SELECT id FROM projects")
        tree = records.create(d, project, "pending", None)
        other = records.create(d, project, "other", "opencode")
    owned_library.prepare_library(cfg.path, owner)
    with closing(sqlite3.connect(cfg.path)) as db, db:
        root = db.execute(
            "SELECT id FROM branches WHERE tree_id=? AND harness_id IS NULL", (tree,)
        ).fetchone()[0]
        other_root = db.execute(
            "SELECT id FROM branches WHERE tree_id=?", (other,)
        ).fetchone()[0]
        message = "INSERT INTO messages(id,branch_id,role,created_at) VALUES(?,?,'user','now')"
        db.execute(message, ("existing", other_root))
        for sql, args in (
            ("UPDATE branches SET next_model='x' WHERE id=?", (root,)),
            ("UPDATE branches SET harness_id='' WHERE id=?", (root,)),
            (message, ("question", root)),
            ("UPDATE messages SET branch_id=? WHERE id='existing'", (root,)),
            (
                "INSERT INTO branches(id,tree_id,parent_id,title,harness_id,created_at,updated_at) VALUES('child',?,?,'child','codex','t','t')",
                (tree, root),
            ),
            (
                "INSERT INTO branches(id,tree_id,parent_id,title,created_at,updated_at) VALUES('child',?,?,'child','t','t')",
                (other, other_root),
            ),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql, args)
        db.execute(
            "UPDATE branches SET harness_id='dsh',next_model='x',preference_revision=2 WHERE id=?",
            (root,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE branches SET harness_id=NULL,next_model=NULL WHERE id=?",
                (root,),
            )
        db.execute(message, ("question", root))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE branches SET harness_id='codex' WHERE id=?", (root,))


def test_hp03_recover_prior_restore_before_upgrade(tmp_path):
    owner, cfg = config(tmp_path)
    old_library(cfg.path, owner, {"model": "partial"})
    backups = Backups(cfg)
    assert backups.owned
    previous = backups.owned.stage / "previous.sqlite3"
    library = old_library(previous, owner, {"model": "original"})
    write_private(
        backups.journal_path,
        {
            "owner_id": owner,
            "library_id": library,
            "db": paths.checksum(previous),
            "objects": sha256(b"").hexdigest(),
        },
    )
    with pytest.raises(Fault):
        upgrade.upgrade_registered(cfg)
    backups.recover_interrupted_restore()
    upgrade.upgrade_registered(cfg)
    assert owned_library.verify_owner(cfg.path, owner) == library
    assert (
        preferences(cfg.path)["harness_preferences"]["codex"]["default"]["model"]
        == "original"
    )


def test_hp03_conversion_detects_replaced_source(tmp_path, monkeypatch):
    owner, cfg = config(tmp_path)
    library = old_library(cfg.path, owner, {"model": "initial"})
    migrate = owned_library.migrate

    def change(path, *args, **kwargs):
        # Same normalized preference, different raw bytes.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE settings SET value_json=value_json || ' '")
        migrate(path, *args, **kwargs)

    monkeypatch.setattr(owned_library, "migrate", change)
    with pytest.raises(Fault):
        upgrade.upgrade_registered(cfg)
    assert owned_library.verify_owner(cfg.path, owner, allow_legacy=True) == library
    assert preferences(cfg.path) == {"model": "initial"}


def test_upgrade_0014_keeps_manual_anchors_and_settings(tmp_path):
    from account_data import _history

    owner, cfg = config(tmp_path)
    cfg.path.parent.mkdir(mode=0o700, parents=True)
    config_db = Config(str(ROOT / "alembic.ini"))
    config_db.attributes.update(path=cfg.path, owner_id=owner, staged=True)
    with MIGRATION_LOCK:
        command.upgrade(config_db, "0014")
    with connection(cfg.path, write=True) as d:
        _history(d)
    previous = preferences(cfg.path)
    upgrade.upgrade_registered(cfg)
    assert preferences(cfg.path) == previous
    with connection(cfg.path) as d:
        assert d.value("select is_harness_switch from anchors") == 0
        assert (
            d.value("select version_num from alembic_version") == owned_library.VERSION
        )

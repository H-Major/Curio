"""System storage tests. Every DB, key and lock lives under tmp_path."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from alembic import command
from legacy_workspace import make_legacy

from db import ROOT
from identity import storage
from identity.storage import StorageError, SystemStore


@pytest.fixture
def store(tmp_path):
    with closing(SystemStore(tmp_path).open()) as site:
        yield site


def add_user(db, uid="admin", *, role="admin"):
    db.execute(
        """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at)
           VALUES(?,?,?,'test',?,'active',1,1)""",
        (uid, uid + "@example.invalid", uid.lower() + "@example.invalid", role),
    )


def test_initial_policy_and_lock_across_restart(store):
    db = store.db
    assert not store.legacy
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert (
        db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "s0003"
    )
    assert "projects" not in {
        row[0] for row in db.execute("SELECT name FROM sqlite_schema")
    }
    assert dict(db.execute("SELECT * FROM system_policy").fetchone()) == {
        "id": 1,
        "user_access_enabled": 0,
        "public_access_enabled": 0,
        "domains_digest": None,
        "ever_multi_user": 0,
        "sandbox_mode": "auto",
        "download_source": "domestic_first",
        "access_epoch": 1,
        "revision": 1,
    }
    assert dict(db.execute("SELECT harness_id,enabled FROM harness_policy")) == {
        h: 0 for h in ("codex", "opencode", "antigravity", "dsh")
    }
    assert isinstance(store.secret, bytes) and len(store.secret) == 32
    assert store.secret not in store.path.read_bytes()
    if os.name == "posix":
        for name in (
            "system.sqlite3",
            "system.sqlite3-shm",
            "system.sqlite3-wal",
            ".identity.lock",
            ".identity.secret",
        ):
            assert (store.root / name).stat().st_mode & 0o077 == 0
    with pytest.raises(StorageError):
        SystemStore(store.root).open()
    # An independent service / maintenance command cannot acquire the lock either.
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from identity.storage import SystemStore, StorageError
from pathlib import Path
import sys
try:
    SystemStore(Path(sys.argv[1])).open()
except StorageError:
    sys.exit(0)
sys.exit(1)
""",
            str(store.root),
        ],
        cwd=ROOT / "src",
        timeout=15,
        check=False,
    )
    assert child.returncode == 0
    with store.transaction() as db:
        add_user(db)
    secret = store.secret
    store.close()
    store.open()
    assert store.secret == secret
    assert store.db.execute("SELECT id FROM users").fetchone()[0] == "admin"


def test_global_interlocks_and_unique_admin(store):
    with store.transaction() as db:
        add_user(db)
        add_user(db, "regular", role="user")
        db.execute("UPDATE system_policy SET sandbox_mode='off'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE system_policy SET user_access_enabled=1,ever_multi_user=1"
            )
        db.execute("UPDATE system_policy SET sandbox_mode='auto'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE system_policy SET user_access_enabled=1")
        db.execute("UPDATE system_policy SET ever_multi_user=1,user_access_enabled=1")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE system_policy SET sandbox_mode='off'")
        db.execute("UPDATE system_policy SET user_access_enabled=0,sandbox_mode='off'")
        with pytest.raises(sqlite3.IntegrityError):
            add_user(db, "second")
        with pytest.raises(sqlite3.IntegrityError):
            add_user(db, "Regular", role="user")
        for statement in (
            "UPDATE system_policy SET ever_multi_user=0",
            "DELETE FROM system_policy",
            "INSERT OR REPLACE INTO system_policy(id) VALUES(1)",
            "UPDATE users SET state='disabled' WHERE role='admin'",
            "UPDATE users SET role='user' WHERE role='admin'",
            "UPDATE users SET id='replaced' WHERE role='admin'",
            "DELETE FROM users WHERE role='admin'",
            "UPDATE users SET delete_after=1 WHERE role='user'",
            "UPDATE users SET state='pending_delete' WHERE role='user'",
            "UPDATE users SET task_epoch=0",
            "UPDATE harness_policy SET enabled=2",
            "INSERT INTO allowed_endpoints VALUES('1','dsh','https://user@example.invalid',1,1)",
            "INSERT INTO allowed_endpoints VALUES('1','opencode','http://localhost',1,1)",
            "INSERT INTO allowed_endpoints VALUES('1','unknown','https://example.invalid',1,1)",
            "INSERT INTO maintenance_jobs(user_id,kind,stage) VALUES('other','provision','new')",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement)
        db.execute(
            "INSERT INTO maintenance_jobs(user_id,kind,stage) VALUES('regular','provision','new')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO maintenance_jobs(user_id,kind,stage) VALUES('regular','provision','new')"
            )


def test_rollback_never_commits_changed_policy_or_users(store):
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as db:
        add_user(db)
        db.execute("UPDATE system_policy SET public_access_enabled=1")
        db.execute("INSERT INTO audit_events(id) VALUES('failure')")
    assert not store.db.in_transaction
    assert store.db.execute("SELECT count(*) FROM users").fetchone()[0] == 0
    assert (
        store.db.execute("SELECT public_access_enabled FROM system_policy").fetchone()[
            0
        ]
        == 0
    )
    store.close()
    store.open()
    with store.transaction() as db:
        add_user(db)


def test_consumed_invitation_and_audit_survive_account_deletion(store):
    with store.transaction() as db:
        add_user(db)
        add_user(db, "guest", role="user")
        db.execute(
            "INSERT INTO invitations VALUES('invite',zeroblob(32),'admin',0,20,1,10,'guest',NULL)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE invitations SET revoked_at=10")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO invitations VALUES('bad',randomblob(32),'guest',0,20,1,NULL,NULL,NULL)"
            )
        db.execute(
            "INSERT INTO audit_events VALUES('event',1,'delete','ok','admin','guest','request')"
        )
        db.execute(
            "INSERT INTO recovery_codes VALUES('code',zeroblob(32),'guest','admin',0,10,1,1,NULL,NULL)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO recovery_codes VALUES('code2',randomblob(32),'guest','admin',0,10,1,1,NULL,NULL)"
            )
        db.execute("UPDATE users SET state='purging',delete_after=2 WHERE id='guest'")
        db.execute("DELETE FROM users WHERE id='guest'")
        db.execute("INSERT INTO deleted_users VALUES('guest',10)")
        with pytest.raises(sqlite3.IntegrityError):
            add_user(db, "guest", role="user")
        add_user(db, "Guest", role="user")
        assert tuple(
            db.execute("SELECT used_at,used_by FROM invitations").fetchone()
        ) == (10, None)
        assert db.execute("SELECT target_id FROM audit_events").fetchone()[0] == "guest"
        assert not db.execute("SELECT 1 FROM recovery_codes").fetchone()


def test_expiration_and_audit_rotation(store):
    instant = 100 * 86400
    with store.transaction() as db:
        add_user(db)
        add_user(db, "guest", role="user")
        db.execute(
            """INSERT INTO web_sessions VALUES(
            's','guest',randomblob(32),randomblob(32),2,1,1,1,'local','https://localhost',
            'device',0,1,1,10,20,?,3,'logout')""",
            (instant,),
        )
        db.execute(
            "INSERT INTO spent_refresh VALUES(zeroblob(32),'s',1,1,?)", (instant,)
        )
        db.execute(
            "INSERT INTO recovery_codes VALUES('code',zeroblob(32),'guest','admin',0,?,1,1,NULL,NULL)",
            (instant,),
        )
        db.execute(
            "INSERT INTO audit_events VALUES('event',?,'login','ok',NULL,NULL,'request')",
            (instant - 90 * 86400,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO spent_refresh VALUES(randomblob(32),'s',1,1,?)", (instant,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE web_sessions SET access_digest='raw'")
    for now, expected in [(instant - 0.1, 1), (instant, 0)]:
        store.prune(now)
        for table in (
            "web_sessions",
            "spent_refresh",
            "audit_events",
            "recovery_codes",
        ):
            assert (
                store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                == expected
            )


def test_non_private_upgrade_root_is_rejected_before_claim_or_lock(tmp_path):
    root = tmp_path / "upgrade"
    source = make_legacy(root, all_backups=False)
    original = source.read_bytes()
    if os.name == "posix":
        for mode in (0o755, 0o750, 0o711):
            root.chmod(mode)
            with pytest.raises(StorageError, match="0700"):
                SystemStore(root, upgrade_legacy=True).open()
            assert not (root / ".identity.lock").exists()
            assert not (root / "system.sqlite3").exists()
            assert root.stat().st_mode & 0o777 == mode
        root.chmod(0o700)
    with closing(SystemStore(root, upgrade_legacy=True).open()) as store:
        assert store.legacy
    assert source.read_bytes() == original


def test_legacy_import_requires_opt_in_and_uses_sandbox_only_at_bootstrap(tmp_path):
    root = tmp_path / "old"
    path = make_legacy(root, all_backups=False)
    original = path.read_bytes()
    with pytest.raises(StorageError, match="升级"):
        SystemStore(root).open()
    assert not (root / "system.sqlite3").exists()
    with closing(SystemStore(root, upgrade_legacy=True).open()) as store:
        assert store.legacy
        policy = store.db.execute("SELECT * FROM system_policy").fetchone()
        assert (
            policy["sandbox_mode"] == "off" and policy["download_source"] == "official"
        )
        assert not policy["user_access_enabled"] and not policy["public_access_enabled"]
    (root / "sandbox.json").write_text("{}", encoding="utf-8")
    with closing(SystemStore(root).open()) as store:
        assert store.legacy
        assert (
            store.db.execute("SELECT sandbox_mode FROM system_policy").fetchone()[0]
            == "off"
        )
    assert path.read_bytes() == original


def test_startup_failure_before_publish_releases_directory(tmp_path, monkeypatch):
    root = tmp_path / "new"
    root.mkdir(mode=0o700)
    sandbox = root / "sandbox.json"
    sandbox.write_bytes(b"broken")
    with pytest.raises(StorageError, match="沙箱"):
        SystemStore(root).open()
    sandbox.unlink()

    def disk_full(*args):
        raise OSError(28, "full")

    with monkeypatch.context() as patch:
        patch.setattr(command, "upgrade", disk_full)
        with pytest.raises(StorageError):
            SystemStore(root).open()
    assert not (root / "system.sqlite3").exists()
    assert not (root / ".identity.secret").exists()
    SystemStore(root).open().close()


@pytest.mark.parametrize(
    "file", ["system.sqlite3", ".identity.secret", ".identity.lock"]
)
def test_cannot_reclaim_after_loss_of_one_component(tmp_path, file):
    with closing(SystemStore(tmp_path).open()) as store, store.transaction() as db:
        add_user(db)
    (tmp_path / file).unlink()
    with pytest.raises(StorageError):
        SystemStore(tmp_path, upgrade_legacy=True).open()


def test_empty_system_db_copy_cannot_replace_a_claimed_instance(tmp_path):
    with closing(SystemStore(tmp_path).open()) as store:
        filename = store.path
        unclaimed = filename.read_bytes()
        with store.transaction() as db:
            add_user(db)
    filename.write_bytes(unclaimed)
    with pytest.raises(StorageError):
        SystemStore(tmp_path).open()


@pytest.mark.parametrize(
    "damage", ["wrong_secret", "db", "trigger", "version", "partial"]
)
def test_damage_never_reinitializes(tmp_path, damage):
    with closing(SystemStore(tmp_path).open()) as store:
        if damage == "trigger":
            store.db.execute("DROP TRIGGER keep_admin")
        elif damage == "version":
            store.db.execute("UPDATE alembic_version SET version_num='s0000'")
    if damage == "db":
        store.path.write_bytes(b"invalid")
    elif damage == "wrong_secret":
        store.secret_path.write_bytes(bytes(32))
    elif damage == "partial":
        (tmp_path / "users").mkdir()
    with pytest.raises(StorageError):
        SystemStore(tmp_path).open()


@pytest.mark.parametrize(
    "name",
    ["system.sqlite3", ".identity.lock", ".identity.secret", "system.sqlite3-wal"],
)
def test_reject_links_to_private_storage(tmp_path, name):
    root = tmp_path / "new"
    SystemStore(root).open().close()
    target = root / name
    target.unlink(missing_ok=True)
    outside = tmp_path / "outside"
    outside.write_bytes(b"untouched")
    if os.name == "posix":
        target.symlink_to(outside)
        with pytest.raises(StorageError):
            SystemStore(root).open()
        target.unlink()
    target.hardlink_to(outside)
    with pytest.raises(StorageError):
        SystemStore(root).open()
    assert outside.read_bytes() == b"untouched"


@pytest.mark.parametrize("name", [".identity.secret", "system.sqlite3"])
def test_interrupted_initial_publication_reuses_pair(tmp_path, monkeypatch, name):
    site = SystemStore(tmp_path)
    rename = storage.Path.rename

    def interrupted(path, target):
        if target == tmp_path / name:
            raise OSError(28, "full")
        return rename(path, target)

    with monkeypatch.context() as patch:
        patch.setattr(storage.Path, "rename", interrupted)
        with pytest.raises(StorageError):
            site.open()
    key = (
        site.secret_path
        if site.secret_path.exists()
        else site.staging / site.secret_path.name
    )
    secret = key.read_bytes()
    with closing(site.open()):
        assert secret == site.secret
        assert not site.staging.exists()
        assert not site.db.execute("SELECT 1 FROM users").fetchone()


def test_interrupted_admin_commit_resumes_same_administrator(tmp_path, monkeypatch):
    with closing(SystemStore(tmp_path).open()) as site:

        def power_loss(fd, data):
            raise OSError(28, "full")

        with monkeypatch.context() as patch:
            patch.setattr(storage, "_append_marker", power_loss)
            with pytest.raises(OSError), site.transaction() as db:
                add_user(db)
                db.execute("UPDATE users SET state='provisioning'")
                db.execute(
                    "INSERT INTO maintenance_jobs(user_id,kind,stage) VALUES('admin','provision','new')"
                )
    with closing(site.open()):
        assert (
            site.db.execute("SELECT user_id FROM maintenance_jobs").fetchone()[0]
            == "admin"
        )
        with pytest.raises(sqlite3.IntegrityError), site.transaction() as db:
            add_user(db, "other")


def test_malformed_or_shared_directory_is_never_opened(tmp_path):
    if os.name == "posix":
        root = tmp_path / "real"
        root.mkdir()
        alias = tmp_path / "alias"
        alias.symlink_to(root, target_is_directory=True)
        with pytest.raises(StorageError):
            SystemStore(alias / "instance").open()
        assert not (root / "instance").exists()
        root.chmod(0o777)
        with pytest.raises(StorageError):
            SystemStore(root).open()
        root.chmod(0o700)
        SystemStore(root).open().close()
        (root / ".identity.secret").chmod(0o644)
        with pytest.raises(StorageError):
            SystemStore(root).open()
    orphan = tmp_path / "orphan"
    orphan.mkdir(mode=0o700)
    (orphan / "users").mkdir()
    with pytest.raises(StorageError):
        SystemStore(orphan).open()
    assert not (orphan / "system.sqlite3").exists()


def install_prior_site(root, *, claimed=True, version="s0001"):
    from hashlib import sha256

    path = root / "system.sqlite3"
    path.touch(mode=0o600)
    key = root / ".identity.secret"
    key.touch(mode=0o600)
    key.write_bytes(os.urandom(32))
    cfg = storage._config(path)
    cfg.attributes.update(
        secret_digest=sha256(key.read_bytes()).digest(),
        legacy=False,
        sandbox_preferences=("auto", "official"),
    )
    with storage.MIGRATION_LOCK:
        command.upgrade(cfg, version)
    with closing(sqlite3.connect(path)) as db:
        if claimed:
            add_user(db)
            add_user(db, "one", role="user")
            db.execute("UPDATE users SET state='disabled' WHERE id='one'")
            db.execute("UPDATE system_policy SET ever_multi_user=1,revision=3")
        db.commit()
        seal, _ = storage._check_schema(db, key.read_bytes())
    assert seal.startswith(f"CurioTree:{version}:".encode())
    lock = root / ".identity.lock"
    lock.touch(mode=0o600)
    lock.write_bytes(seal + (sha256(b"admin").digest() if claimed else b""))
    return path


@pytest.mark.parametrize("version", ["s0001", "s0002"])
@pytest.mark.parametrize("claimed", [True, False])
@pytest.mark.parametrize("boundary", ["normal", "before_seal", "sealed", "committed"])
def test_upgrade_site_programs_keeps_identity_across_interruptions(
    tmp_path, claimed, boundary, monkeypatch, version
):
    old = install_prior_site(tmp_path, claimed=claimed, version=version)
    before = old.read_bytes()
    if boundary != "normal":
        append = storage._append_marker

        def stop(fd, data):
            if boundary == "before_seal" or (
                boundary == "committed" and data == storage._COMMITTED
            ):
                raise OSError("disk full")
            append(fd, data)
            if boundary == "sealed":
                raise OSError("commit interrupted")

        with monkeypatch.context() as patch:
            patch.setattr(storage, "_append_marker", stop)
            with pytest.raises(StorageError):
                SystemStore(tmp_path).open()
    with closing(SystemStore(tmp_path).open()) as store:
        db = store.db
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0003"
        )
        assert not db.execute(
            "SELECT 1 FROM harness_policy WHERE program_state IS NOT NULL"
        ).fetchone()
        assert (
            db.execute("SELECT download_source FROM system_policy").fetchone()[0]
            == "official"
        )
        if claimed:
            assert (
                db.execute("SELECT state FROM users WHERE id='one'").fetchone()[0]
                == "disabled"
            )
            assert db.execute("SELECT revision FROM system_policy").fetchone()[0] == 3
        else:
            assert not db.execute("SELECT 1 FROM users").fetchone()
            with store.transaction() as connection:
                add_user(connection)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE harness_policy SET program_state=?", ("X" * 262145,))
        db.execute(
            "UPDATE harness_policy SET program_state='{}' WHERE harness_id='codex'"
        )
    with closing(SystemStore(tmp_path).open()) as store:
        assert (
            store.db.execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
            == "admin"
        )
        assert (
            store.db.execute(
                "SELECT program_state FROM harness_policy WHERE harness_id='codex'"
            ).fetchone()[0]
            == "{}"
        )
    # Even a consistent schema and the correct old secret must not authorize rollback.
    old.write_bytes(before)
    with pytest.raises(StorageError):
        SystemStore(tmp_path).open()


@pytest.mark.parametrize("damage", ["schema", "claim", "seal"])
def test_corrupt_site_never_advances_to_program_management(tmp_path, damage):
    path = install_prior_site(tmp_path)
    lock = tmp_path / ".identity.lock"
    if damage == "schema":
        with closing(sqlite3.connect(path)) as db:
            db.execute("DROP TRIGGER keep_admin")
    elif damage == "claim":
        lock.write_bytes(lock.read_bytes()[:-32] + os.urandom(32))
    else:
        lock.write_bytes(lock.read_bytes() + storage._CURRENT + os.urandom(32))
    with pytest.raises(StorageError):
        SystemStore(tmp_path).open()
    with closing(sqlite3.connect(path)) as db:
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0001"
        )


@pytest.mark.parametrize("chained", [False, True])
def test_hp03_offline_program_site_verification_does_not_upgrade(
    tmp_path, monkeypatch, chained
):
    if chained:
        path = install_prior_site(tmp_path)
        advance = SystemStore._advance

        def pause(self, version, *args):
            if version == "s0003":
                raise OSError("stop after s0002")
            return advance(self, version, *args)

        with monkeypatch.context() as patch:
            patch.setattr(SystemStore, "_advance", pause)
            with pytest.raises(StorageError):
                SystemStore(tmp_path).open()
    else:
        path = install_prior_site(tmp_path, version="s0002")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT INTO allowed_endpoints VALUES('k','dsh','https://example.invalid',1,3)"
        )
        db.execute(
            "UPDATE harness_policy SET enabled=1,revision=5,program_state='{}' WHERE harness_id='dsh'"
        )
        db.execute("DELETE FROM harness_policy WHERE harness_id='antigravity'")
    lock = tmp_path / ".identity.lock"
    before = lock.read_bytes()
    with SystemStore(tmp_path).snapshot() as site:
        assert (
            site.db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0002"
        )
        assert site.db.execute("SELECT COUNT(*) FROM harness_policy").fetchone()[0] == 3
    assert lock.read_bytes() == before
    with closing(SystemStore(tmp_path).open()) as site:
        assert site.db.execute("SELECT COUNT(*) FROM harness_policy").fetchone()[0] == 4
        assert tuple(site.db.execute("SELECT * FROM allowed_endpoints").fetchone()) == (
            "k",
            "dsh",
            "https://example.invalid",
            1,
            3,
        )
        assert tuple(
            site.db.execute(
                "SELECT * FROM harness_policy WHERE harness_id='dsh'"
            ).fetchone()
        ) == ("dsh", 1, 5, "{}")
        with site.transaction() as db:
            db.execute("INSERT INTO harness_policy(harness_id) VALUES('example')")
            db.execute(
                "INSERT INTO allowed_endpoints VALUES('new','example','https://example.invalid',1,1)"
            )
        with pytest.raises(sqlite3.IntegrityError), site.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES('other','example','https://example.invalid',1,1)"
            )
    assert lock.read_bytes().startswith(before)
    assert lock.read_bytes().endswith(storage._COMMITTED)


def test_hp03_unclaimed_maintenance_neither_claims_nor_makes_a_snapshot(tmp_path):
    path = install_prior_site(tmp_path, claimed=False, version="s0002")
    marker = tmp_path / ".identity.lock"
    before = marker.read_bytes()
    with SystemStore(tmp_path).maintenance() as store, store.transaction() as db:
        assert not db.execute("SELECT 1 FROM users").fetchone()
    with pytest.raises(StorageError), SystemStore(tmp_path).snapshot():
        pass
    assert marker.read_bytes() == before
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "s0002",
        )

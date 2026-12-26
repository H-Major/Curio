"""Freeze only the installed account edition. Never migrate or repair source data."""

import hashlib
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

import owned_library
from db import ACTIVE, canonical_id, uid
from identity.common import audit
from identity.core import domain_digest
from identity.storage import SystemStore
from owned_backups import OwnedBackups
from personal_credentials import verify_connections
from personal_credentials.keys import ENV, Keyring, unb64
from personal_credentials.safe import check, decode, read
from public_domains import PublicDomains
from workspaces import paths

from .archive import entries


def checkpoint(db: sqlite3.Connection):
    db.execute("PRAGMA trusted_schema=OFF")
    check(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
    check(db.execute("PRAGMA foreign_key_check").fetchone() is None)
    check(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0)


@contextmanager
def database(path: Path):
    owned_library.check_files(path)
    check(not os.path.lexists(path.with_name(path.name + "-journal")))
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        checkpoint(db)
        yield db


def verify_home(root: Path, owner: str, versions: set[str]):
    folder = paths.home(root, owner)
    check(not os.path.lexists(folder / ".restore-journal.json"))
    check(not os.path.lexists(folder / ".restore-stage"))
    check(not os.path.lexists(folder / ".harness-upgrade"))
    path = folder / "learning.sqlite3"
    library = owned_library.verify_owner(path, owner, allow_legacy=True)
    with database(path) as db:
        version = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        check(version in versions)
        versions.intersection_update({version})
        for query in (
            f"SELECT 1 FROM runs WHERE status IN {ACTIVE} LIMIT 1",
            "SELECT 1 FROM requests WHERE state='preparing' LIMIT 1",
            "SELECT 1 FROM draft_uploads WHERE state IN ('reserved','uploading') LIMIT 1",
        ):
            check(db.execute(query).fetchone() is None)
        for blob, checksum, size in db.execute(
            """SELECT DISTINCT b.id,b.sha256,b.size_bytes FROM attachment_blobs b
               JOIN attachments a ON a.blob_id=b.id WHERE b.state='available'"""
        ):
            check(canonical_id(blob))
            obj = folder / "attachments/objects" / blob
            check(paths.file(obj).st_size == size and paths.checksum(obj) == checksum)
    verify_connections(folder, owner, root)
    OwnedBackups.verify_all(folder, owner)
    return library


def verify_reservations(root: Path):
    """Verify the separately committed nonce journal, including retained blobs."""
    system = root / "credential-system"
    check(not (system / "key-init.json").exists())
    vaults = [
        home / "vault"
        for home in paths.users(root).iterdir()
        if (home / "vault").exists()
    ]
    if not (system / "key.json").exists():
        check(not (system / "nonce.sqlite3").exists())
        check(not any(file for folder in vaults for file in paths.contents(folder)))
        return
    check(ENV in os.environ)
    ring = Keyring(root, root)
    with database(ring.ledger) as ledger:
        check(ledger.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
        ledger.execute("SELECT key_id,iv FROM nonce LIMIT 0")
        for folder in vaults:
            for obj in paths.contents(folder):
                data = decode(read(obj))
                nonce = unb64(data["nonce"])
                check(len(nonce) == 12)
                check(
                    ledger.execute(
                        "SELECT 1 FROM nonce WHERE key_id=? AND iv=?",
                        (data["key_id"], nonce),
                    ).fetchone()
                )


def validate(store: SystemStore):
    root, db = store.root, store.db
    schema = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    check(schema in ("s0002", "s0003", "s0004", "s0005", "s0006"))
    if schema in ("s0005", "s0006"):
        check(
            not db.execute(
                "SELECT 1 FROM demo_models m JOIN users u ON u.id=m.owner_id WHERE u.role!='admin'"
            ).fetchone()
        )
        check(
            not db.execute(
                """SELECT 1 FROM system_policy WHERE demo_enabled=1 AND
               NOT EXISTS(SELECT 1 FROM users WHERE is_demo AND state='active')"""
            ).fetchone()
        )
    versions = {"0013"} if schema == "s0002" else {"0014"}
    if schema in ("s0005", "s0006"):
        versions.update({"0015", "0016", owned_library.VERSION})
    check(db.execute("SELECT 1 FROM maintenance_jobs LIMIT 1").fetchone() is None)
    for name in (".curio-purge", ".curio-preparation"):
        if os.path.lexists(root / name):
            check(not any(paths.directory(root / name).iterdir()))
    # Check every parent and SQLite side file before following any references.
    for _ in entries(root, checkpointed=False):
        pass
    config = db.execute(
        "SELECT public_access_enabled,domains_digest FROM system_policy WHERE id=1"
    ).fetchone()
    source = root / "public-domains.json"
    domains = (
        PublicDomains.model_validate_json(read(source, private=False)).domains
        if source.exists()
        else []
    )
    if config[0]:
        check(domains and config[1] == domain_digest(domains))
    users = db.execute("SELECT id,state,role FROM users").fetchall()
    check(sum(row[2] == "admin" and row[1] == "active" for row in users) == 1)
    check({user[0] for user in users} == {p.name for p in paths.users(root).iterdir()})
    check(
        db.execute(
            "SELECT 1 FROM users JOIN deleted_users ON users.id=deleted_users.user_id LIMIT 1"
        ).fetchone()
        is None
    )
    verify_reservations(root)
    libraries = set()
    for owner, state, _ in users:
        check(state in ("active", "disabled", "pending_delete"))
        libraries.add(verify_home(root, owner, versions))
    check(len(libraries) == len(users))
    checkpoint(db)
    return hashlib.sha256(store.secret).hexdigest()


@contextmanager
def frozen(root: Path, *, pending=False):
    # SystemStore normally also initializes new instances. Offline capture
    # must never treat an incomplete or wrong source as a first launch.
    paths.directory(root, boundary=True)
    for name in (".identity.lock", ".identity.secret", "system.sqlite3"):
        check(paths.file(root / name).st_size > 0)
    check(not os.path.lexists(root / ".curio-identity-init"))
    check(not os.path.lexists(root / "system.sqlite3-journal"))
    with SystemStore(root).snapshot(pending=pending) as store:
        yield validate(store), store.seal


def quarantine(root: Path):
    """Only operate on a private, unpublished, independently matched clone."""
    now = time.time()
    with database(root / "system.sqlite3") as db:
        db.execute("PRAGMA secure_delete=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """UPDATE system_policy SET user_access_enabled=0,public_access_enabled=0,
                   access_epoch=access_epoch+1,revision=revision+1 WHERE id=1"""
            )
            db.execute(
                "UPDATE users SET auth_epoch=auth_epoch+1,task_epoch=task_epoch+1,revision=revision+1"
            )
            if db.execute("SELECT version_num FROM alembic_version").fetchone()[0] in (
                "s0005",
                "s0006",
            ):
                db.execute("""UPDATE system_policy SET demo_enabled=0,
                              demo_epoch=demo_epoch+1,demo_link_nonce=NULL""")
                db.execute("UPDATE demo_harnesses SET enabled=0,revision=revision+1")
                db.execute("UPDATE demo_models SET enabled=0,revision=revision+1")
            if (
                db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                == "s0006"
            ):
                db.execute(
                    "UPDATE harness_auto SET stopped=1,notice=0,personal_revision=NULL,failure=NULL"
                )
            db.execute("DELETE FROM web_sessions")
            for table in ("invitations", "recovery_codes"):
                db.execute(
                    f"UPDATE {table} SET revoked_at=? WHERE used_at IS NULL AND revoked_at IS NULL",
                    (now,),
                )
            for table in ("harness_policy", "allowed_endpoints"):
                db.execute(f"UPDATE {table} SET enabled=0, revision=revision+1")
            audit(db, {"curio.request_id": uid()}, now, "site.offline_restore")
        checkpoint(db)
    # A restored page or an unsent request must not mutate the new library
    # under a previous generation, even after a fresh login.
    for folder in paths.users(root).iterdir():
        with database(folder / "learning.sqlite3") as db:
            with db:
                db.execute("UPDATE catalog_state SET library_id=?", (uid(),))
                db.execute("UPDATE sessions SET state='stale'")
            checkpoint(db)

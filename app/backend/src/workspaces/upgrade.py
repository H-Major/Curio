"""Cold-start only. Publish an owner's verified legacy → current copy beside its source."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import owned_library
from db import Settings, canonical_id, require
from harness_plugins.opencode.migration import directories
from private_files import write_private

from . import paths
from .provision import reserve

STAGE = ".harness-upgrade"
REPORT = ".harness-upgrade.json"


def _verify_objects(path: Path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for blob, size, digest in db.execute(
            """SELECT DISTINCT b.id,b.size_bytes,b.sha256 FROM attachment_blobs b
               JOIN attachments a ON a.blob_id=b.id WHERE b.state='available'"""
        ):
            paths.validate(canonical_id(blob))
            obj = path.parent / "attachments" / "objects" / blob
            paths.validate(
                paths.file(obj).st_size == size and paths.checksum(obj) == digest
            )


def _stage(cfg: Settings, owner: str, library: str, stage: Path):
    path = cfg.path.absolute()
    size = paths.file(path).st_size
    wal = path.with_name(path.name + "-wal")
    if os.path.lexists(wal):
        size += paths.file(wal).st_size
    reserve(path.parent, 4 * size, cfg.disk_reserve_bytes)
    _verify_objects(path)
    catalog = directories(path.parent, owner)
    # The service owns the site lock, no workspace handles exist, and switching
    # to DELETE refuses a concurrent reader. Include committed WAL frames before
    # taking the immutable source copy and hashing both sides of the replacement.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        require(
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0,
            "BRANCH_BUSY",
        )
        require(
            db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",),
            "BRANCH_BUSY",
        )
    paths.directory(stage, create=True)
    previous, target = stage / "source.sqlite3", stage / "target.sqlite3"
    paths.copy_file(path, previous)
    paths.copy_file(previous, target)
    report = owned_library.prepare_library(
        target,
        owner,
        directories=catalog,
        legacy_id="fake" if cfg.provider == "fake" else "codex",
    )
    paths.validate(
        report["source_version"] in owned_library.LEGACY
        and report["library_id"] == library
    )
    paths.sync_tree(stage)
    write_private(
        stage / "ready.json",
        {
            "owner": owner,
            "library": library,
            "source": paths.checksum(previous),
            "target": paths.checksum(target),
            "conversion": report["preferences_conversion"],
        },
    )
    paths.sync(stage)
    paths.sync(path.parent)


def _publish(path: Path, owner: str, library: str, stage: Path):
    journal = stage / "ready.json"
    with paths.reader(journal) as f:
        record = json.load(f)
    paths.validate(record["owner"] == owner and record["library"] == library)
    previous, target = stage / "source.sqlite3", stage / "target.sqlite3"
    paths.validate(
        paths.checksum(previous) == record["source"]
        and owned_library.verify_owner(previous, owner, allow_legacy=True) == library
    )
    for suffix in ("-wal", "-shm", "-journal"):
        paths.validate(not os.path.lexists(str(path) + suffix))
    if os.path.lexists(target):
        paths.validate(
            paths.checksum(path) == record["source"]
            and paths.checksum(target) == record["target"]
            and owned_library.verify_owner(target, owner, allow_legacy=True) == library
        )
        target.replace(path)
    paths.sync(path.parent)
    paths.sync(stage)
    paths.validate(
        paths.checksum(path) == record["target"]
        and owned_library.verify_owner(path, owner, allow_legacy=True) == library
    )
    # No paths, models, connection IDs or credentials in the retained report.
    if record["conversion"] is not None:
        write_private(path.parent / REPORT, record["conversion"])
    paths.sync(path.parent)
    journal.unlink()
    paths.sync(stage)
    paths.remove_tree(stage)


def upgrade_registered(cfg: Settings):
    """Resume publication before any workspace handles can be created."""
    owner, path = cfg.owner_id, cfg.path.absolute()
    if not owner:
        raise ValueError("Missing workspace owner")
    stage = path.parent / STAGE
    paths.validate(not os.path.lexists(path.parent / ".restore-journal.json"))
    library = owned_library.verify_owner(path, owner, allow_legacy=True)
    if os.path.lexists(stage):
        paths.directory(stage)
        paths.check_tree(stage)
        if os.path.lexists(stage / "ready.json"):
            _publish(path, owner, library, stage)
            return upgrade_registered(cfg)
        # No switch can occur before ready.json. Failed staging and a crash
        # after completion both leave the installed library authoritative.
        paths.remove_tree(stage)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        version = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    if version in owned_library.LEGACY:
        _stage(cfg, owner, library, stage)
        _publish(path, owner, library, stage)

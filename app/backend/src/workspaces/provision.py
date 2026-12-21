"""Restartable installation. Blocking steps only operate on a private staging copy."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import maintenance
import owned_library
import personal_credentials as credentials
from db import require
from harness_plugins.opencode.migration import single_user
from private_files import write_private

from . import paths

SOURCE = "learning.sqlite3"
REPORT = ".provision.json"
# The managed binaries and installation caches stay on the host. Only inputs
# needed by the migration are copied. Never discover credentials via $HOME.
_INPUTS = (
    SOURCE,
    SOURCE + "-wal",
    SOURCE + "-journal",
    ".restore-journal.json",
    "learning.rollback",
    "learning.rollback-wal",
    "attachments",
    "backups",
    "codex-login/auth.json",
    "codex-programs",
    "antigravity-home",
    "dsh-home",
    "opencode-home",
    "sandbox.json",
    "public-domains.json",
)
_SECRET_FILES = (
    "codex-programs/*/preferences.json",
    "antigravity-home/*/connections.json",
    "antigravity-home/*/logins/*/.gemini/antigravity-cli/antigravity-oauth-token-unified*",
    "dsh-home/*/connections.json",
    "dsh-home/*/secrets/*.json",
    "opencode-home/connections.json",
    "opencode-home/profiles/*/data/opencode.db*",
    "opencode-home/profiles/*/data/auth.json",
)


def inputs(root: Path):
    for name in _INPUTS:
        item = root / name
        if name == "codex-login/auth.json" and os.path.lexists(item.parent):
            paths.directory(item.parent, private=False)
        if not os.path.lexists(item):
            continue
        if name in {"attachments", "backups"}:
            yield from paths.walk(item)
        elif name in {
            "codex-programs",
            "antigravity-home",
            "dsh-home",
            "opencode-home",
        }:
            # Match only credential/configuration paths. Do not follow links
            # into managed packages or runtime caches.
            for pattern in _SECRET_FILES:
                if not pattern.startswith(name + "/"):
                    continue
                selected = [root]
                parts = Path(pattern).parts
                for part in parts[:-1]:
                    selected = [
                        paths.directory(d, private=False)
                        for parent in selected
                        for d in parent.glob(part)
                    ]
                for parent in selected:
                    for child in parent.glob(parts[-1]):
                        if child.name.endswith("-shm"):
                            continue
                        paths.file(child)
                        yield child
        else:
            paths.file(item)
            yield item


def inventory(root: Path, *, legacy=False):
    files = {}
    for item in inputs(root) if legacy else paths.walk(root):
        if item == root or item == root / REPORT:
            continue
        name = item.relative_to(root).as_posix()
        if item.is_dir():
            files[name + "/"] = "directory"
        elif item.name != SOURCE + "-shm" and (
            item.name != SOURCE + "-wal" or item.stat().st_size
        ):
            files[name] = paths.checksum(item)
    return files


def reserve(root: Path, size: int, reserve_bytes: int):
    require(shutil.disk_usage(root).free >= size + reserve_bytes, "STORAGE_LIMIT", 507)


def consolidate(name: Path):
    # Operate on a frozen copy only. Keep the original database, WAL and
    # the prior site's rollback files untouched even when recovery fails.
    paths.file(name)
    destination = name.with_suffix(".consolidated")
    paths.validate(not os.path.lexists(destination))
    maintenance.copy_db(name, destination)
    destination.replace(name)
    for suffix in ("-shm", "-wal", "-journal"):
        name.with_name(name.name + suffix).unlink(missing_ok=True)


def freeze(root: Path, target: Path, reserve_bytes: int):
    paths.directory(root, boundary=True)
    files = list(inputs(root))
    reserve(root, 3 * sum(p.stat().st_size for p in files), reserve_bytes)
    before = inventory(root, legacy=True)
    for item in files:
        dest = target / item.relative_to(root)
        if item.is_dir():
            dest.mkdir(mode=0o700)
            continue
        dest.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        paths.copy_file(item, dest)
        if item.parent == root / "backups" and item.suffix == ".sqlite3":
            # The legacy sqlite_v1 format derives creation time from mtime.
            timestamp = item.stat().st_mtime_ns
            os.utime(dest, ns=(timestamp, timestamp))
    paths.validate(
        before == inventory(root, legacy=True) == inventory(target, legacy=True)
    )
    if (target / ".restore-journal.json").exists():
        consolidate(target / "learning.rollback")
        maintenance.recover_legacy_restore(target, root)
    consolidate(target / SOURCE)
    for item in target.glob("opencode-home/profiles/*/data/opencode.db"):
        consolidate(item)
    return before


def transfer_attachments(snapshot: Path, stage: Path):
    # Do not classify a new copy failure as pre-existing loss. The complete
    # original file list is anchored to the system journal before this step.
    missing = []
    files = 0
    with closing(sqlite3.connect(stage / SOURCE)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='attachment_blobs'"
        ).fetchone():
            return {"count": 0, "missing": []}
        # mkdir(parents=True) would ignore mode for the intermediate directory
        # and make a migrated library unusable under a common 0022 umask.
        attachments = paths.directory(stage / "attachments", create=True)
        target = paths.directory(attachments / "objects", create=True)
        for identifier, digest, size, state in db.execute(
            "SELECT id,sha256,size_bytes,state FROM attachment_blobs ORDER BY id"
        ):
            paths.identity(identifier)
            src = snapshot / "attachments" / "objects" / identifier
            if state == "missing" or not os.path.lexists(src):
                if state == "available":
                    db.execute(
                        "UPDATE attachment_blobs SET state='missing' WHERE id=?",
                        (identifier,),
                    )
                if state != "pending_delete":
                    missing.append(identifier)
                continue
            paths.validate(
                paths.file(src).st_size == size and paths.checksum(src) == digest
            )
            dest = target / identifier
            paths.copy_file(src, dest)
            dest.chmod(0o400)
            files += 1
    return {"count": files, "missing": missing}


def checked_json(path: Path, reference: str):
    paths.validate(paths.checksum(path) == reference)
    return json.loads(path.read_bytes())


@dataclass(frozen=True, slots=True)
class Install:
    root: Path
    owner: str
    kind: str
    reserve_bytes: int

    def __post_init__(self):
        paths.identity(self.owner)
        paths.validate(self.kind in {"provision", "upgrade"})

    @property
    def pending(self):
        return self.root / ".curio-preparation" / self.owner

    @property
    def installed(self):
        return self.root / "users" / self.owner

    def scratch(self, *, create=False):
        paths.directory(self.pending.parent, create=create)
        paths.directory(self.pending, create=create)
        marker = self.pending / ".owner"
        if create and not any(self.pending.iterdir()):
            write_private(marker, self.owner)
        paths.file(marker)
        paths.validate(json.loads(marker.read_bytes()) == self.owner)
        return self.pending

    def snapshot(self, reference: str | None) -> tuple[str, str | None]:
        reserve(self.root, 1024 * 1024, self.reserve_bytes)
        paths.users(self.root, create=True)
        paths.validate(not os.path.lexists(self.installed))
        scratch = self.scratch(create=True)
        source = scratch / "source"
        paths.remove_tree(source)
        paths.directory(source, create=True)
        version = None
        original = {}
        if self.kind == "upgrade":
            original = freeze(self.root, source, self.reserve_bytes)
            with closing(
                sqlite3.connect((source / SOURCE).as_uri() + "?mode=ro", uri=True)
            ) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                version = db.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchone()[0]
                paths.validate(version in {f"{i:04}" for i in range(1, 13)})
        report = {
            "owner": self.owner,
            "kind": self.kind,
            "source": original,
            "copy": inventory(source),
            "enabled": json.loads(reference or "[]"),
        }
        write_private(scratch / "snapshot.json", report)
        paths.sync_tree(scratch)
        return paths.checksum(scratch / "snapshot.json"), version

    def stage(self, reference: str) -> str:
        scratch = self.scratch()
        report = checked_json(scratch / "snapshot.json", reference)
        paths.validate(report["owner"] == self.owner and report["kind"] == self.kind)
        source = scratch / "source"
        paths.validate(report["copy"] == inventory(source))
        container = paths.directory(scratch / "install", create=True)
        dest = container / self.owner
        paths.remove_tree(dest)
        paths.directory(dest, create=True)
        reserve(
            self.root,
            2 * sum(paths.file(item).st_size for item in paths.contents(source)),
            self.reserve_bytes,
        )
        if self.kind == "upgrade":
            paths.copy_file(source / SOURCE, dest / SOURCE)
            report["attachments"] = transfer_attachments(source, dest)
        report["database"] = owned_library.prepare_library(
            dest / SOURCE,
            self.owner,
            directories=single_user(source, self.owner)
            if self.kind == "upgrade"
            else None,
            legacy_id="fake" if "fake" in report["enabled"] else "codex",
        )
        if self.kind == "upgrade":
            report["backups"] = maintenance.import_legacy_backups(
                source, dest, self.owner
            )
            report["connections"] = credentials.migrate_connections(
                source, dest, self.owner, self.root
            )
            if "fake" in report["enabled"]:
                credentials.ensure_fake(dest, self.owner, self.root, enabled=True)
        else:
            report["connections"] = credentials.initialize_connections(
                dest, self.owner, self.root, enabled=set(report["enabled"])
            )
        for name in ("backups", "attachments", "exports"):
            (dest / name).mkdir(mode=0o700, exist_ok=True)
        paths.validate(report["copy"] == inventory(source))
        report["installed"] = inventory(dest)
        write_private(dest / REPORT, report)
        paths.sync_tree(dest)
        digest = paths.checksum(dest / REPORT)
        self.verify(dest, digest)
        return digest

    def verify(self, directory: Path, reference: str):
        paths.directory(directory)
        report = checked_json(directory / REPORT, reference)
        paths.validate(report["owner"] == self.owner and report["kind"] == self.kind)
        paths.validate(report["installed"] == inventory(directory))
        if self.kind == "upgrade":
            paths.validate(report["source"] == inventory(self.root, legacy=True))
        # A job may have completed staging on the previous account release.
        stamp = owned_library.verify_owner(
            directory / SOURCE,
            self.owner,
            allow_legacy=report["database"]["schema_version"] == owned_library.PREVIOUS,
        )
        paths.validate(stamp == report["database"]["library_id"])
        credentials.verify_connections(directory, self.owner, self.root)
        return stamp

    def publish(self, reference: str):
        paths.users(self.root)
        staged = paths.directory(self.scratch() / "install") / self.owner
        paths.validate(os.path.lexists(staged) != os.path.lexists(self.installed))
        if os.path.lexists(staged):
            self.verify(staged, reference)
            staged.rename(self.installed)
            paths.sync(self.installed.parent)
            paths.sync(staged.parent)
        self.verify(self.installed, reference)

    def finish(self, reference: str):
        paths.users(self.root)
        self.verify(self.installed, reference)
        if os.path.lexists(self.pending):
            paths.directory(self.pending.parent)
            # The verified, published directory and receipt are authoritative.
            # An interrupted cleanup may already have removed the scratch marker.
            paths.remove_tree(self.pending)
        return self.installed

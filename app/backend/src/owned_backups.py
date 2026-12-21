"""Personal backup publication, one-time legacy conversion and paired recovery.

Only the offline first-administrator migration accepts unowned input. Runtime
restoration always starts from a verified account library, including converted IDs.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import sqlite3
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError

from db import Fault, canonical_id, finish_io, now, require, uid
from lifecycle import pending
from maintenance import (
    LEGACY_ATTACHMENT_VERSIONS,
    OWNED_SCHEMA_VERSION,
    _inspect_bundle,
    _rmtree_writable,
    _safe_no_symlinks,
    _safe_node,
    inspect_sqlite,
)
from owned_library import prepare_backup, prepare_library, verify_owner
from private_files import is_link, write_private
from project_export import connection
from workspaces import paths

if TYPE_CHECKING:
    from maintenance import Backups


def _check(ok):
    require(ok, "INVALID_BACKUP", 422)


@contextmanager
def _validate():
    """Keep paths, SQL errors and raw manifest fields out of API errors."""
    try:
        yield
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise Fault("STORAGE_FULL", 507) from None
        raise Fault("INVALID_BACKUP", 422) from None
    except (sqlite3.Error, SQLAlchemyError) as exc:
        if (
            getattr(getattr(exc, "orig", exc), "sqlite_errorcode", None)
            == sqlite3.SQLITE_FULL
        ):
            raise Fault("STORAGE_FULL", 507) from None
        raise Fault("INVALID_BACKUP", 422) from None
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):
        raise Fault("INVALID_BACKUP", 422) from None


def _directory(path: Path, *, optional=False):
    _check(not is_link(path))
    if optional and not path.exists():
        return
    _check(_safe_node(path) and path.is_dir())
    paths.directory(path, private=False)


def _root(path: Path):
    _check(".." not in path.parts and not any(is_link(p) for p in path.parents))
    _directory(path)


def _flush(path: Path):
    if path.is_dir():
        if os.name == "nt":
            return
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    else:
        with path.open("r+b" if os.name == "nt" else "rb") as f:
            os.fsync(f.fileno())


def _sync_objects(folder: Path):
    for blob in folder.iterdir():
        # Windows requires a writable handle for FlushFileBuffers. Only
        # unpublished private copies are writable during this operation.
        if os.name == "nt":
            blob.chmod(0o600)
        try:
            _flush(blob)
        finally:
            if os.name == "nt":
                blob.chmod(0o400)
    _flush(folder)


def _json(path: Path) -> dict:
    _check(path.is_file() and _safe_node(path))
    with paths.reader(path) as stream:
        result = json.load(stream)
    _check(isinstance(result, dict))
    return result


def _metadata(path: Path):
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "sha256": paths.checksum(path),
    }


def _verify_ids(manifest: dict):
    _check(all(canonical_id(entry["id"]) for entry in manifest["blobs"]))
    _check(all(canonical_id(blob) for blob in manifest["missing_blob_ids"]))
    _check(datetime.fromisoformat(manifest["created_at"]).tzinfo is not None)


def _objects(src: Path, dest: Path, blobs: list):
    dest.mkdir(mode=0o700)
    for entry in blobs:
        name = entry["id"]
        _check(canonical_id(name))
        target = dest / name
        paths.copy_file(src / name, target)
        _check(paths.checksum(target) == entry["sha256"])
        target.chmod(0o400)
    _sync_objects(dest)


def _convert(original: Path, dest: Path, owner: str) -> dict:
    dest.mkdir(mode=0o700)
    objects = dest / "objects"
    db = dest / "learning.sqlite3"
    if original.is_file():
        _check(original.suffix == ".sqlite3")
        paths.copy_file(original, db)
        info = inspect_sqlite(db, True, allow_v4=False)
        info["created_at"] = datetime.fromtimestamp(
            original.stat().st_mtime, UTC
        ).isoformat()
        evidence = original
        blobs = missing = []
    else:
        info = _inspect_bundle(original, True)
        _check(info["schema_version"] in LEGACY_ATTACHMENT_VERSIONS)
        evidence = original / "manifest.json"
        old = _json(evidence)
        _verify_ids(old)
        source_db = original / db.name
        blobs = [
            {k: entry[k] for k in ("id", "sha256", "size_bytes")}
            for entry in old["blobs"]
        ]
        missing = old["missing_blob_ids"]
        paths.copy_file(source_db, db)
        _check(paths.checksum(db) == old["db"]["sha256"])
    _objects(original / "objects", objects, blobs)
    receipt = {
        "schema_version": info["schema_version"],
        "sha256": paths.checksum(evidence),
    }
    result = prepare_library(db, owner, restore=True)
    _check(result["source_version"] == info["schema_version"])
    receipt["unresolved_connections"] = result["preferences_conversion"][
        "unresolved_connections"
    ]
    _flush(db)
    path = dest / "manifest.json"
    write_private(
        path,
        {
            "format": "bundle_v2",
            "owner_id": owner,
            "schema_version": OWNED_SCHEMA_VERSION,
            "created_at": info["created_at"],
            "db": _metadata(db),
            "blobs": blobs,
            "missing_blob_ids": missing,
            "legacy": receipt,
        },
    )
    converted = _inspect_bundle(dest, verify=True, owner_id=owner)
    _check(
        all(
            converted[k] == info[k]
            for k in ("tree_count", "branch_count", "attachment_count", "missing_count")
        )
    )
    _flush(dest)
    return dict(receipt, bundle_sha256=paths.checksum(path))


def import_legacy(source: Path, home: Path, owner_id: str) -> dict:
    """Called only on a frozen single-user snapshot and an uninstalled workspace."""
    with _validate():
        _check(canonical_id(owner_id) and home.name == owner_id)
        _root(source)
        _root(home)
        if os.path.lexists(home / "learning.sqlite3"):
            verify_owner(home / "learning.sqlite3", owner_id)
        _check(not home.is_relative_to(source) and not source.is_relative_to(home))
        original = source / "backups"
        _directory(original, optional=True)
        if not original.exists():
            return {"count": 0, "sources": {}}
        target = home / "backups"
        _directory(target, optional=True)
        _check(not target.exists() or not any(target.iterdir()))
        stage = home / (".import-" + uid())
        stage.mkdir(mode=0o700)
        try:
            records = {}
            for item in sorted(original.iterdir()):
                _check(_safe_node(item))
                if item.name.startswith(".stage-") and canonical_id(item.name[7:]):
                    continue  # Never published by the legacy service.
                ident = item.stem if item.is_file() else item.name
                _check(canonical_id(ident) and ident not in records)
                records[ident] = _convert(item, stage / ident, owner_id)
            write_private(
                stage / ".legacy.json", {"owner_id": owner_id, "sources": records}
            )
            _flush(stage)
            if target.exists():
                target.rmdir()
            stage.rename(target)
            _flush(home)
            return {"count": len(records), "sources": records}
        finally:
            _rmtree_writable(stage)


def _object_digest(folder: Path) -> str:
    _directory(folder)
    result = sha256()
    for file in sorted(folder.iterdir()):
        _check(canonical_id(file.name) and _safe_node(file) and file.is_file())
        result.update(file.name.encode("ascii"))
        result.update(bytes.fromhex(paths.checksum(file)))
    return result.hexdigest()


class OwnedBackups:
    def __init__(self, backups: Backups, owner: str, authorize):
        self.b = backups
        self.owner = owner
        self.home = backups.path.parent
        self.stage = self.home / ".restore-stage"
        self.authorize = authorize
        _check(canonical_id(owner) and self.home.name == owner)
        self._layout()

    def _layout(self):
        _root(self.home)
        _directory(self.home / "backups", optional=True)
        attachments = self.home / "attachments"
        _directory(attachments, optional=True)
        for sub in ("objects", "quarantine", ".tmp"):
            _directory(attachments / sub, optional=True)

    def check_live(self) -> str:
        self._layout()
        _check(not self.b.journal_path.exists() and not is_link(self.b.journal_path))
        return verify_owner(self.b.path, self.owner)

    @staticmethod
    def check_blob_id(blob_id):
        _check(canonical_id(blob_id))

    def clean_snapshot(self, path: Path):
        prepare_backup(path, self.owner)
        _flush(path)

    def create(self):
        with _validate():
            self.check_live()
            return self.b._create()

    def _guard(self):
        require(self.authorize is not None, "PERMISSION_DENIED", 403)
        return self.authorize()

    def publish(self, stage: Path, final: Path, manifest: dict):
        manifest["owner_id"] = self.owner
        write_private(stage / "manifest.json", manifest)
        with _validate():
            info = _inspect_bundle(stage, verify=True, owner_id=self.owner)
            library = verify_owner(stage / "learning.sqlite3", self.owner)
            _sync_objects(stage / "objects")
            _flush(stage)
        published = False
        try:
            with self._guard():
                require(self.check_live() == library, "LIBRARY_CHANGED")
                _check(not final.exists() and not is_link(final))
                stage.rename(final)
                published = True
                _flush(final.parent)
        except BaseException:
            if published:
                final.rename(stage)
            raise
        return dict(info, id=final.name)

    @staticmethod
    def _registry(folder: Path, owner: str) -> dict:
        path = folder / ".legacy.json"
        if not os.path.lexists(path):
            return {}
        registry = _json(path)
        require(registry["owner_id"] == owner, "NOT_FOUND", 404)
        _check(isinstance(registry["sources"], dict))
        return registry["sources"]

    @staticmethod
    def _inspect(bundle: Path, owner: str, records: dict, *, verify=False):
        _check(canonical_id(bundle.name))
        _directory(bundle)
        manifest_path = bundle / "manifest.json"
        manifest = _json(manifest_path)
        require(manifest.get("owner_id") == owner, "NOT_FOUND", 404)
        info = _inspect_bundle(bundle, verify=verify, owner_id=owner)
        _verify_ids(manifest)
        if "legacy" in manifest or bundle.name in records:
            _check(
                records.get(bundle.name)
                == {
                    **manifest["legacy"],
                    "bundle_sha256": paths.checksum(manifest_path),
                }
            )
        return info, manifest

    @classmethod
    def verify_all(cls, home: Path, owner: str):
        """Fail the entire offline drill on a missing or invalid bundle."""
        _check(canonical_id(owner) and home.name == owner)
        folder = home / "backups"
        _directory(folder, optional=True)
        if not folder.exists():
            return
        records = cls._registry(folder, owner)
        found = set()
        for bundle in folder.iterdir():
            if bundle.name == ".legacy.json":
                continue
            cls._inspect(bundle, owner, records, verify=True)
            verify_owner(bundle / "learning.sqlite3", owner, allow_legacy=True)
            found.add(bundle.name)
        _check(records.keys() <= found)

    def list(self):
        self.check_live()
        result = []
        with _validate():
            try:
                records = self._registry(self.b.folder, self.owner)
            except Fault:
                return []
        for item in self.b.folder.iterdir():
            if canonical_id(item.name):
                with suppress(Fault), _validate():
                    info, _ = self._inspect(item, self.owner, records)
                    result.append(info)
        return sorted(result, key=lambda row: row["created_at"], reverse=True)

    def _stage(self, backup_id, recover):
        bundle = self.b.folder / backup_id
        require(bundle.exists() and not is_link(bundle), "NOT_FOUND", 404)
        info, manifest = self._inspect(
            bundle, self.owner, self._registry(self.b.folder, self.owner), verify=True
        )
        new_db = self.stage / "new.sqlite3"
        objects = self.stage / "objects"
        # Recheck the actual staged bytes. Never assign ownership to a
        # substituted unowned database between inspection and the copy.
        paths.copy_file(bundle / "learning.sqlite3", new_db)
        _check(paths.checksum(new_db) == manifest["db"]["sha256"])
        verify_owner(new_db, self.owner, allow_legacy=True)
        _objects(bundle / "objects", objects, manifest["blobs"])
        prepared = prepare_library(
            new_db,
            self.owner,
            restore=True,
            legacy_id="fake" if self.b.cfg.provider == "fake" else "codex",
        )
        if report := prepared["preferences_conversion"]:
            logging.getLogger(__name__).warning(
                "旧备份偏好转换，无法还原旧目录的连接数 %d",
                report["unresolved_connections"],
            )
        with connection(new_db, write=True) as d:
            recover(d)
        _check(verify_owner(new_db, self.owner) == prepared["library_id"])
        inspect_sqlite(new_db, True, owner_id=self.owner)
        _flush(new_db)
        return info, prepared["library_id"]

    def _save_original(self, library):
        path = self.b.path
        # db.lock excludes writes and the pool has been disposed. Read-only
        # opens of WAL databases may themselves leave WAL/SHM side files.
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            require(
                db.execute("pragma journal_mode=delete").fetchone() == ("delete",),
                "BRANCH_BUSY",
            )
        self._no_side_files()
        original = self.stage / "previous.sqlite3"
        paths.copy_file(path, original)
        _check(verify_owner(original, self.owner) == library)
        inspect_sqlite(original, True, owner_id=self.owner)
        checksum = paths.checksum(original)
        # Objects are immutable. Moving their entire directory retains the
        # original set for rollback without duplicating large attachments.
        digest = _object_digest(self.b.store.objects_dir)
        _flush(self.stage)
        write_private(
            self.b.journal_path,
            {
                "owner_id": self.owner,
                "library_id": library,
                "db": checksum,
                "objects": digest,
            },
        )
        _flush(self.home)

    def _no_side_files(self):
        for suffix in ("-wal", "-shm", "-journal"):
            require(not os.path.lexists(str(self.b.path) + suffix), "BRANCH_BUSY")

    def _flush_swap(self):
        for directory in (self.b.store.root, self.stage, self.home):
            _flush(directory)

    def _swap(self, previous: str, new: str):
        path = self.b.path
        objects = self.b.store.objects_dir
        with self._guard():
            self._layout()
            _check(verify_owner(path, self.owner) == previous)
            _check(
                verify_owner(self.stage / "new.sqlite3", self.owner) == new
                and previous != new
            )
            self._no_side_files()
            (self.stage / "new.sqlite3").replace(path)
            objects.rename(self.stage / "previous-objects")
            (self.stage / "objects").rename(objects)
            self._flush_swap()
            _check(verify_owner(path, self.owner) == new)
        # Keep rollback material until the authorization/audit context also
        # committed. A failure in __exit__ must undo the whole operation.
        self.b.journal_path.unlink()
        _flush(self.home)

    def recover(self):
        """Recover only fixed, private names. Journal data never selects a path."""
        with _validate():
            self._layout()
            journal = self.b.journal_path
            if os.path.lexists(journal):
                _directory(self.stage)
                _check(_safe_no_symlinks(self.stage))
                record = _json(journal)
                _check(record["owner_id"] == self.owner)
                saved = self.stage / "previous.sqlite3"
                objects = self.b.store.objects_dir
                old_objects = self.stage / "previous-objects"
                _check(
                    verify_owner(saved, self.owner, allow_legacy=True)
                    == record["library_id"]
                )
                _check(paths.checksum(saved) == record["db"])
                _check(
                    _object_digest(old_objects if old_objects.exists() else objects)
                    == record["objects"]
                )
                self._no_side_files()
                path = self.b.path
                if os.path.lexists(path):
                    verify_owner(path, self.owner, allow_legacy=True)
                if not path.exists() or paths.checksum(path) != record["db"]:
                    restoring = self.stage / "recovering.sqlite3"
                    restoring.unlink(missing_ok=True)
                    paths.copy_file(saved, restoring)
                    restoring.replace(path)
                if old_objects.exists():
                    _rmtree_writable(objects)
                    old_objects.rename(objects)
                self._flush_swap()
                _check(
                    verify_owner(path, self.owner, allow_legacy=True)
                    == record["library_id"]
                )
                _check(paths.checksum(path) == record["db"])
                _check(_object_digest(objects) == record["objects"])
                journal.unlink()
                _flush(self.home)
            self._cleanup()

    def _cleanup(self):
        _directory(self.stage, optional=True)
        _rmtree_writable(self.stage)
        for name in self.b.folder.glob(".stage-*"):
            if canonical_id(name.name[7:]):
                _directory(name)
                _rmtree_writable(name)

    def _replace(self, backup_id, recover):
        with _validate():
            previous = self.check_live()
            self.stage.mkdir(mode=0o700)
            try:
                info, library = self._stage(backup_id, recover)
                self._save_original(previous)
                self._swap(previous, library)
            finally:
                self.recover()
        return {
            "restored_backup_id": backup_id,
            "restored_at": now(),
            "tree_count": info["tree_count"],
            "attachment_count": info["attachment_count"],
            "missing_count": info["missing_count"],
        }

    async def restore(self, db, backup_id, recover):
        _check(db.owner_id == self.owner and db.cfg.path.absolute() == self.b.path)
        async with db.lock:
            require(not await db.transact(pending, write=False), "PENDING_DELETIONS")
            await db.engine.dispose()
            task = asyncio.create_task(
                asyncio.to_thread(self._replace, backup_id, recover)
            )
            result = await finish_io(task)
        await self.b.store.startup_sweep(db)
        return result

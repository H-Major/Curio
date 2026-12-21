import asyncio
import json
import os
import shutil
import sqlite3
import stat
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from attachments import BlobStore, compute_file_sha256, verify_file_sha256
from db import Fault, Settings, migrate, now, require, uid
from lifecycle import pending, validate
from private_files import is_link, write_private
from project_export import connection

LEGACY_VERSIONS = ("0001", "0002", "0003")
CURRENT_SCHEMA_VERSION = "0012"
OWNED_SCHEMA_VERSION = "0014"
LEGACY_ATTACHMENT_VERSIONS = (
    "0004",
    "0005",
    "0006",
    "0007",
    "0008",
    "0009",
    "0010",
    "0011",
    "0012",
)
ATTACHMENT_VERSIONS = (*LEGACY_ATTACHMENT_VERSIONS, "0013", OWNED_SCHEMA_VERSION)
SUPPORTED_VERSIONS = (*LEGACY_VERSIONS, *ATTACHMENT_VERSIONS)


PROGRAM_PATHS = ("codex_path", "acp_adapter_path")


def remove_program_paths(d, programs=None):
    """One-time migration only. Restores and backup copies drop paths unconditionally."""
    saved = json.loads(
        d.value("select value_json from settings where key='global'") or "{}"
    )
    if not any(key in saved for key in PROGRAM_PATHS):
        return
    if programs is not None:
        try:
            programs.import_legacy(saved)
        except Fault:
            return  # Preserve the old values for migration retry, never delegate execution.
    for key in PROGRAM_PATHS:
        saved.pop(key, None)
    d.execute("pragma secure_delete=on")
    d.execute("update settings set value_json=? where key='global'", json.dumps(saved))


def preferences(d, patch=None):
    if getattr(d, "owner_id", None) is not None:
        from harness_plugins.preferences import stored_settings

        return stored_settings(d, patch)

    current = {
        "model": None,
        "hidden_models": [],
        "branch_summary": None,
        "title_config": None,
        "last_root_harness_id": None,
        "harness_preferences": {},
        "auxiliary_model": None,
        "auxiliary_effort": None,
        "effort": None,
        "first_use_confirmed": False,
        "search_enabled": True,
        "response_verbosity": "balanced",
        "lan_access_enabled": True,
    }
    current.update(
        json.loads(
            d.value("select value_json from settings where key='global'") or "{}"
        )
    )
    if patch:
        current.update(patch)
        d.execute(
            "insert or replace into settings values('global',?)", json.dumps(current)
        )
    return dict(current, codex_path="", acp_adapter_path="")


def codex_auth_mode(d, mode: str | None = None) -> str:
    current = json.loads(
        d.value("select value_json from settings where key='codex_auth'")
        or '{"mode":"app"}'
    ).get("mode", "app")
    if current not in ("app", "reuse"):
        current = "app"
    if mode is not None:
        if mode not in ("app", "reuse"):
            raise ValueError(f"Unsupported codex auth mode: {mode}")
        d.execute(
            "insert or replace into settings values('codex_auth',?)",
            json.dumps({"mode": mode}),
        )
        return mode
    return current


def prepare_snapshot(path, restore=False, auth_mode="app"):
    with connection(path, write=True) as d:
        remove_program_paths(d)
        # Consent to reuse a machine's account cannot come from another library.
        d.execute("delete from settings where key='codex_auth'")
        if restore:
            codex_auth_mode(d, auth_mode)
        validate(d)
        require(not pending(d), "PENDING_DELETIONS")
        d.execute(
            "update catalog_operations set state='superseded' where state='open' and kind='archive_project'"
        )
        if restore:
            d.execute("delete from catalog_commands")
            d.execute("update catalog_state set library_id=?", uid())


def copy_db(src: Path, dst: Path):
    with (
        closing(
            sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
        ) as reader,
        closing(sqlite3.connect(dst)) as writer,
    ):
        reader.backup(writer, pages=128)
        writer.execute("pragma journal_mode=delete")


def _safe_node(path: Path) -> bool:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    return (
        not is_link(path)
        and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and info.st_dev == path.parent.stat().st_dev
        and (
            stat.S_ISDIR(info.st_mode)
            or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        )
    )


def _safe_no_symlinks(root: Path) -> bool:
    if not _safe_node(root):
        return False
    if root.is_dir():

        def fail(exc):
            raise exc

        for dirpath, dirnames, filenames in os.walk(
            root, onerror=fail, followlinks=False
        ):
            dp = Path(dirpath)
            for name in dirnames + filenames:
                if not _safe_node(dp / name):
                    return False
    return True


def inspect_sqlite(
    path: Path,
    verify: bool = False,
    *,
    allow_v4: bool = True,
    owner_id: str | None = None,
) -> dict[str, Any]:
    require(path.is_file() and _safe_node(path), "NOT_FOUND", 404)
    allowed = (
        (*LEGACY_VERSIONS, *LEGACY_ATTACHMENT_VERSIONS) if allow_v4 else LEGACY_VERSIONS
    )
    if owner_id is not None:
        from owned_library import verify_owner

        verify_owner(path, owner_id, allow_legacy=True)
        allowed = (
            "0013",
            OWNED_SCHEMA_VERSION,
        )
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        con.execute("pragma trusted_schema=off")

        def scalar(sql: str):
            return con.execute(sql).fetchone()[0]

        require(
            scalar("select count(*) from alembic_version") == 1, "INVALID_BACKUP", 422
        )
        ver = scalar("select version_num from alembic_version")
        if verify:
            require(
                ver in allowed
                and scalar("pragma integrity_check") == "ok"
                and not con.execute("pragma foreign_key_check").fetchone(),
                "INVALID_BACKUP",
                422,
            )
        return {
            "id": path.stem,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            "schema_version": ver,
            "compatible": ver in allowed,
            "format": "sqlite_v1",
            "attachment_count": 0,
            "missing_count": 0,
            "tree_count": scalar("select count(*) from trees"),
            "branch_count": scalar("select count(*) from branches"),
            "size_bytes": path.stat().st_size,
        }


# Backwards-compatible alias used by existing tests
inspect = inspect_sqlite


def _inspect_bundle(
    bundle_dir: Path, verify: bool = False, *, owner_id: str | None = None
) -> dict[str, Any]:
    require(
        bundle_dir.is_dir()
        and _safe_no_symlinks(bundle_dir)
        and {p.name for p in bundle_dir.iterdir()}
        == {"objects", "manifest.json", "learning.sqlite3"},
        "INVALID_BACKUP",
        422,
    )
    manifest_path = bundle_dir / "manifest.json"
    require(
        manifest_path.is_file() and not manifest_path.is_symlink(),
        "INVALID_BACKUP",
        422,
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise Fault("INVALID_BACKUP", 422) from None

    require(
        isinstance(manifest, dict)
        and manifest.get("format") == "bundle_v2"
        and manifest.get("owner_id") == owner_id,
        "INVALID_BACKUP",
        422,
    )
    db_info = manifest.get("db") or {}
    require(
        isinstance(db_info, dict)
        and db_info.get("file", "learning.sqlite3") == "learning.sqlite3",
        "INVALID_BACKUP",
        422,
    )
    db_file = bundle_dir / "learning.sqlite3"
    require(
        db_file.parent == bundle_dir and db_file.is_file() and not db_file.is_symlink(),
        "INVALID_BACKUP",
        422,
    )
    objects_dir = bundle_dir / "objects"
    require(
        objects_dir.is_dir() and not objects_dir.is_symlink(), "INVALID_BACKUP", 422
    )

    blobs_list = manifest.get("blobs", [])
    missing_ids = manifest.get("missing_blob_ids", [])
    require(
        isinstance(blobs_list, list)
        and isinstance(missing_ids, list)
        and all(isinstance(entry, dict) for entry in blobs_list)
        and all(isinstance(i, str) for i in missing_ids),
        "INVALID_BACKUP",
        422,
    )

    db_meta = inspect_sqlite(db_file, verify=verify, owner_id=owner_id)

    require(
        manifest.get("schema_version") == db_meta["schema_version"]
        and db_meta["compatible"],
        "INVALID_BACKUP",
        422,
    )
    if verify:
        require(
            db_file.stat().st_size == db_info.get("size_bytes")
            and verify_file_sha256(db_file, str(db_info.get("sha256", ""))),
            "INVALID_BACKUP",
            422,
        )
        listed: dict[str, tuple[str, int]] = {}
        missing = set(missing_ids)
        require(len(missing_ids) == len(missing), "INVALID_BACKUP", 422)
        actual_names = {p.name for p in objects_dir.iterdir()}
        for entry in blobs_list:
            bid = str(entry.get("id", ""))
            require(
                bid in actual_names
                and bid not in missing
                and "\\" not in bid
                and ".." not in bid,
                "INVALID_BACKUP",
                422,
            )
            require(bid not in listed, "INVALID_BACKUP", 422)
            listed[bid] = (entry.get("sha256"), entry.get("size_bytes"))
            obj_path = objects_dir / bid
            require(
                obj_path.is_file()
                and not obj_path.is_symlink()
                and obj_path.stat().st_size == entry.get("size_bytes")
                and verify_file_sha256(obj_path, str(entry.get("sha256", ""))),
                "INVALID_BACKUP",
                422,
            )
        require(actual_names == set(listed), "INVALID_BACKUP", 422)

        # Verify DB referenced blobs match manifest (no missing undeclared or extra blobs)
        if db_meta["schema_version"] in ATTACHMENT_VERSIONS:
            with closing(
                sqlite3.connect(db_file.as_uri() + "?mode=ro", uri=True)
            ) as con:
                con.execute("pragma trusted_schema=off")
                ref_rows = con.execute(
                    """SELECT DISTINCT b.id, b.sha256, b.size_bytes, b.state
                       FROM attachment_blobs b
                       JOIN attachments a ON a.blob_id=b.id"""
                ).fetchall()
                expected_avail = {
                    r[0]: (r[1], r[2]) for r in ref_rows if r[3] == "available"
                }
                expected_missing = {r[0] for r in ref_rows if r[3] != "available"}
                require(
                    listed == expected_avail and missing == expected_missing,
                    "INVALID_BACKUP",
                    422,
                )
        else:
            require(not listed and not missing_ids, "INVALID_BACKUP", 422)

    total_size = manifest_path.stat().st_size + db_file.stat().st_size
    for p in objects_dir.iterdir():
        if p.is_file() and not p.is_symlink():
            total_size += p.stat().st_size

    return {
        "id": bundle_dir.name,
        "created_at": str(manifest.get("created_at") or db_meta["created_at"]),
        "schema_version": db_meta["schema_version"],
        "compatible": db_meta["compatible"],
        "format": "bundle_v2",
        "attachment_count": len(blobs_list) + len(missing_ids),
        "missing_count": len(missing_ids),
        "tree_count": db_meta["tree_count"],
        "branch_count": db_meta["branch_count"],
        "size_bytes": total_size,
    }


def _copy_dir_objects(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not src_dir.is_dir():
        return
    for p in src_dir.iterdir():
        if p.is_file() and not p.is_symlink():
            dst = dst_dir / p.name
            shutil.copy2(p, dst)
            os.chmod(dst, 0o400)
            require(
                verify_file_sha256(dst, compute_file_sha256(p)), "INVALID_BACKUP", 422
            )


def _rmtree_writable(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if is_link(path) or path.is_file():
        path.unlink(missing_ok=True)
        return
    require(_safe_no_symlinks(path), "INVALID_BACKUP", 422)
    for dirpath, _, filenames in os.walk(path):
        dp = Path(dirpath)
        with suppress(OSError):
            dp.chmod(0o700)
        for fn in filenames:
            with suppress(OSError):
                (dp / fn).chmod(0o600)
    shutil.rmtree(path, ignore_errors=True)


def recover_legacy_restore(source: Path, original: Path) -> None:
    """Rebase only the two expected rollback names in a private, frozen copy."""
    source = source.absolute()
    original = original.absolute()
    journal = source / ".restore-journal.json"
    if not journal.exists() and not is_link(journal):
        return
    require(
        source.resolve() != original.resolve()
        and _safe_no_symlinks(source)
        and _safe_node(journal),
        "INVALID_BACKUP",
        422,
    )
    try:
        record = json.loads(journal.read_bytes())
        rollback = Path(record["rollback_db"])
        objects = Path(record["rollback_objects"])
    except (TypeError, ValueError, KeyError):
        raise Fault("INVALID_BACKUP", 422) from None
    require(
        rollback in (original / "learning.rollback", source / "learning.rollback")
        and objects.parent == rollback.parent / "attachments"
        and objects.name.startswith(".rollback-objects-")
        and (source / "attachments").is_dir()
        and (source / "learning.rollback").is_file()
        and _safe_node(source / "learning.rollback"),
        "INVALID_BACKUP",
        422,
    )
    write_private(
        journal,
        {
            "rollback_db": str(source / "learning.rollback"),
            "rollback_objects": str(source / "attachments" / objects.name),
        },
    )
    Backups(Settings(data=source, owner_id=None)).recover_interrupted_restore()


def import_legacy_backups(source: Path, home: Path, owner_id: str) -> dict:
    from owned_backups import import_legacy

    return import_legacy(source.absolute(), home.absolute(), owner_id)


class Backups:
    def __init__(self, cfg, store: BlobStore | None = None, *, authorize=None):
        self.cfg = cfg
        self.path = cfg.path.absolute()
        self.owner_id = cfg.owner_id
        self.owned = None
        if self.owner_id is not None:
            from owned_backups import OwnedBackups

            self.owned = OwnedBackups(self, self.owner_id, authorize)
        self.store = store or BlobStore(cfg)
        if self.owned:
            require(
                self.store.root == self.path.parent / "attachments",
                "INVALID_BACKUP",
                422,
            )
        self.folder = self.path.parent / "backups"
        self.folder.mkdir(exist_ok=True, parents=True, mode=0o700)
        self.journal_path = self.path.parent / ".restore-journal.json"

    def recover_interrupted_restore(self) -> None:
        """If a previous restore crashed mid-swap, roll back to the consistent pre-restore copy."""
        if self.owned:
            self.owned.recover()
            return
        if not self.journal_path.is_file():
            return
        journal = json.loads(self.journal_path.read_text(encoding="utf-8"))
        rb_db = Path(journal["rollback_db"])
        rb_objs = Path(journal["rollback_objects"])
        require(
            rb_db == self.path.with_suffix(".rollback")
            and rb_objs.parent == self.store.root
            and rb_objs.name.startswith(".rollback-objects-")
            and rb_objs.is_dir()
            and _safe_no_symlinks(rb_objs),
            "INVALID_BACKUP",
            422,
        )
        inspect_sqlite(rb_db, True)
        # Leave both rollback sources intact until both replacements succeed.
        restored = self.path.with_suffix(".recovering")
        restored.unlink(missing_ok=True)
        copy_db(rb_db, restored)
        for suffix in ("-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
        restored.replace(self.path)
        _rmtree_writable(self.store.objects_dir)
        require(not self.store.objects_dir.exists(), "INVALID_BACKUP", 422)
        self.store.ensure_dirs()
        _copy_dir_objects(rb_objs, self.store.objects_dir)
        inspect_sqlite(self.path, True)
        self.journal_path.unlink()
        rb_db.unlink(missing_ok=True)
        _rmtree_writable(rb_objs)

    def create(self) -> dict[str, Any]:
        if self.owned:
            return self.owned.create()
        return self._create()

    def _create(self) -> dict[str, Any]:
        backup_id = uid()
        final_dir = self.folder / backup_id
        stage_dir = self.folder / f".stage-{backup_id}"
        stage_objs = stage_dir / "objects"
        leased_ids: list[str] = []

        self.store.leases.pause_gc()
        gc_paused = True
        try:
            stage_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            stage_objs.mkdir(parents=True, exist_ok=True, mode=0o700)
            stage_db = stage_dir / "learning.sqlite3"
            copy_db(self.path, stage_db)
            if self.owned:
                self.owned.clean_snapshot(stage_db)
            elif (
                inspect_sqlite(stage_db, True)["schema_version"]
                == CURRENT_SCHEMA_VERSION
            ):
                prepare_snapshot(stage_db)

            with closing(
                sqlite3.connect(stage_db.as_uri() + "?mode=ro", uri=True)
            ) as con:
                ver = con.execute("select version_num from alembic_version").fetchone()[
                    0
                ]
                if ver in ATTACHMENT_VERSIONS:
                    ref_rows = con.execute(
                        """SELECT DISTINCT b.id, b.sha256, b.size_bytes, b.state
                           FROM attachment_blobs b
                           JOIN attachments a ON a.blob_id=b.id"""
                    ).fetchall()
                else:
                    ref_rows = []

            for bid, _, _, state in ref_rows:
                if self.owned:
                    self.owned.check_blob_id(bid)
                if state == "available":
                    self.store.leases.acquire(bid)
                    leased_ids.append(bid)

            # Release global GC pause once leases protect all referenced blobs
            self.store.leases.resume_gc()
            gc_paused = False

            blobs_manifest: list[dict[str, Any]] = []
            missing_ids: list[str] = []
            for bid, sha, size_bytes, state in ref_rows:
                if state != "available":
                    missing_ids.append(bid)
                    continue
                src_obj = self.store.object_path(bid)
                if (
                    not src_obj.is_file()
                    or not _safe_node(src_obj)
                    or src_obj.stat().st_size != size_bytes
                    or not verify_file_sha256(src_obj, sha)
                ):
                    raise Fault("INVALID_BACKUP", 422)
                dst_obj = stage_objs / bid
                shutil.copy2(src_obj, dst_obj)
                os.chmod(dst_obj, 0o400)
                blobs_manifest.append(
                    {"id": bid, "sha256": sha, "size_bytes": size_bytes}
                )

            manifest = {
                "format": "bundle_v2",
                "schema_version": ver,
                "created_at": now(),
                "db": {
                    "file": "learning.sqlite3",
                    "size_bytes": stage_db.stat().st_size,
                    "sha256": compute_file_sha256(stage_db),
                },
                "blobs": blobs_manifest,
                "missing_blob_ids": sorted(missing_ids),
            }
            if self.owned:
                return self.owned.publish(stage_dir, final_dir, manifest)
            write_private(stage_dir / "manifest.json", manifest)
            _inspect_bundle(stage_dir, verify=True)
            os.replace(stage_dir, final_dir)
            return _inspect_bundle(final_dir, verify=False)
        except BaseException:
            _rmtree_writable(stage_dir)
            raise
        finally:
            if gc_paused:
                self.store.leases.resume_gc()
            for bid in leased_ids:
                self.store.leases.release(bid)

    def list(self) -> list[dict[str, Any]]:
        if self.owned:
            return self.owned.list()
        result: list[dict[str, Any]] = []
        for p in self.folder.iterdir():
            if p.name.startswith("."):
                continue
            try:
                if p.is_file() and p.suffix == ".sqlite3":
                    result.append(inspect_sqlite(p, allow_v4=False))
                elif p.is_dir() and (p / "manifest.json").is_file():
                    result.append(_inspect_bundle(p, verify=False))
            except (sqlite3.Error, Fault, TypeError, OSError):
                continue
        return sorted(result, key=lambda x: x["created_at"], reverse=True)

    async def restore(self, db, i: str, recover) -> dict[str, Any]:
        try:
            require(str(UUID(i)) == i, "NOT_FOUND", 404)
        except ValueError:
            raise Fault("NOT_FOUND", 404) from None
        if self.owned:
            return await self.owned.restore(db, i, recover)

        bundle_dir = self.folder / i
        legacy_file = self.folder / f"{i}.sqlite3"
        is_bundle = bundle_dir.is_dir() and not bundle_dir.is_symlink()
        is_legacy = legacy_file.is_file() and not legacy_file.is_symlink()
        require(is_bundle or is_legacy, "NOT_FOUND", 404)

        stage_db = self.path.with_suffix(".stage")
        stage_objs = self.store.root / f".stage-objects-{uid()[:8]}"
        rollback_db = self.path.with_suffix(".rollback")
        rollback_objs = self.store.root / f".rollback-objects-{uid()[:8]}"

        async with db.lock:
            require(not await db.transact(pending, write=False), "PENDING_DELETIONS")
            try:
                # Save a pre-restore backup first (best-effort; ignore if existing DB lacks intact blobs)
                with suppress(Fault, OSError, sqlite3.Error):
                    await asyncio.to_thread(self.create)

                stage_db.unlink(missing_ok=True)
                _rmtree_writable(stage_objs)
                stage_objs.mkdir(parents=True, exist_ok=True, mode=0o700)

                if is_bundle:
                    info = await asyncio.to_thread(_inspect_bundle, bundle_dir, True)
                    await asyncio.to_thread(
                        copy_db, bundle_dir / "learning.sqlite3", stage_db
                    )
                    await asyncio.to_thread(
                        _copy_dir_objects, bundle_dir / "objects", stage_objs
                    )
                    if info["schema_version"] != CURRENT_SCHEMA_VERSION:
                        await asyncio.to_thread(migrate, stage_db)
                    att_count = info["attachment_count"]
                    miss_count = info["missing_count"]
                    tree_count = info["tree_count"]
                else:
                    info = await asyncio.to_thread(
                        inspect_sqlite, legacy_file, True, allow_v4=False
                    )
                    await asyncio.to_thread(copy_db, legacy_file, stage_db)
                    await asyncio.to_thread(migrate, stage_db)
                    upgraded = await asyncio.to_thread(
                        inspect_sqlite, stage_db, True, allow_v4=True
                    )
                    # Legacy sqlite_v1 restores with an empty attachments set (never keeps old objects)
                    att_count = 0
                    miss_count = 0
                    tree_count = upgraded["tree_count"]
                auth_mode = await db.transact(codex_auth_mode, write=False)
                await asyncio.to_thread(prepare_snapshot, stage_db, True, auth_mode)
            except Fault:
                stage_db.unlink(missing_ok=True)
                _rmtree_writable(stage_objs)
                raise
            except (sqlite3.Error, SQLAlchemyError, RuntimeError, TypeError, OSError):
                stage_db.unlink(missing_ok=True)
                _rmtree_writable(stage_objs)
                raise Fault("INVALID_BACKUP", 422) from None
            finally:
                # The original backup is retained. Do not leave a second copy of
                # the old schema next to a migrated staging database.
                stage_db.with_name(stage_db.name + ".pre-migration").unlink(
                    missing_ok=True
                )

            await db.engine.dispose()
            require(
                not any(
                    self.path.with_name(self.path.name + s).exists()
                    for s in ("-wal", "-shm")
                ),
                "BRANCH_BUSY",
            )

            # Prepare atomic paired rollback
            rollback_db.unlink(missing_ok=True)
            _rmtree_writable(rollback_objs)
            await asyncio.to_thread(copy_db, self.path, rollback_db)
            await asyncio.to_thread(
                _copy_dir_objects, self.store.objects_dir, rollback_objs
            )

            temp_journal = self.journal_path.with_suffix(".tmp")
            temp_journal.write_text(
                json.dumps(
                    {
                        "rollback_db": str(rollback_db),
                        "rollback_objects": str(rollback_objs),
                    }
                ),
                encoding="utf-8",
            )

            temp_journal.replace(self.journal_path)
            try:
                stage_db.replace(self.path)
                _rmtree_writable(self.store.objects_dir)
                stage_objs.replace(self.store.objects_dir)
                self.store.ensure_dirs()
                await db.transact(recover)
                # Final post-restore integrity verification
                await asyncio.to_thread(inspect_sqlite, self.path, True, allow_v4=True)
            except BaseException:
                await db.engine.dispose()
                await asyncio.to_thread(self.recover_interrupted_restore)
                stage_db.unlink(missing_ok=True)
                _rmtree_writable(stage_objs)
                raise

            self.journal_path.unlink(missing_ok=True)
            rollback_db.unlink(missing_ok=True)
            _rmtree_writable(rollback_objs)

        await self.store.startup_sweep(db)

        return {
            "restored_backup_id": i,
            "restored_at": now(),
            "tree_count": tree_count,
            "attachment_count": att_count,
            "missing_count": miss_count,
        }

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

from attachments import BlobStore, compute_file_sha256, verify_file_sha256
from db import Fault, now, require, uid
from harness_plugins.preferences import stored_settings as preferences
from owned_library import LEGACY, VERSION
from private_files import is_link
from workspaces.paths import tree_io

CURRENT_SCHEMA_VERSION = VERSION
ACCOUNT_VERSIONS = (*LEGACY, VERSION)

__all__ = ["Backups", "copy_db", "inspect_sqlite", "preferences"]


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
    owner_id: str,
) -> dict[str, Any]:
    require(path.is_file() and _safe_node(path), "NOT_FOUND", 404)
    from owned_library import verify_owner

    verify_owner(path, owner_id, allow_legacy=True)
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
                ver in ACCOUNT_VERSIONS
                and scalar("pragma integrity_check") == "ok"
                and not con.execute("pragma foreign_key_check").fetchone(),
                "INVALID_BACKUP",
                422,
            )
        return {
            "id": path.stem,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            "schema_version": ver,
            "compatible": ver in ACCOUNT_VERSIONS,
            "attachment_count": 0,
            "missing_count": 0,
            "tree_count": scalar("select count(*) from trees"),
            "branch_count": scalar("select count(*) from branches"),
            "size_bytes": path.stat().st_size,
        }


def _inspect_bundle(
    bundle_dir: Path, verify: bool = False, *, owner_id: str
) -> dict[str, Any]:
    require(
        bundle_dir.is_dir()
        and _safe_no_symlinks(tree_io(bundle_dir))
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
    objects_dir = tree_io(bundle_dir / "objects")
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
        with closing(sqlite3.connect(db_file.as_uri() + "?mode=ro", uri=True)) as con:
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


def _rmtree_writable(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if is_link(path) or path.is_file():
        path.unlink(missing_ok=True)
        return
    path = tree_io(path)
    require(_safe_no_symlinks(path), "INVALID_BACKUP", 422)
    for dirpath, _, filenames in os.walk(path):
        dp = Path(dirpath)
        with suppress(OSError):
            dp.chmod(0o700)
        for fn in filenames:
            with suppress(OSError):
                (dp / fn).chmod(0o600)
    shutil.rmtree(path, ignore_errors=True)


class Backups:
    def __init__(self, cfg, store: BlobStore | None = None, *, authorize=None):
        self.cfg = cfg
        self.path = cfg.path.absolute()
        self.owner_id = cfg.owner_id
        from owned_backups import OwnedBackups

        self.owned = OwnedBackups(self, self.owner_id, authorize)
        self.store = store or BlobStore(cfg)
        require(
            self.store.root == self.path.parent / "attachments", "INVALID_BACKUP", 422
        )
        self.folder = self.path.parent / "backups"
        self.folder.mkdir(exist_ok=True, parents=True, mode=0o700)
        self.journal_path = self.path.parent / ".restore-journal.json"

    def recover_interrupted_restore(self) -> None:
        """If a previous restore crashed mid-swap, roll back to the consistent pre-restore copy."""
        self.owned.recover()

    def create(self) -> dict[str, Any]:
        return self.owned.create()

    def _create(self) -> dict[str, Any]:
        backup_id = uid()
        final_dir = self.folder / backup_id
        stage_dir = self.folder / f".stage-{backup_id}"
        stage_objs = tree_io(stage_dir / "objects")
        leased_ids: list[str] = []

        self.store.leases.pause_gc()
        gc_paused = True
        try:
            stage_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            stage_objs.mkdir(parents=True, exist_ok=True, mode=0o700)
            stage_db = stage_dir / "learning.sqlite3"
            copy_db(self.path, stage_db)
            self.owned.clean_snapshot(stage_db)

            with closing(
                sqlite3.connect(stage_db.as_uri() + "?mode=ro", uri=True)
            ) as con:
                ver = con.execute("select version_num from alembic_version").fetchone()[
                    0
                ]
                require(ver in ACCOUNT_VERSIONS, "INVALID_BACKUP", 422)
                ref_rows = con.execute(
                    """SELECT DISTINCT b.id, b.sha256, b.size_bytes, b.state
                       FROM attachment_blobs b
                       JOIN attachments a ON a.blob_id=b.id"""
                ).fetchall()

            for bid, _, _, state in ref_rows:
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
            return self.owned.publish(stage_dir, final_dir, manifest)
        except BaseException:
            _rmtree_writable(stage_dir)
            raise
        finally:
            if gc_paused:
                self.store.leases.resume_gc()
            for bid in leased_ids:
                self.store.leases.release(bid)

    def list(self) -> list[dict[str, Any]]:
        return self.owned.list()

    async def restore(self, db, i: str, recover) -> dict[str, Any]:
        try:
            require(str(UUID(i)) == i, "NOT_FOUND", 404)
        except ValueError:
            raise Fault("NOT_FOUND", 404) from None
        return await self.owned.restore(db, i, recover)

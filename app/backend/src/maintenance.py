import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from uuid import UUID

from db import Fault, migrate, now, require, uid
from records import PathView, summaries


def preferences(d, patch=None):
    current = {
        "model": None,
        "auxiliary_model": None,
        "auxiliary_effort": None,
        "effort": None,
        "first_use_confirmed": False,
        "search_enabled": True,
        "codex_path": "",
        "acp_adapter_path": "",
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
    return current


def export(d, t):
    d.get("trees", t)
    data = {
        "export_version": 1,
        "exported_at": now(),
        "tree": next(x for x in summaries(d) if x["id"] == t),
        "branches": [],
    }
    for b in d.rows("select * from branches where tree_id=?", t):
        p = PathView(d, b["id"])
        data["branches"].append(
            {
                "id": b["id"],
                "title": b["title"],
                "parent_branch_id": b["parent_id"],
                "summary": b["summary"],
                "active_tip_id": p.tip,
                "source_anchor": next(
                    (a for a in p.anchors if a["child_branch_id"] == b["id"]), None
                ),
                "turns": p.turns(),
                "versions": [
                    dict(
                        **p.detail(v),
                        predecessor_version_id=item["predecessor_version_id"],
                    )
                    for v, item in p.versions.items()
                ],
            }
        )
    return data


def copy_db(src, dst):
    with (
        closing(
            sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
        ) as reader,
        closing(sqlite3.connect(dst)) as writer,
    ):
        reader.backup(writer, pages=128)
        writer.execute("pragma journal_mode=delete")


def inspect(path, verify=False):
    require(path.is_file() and not path.is_symlink(), "NOT_FOUND", 404)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:

        def scalar(sql):
            return con.execute(sql).fetchone()[0]

        ver = scalar("select version_num from alembic_version")
        if verify:
            require(
                ver in ("0001", "0002", "0003")
                and scalar("pragma integrity_check") == "ok"
                and not con.execute("pragma foreign_key_check").fetchone(),
                "INVALID_BACKUP",
                422,
            )
        return {
            "id": path.stem,
            "created_at": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
            "schema_version": ver,
            "compatible": ver in ("0001", "0002", "0003"),
            "tree_count": scalar("select count(*) from trees"),
            "branch_count": scalar("select count(*) from branches"),
            "size_bytes": path.stat().st_size,
        }


class Backups:
    def __init__(self, cfg):
        self.path = cfg.path.absolute()
        self.folder = self.path.parent / "backups"
        self.folder.mkdir(exist_ok=True, parents=True, mode=0o700)

    def create(self):
        path = self.folder / (uid() + ".sqlite3")
        tmp = path.with_suffix(".tmp")
        copy_db(self.path, tmp)
        tmp.replace(path)
        return inspect(path)

    def list(self):
        result = []
        for p in self.folder.glob("*.sqlite3"):
            try:
                result.append(inspect(p))
            except (sqlite3.Error, Fault, TypeError):
                continue
        return sorted(result, key=lambda x: x["created_at"], reverse=True)

    async def restore(self, db, i, recover):
        try:
            require(str(UUID(i)) == i, "NOT_FOUND", 404)
        except ValueError:
            raise Fault("NOT_FOUND", 404) from None
        candidate = self.folder / (i + ".sqlite3")
        stage = self.path.with_suffix(".stage")
        rollback = self.path.with_suffix(".rollback")
        async with db.lock:
            try:
                require(
                    candidate.is_file() and not candidate.is_symlink(), "NOT_FOUND", 404
                )
                await asyncio.to_thread(self.create)
                await asyncio.to_thread(inspect, candidate, True)
                stage.unlink(missing_ok=True)
                await asyncio.to_thread(copy_db, candidate, stage)
                info = await asyncio.to_thread(inspect, stage, True)
                if info["schema_version"] != "0003":
                    await asyncio.to_thread(migrate, stage)
                    info = await asyncio.to_thread(inspect, stage, True)
            except (sqlite3.Error, TypeError, OSError):
                raise Fault("INVALID_BACKUP", 422) from None
            await db.engine.dispose()
            require(
                not any(
                    self.path.with_name(self.path.name + s).exists()
                    for s in ("-wal", "-shm")
                ),
                "BRANCH_BUSY",
            )
            await asyncio.to_thread(copy_db, self.path, rollback)
            stage.replace(self.path)
            try:
                await db.transact(recover)
            except BaseException:
                await db.engine.dispose()
                rollback.replace(self.path)
                raise
            rollback.unlink(missing_ok=True)
            return {
                "restored_backup_id": i,
                "restored_at": now(),
                "tree_count": info["tree_count"],
            }

"""Prepare private copies only. Never migrate a live library in a request."""

import json
import os
import sqlite3
import stat
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter
from sqlalchemy.exc import SQLAlchemyError

import lifecycle
from contracts import Patch, SummaryConfig, TitleConfig
from db import Fault, Query, canonical_id, migrate, require, uid
from identity.storage import require_owned
from private_files import is_link
from project_export import connection

VERSION = "0013"
_INVALID = ("INVALID_BACKUP", 422)
_LEGACY = {f"{i:04}" for i in range(1, 13)}
_TABLES = frozenset(
    [
        "projects",
        "trees",
        "branches",
        "messages",
        "message_versions",
        "anchors",
        "runs",
        "sessions",
        "requests",
        "catalog_state",
        "catalog_operations",
        "catalog_commands",
        "root_keys",
        "tree_legacy_titles",
        "drafts",
        "draft_focus",
        "draft_uploads",
        "attachment_blobs",
        "attachments",
        "question_focus",
        "question_attachments",
        "settings",
    ]
)
# Only these recovery fields may change. The stable projection includes every
# primary key, historical body, attachment reference, partial answer and order.
_MUTABLE = {
    "catalog_state": {"owner_id", "library_id"},
    "sessions": {"provider_session_id", "state"},
    "runs": {"status", "seq", "updated_at"},
    "requests": {"state", "error_code"},
    "drafts": {"preparing_request_id", "draft_revision", "updated_at"},
    "draft_uploads": {"state", "error_code", "updated_at"},
}
_PREFERENCES = frozenset(
    [
        "title_config",
        "branch_summary",
        "harness_preferences",
        "last_root_harness_id",
        "hidden_models",
        "auxiliary_model",
        "auxiliary_effort",
        "model",
        "effort",
        "first_use_confirmed",
        "search_enabled",
        "response_verbosity",
    ]
)


def check_files(path: Path, *, creating=False) -> None:
    """Reject even dangling links and SQLite side-file aliases before opening."""
    path = path.absolute()
    require(
        ".." not in path.parts and not any(is_link(p) for p in path.parents), *_INVALID
    )
    for suffix in ("", "-wal", "-shm", "-journal"):
        file = path.with_name(path.name + suffix)
        try:
            info = file.lstat()
        except FileNotFoundError:
            require(creating or suffix, *_INVALID)
            continue
        require(
            not creating
            and stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and not is_link(file),
            *_INVALID,
        )
        require_owned(file)


def check_catalog(cursor, owner_id: str) -> str:
    cursor.execute("SELECT id,owner_id,library_id FROM catalog_state")
    rows = cursor.fetchall()
    require(
        len(rows) == 1
        and rows[0][0] == 1
        and rows[0][1] == owner_id
        and canonical_id(rows[0][2]),
        *_INVALID,
    )
    cursor.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    require(
        {row[0] for row in cursor.fetchall()} == _TABLES | {"alembic_version"},
        *_INVALID,
    )
    cursor.execute(
        "SELECT sql FROM sqlite_schema WHERE type='trigger' AND tbl_name='catalog_state'"
    )
    require(
        {" ".join(row[0].split()) for row in cursor.fetchall()}
        == {
            f"CREATE TRIGGER {action} ON catalog_state BEGIN SELECT raise(abort,'immutable owner'); END"
            for action in (
                "fixed_owner BEFORE UPDATE OF owner_id,id",
                "keep_catalog BEFORE DELETE",
                "no_catalog_replace BEFORE INSERT",
            )
        },
        *_INVALID,
    )
    return rows[0][2]


def _version(db: sqlite3.Connection) -> str:
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    require(len(rows) == 1 and rows[0][0] in _LEGACY | {VERSION}, *_INVALID)
    return rows[0][0]


def verify_owner(path: Path, owner_id: str) -> str:
    """No create, no upgrade, and no immutable=1 (it would hide committed WAL)."""
    try:
        require(canonical_id(owner_id), *_INVALID)
        check_files(path)
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            require(_version(db) == VERSION, *_INVALID)
            return check_catalog(db.cursor(), owner_id)
    except (sqlite3.Error, OSError, RuntimeError, ValueError):
        raise Fault(*_INVALID) from None


def _preferences(d: Query) -> dict:
    raw = json.loads(
        d.value("SELECT value_json FROM settings WHERE key='global'") or "{}"
    )
    require(isinstance(raw, dict), *_INVALID)
    value = {k: v for k, v in raw.items() if k in _PREFERENCES}
    if "last_root_harness_id" in value:
        TypeAdapter(str | None).validate_python(
            value["last_root_harness_id"], strict=True
        )
    # Patch validates nested defaults and tool-specific model references too.
    Patch.model_validate(
        {k: v for k, v in value.items() if k != "last_root_harness_id"}
    )
    return value


def _execution(raw: str) -> str:
    """Retain historical model choices, never restore executable authorization."""
    saved = json.loads(raw)
    require(isinstance(saved, dict), *_INVALID)
    result = {}
    for key in ("harness_id", "connection_id"):
        if key in saved:
            result[key] = TypeAdapter(str | None).validate_python(
                saved[key], strict=True
            )
    if "combo" in saved:
        model, effort, search = saved["combo"]
        require(
            isinstance(model, str)
            and (effort is None or isinstance(effort, str))
            and isinstance(search, int)
            and search in (0, 1),
            *_INVALID,
        )
        result["combo"] = [model, effort, search]
    for key, contract in (("title", TitleConfig), ("summary", SummaryConfig)):
        if key in saved and saved[key] is not None:
            result[key] = contract.model_validate(saved[key]).model_dump()
    return json.dumps(result, sort_keys=True)


def _historical_digest(d: Query, revision: str, layout: dict | None = None):
    """Compare the original columns across earlier, intentionally additive upgrades."""
    excluded = {
        "message_versions": {"normalized_text"} if revision < "0006" else set(),
        "sessions": {"state"} if revision < "0004" else set(),
        "trees": {"position"},  # 0012 computes recent order once.
        "catalog_state": {"catalog_revision"},
    }
    if layout is None:
        layout = {}
        for table in sorted(_TABLES):
            columns = [
                r[1]
                for r in d.execute(f"PRAGMA table_info({table})")
                if r[1] not in excluded.get(table, ())
            ]
            if columns:
                layout[table] = columns
    digest = sha256()
    for table, columns in layout.items():
        digest.update(table.encode())
        # 0008 harmonizes root names and records the old title separately.
        legacy_title = (
            table == "branches"
            and revision < "0008"
            and d.value("SELECT 1 FROM sqlite_schema WHERE name='tree_legacy_titles'")
        )
        sql = f"SELECT * FROM {table} ORDER BY rowid"
        if legacy_title:
            sql = """SELECT b.*,t.root_title FROM branches b
                     JOIN tree_legacy_titles t ON t.tree_id=b.tree_id ORDER BY b.rowid"""
        for row in d.execute(sql).mappings():
            values = {name: row[name] for name in columns}
            if legacy_title and row["parent_id"] is None:
                values["title"] = row["root_title"]
            digest.update(json.dumps(values, sort_keys=True).encode() + b"\n")
    return layout, digest.digest()


def _digest(d: Query, *, snapshot: bool, restore: bool) -> dict:
    tables = {
        row[0]
        for row in d.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    require(tables == _TABLES | {"alembic_version"}, *_INVALID)
    summary = {}
    for table in sorted(_TABLES):
        digest = sha256()
        count = 0
        if table == "settings":
            digest.update(json.dumps(_preferences(d), sort_keys=True).encode())
            count = 1
        elif table != "catalog_commands" or not restore:
            mutable = _MUTABLE.get(table, set())
            for row in d.execute(f"SELECT * FROM {table} ORDER BY rowid").mappings():
                value = {k: v for k, v in row.items() if k not in mutable}
                if table == "requests" and value["execution_json"] is not None:
                    value["execution_json"] = _execution(value["execution_json"])
                if (
                    snapshot
                    and table == "catalog_operations"
                    and value["kind"] == "archive_project"
                    and value["state"] == "open"
                ):
                    value["state"] = "superseded"
                digest.update(
                    json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
                    + b"\n"
                )
                count += 1
        summary[table] = {"count": count, "sha256": digest.hexdigest()}
    return summary


def _validate(d: Query):
    require(
        d.value("PRAGMA integrity_check") == "ok"
        and not d.rows("PRAGMA foreign_key_check"),
        *_INVALID,
    )
    lifecycle.validate(d)
    # Foreign keys alone do not enforce that the referenced message is
    # on the correct predecessor chain or even in the same branch.
    require(
        not d.value("""
        SELECT 1 FROM branches b JOIN message_versions v ON v.id=b.active_tip_id
            JOIN messages m ON m.id=v.message_id WHERE m.branch_id!=b.id OR m.role!='assistant'
        UNION ALL SELECT 1 FROM messages m JOIN message_versions v ON v.id=m.predecessor_version_id
            JOIN messages p ON p.id=v.message_id WHERE p.branch_id!=m.branch_id OR m.role=p.role
        UNION ALL SELECT 1 FROM anchors a JOIN branches b ON b.id=a.child_branch_id
            JOIN message_versions v ON v.id=a.message_version_id JOIN messages m ON m.id=v.message_id
            WHERE b.parent_id IS NOT m.branch_id OR m.role!='assistant'
        UNION ALL SELECT 1 FROM drafts dr JOIN message_versions v ON v.id=dr.anchor_version_id
            JOIN messages m ON m.id=v.message_id WHERE dr.branch_id!=m.branch_id OR m.role!='assistant'
        UNION ALL SELECT 1 FROM runs r JOIN messages m ON m.id=r.message_id
            WHERE r.branch_id!=m.branch_id OR m.predecessor_version_id IS NOT r.question_version_id
        LIMIT 1"""),
        *_INVALID,
    )


def _clean(d: Query, *, restore: bool, snapshot: bool):
    from commands import recover

    prefs = _preferences(d)
    d.execute("DELETE FROM settings")
    d.insert("settings", key="global", value_json=json.dumps(prefs))
    recover(d)
    d.execute("UPDATE sessions SET provider_session_id=''")
    for rid, raw in d.execute(
        "SELECT id,execution_json FROM requests WHERE execution_json IS NOT NULL"
    ):
        d.update("requests", rid, execution_json=_execution(raw))
    if snapshot:
        d.execute(
            "UPDATE catalog_operations SET state='superseded' WHERE state='open' AND kind='archive_project'"
        )
    if restore:
        d.execute("DELETE FROM catalog_commands")


def _prepare(path: Path, owner_id: str, *, restore: bool, backup: bool) -> dict:
    require(canonical_id(owner_id), *_INVALID)
    path = path.absolute()
    source = None
    if os.path.lexists(path):
        check_files(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            source = _version(db)
        if source == VERSION:
            verify_owner(path, owner_id)
    else:
        require(not restore and not backup, *_INVALID)
        check_files(path, creating=True)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=False)
    require(not backup or source == VERSION, *_INVALID)
    if os.name != "nt":
        path.chmod(0o600)
    original = None
    if source is not None and source not in ("0012", VERSION):
        with connection(path) as d:
            d.execute("PRAGMA trusted_schema=OFF")
            original = _historical_digest(d, source)
    if source not in ("0012", VERSION):
        migrate(path, staged=True)
    snapshot = restore or backup
    with connection(path) as d:
        d.execute("PRAGMA trusted_schema=OFF")
        _validate(d)
        if original is not None and source is not None:
            require(_historical_digest(d, source, original[0]) == original, *_INVALID)
        require(not snapshot or not lifecycle.pending(d), "PENDING_DELETIONS")
        before = _digest(d, snapshot=snapshot, restore=restore)
    if source != VERSION:
        migrate(path, owner_id, staged=True)
    verify_owner(path, owner_id)
    with connection(path, write=True) as d:
        d.execute("PRAGMA trusted_schema=OFF")
        d.execute("PRAGMA secure_delete=ON")
        if source == VERSION and restore:
            d.execute("UPDATE catalog_state SET library_id=?", uid())
        _clean(d, restore=restore, snapshot=snapshot)
        _validate(d)
        require(_digest(d, snapshot=snapshot, restore=restore) == before, *_INVALID)
    # Erase obsolete values in free pages. The stage must stand on its own
    # before it is hashed or renamed without SQLite side files.
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("VACUUM")
        require(
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0, *_INVALID
        )
        # Read-only verification must not create -shm/-wal beside the receipt.
        # Runtime setup switches the installed DB back to WAL on first open.
        require(
            db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete",
            *_INVALID,
        )
    return {
        "schema_version": VERSION,
        "source_version": source,
        "owner_id": owner_id,
        "library_id": verify_owner(path, owner_id),
        "tables": before,
    }


def prepare_library(path: Path, owner_id: str, *, restore: bool = False) -> dict:
    """Upgrade a staged legacy copy or verified restore. Discard it on error."""
    try:
        return _prepare(path, owner_id, restore=restore, backup=False)
    except (sqlite3.Error, SQLAlchemyError, ValueError, TypeError, RuntimeError):
        raise Fault(*_INVALID) from None


def prepare_backup(path: Path, owner_id: str) -> dict:
    """Scrub only an existing 0013 copy, keeping the source generation."""
    try:
        return _prepare(path, owner_id, restore=False, backup=True)
    except (sqlite3.Error, SQLAlchemyError, ValueError, TypeError, RuntimeError):
        raise Fault(*_INVALID) from None

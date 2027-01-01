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

import answer_files
import lifecycle
import project_colors
from contracts import PersonalSettingsV2, Preferences0013, SummaryConfig, TitleConfig
from db import Fault, Query, canonical_id, migrate, require, uid
from development import bindings, session_links
from identity.storage import require_owned
from private_files import is_link
from project_export import connection

VERSION = "0026"
LEGACY = ("0013", "0014", "0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025")
PREVIOUS = "0013"
# Approved schema projections, including every table, index and trigger.
# Generate each from an empty DB upgraded to that exact Alembic revision.
_SCHEMAS = {
    "0026": "b0c16ab2610f971d523e8b086c810619acc6dcc0941f495ad1e6c7a06eb70416",
    "0025": "66809ddee3d7b942942371b8a6b04bff1a1722ffc377976c56cea92d276470aa",
    "0024": "fddb30912bc5788413e9cdf7c5e557ed6cf8ef2b37a6b3c8aaea689611abaf59",
    "0023": "8b0dbcf8fe3f9aae9a9a704ff067721287b1ac5f879c546a29ba2c5f9ad26093",
    "0022": "6c7009714523f2e7d0a4c933dff67f31f247687c7a6d5c0735e370577c780c15",
    "0021": "482ce6ea2163b3e93f627a7cb9ab6f040b6356de2665f04a10228fe594235e11",
    "0020": "394737a1f426eb24c25d1765aaae019a58370201a4987932d9e0a96e17bf55ed",
    "0019": "0a39a98743bc67607587d342662d04ee4d26b14eb075a3076282796048d24343",
    "0018": "5772372d588b9e437d0230c629c373a795ac21f48a2711fe962568e6fe813b77",
    "0017": "d4523b5596db0f89e3d879f0a27965c0d8202a69ca91ba25541ae630369fceac",
    "0016": "27fc02745dc5a6a598491d21723a5f3755dfa8f1cfbbe19d501f0387db61405e",
    "0015": "b0b95c7800a4ace69d26207326ecea2ecec5b90038ec4fba4b4d5a194193ad66",
    "0013": "f91f27947ca6fa8c6f9b139df63f7c6dab1eecc33453a14e92cc1afee69cbc11",
    "0014": "7aa6ae7feced313524baf7df6dbc7f9afac3b9a9042e0936d8d1915c6b77bfa4",
}

_INVALID = ("INVALID_BACKUP", 422)
_SIDE = {"side_chats", "side_turns", "side_files"}
_TIMELINE = {
    "timeline_interactions",
    "timeline_batches",
    "timeline_receipts",
    "timeline_media",
    "timeline_executions",
    "timeline_items",
    "timeline_jobs",
    "timeline_workspaces",
}
_MAIL_TABLES = {"session_mail", "session_refs", "session_receipts"}
_QUEUE_TABLES = {"queue_items", "queue_files", "run_guidance", "queue_receipts"}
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
    "branches": {"queue_revision", "queue_paused_reason"},
    "queue_items": {"state", "preparation_request_id"},
    "queue_receipts": {"outcome", "result_run_id", "execution_request_id"},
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


def _check_schema(cursor, version: str):
    cursor.execute(
        "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*' ORDER BY type,name"
    )
    digest = sha256()
    for (sql,) in cursor.fetchall():
        digest.update(" ".join(sql.split()).encode() + b"\x00")
    require(digest.hexdigest() == _SCHEMAS.get(version), *_INVALID)


def check_catalog(cursor, owner_id: str, version: str = VERSION) -> str:
    _check_schema(cursor, version)
    cursor.execute("SELECT id,owner_id,library_id FROM catalog_state")
    rows = cursor.fetchall()
    require(
        len(rows) == 1
        and rows[0][0] == 1
        and rows[0][1] == owner_id
        and canonical_id(rows[0][2]),
        *_INVALID,
    )
    return rows[0][2]


def _version(db: sqlite3.Connection) -> str:
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    require(len(rows) == 1 and rows[0][0] in (*LEGACY, VERSION), *_INVALID)
    return rows[0][0]


def verify_owner(path: Path, owner_id: str, *, allow_legacy=False) -> str:
    """No create, no upgrade, and no immutable=1 (it would hide committed WAL)."""
    try:
        require(canonical_id(owner_id), *_INVALID)
        check_files(path)
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            version = _version(db)
            require(
                version == VERSION or (allow_legacy and version in LEGACY), *_INVALID
            )
            library = check_catalog(db.cursor(), owner_id, version)
            if version != PREVIOUS:
                row = db.execute(
                    "SELECT value_json FROM settings WHERE key='global'"
                ).fetchone()
                require(row and isinstance(row[0], str), *_INVALID)
                PersonalSettingsV2.model_validate_json(row[0])
            return library
    except (sqlite3.Error, OSError, RuntimeError, ValueError):
        raise Fault(*_INVALID) from None


def _preferences(d: Query) -> dict:
    raw = d.value("SELECT value_json FROM settings WHERE key='global'")
    require(isinstance(raw, str), *_INVALID)
    return PersonalSettingsV2.model_validate_json(raw).model_dump()


def convert_preferences(
    source: str | None, directories: dict[str, list[str]] | None, *, legacy_id: str
) -> tuple[dict, dict]:
    """Read only whitelisted old settings, keeping a non-sensitive conversion report."""
    from harness_plugins.preferences import migrate_settings

    raw = json.loads(source if source is not None else "{}")
    require(
        isinstance(raw, dict)
        and {"settings_revision", "preferences_version"}.isdisjoint(raw),
        *_INVALID,
    )
    value = {k: v for k, v in raw.items() if k in _PREFERENCES}
    if "last_root_harness_id" in value:
        TypeAdapter(str | None).validate_python(
            value["last_root_harness_id"], strict=True
        )
    Preferences0013.model_validate(
        {k: v for k, v in value.items() if k != "last_root_harness_id"}
    )
    converted = migrate_settings(value, directories, legacy_id=legacy_id)
    validated = PersonalSettingsV2.model_validate(converted).model_dump()
    explicit = (
        value.get("harness_preferences", {})
        .get("opencode", {})
        .get("visible_models", {})
    )
    known = directories or {}
    return validated, {
        "source_sha256": sha256((source or "").encode()).hexdigest(),
        "harnesses": len(validated["harness_preferences"]),
        "hidden": sum(
            len(p["hidden_models"]) for p in validated["harness_preferences"].values()
        ),
        "unresolved_connections": sum(not known.get(k) for k in explicit),
    }


def _execution(raw: str) -> str:
    """Retain historical model choices, never restore executable authorization."""
    saved = json.loads(raw)
    require(isinstance(saved, dict), *_INVALID)
    result = {}
    if target := saved.get("development"):
        result["development"] = {
            "id": TypeAdapter(str).validate_python(target["id"], strict=True)
        }
        if target.get("native_model"):
            result["development"]["native_model"] = TypeAdapter(str).validate_python(
                target["native_model"], strict=True
            )
    from contracts import TraceFileSummary

    summary = saved.get("timeline_summary") or (target or {}).get("summary")
    if isinstance(summary, dict) and summary.get("files"):
        files = TypeAdapter(list[TraceFileSummary]).validate_python(summary["files"])
        result["timeline_summary"] = {"files": [f.model_dump() for f in files]}
    for key in ("harness_id", "connection_id"):
        if key in saved:
            result[key] = TypeAdapter(str | None).validate_python(
                saved[key], strict=True
            )
    if "cancelled_inputs" in saved:
        result["cancelled_inputs"] = TypeAdapter(list[str]).validate_python(
            saved["cancelled_inputs"], strict=True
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


def _digest(
    d: Query, *, snapshot: bool, restore: bool, canonical=None, live=False
) -> dict:
    tables = {
        row[0]
        for row in d.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
        )
    }
    version = d.value("SELECT version_num FROM alembic_version")
    has_side = version in ("0024", "0025", VERSION)
    has_timeline = has_side or version in ("0022", "0023")
    has_mail = has_timeline or version == "0021"
    has_queue = has_mail or version in ("0017", "0018", "0019", "0020")
    require(
        tables
        == _TABLES
        | {"alembic_version"}
        | (_QUEUE_TABLES if has_queue else set())
        | (_MAIL_TABLES if has_mail else set())
        | (_TIMELINE if has_timeline else set())
        | (_SIDE if has_side else set()),
        *_INVALID,
    )
    colors = None
    if not has_mail and version != "0020":
        colors = project_colors.colors_0020(
            pid for (pid,) in d.execute("SELECT id FROM projects ORDER BY position")
        )
    summary = {}
    for table in sorted(_TABLES | _QUEUE_TABLES | _MAIL_TABLES | _TIMELINE | _SIDE):
        digest = sha256()
        count = 0
        if (
            table in _SIDE and not has_side
            or table in _TIMELINE
            and not has_timeline
            or table in _MAIL_TABLES
            and not has_mail
            or not has_queue
            and table in _QUEUE_TABLES
        ):
            pass
        elif table == "settings":
            digest.update(
                json.dumps(
                    canonical if canonical is not None else _preferences(d),
                    sort_keys=True,
                ).encode()
            )
            count = 1
            if dirs := _retained_settings(d):
                digest.update(json.dumps(dirs, sort_keys=True).encode())
                count += len(dirs)
        elif table != "catalog_commands" or not restore:
            mutable = set() if live else _MUTABLE.get(table, set())
            for row in d.execute(f"SELECT * FROM {table} ORDER BY rowid").mappings():
                value = {k: v for k, v in row.items() if k not in mutable}
                if snapshot and table == "session_mail":
                    value.pop("task_epoch", None)
                if table == "projects":
                    value.pop("title_key", None)  # Removed in 0025.
                    if colors is not None:
                        value["icon_color"] = colors.get(value["id"])
                if table in ("drafts", "queue_items", "message_versions"):
                    value.setdefault("path_spans", "[]")
                if table == "anchors":
                    value.setdefault("is_harness_switch", 0)
                if table == "run_guidance":
                    value.setdefault("answer_offset", 0)
                if table == "branches":
                    if live:
                        value.setdefault("queue_revision", 0)
                        value.setdefault("queue_paused_reason", None)
                    value.setdefault("queue_tip_id", None)
                    value.setdefault("queue_after_run_id", None)
                    value.setdefault("event_version", 0)
                    value.setdefault("read_version", 0)
                    value.setdefault("unread_kind", None)
                    value.setdefault("todo", 0)
                if (
                    not live
                    and table == "requests"
                    and value["execution_json"] is not None
                ):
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
    version = d.value("SELECT version_num FROM alembic_version")
    if version in ("0022", "0023", "0024", "0025", VERSION):
        from timeline import store

        store.validate(d)
    if version in ("0020", "0021", "0022", "0023", "0024", "0025", VERSION):
        from chat_groups import GROUPS

        require(
            not d.value(
                "SELECT 1 FROM projects WHERE (icon_color IS NULL) != (id IN (?,?)) LIMIT 1",
                *GROUPS,
            ),
            *_INVALID,
        )
    if version in ("0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", VERSION):
        from question_queue.storage import validate

        validate(d)
    if version in ("0015", "0016", "0017", "0018", "0019", "0020", "0021", "0022", "0023", "0024", "0025", VERSION):
        require(
            not d.value("""SELECT 1 FROM anchors a
            JOIN branches c ON a.child_branch_id=c.id
            LEFT JOIN branches p ON c.parent_id=p.id
            WHERE a.is_harness_switch AND (p.id IS NULL OR p.tree_id!=c.tree_id
            OR p.harness_id=c.harness_id) LIMIT 1"""),
            *_INVALID,
        )
    # Foreign keys alone do not enforce that the referenced message is
    # on the correct predecessor chain or even in the same branch.
    require(
        not d.value("""
        SELECT 1 FROM branches b WHERE trim(b.harness_id)='' OR (
            b.harness_id IS NULL AND (b.parent_id IS NOT NULL OR b.next_model IS NOT NULL
            OR b.next_effort IS NOT NULL OR EXISTS (SELECT 1 FROM messages m WHERE m.branch_id=b.id)
            OR EXISTS (SELECT 1 FROM branches c WHERE c.parent_id=b.id)))
        UNION ALL SELECT 1 FROM branches b JOIN message_versions v ON v.id=b.active_tip_id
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


def _retained_settings(d: Query):
    return (
        bindings.restore_entries(d)
        | answer_files.restore_entries(d)
        | session_links.restore_entries(d)
    )


def _clean(d: Query, *, restore: bool, snapshot: bool):
    from commands import recover

    prefs = _preferences(d)
    directories = _retained_settings(d)
    d.execute("DELETE FROM settings")
    for key, raw in directories.items():
        d.insert("settings", key=key, value_json=raw)
    d.insert("settings", key="global", value_json=json.dumps(prefs))
    recover(d)
    d.execute("UPDATE sessions SET provider_session_id=''")
    for rid, raw in d.execute(
        "SELECT id,execution_json FROM requests WHERE execution_json IS NOT NULL"
    ):
        d.update("requests", rid, execution_json=_execution(raw))
    if snapshot:
        d.execute("UPDATE session_mail SET task_epoch=-1")
        d.execute(
            "UPDATE catalog_operations SET state='superseded' WHERE state='open' AND kind='archive_project'"
        )
    if restore:
        d.execute("DELETE FROM catalog_commands")


def _prepare(
    path: Path,
    owner_id: str,
    *,
    restore: bool,
    backup: bool,
    directories=None,
    legacy_id="codex",
) -> dict:
    require(canonical_id(owner_id), *_INVALID)
    path = path.absolute()
    source = None
    if os.path.lexists(path):
        check_files(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            source = _version(db)
            check_catalog(db.cursor(), owner_id, source)
            require(
                db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                and not db.execute("PRAGMA foreign_key_check").fetchone(),
                *_INVALID,
            )
    else:
        require(not restore and not backup, *_INVALID)
        check_files(path, creating=True)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=False)
    require(not backup or source == VERSION, *_INVALID)
    if os.name != "nt":
        path.chmod(0o600)
    if source is None:
        migrate(path, owner_id, staged=True)
    snapshot = restore or backup
    live = source in LEGACY and not snapshot
    canonical = conversion = None
    if source in ("0022", "0023", "0024", "0025", VERSION) and snapshot:
        # Settle live-only resources on the private copy before comparing the
        # two durable projections. No runtime, credentials or programs exist here.
        from commands import recover

        with connection(path, write=True) as copy:
            copy.execute("PRAGMA trusted_schema=OFF")
            _validate(copy)
            if source in ("0024", "0025", VERSION):
                # Only the unpublished backup/restore copy. Shared blobs stay live.
                copy.execute("PRAGMA secure_delete=ON")
                copy.execute("""CREATE TEMP TABLE side_copies AS
                    SELECT a.id, a.blob_id FROM attachments a
                    JOIN side_files f ON f.attachment_id=a.id""")
                copy.execute("DELETE FROM side_chats")
                copy.execute("DELETE FROM attachments WHERE id IN (SELECT id FROM side_copies)")
                copy.execute("""DELETE FROM attachment_blobs
                    WHERE id IN (SELECT blob_id FROM side_copies)
                    AND NOT EXISTS (SELECT 1 FROM attachments WHERE blob_id=attachment_blobs.id)""")
                copy.execute("DROP TABLE side_copies")
            recover(copy)
    with connection(path) as d:
        d.execute("PRAGMA trusted_schema=OFF")
        _validate(d)
        require(not snapshot or not lifecycle.pending(d), "PENDING_DELETIONS")
        if source == PREVIOUS:
            require(
                not d.value("SELECT 1 FROM branches WHERE harness_id IS NULL LIMIT 1"),
                *_INVALID,
            )
            raw = d.value("SELECT value_json FROM settings WHERE key='global'")
            canonical, conversion = convert_preferences(
                raw, directories, legacy_id=legacy_id
            )
        before = _digest(
            d, snapshot=snapshot, restore=restore, canonical=canonical, live=live
        )
    if source in LEGACY:
        migrate(
            path,
            owner_id,
            staged=True,
            directories=directories,
            legacy_id=legacy_id,
            expected_conversion=conversion,
        )
    verify_owner(path, owner_id)
    with connection(path, write=True) as d:
        d.execute("PRAGMA trusted_schema=OFF")
        d.execute("PRAGMA secure_delete=ON")
        if restore:
            d.execute("UPDATE catalog_state SET library_id=?", uid())
        if not live:
            _clean(d, restore=restore, snapshot=snapshot)
        _validate(d)
        require(
            _digest(d, snapshot=snapshot, restore=restore, live=live) == before,
            *_INVALID,
        )
        if restore:
            # The verified snapshot remains readable, but remote cursors and
            # on-disk directory identities are never transferable capabilities.
            d.execute("DELETE FROM timeline_batches")
            d.execute("UPDATE timeline_workspaces SET is_current=0")
            for (key,) in d.execute("SELECT id FROM timeline_executions").fetchall():
                d.update(
                    "timeline_executions",
                    key,
                    epoch=uid(),
                    replay_floor=d.value(
                        "SELECT cursor FROM timeline_executions WHERE id=?", key
                    ),
                )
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
        "preferences_conversion": conversion,
    }


def prepare_library(
    path: Path,
    owner_id: str,
    *,
    restore: bool = False,
    directories: dict[str, list[str]] | None = None,
    legacy_id: str = "codex",
) -> dict:
    """Initialize a library or upgrade a verified account copy. Discard it on error."""
    try:
        return _prepare(
            path,
            owner_id,
            restore=restore,
            backup=False,
            directories=directories,
            legacy_id=legacy_id,
        )
    except (sqlite3.Error, SQLAlchemyError, ValueError, TypeError, RuntimeError):
        raise Fault(*_INVALID) from None


def prepare_backup(path: Path, owner_id: str) -> dict:
    """Scrub only a current account copy, keeping the source generation."""
    try:
        return _prepare(path, owner_id, restore=False, backup=True)
    except (sqlite3.Error, SQLAlchemyError, ValueError, TypeError, RuntimeError):
        raise Fault(*_INVALID) from None

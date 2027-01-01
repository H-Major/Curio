"""Read visible OpenCode turns from current and pre-v2 local SQLite stores."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

from ..local_sessions import Session, Turn, local_file, matches, timestamp


@contextmanager
def _snapshot(path: Path):
    target = local_file(path.parent, path)
    with closing(
        sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=0.2)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        db.row_factory = sqlite3.Row
        yield db


def _columns(db, table):
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def _index(db, directory, sid=None):
    """Keep v2 authoritative during migration, even if its copy has moved."""
    seen = set()
    archived_projects = "time_archived" in _columns(db, "project")
    for table in ("session_v2", "session"):
        columns = _columns(db, table)
        if not {"id", "directory"} <= columns:
            continue
        fields = [
            key if key in columns else f"NULL AS {key}"
            for key in (
                "id",
                "directory",
                "title",
                "time_updated",
                "time_created",
                "time_idle",
                "model",
                "parent_id",
                "time_archived",
            )
        ]
        # Revert metadata can carry a large diff. Only inspect its message
        # boundary after the user has chosen the corresponding conversation.
        if sid:
            fields.append("revert" if "revert" in columns else "NULL AS revert")
        if archived_projects and "project_id" in columns:
            fields.append(
                f"(SELECT time_archived FROM project WHERE id={table}.project_id) AS archived_project"
            )
        else:
            fields.append("NULL AS archived_project")
        sql = f"SELECT {','.join(fields)} FROM {table}"
        rows = db.execute(sql + " WHERE id=?", (sid,)) if sid else db.execute(sql)
        for row in rows:
            key = row["id"]
            if not isinstance(key, str) or not key or key in seen:
                continue
            seen.add(key)
            if (
                not row["parent_id"]
                and row["time_archived"] is None
                and row["archived_project"] is None
                and matches(row["directory"], directory)
            ):
                yield table, row


def _object(value):
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def _model(value):
    data = _object(value)
    key = data.get("id") or data.get("modelID")
    if not key and isinstance(value, str) and not value.lstrip().startswith(("{", "[")):
        key = value
    return key if isinstance(key, str) and key.strip() else None


def sessions(directory: Path):
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode"
    db_path = data / (os.getenv("OPENCODE_DB") or "opencode.db")
    try:
        with _snapshot(db_path) as db:
            for table, row in _index(db, directory):
                updated = max(
                    timestamp(row[key])
                    for key in ("time_updated", "time_idle", "time_created")
                )
                yield Session(
                    row["id"],
                    row["title"] if isinstance(row["title"], str) else "",
                    updated,
                    _model(row["model"]),
                    None,
                    partial(_read, db_path, directory, table, row["id"]),
                )
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return


def _text(part):
    if (
        isinstance(part, dict)
        and part.get("type") == "text"
        and not part.get("synthetic")
        and not part.get("ignored")
        and isinstance(part.get("text"), str)
    ):
        return part["text"]
    return ""


def _parts(db, sid, v2):
    table = "session_part" if v2 else "part"
    columns = _columns(db, table)
    if not columns:
        return {}
    order = "ordinal" if v2 else "id"
    predicate = "session_id=?"
    if not v2 and "session_id" not in columns:
        predicate = "message_id IN (SELECT id FROM message WHERE session_id=?)"
    if v2:
        predicate += " AND type='text'"
    rows = db.execute(
        f"SELECT message_id,data FROM {table} WHERE {predicate} ORDER BY message_id,{order}",
        (sid,),
    )
    result = {}
    for key, raw in rows:
        if text := _text(_object(raw)):
            result.setdefault(key, []).append(text)
    return result


def _read(path, directory, table, sid):
    with _snapshot(path) as db:
        # Recheck the directory and visibility in the same snapshot as the body.
        current = next(_index(db, directory, sid), None)
        if not current or current[0] != table:
            return
        revert = _object(current[1]["revert"]).get("messageID")
        v2 = table == "session_v2"
        parts = _parts(db, sid, v2)
        messages = db.execute(
            "SELECT id,type,time_created,data FROM session_message WHERE session_id=? ORDER BY seq"
            if v2
            else "SELECT id,NULL,time_created,data FROM message WHERE session_id=? ORDER BY time_created,id",
            (sid,),
        )
        question = None
        for key, kind, stamp, raw in messages:
            if key == revert:
                break
            data = _object(raw)
            role = kind if v2 else data.get("role")
            if role in ("idle", "location-switched") or not data:
                question = None
                continue
            if role not in ("user", "assistant"):
                continue
            clock = _object(data.get("time"))
            created = timestamp(clock.get("created")) or timestamp(stamp)
            if role == "user":
                text = data.get("text") if v2 else "\n\n".join(parts.get(key, []))
                question = (
                    (key, text, created)
                    if isinstance(text, str)
                    and text.strip()
                    and not data.get("synthetic")
                    else None
                )
                continue
            completed = timestamp(clock.get("completed"))
            finish = data.get("finish")
            if (
                not question
                or data.get("parentID", question[0]) != question[0]
                or data.get("error")
                or data.get("summary")
                or finish not in (None, "stop", "end_turn")
                or (finish is None and not completed)
            ):
                continue
            # v2 stores each answer either inline or in the part table. A tool
            # step can contain visible progress text, but is not a final answer.
            content = data.get("content")
            body = parts.get(key)
            if not body and isinstance(content, list):
                body = [text for item in content if (text := _text(item))]
            answer = "\n\n".join(body or [])
            if answer.strip():
                yield Turn(
                    question[1],
                    answer,
                    question[2],
                    completed or created,
                    _model(data.get("model") or data.get("modelID")),
                )
                question = None

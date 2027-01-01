"""Antigravity desktop and CLI have overlapping indexes but separate transcripts."""

import json
import re
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from ..local_sessions import Session, Turn, json_lines, local_file, matches, timestamp
from ..project_files import rows


def _belongs(raw, directory: Path) -> bool:
    try:
        uris = json.loads(raw)
        if not isinstance(uris, list) or not uris:
            return False
        for uri in uris:
            if not isinstance(uri, str):
                return False
            parts = urlsplit(uri)
            if (
                parts.scheme != "file"
                or parts.netloc not in ("", "localhost")
                or not matches(url2pathname(parts.path), directory)
            ):
                return False
        return True
    except (ValueError, TypeError, OSError, RecursionError):
        return False


def _question(text: str) -> str:
    # A user step includes IDE context, file names and other generated metadata.
    if "<USER_REQUEST>" in text:
        text, end, _ = text.partition("<USER_REQUEST>")[2].partition("</USER_REQUEST>")
        if not end:
            return ""
    text = text.partition("<ADDITIONAL_METADATA>")[0].strip()
    if text.startswith(("<talker_agent_context>", "<voice_instructions>")):
        return ""
    return text


def _turns(root: Path, path: Path) -> Iterator[Turn]:
    question, created = "", 0.0
    for event in json_lines(local_file(root, path)):
        kind = event.get("type")
        if kind == "USER_INPUT":
            question = ""
        text = event.get("content")
        if (
            event.get("status", "DONE") != "DONE"
            or not isinstance(text, str)
            or not text.strip()
            or event.get("truncated_fields")
        ):
            continue
        if (
            kind == "USER_INPUT"
            and event.get("source", "USER_EXPLICIT") == "USER_EXPLICIT"
        ):
            question = _question(text)
            created = timestamp(event.get("created_at"))
        elif (
            question
            and kind == "PLANNER_RESPONSE"
            and event.get("source", "MODEL") == "MODEL"
            and not event.get("tool_calls")
        ):
            model = event.get("model")
            yield Turn(
                question,
                text.strip(),
                created,
                timestamp(event.get("created_at")),
                model if isinstance(model, str) else None,
            )
            # Automatic follow-ups to SYSTEM_MESSAGE have no user question.
            question = ""


def _transcript(roots: list[Path], native_id: str):
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        for root in roots:
            path = root / native_id / ".system_generated" / "logs" / name
            try:
                if local_file(root, path).stat().st_size:
                    return partial(_turns, root, path)
            except (ValueError, RuntimeError, OSError):
                continue
    return None


def sessions(directory: Path) -> Iterator[Session]:
    home = Path.home() / ".gemini"
    roots = [home / name / "brain" for name in ("antigravity", "antigravity-cli")]
    latest = {}
    archived = set()
    for root in roots:
        db = root.parent / "conversation_summaries.db"
        archived.update(
            key
            for (key,) in rows(
                db, "SELECT conversation_id FROM conversations_fts WHERE archived=1"
            )
        )
        columns = {r[1] for r in rows(db, "PRAGMA table_info(conversation_summaries)")}
        filters = [
            f"NOT coalesce({name},0)"
            for name in ("non_top_level", "nesting_depth", "archived", "killed")
            if name in columns
        ]
        if "parent_conversation_id" in columns:
            filters.append("coalesce(parent_conversation_id,'')=''")
        query = (
            "SELECT conversation_id,title,last_modified_time,workspace_uris "
            "FROM conversation_summaries"
        )
        if filters:
            query += " WHERE " + " AND ".join(filters)
        for key, title, stamp, uris in rows(db, query):
            if not isinstance(key, str) or not re.fullmatch(r"[\w-]{1,128}", key):
                continue
            updated = timestamp(stamp)
            if key not in latest or updated > latest[key][0]:
                latest[key] = (updated, title, uris, root)

    for key, (updated, title, uris, preferred) in latest.items():
        if key in archived or not _belongs(uris, directory):
            continue
        order = [preferred, *(r for r in roots if r != preferred)]
        read = _transcript(order, key)
        if read:
            # step_count includes tool calls. Model and turn count require the transcript.
            yield Session(
                key, title if isinstance(title, str) else "", updated, None, None, read
            )

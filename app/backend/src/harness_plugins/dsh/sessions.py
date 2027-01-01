"""DeepSeek Harness v4. The workspace's sessionIds omit CLI conversations."""

import os
from collections.abc import Iterator
from functools import partial
from pathlib import Path

import zstandard

from ..local_sessions import Session, Turn, json_lines, local_file, matches, timestamp
from ..project_files import document


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _string(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _text(message: dict) -> str:
    blocks = message.get("content")
    if not isinstance(blocks, list):
        return ""
    return "".join(
        part["text"]
        for part in blocks
        if isinstance(part, dict)
        and part.get("type") == "text"
        and isinstance(part.get("text"), str)
    ).strip()


def _belongs(header: dict, directory: Path, key: str) -> bool:
    return (
        header.get("type") == "session"
        and header.get("id") == key
        and not header.get("delegationDepth")
        and not header.get("parentSessionId")
        and not header.get("archived")
        and matches(header.get("cwd", ""), directory)
    )


def _turns(root: Path, path: Path, directory: Path, key: str) -> Iterator[Turn]:
    lines = json_lines(local_file(root, path))
    if not _belongs(next(lines, {}), directory, key):
        return
    selected = model = answer = ""
    active = None
    questions = []
    created = 0.0
    for event in lines:
        kind = event.get("type")
        data = _object(event.get("data"))
        if kind == "model/selection":
            selected = _string(data.get("model"))
        elif kind == "turn/start":
            active = data.get("turn")
            questions = []
            answer = ""
        elif active is None or data.get("turn", active) != active:
            continue
        elif kind == "user/message":
            # System instructions and workspace snapshots also have role=user.
            if _object(data.get("source")).get("kind") == "user" and (
                text := _text(data)
            ):
                if not questions:
                    created = timestamp(event.get("time"))
                questions.append(text)
        elif kind == "assistant/message":
            message = _object(data.get("message"))
            source = _object(message.get("source"))
            answer = _text(message) if source.get("kind") == "model" else ""
            model = _string(source.get("model")) or selected
        elif kind == "tool/call":
            # A text preamble preceding a tool call is not a final reply.
            answer = ""
        elif kind == "turn/end":
            active = None
            if (
                questions
                and answer
                and _object(data.get("reason")).get("kind") == "completed"
            ):
                yield Turn(
                    "\n\n".join(questions),
                    answer,
                    created,
                    timestamp(event.get("time")),
                    model or None,
                )


def _metadata(home: Path, file: Path | None, header: dict) -> dict:
    if not file:
        return {}
    record = _object(document(local_file(home, file)).get("record"))
    identity = _object(record.get("identity"))
    if identity.get("cwd") != header["cwd"] or identity.get("createdAt") != header.get(
        "createdAt"
    ):
        return {}
    return {
        name: _object(row).get("val")
        for name, row in _object(record.get("rows")).items()
    }


def sessions(directory: Path) -> Iterator[Session]:
    home = Path(os.getenv("DSH_HOME") or Path.home() / ".dsh")
    cache = {f.stem: f for f in (home / "storages/session_projcache").glob("*/*.json")}
    root = home / "sessions"
    seen = set()
    for path in root.glob("*/*/session.v4.jsonl.zstd"):
        key = path.parent.name
        if key in seen:
            continue
        try:
            file = local_file(root, path)
            # Only inspect the first record. The projection does not identify subagents.
            header = next(json_lines(file), {})
            if not _belongs(header, directory, key):
                continue
            rows = _metadata(home, cache.get(key), header)
            meta = _object(rows.get("sessionListMetadata"))
            if meta.get("blank") or meta.get("archived"):
                continue
            last = _object(_object(rows.get("modelSelection")).get("lastUsed"))
            updated = file.stat().st_mtime
        except (OSError, ValueError, RuntimeError, zstandard.ZstdError):
            continue
        seen.add(key)
        yield Session(
            key,
            _string(rows.get("title")),
            updated,
            _string(last.get("model")) or None,
            None,  # lastTurn also counts failed and interrupted turns.
            partial(_turns, root, path, directory, key),
        )

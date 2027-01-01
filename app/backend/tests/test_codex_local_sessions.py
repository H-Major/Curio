import json
import sqlite3
from contextlib import closing

import pytest
import zstandard

from harness_plugins.codex.sessions import sessions
from harness_plugins.local_sessions import Turn


def _event(kind, **fields):
    return {"type": "event_msg", "payload": {"type": kind, **fields}}


def _item(kind, text, **fields):
    return _event(
        "item_completed",
        item={
            "type": kind,
            "content": [
                {"type": "Text" if kind == "AgentMessage" else "text", "text": text}
            ],
            **fields,
        },
    )


def _encode(*events):
    return b"".join(json.dumps(event).encode() + b"\n" for event in events)


def test_codex_compressed_history(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    project = tmp_path / "project"
    project.mkdir()
    folder = tmp_path / "sessions"
    folder.mkdir()
    path = folder / "rollout-a.jsonl"
    outside = tmp_path / "outside.jsonl"
    outside.touch()
    compressed = folder / "rollout-a.jsonl.zst"
    compressed.touch()
    with closing(sqlite3.connect(tmp_path / "state_5.sqlite")) as db, db:
        db.execute("""CREATE TABLE threads(id,cwd,rollout_path,name,title,model,updated_at_ms,
                       source,archived)""")
        db.executemany(
            "INSERT INTO threads VALUES(?,?,?,'Named','First question','gpt-test',1710000000123,?,?)",
            [
                ("a", str(project), str(path), "vscode", 0),
                ("b", str(project), str(path), "vscode", 1),
                ("c", str(project), str(path), '{"subagent":{}}', 0),
                ("d", str(tmp_path), str(path), "cli", 0),
                ("e", str(project), str(outside), "cli", 0),
            ],
        )
    with closing(sqlite3.connect(tmp_path / "thread_history_1.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE thread_turns(thread_id,status,first_user_item_id,final_agent_item_id)"
        )
        db.execute(
            "INSERT INTO thread_turns VALUES('a','completed','q','r'),('a','interrupted','q',NULL)"
        )

    (session,) = sessions(project)
    assert (session.native_id, session.title, session.model) == (
        "a",
        "Named",
        "gpt-test",
    )
    assert session.updated == 1710000000.123
    assert session.count == 1

    # Only preview/import reads the rollout. Newer files may contain multiple frames.
    compressor = zstandard.ZstdCompressor()
    compressed.write_bytes(
        compressor.compress(
            _encode(
                {"type": "session_meta", "payload": {"id": "a", "cwd": str(project)}},
                _event("task_started"),
                {"type": "turn_context", "payload": {"model": "earlier-model"}},
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": "private instructions"}
                        ],
                    },
                },
                dict(
                    _item("UserMessage", "question"), timestamp="2025-01-01T00:00:00Z"
                ),
                _event("user_message", message="question"),
                _item("AgentMessage", "progress", phase="commentary"),
                _item("UserMessage", "clarification"),
            )
        )
        + compressor.compress(
            _encode(
                _item("Reasoning", "hidden"),
                _item("AgentMessage", "answer", phase="final_answer"),
                _event(
                    "task_complete",
                    last_agent_message="answer",
                    completed_at=1735689605,
                ),
                _event("task_started"),
                _item("UserMessage", "cancelled"),
                _event("turn_aborted"),
                _event("task_complete", last_agent_message="ignore"),
            )
        )
    )
    assert list(session.read()) == [
        Turn(
            "question\n\nclarification",
            "answer",
            1735689600,
            1735689605,
            "earlier-model",
        )
    ]


def test_codex_legacy_history_and_changed_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    folder = tmp_path / "sessions"
    folder.mkdir()
    path = folder / "old.jsonl"
    path.write_bytes(
        _encode(
            _event("user_message", message="one"),
            _event("agent_message", message="first"),
            _event("task_complete"),
            _event("user_message", message="two"),
            _event("task_complete", last_agent_message="discarded"),
            _event("thread_rolled_back", num_turns=1),
            _event("user_message", message="unanswered"),
        )
    )
    with closing(sqlite3.connect(tmp_path / "state_5.sqlite")) as db, db:
        db.execute("CREATE TABLE threads(id,cwd,rollout_path,title,updated_at)")
        db.execute(
            "INSERT INTO threads VALUES('old',?,?,'Title',123)",
            (str(tmp_path), str(path)),
        )

    (session,) = sessions(tmp_path)
    assert (session.title, session.updated, session.count) == ("Title", 123, None)
    assert list(session.read()) == [Turn("one", "first", 0, 0, None)]
    path.write_bytes(_encode({"type": "session_meta", "payload": {"id": "other"}}))
    with pytest.raises(ValueError):
        list(session.read())

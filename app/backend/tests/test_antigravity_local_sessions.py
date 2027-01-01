import json
import sqlite3
from contextlib import closing
from pathlib import Path

from harness_plugins.antigravity import sessions as ag
from harness_plugins.local_sessions import Turn


def _index(root, entries):
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
        db.execute(
            "CREATE TABLE conversation_summaries(conversation_id,title,last_modified_time,"
            "workspace_uris,non_top_level,step_count DEFAULT 57)"
        )
        db.executemany(
            "INSERT INTO conversation_summaries"
            "(conversation_id,title,last_modified_time,workspace_uris,non_top_level) "
            "VALUES (?,?,?,?,?)",
            entries,
        )
        db.execute("CREATE TABLE conversations_fts(conversation_id,archived)")
        db.execute("INSERT INTO conversations_fts VALUES ('archived',1)")


def _log(root, key, events, name="transcript_full.jsonl"):
    folder = root / "brain" / key / ".system_generated/logs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("\n".join(map(json.dumps, events)), "utf-8")


def test_antigravity_overlapping_indexes_and_visible_turns(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    desktop = tmp_path / ".gemini/antigravity"
    cli = tmp_path / ".gemini/antigravity-cli"
    project = tmp_path / "project space"
    project.mkdir()
    uris = json.dumps([project.as_uri()])
    _index(
        desktop,
        [
            ("same", "Newest", "2026-01-01 00:00:00+00:00", uris, 0),
            ("archived", "Archive", 3, uris, 0),
            ("child", "Child", 4, uris, 1),
            ("away", "Other", 5, json.dumps([tmp_path.as_uri()]), 0),
            ("multi", "Two", 6, json.dumps([project.as_uri(), tmp_path.as_uri()]), 0),
            (
                "remote",
                "Host",
                7,
                json.dumps(["file://remote" + project.as_posix()]),
                0,
            ),
            ("absent", "No log", 8, uris, 0),
            ("../escape", "Invalid", 9, uris, 0),
            ("bad", "Malformed", 10, "{", 0),
        ],
    )
    _index(cli, [("same", "Older", 1, uris, 0)])
    for key in ("archived", "child", "away", "multi", "remote", "../escape", "bad"):
        _log(desktop, key, [{}])
    user = {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE"}
    reply = {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE"}
    _log(
        cli,
        "same",
        [
            dict(
                user,
                content="<USER_REQUEST>Question</USER_REQUEST>"
                "<ADDITIONAL_METADATA>metadata</ADDITIONAL_METADATA>",
                created_at=11,
            ),
            dict(reply, content="Interim", tool_calls=[{}], thinking="thoughts"),
            {"type": "GENERIC", "content": "Tool output"},
            dict(
                reply,
                content="Answer",
                created_at=12,
                model="gemini",
                thinking="hidden",
            ),
            {"type": "SYSTEM_MESSAGE", "content": "background"},
            dict(reply, content="Automatic follow-up"),
            dict(user, content="Canceled"),
            dict(reply, status="CANCELED", content="Draft"),
            dict(user, content="Injected", source="MODEL"),
            dict(reply, content="Synthetic"),
            dict(user, content="Next", created_at=13),
            dict(reply, content="Second", created_at=14, model="claude"),
        ],
    )
    _log(desktop, "same", [{}], "transcript.jsonl")

    opened = []
    original = ag.json_lines

    def read(path):
        opened.append(path.name)
        return original(path)

    monkeypatch.setattr(ag, "json_lines", read)
    (item,) = ag.sessions(project)
    assert (item.title, item.updated, item.count) == ("Newest", 1767225600, None)
    assert not opened
    assert list(item.read()) == [
        Turn("Question", "Answer", 11, 12, "gemini"),
        Turn("Next", "Second", 13, 14, "claude"),
    ]
    assert opened == ["transcript_full.jsonl"]


def test_antigravity_short_transcript_omits_truncated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / ".gemini/antigravity-cli"
    _index(root, [("short", "Short", 1, json.dumps([tmp_path.as_uri()]), 0)])
    _log(
        root,
        "short",
        [
            {"type": "USER_INPUT", "content": "Prompt"},
            {
                "type": "PLANNER_RESPONSE",
                "content": "Part",
                "truncated_fields": ["content"],
            },
            {"type": "USER_INPUT", "content": "<USER_REQUEST>Unclosed"},
            {"type": "PLANNER_RESPONSE", "content": "Unmatched"},
            {"type": "USER_INPUT", "content": "Final"},
            {"type": "PLANNER_RESPONSE", "content": "Answer"},
        ],
        "transcript.jsonl",
    )
    (item,) = ag.sessions(tmp_path)
    assert list(item.read()) == [Turn("Final", "Answer", 0, 0, None)]

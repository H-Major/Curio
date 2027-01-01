import json

import zstandard

from harness_plugins.dsh import sessions as dsh
from harness_plugins.local_sessions import Turn


def _event(kind, time=0, **data):
    return {"type": kind, "time": time, "data": data}


def _question(text, source="user"):
    return _event(
        "user/message",
        1767225600000,
        role="user",
        source={"kind": source},
        content=[{"type": "text", "text": text}],
    )


def _answer(text, model=None):
    return _event(
        "assistant/message",
        message={
            "role": "assistant",
            "source": {"kind": "model", "model": model},
            "content": [
                {"type": "reasoning", "text": "private"},
                {"type": "text", "text": text},
                {"type": "tool-call", "text": "private"},
            ],
        },
    )


def _end(turn, reason="completed"):
    return _event("turn/end", 1767225605000, turn=turn, reason={"kind": reason})


def _write(home, key, directory, *events, **options):
    header = dict(
        type="session", id=key, cwd=str(directory), createdAt=1, version=4, **options
    )
    path = home / "sessions" / "bucket" / key / "session.v4.jsonl.zstd"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"".join(
            zstandard.compress(json.dumps(event).encode() + b"\n")
            for event in (header, *events)
        )
    )
    return path


def test_dsh_cli_history_and_projection(tmp_path, monkeypatch):
    monkeypatch.setenv("DSH_HOME", str(tmp_path))
    _write(
        tmp_path,
        "cli",
        tmp_path,
        _event("model/selection", model="default"),
        _event("turn/start", turn=1),
        _question("question"),
        _question("metadata", "runtime-context"),
        _question("system", "agent-instructions"),
        _answer("intermediate"),
        _event("tool/call"),
        _event("tool/result", output="private"),
        _answer("answer", "actual"),
        _end(1),
        _event("turn/start", turn=2),
        _question("discard"),
        _answer("partial"),
        _end(2, "error"),
        _event("turn/start", turn=3),
        _question("next"),
        _answer("second"),
        _end(3),
        _end(3),
        _event("turn/start", turn=4),
        _question("unfinished"),
        _answer("draft"),
    )
    cache = tmp_path / "storages/session_projcache/bucket/cli.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(
        json.dumps(
            {
                "record": {
                    "identity": {"cwd": str(tmp_path), "createdAt": 1},
                    "rows": {
                        "title": {"val": "CLI session"},
                        "modelSelection": {"val": {"lastUsed": {"model": "default"}}},
                    },
                }
            }
        )
    )
    read = []
    original = dsh.json_lines

    def lines(path):
        for event in original(path):
            read.append(event["type"])
            yield event

    monkeypatch.setattr(dsh, "json_lines", lines)
    (item,) = dsh.sessions(tmp_path)
    assert read == ["session"]
    assert (item.native_id, item.title, item.model) == ("cli", "CLI session", "default")
    assert list(item.read()) == [
        Turn("question", "answer", 1767225600, 1767225605, "actual"),
        Turn("next", "second", 1767225600, 1767225605, "default"),
    ]


def test_dsh_header_scope_and_recheck(tmp_path, monkeypatch):
    monkeypatch.setenv("DSH_HOME", str(tmp_path))
    _write(tmp_path, "nested", tmp_path, delegationDepth=1)
    _write(tmp_path, "archived", tmp_path, archived=True)
    _write(tmp_path, "other", tmp_path.parent)
    _write(tmp_path, "broken", tmp_path).write_bytes(b"corrupt")
    _write(tmp_path, "uncached", tmp_path)
    (item,) = dsh.sessions(tmp_path)
    assert item.native_id == "uncached"
    _write(
        tmp_path,
        "uncached",
        tmp_path.parent,
        _event("turn/start", turn=1),
        _question("outside"),
        _answer("outside"),
        _end(1),
    )
    assert list(item.read()) == []

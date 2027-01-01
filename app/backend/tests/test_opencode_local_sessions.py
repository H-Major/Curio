import json
import sqlite3
import sys
from contextlib import closing

import pytest

from harness_plugins.local_sessions import Turn
from harness_plugins.opencode.sessions import sessions


@pytest.fixture
def store(tmp_path, monkeypatch):
    database = tmp_path / "local opencode.db"
    monkeypatch.setenv("OPENCODE_DB", str(database))
    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE project(id TEXT PRIMARY KEY, time_archived INTEGER);
            INSERT INTO project VALUES ('archived', 1000);
            CREATE TABLE session_v2(id TEXT PRIMARY KEY, directory TEXT, title TEXT,
              project_id TEXT, model TEXT, parent_id TEXT, time_archived INTEGER,
              time_updated INTEGER, time_idle INTEGER, revert TEXT);
            CREATE TABLE session_message(id TEXT PRIMARY KEY, session_id TEXT,
              seq INTEGER, type TEXT, time_created INTEGER, data TEXT);
            CREATE TABLE session_part(message_id TEXT, session_id TEXT, ordinal INTEGER,
              type TEXT, data TEXT);
            CREATE TABLE session(id TEXT PRIMARY KEY,directory TEXT,title TEXT,time_updated INTEGER);
            CREATE TABLE message(id TEXT PRIMARY KEY,session_id TEXT,time_created INTEGER,data TEXT);
            CREATE TABLE part(id TEXT PRIMARY KEY,message_id TEXT,data TEXT);
        """)
        yield db


def test_v2_visible_turns(store, tmp_path):
    def message(num, kind, **data):
        store.execute(
            "INSERT INTO session_message VALUES(?, 'new', ?, ?, ?, ?)",
            (str(num), num, kind, num, json.dumps(data)),
        )

    def text(value, **attrs):
        return dict(type="text", text=value, **attrs)

    store.executemany(
        """INSERT INTO session_v2 VALUES (?, ?, '会话', ?, '{"id":"last"}', ?, ?,
          1700000000000, 1700000001000, NULL)""",
        [
            ("new", str(tmp_path), "active", None, None),
            ("child", str(tmp_path), "active", "new", None),
            ("hidden", str(tmp_path), "active", None, 1000),
            ("invisible", str(tmp_path), "archived", None, None),
            ("other", str(tmp_path / "child"), "active", None, None),
        ],
    )
    store.execute("INSERT INTO session VALUES('new', ?, '旧记录', 1)", (str(tmp_path),))
    message(1, "user", text="问题1")
    message(2, "assistant", finish="tool-calls", content=[text("进度")])
    message(3, "synthetic", text="上下文")
    message(
        4,
        "assistant",
        finish="stop",
        model={"id": "first"},
        content=[
            text("合成", synthetic=True),
            {"type": "reasoning", "text": "思考"},
            text("回答1"),
        ],
    )
    message(5, "idle", outcome="succeeded")
    message(6, "user", text="问题2")
    message(
        7,
        "assistant",
        content=[text("备用副本")],
        time={"completed": 8},
        model={"id": "last"},
    )
    store.executemany(
        "INSERT INTO session_part VALUES('7', 'new', ?, ?, ?)",
        [
            (i, part["type"], json.dumps(part))
            for i, part in (
                (2, text("段落2")),
                (1, text("段落1")),
                (0, {"type": "tool", "text": "工具"}),
            )
        ],
    )
    message(9, "user", text="失败的问题")
    message(10, "assistant", finish="error", content=[text("失败")])
    message(11, "user", text="还在生成")
    message(12, "assistant", content=[text("只有部分输出")])
    store.commit()

    [session] = sessions(tmp_path)
    assert (session.native_id, session.title, session.model, session.updated) == (
        "new",
        "会话",
        "last",
        1700000001,
    )
    assert list(session.read()) == [
        Turn("问题1", "回答1", 1, 4, "first"),
        Turn("问题2", "段落1\n\n段落2", 6, 8, "last"),
    ]
    store.execute(
        "UPDATE session_v2 SET directory=? WHERE id='new'", (str(tmp_path / "other"),)
    )
    store.commit()
    assert not list(session.read())
    assert not list(sessions(tmp_path))


@pytest.fixture
def legacy(store, tmp_path):
    store.execute("INSERT INTO session VALUES('old', ?, '旧会话', 5)", (str(tmp_path),))
    store.executemany(
        "INSERT INTO message VALUES(?, 'old', ?, ?)",
        [
            ("q", 1, '{"role":"user"}'),
            ("summary", 2, '{"role":"assistant","summary":true}'),
            ("orphan", 3, '{"role":"assistant","parentID":"another"}'),
            (
                "a",
                4,
                '{"role":"assistant","parentID":"q","modelID":"model-a","finish":"stop"}',
            ),
        ],
    )
    store.executemany(
        "INSERT INTO part VALUES(?,?,?)",
        [
            ("1", "q", '{"type":"text","text":"question"}'),
            ("2", "q", '{"type":"text","synthetic":true,"text":"synthetic"}'),
            ("3", "summary", '{"type":"text","text":"summary"}'),
            ("4", "orphan", '{"type":"text","text":"orphan"}'),
            ("5", "a", '{"type":"text","ignored":true,"text":"ignored"}'),
            ("6", "a", '{"type":"reasoning","text":"reasoning"}'),
            ("7", "a", '{"type":"text","text":"answer"}'),
        ],
    )
    store.commit()
    return tmp_path


def test_legacy_uses_text_parts_only(legacy):
    [session] = sessions(legacy)
    assert session.model is None
    assert list(session.read()) == [Turn("question", "answer", 1, 4, "model-a")]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux delegated worker")
async def test_import_worker_reads_only_selected_history(legacy, monkeypatch):
    from development import host, linux
    from harness_plugins.project_index import ProjectIndex

    # Simulate separate homes without sudo. Only the child sees the fixture DB.
    env = linux.environment()
    env.update(HOME=str(legacy), CODEX_HOME=str(legacy), DSH_HOME=str(legacy))
    monkeypatch.setattr(linux, "environment", lambda: env)
    monkeypatch.setenv("OPENCODE_DB", str(legacy / "empty.db"))
    monkeypatch.setenv("CURIO_DEVELOPMENT_USER", "delegate")
    monkeypatch.setattr(linux, "delegated_account", lambda: 123)
    monkeypatch.setattr(
        linux, "launcher", lambda: [sys.executable, "-I", linux.worker.__file__]
    )
    (legacy / "config.toml").write_text(f'[projects."{legacy}"]\ntrust_level="trusted"')
    monkeypatch.setenv("CODEX_HOME", str(legacy / "empty"))
    projects = ProjectIndex()
    projects.prefetch()
    assert str(legacy) in (await projects.read())["codex"]
    directory = await host.call("resolve", path=str(legacy))
    result = await host.delegated_import(directory=directory)
    assert result["turns"] == {}
    [row] = result["sessions"]
    result = await host.delegated_import(
        directory=directory, session_ids=[row["session_id"]]
    )
    [turn] = result["turns"][row["session_id"]]
    assert (turn["question"], turn["answer"]) == ("question", "answer")

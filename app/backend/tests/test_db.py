import pytest
from sqlalchemy.exc import IntegrityError

from db import Database, guard


async def test_integrity(tmp_path):
    with pytest.raises(RuntimeError):
        guard((3, 51, 2))
    guard()
    from account_client import account_library
    cfg = account_library(tmp_path)
    db = Database(cfg)

    def seed(d):
        assert d.value("pragma journal_mode") == "wal" and d.value(
            "pragma foreign_keys"
        )
        d.execute("insert into trees(id,title,created_at,updated_at,project_id,position) select 't','T','','',id,0 from projects")

        def node(i, parent=None):
            d.insert(
                "branches",
                id=i,
                tree_id="t",
                harness_id="codex",parent_id=parent,
                title=i,
                created_at="",
                updated_at="",
            )

        node("a")
        with pytest.raises(IntegrityError):
            node("other")
        with pytest.raises(IntegrityError):
            node("bad", "missing")
        node("b", "a")
        prev = None
        for i in range(6):
            v = str(i)
            d.execute(
                "insert into messages values (?,'a',?,?,'')",
                v,
                "assistant" if i % 2 else "user",
                prev,
            )
            d.insert(
                "message_versions", id=v, message_id=v, ordinal=1,
                body="x", normalized_text="x", created_at="",
            )
            prev = v
        d.execute("insert into anchors values('b','x','3',0,1,'x','','',1,'','selection',0)")
        assert d.protected("0") and d.protected("2") and not d.protected("4")
        d.execute("delete from branches where id='b'")
        assert not d.protected("0")

    await db.call(seed)
    await db.engine.dispose()

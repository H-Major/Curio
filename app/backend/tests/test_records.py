import pytest

from context import first, fit, normalize, rebuild, selection
from db import Database, Fault, Settings, migrate
from maintenance import Backups, export
from records import create, remove, summaries


def test_selection():
    raw = "# 🐱**中文**\r\n\r\n> [链接](url) $x$右\n```mermaid\nx\n```\n末"
    v = {"body": raw, "normalized_text": normalize(raw), "normalization_version": 1}
    assert v["normalized_text"] == "🐱中文\n链接 右\n末"
    a = {
        "normalization_version": 1,
        "start_offset": 1,
        "end_offset": 3,
        "exact_text": "中文",
    }
    selection(v, a)
    with pytest.raises(Fault):
        selection(v, dict(a, start_offset=4, end_offset=8, exact_text="链接 右"))
    assert rebuild(["x" * 50, "recent"], "", "q", 10) == "recent\n\nq"
    with pytest.raises(Fault):
        fit(first("", ("q", "a", "x"), "z"), 10)


async def test_backup(tmp_path):
    cfg = Settings(data=tmp_path)
    migrate(cfg.path)
    db = Database(cfg)
    backups = Backups(cfg)
    t = (await db.call(create, "T"))["tree"]["id"]
    data = await db.call(export, t)
    item = backups.create()
    await db.call(remove, "trees", t, 1)
    assert not await db.call(summaries)

    def fail(d):
        raise ValueError

    with pytest.raises(ValueError):
        await backups.restore(db, item["id"], fail)
    assert not await db.call(summaries)
    await backups.restore(db, item["id"], summaries)
    assert (await db.call(export, t))["branches"] == data["branches"]
    await db.engine.dispose()

from contextlib import nullcontext

import pytest

from context import first, fit, normalize, rebuild, selection
from db import Database, Fault
from maintenance import Backups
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
    assert rebuild(["recent"], "", "q", 10) == "recent\n\nq"
    with pytest.raises(Fault, match="INPUT_TOO_LONG"):
        rebuild(["x" * 50, "recent"], "", "q", 10)
    with pytest.raises(Fault):
        fit(first("", ("q", "a", "x"), "z"), 10)


async def test_backup(tmp_path):
    from account_client import account_library
    cfg = account_library(tmp_path)
    db = Database(cfg)
    backups = Backups(cfg, authorize=nullcontext)
    pid=await db.read(lambda d:d.value("select id from projects"))
    await db.call(create,pid,"T","codex")
    data=await db.read(summaries,pid)
    item = backups.create()
    await db.call(remove, "trees", data[0]["id"], 1)
    assert not await db.call(summaries,pid)

    def fail(d):
        raise ValueError

    with pytest.raises(Fault, match="INVALID_BACKUP"):
        await backups.restore(db, item["id"], fail)
    assert not await db.call(summaries,pid)
    await backups.restore(db, item["id"], lambda d:summaries(d,pid))
    assert await db.read(summaries,pid)==data
    await db.engine.dispose()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "| 名称 | 示例 |\n|---|---|\n| A | B |\n\n学习递归概念",
            "名称\n示例\nA\nB\n学习递归概念",
        ),
        (
            "# 🐱 **标题**\n\n1. [甲](url)\n2. ~~乙~~\n\nA &amp; B",
            "🐱 标题\n甲\n乙\nA & B",
        ),
        ("普通`$x$`和$x$末尾", "普通$x$和末尾"),
        ("前\n\n~~~js\nlet foo\n~~~\n\n后", "前\n后"),
        ("前\n\n    skip\n\n后", "前\n后"),
        ("前\n\n$$x$$\n\n后", "前\n后"),
        ("前![图](url)后", "前后"),
        (
            "[ L_{\\mathrm{sph}} =|c_\\mu-c_\\nu|2-r\\mu-r_\\nu ]，[ v(t_0)=2.13\\ \\mathrm{m/s} ]，因此满足约束。",
            "，，因此满足约束。",
        ),
        (
            "带公式 \\[ a + b = c \\] 与 \\(x_1\\) 以及 ``$y$`` 后文",
            "带公式  与  以及 $y$ 后文",
        ),
    ],
)
def test_rendered_text(raw, expected):
    assert normalize(raw) == expected
    if raw.startswith("前"):
        v = {"body": raw, "normalized_text": expected, "normalization_version": 1}
        with pytest.raises(Fault, match="INVALID_ANCHOR"):
            selection(
                v,
                {
                    "normalization_version": 1,
                    "start_offset": 0,
                    "end_offset": len(expected),
                    "exact_text": expected,
                },
            )


def test_selection_recomputes_stale_normalized_text_with_bracket_math():
    raw = "公式：[ L_{\\mathrm{sph}} = 1 ]，因此必须满足安全条件。"
    stale_v = {"body": raw, "normalized_text": raw, "normalization_version": 1}
    selection(
        stale_v,
        {
            "normalization_version": 1,
            "start_offset": 4,
            "end_offset": 14,
            "exact_text": "因此必须满足安全条件",
        },
    )

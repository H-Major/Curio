"""BC-01–12. Only use isolated, controllable providers and temporary databases."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_api import COMBO, Browser

import commands
import context
from context import BranchHistory, compress, first, pair, with_response_verbosity
from db import Fault, Settings
from maintenance import CURRENT_SCHEMA_VERSION


def cost(source, question="child", *, raw=(), summary=""):
    prompt = first(summary, source, question, raw=raw)
    return len(with_response_verbosity(prompt).encode())


def exported(ui, branch):
    (tree,) = ui.get(f"projects/{ui.pid}/export")["trees"]
    return next(b for b in tree["branches"] if b["id"] == branch)


def test_exact_budget_bypasses_summary_even_when_unavailable(tmp_path, monkeypatch):
    with Browser(tmp_path) as ui:
        ui.confirm()
        root = ui.root()
        q = "祖先🌱"
        a1 = ui.ask(root, q)
        a2 = ui.ask(root, "来源")
        answer = ui.agent.response
        source = ("来源", answer, "递归")
        raw = [pair(q, answer)]
        cfg = ui.app.state.jobs.cfg
        ui.http.patch("settings", json={"branch_summary": None}).raise_for_status()
        with monkeypatch.context() as m:
            m.setattr(commands, "summary_for", lambda _: pytest.fail("unused config"))
            cfg.budget = cost((q, answer, "递归"))
            assert ui.fork(a1, "child")["status"] == "completed"
            assert "历史摘要" not in ui.agent.calls[-1][-1]
            assert "历史原文" not in ui.agent.calls[-1][-1]
            cfg.budget = cost(source, raw=raw)
            child = ui.fork(a2, "child")
            text = ui.agent.calls[-1][-1]
            assert len(text.encode()) == cfg.budget
            assert "历史摘要" not in text and text.count(q) == 1
            assert exported(ui, child["branch_id"])["summary_turns"] == 0
        cfg.budget -= 1
        assert ui.child(a2, "child")["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        for budget in (cost(source), cost(source) - 1):
            cfg.budget = budget
            assert ui.child(a2, "child", 422)["code"] == "INPUT_TOO_LONG"
        assert not ui.agent.summaries
        assert ui.get("trees")[0]["branch_count"] == 3


@pytest.mark.parametrize("count,needed", [(1, 1), (2, 2), (3, 1), (3, 2), (10, 2)])
def test_prefix_includes_one_more_turn_but_never_the_source(count, needed):
    source = ("来源", "回答", "")
    turns = [pair(f"Q{i}", "中" * 50) for i in range(count)]
    # Compute the boundary independently with the actual prompt formatter.
    estimate = (sum(len(t.encode()) + 2 for t in turns[:needed]) + 3) // 4
    room = cost(source, summary="x" * estimate, raw=turns[needed:]) - cost(source)
    plan = BranchHistory(turns, room)
    assert plan.covered == min(needed + 1, count)
    suffix = turns[plan.covered :]
    limit = plan.summary_room(plan.covered)
    assert cost(source, summary="x" * limit, raw=suffix) == cost(source) + room
    assert BranchHistory(turns, cost(source, raw=turns) - cost(source)).covered == 0


async def test_expansion_preserves_one_deadline_and_disjoint_batches():
    turns = [str(i) * 98 for i in range(8)]
    plan = BranchHistory(turns, 760)
    assert plan.covered == 2
    calls, events = [], []

    async def summarize(text):
        calls.append(text)
        return "x" * 75

    summary = await compress(
        turns[: plan.covered],
        plan.summary_room(plan.covered),
        100,
        summarize,
        events.append,
        expand=plan.expand,
    )
    assert plan.covered == 4
    assert calls == turns[:4]
    assert len(summary.encode()) <= plan.summary_room(4)
    assert events[-1]["calls_used"] == 4
    progress = [e["progress"] for e in events]
    assert progress == sorted(progress)

    # Expansion and merging must not get fresh call counters.
    plan = BranchHistory(turns, 760)
    calls.clear()
    with pytest.raises(Fault, match="SUMMARY_CALL_LIMIT"):
        await compress(
            turns[: plan.covered],
            plan.summary_room(plan.covered),
            50,
            summarize,
            expand=plan.expand,
        )
    assert len(calls) == 12


async def test_expansion_stops_before_sending_anything_after_deadline(monkeypatch):
    turns = [str(i) * 98 for i in range(8)]
    plan = BranchHistory(turns, 760)
    calls = []
    monkeypatch.setattr(
        context, "time", SimpleNamespace(monotonic=lambda: len(calls) * 150)
    )

    async def summarize(text):
        calls.append(text)
        return "x" * 75

    with pytest.raises(Fault, match="SUMMARY_TIMEOUT"):
        await compress(
            turns[: plan.covered],
            plan.summary_room(plan.covered),
            100,
            summarize,
            expand=plan.expand,
        )
    assert calls == turns[:2]


async def test_content_changes_allowed_in_batches_and_merge_but_not_empty_results():
    outputs = iter(["延迟 5 ms", "省略", "旧值"])

    async def summarize(_):
        return next(outputs)

    assert await compress(["5 ms 改为 3 ms", "保持 40%"], 6, 20, summarize) == "旧值"

    async def empty(_):
        return " \n "

    with pytest.raises(Fault, match="SUMMARY_FAILED"):
        await compress(["abc"], 6, 20, empty)


def test_mixed_background_retry_restore_and_deeper_fork(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        early = "A1-延迟 5 ms 更正为 3 ms-" + "x" * 800
        ui.ask(a, early)
        a2 = ui.ask(a, "A2")
        ui.ask(a, "A3-excluded")
        b1 = ui.fork(a2, "B1")
        b2 = ui.ask(b1["branch_id"], "B2")
        ui.ask(b1["branch_id"], "B3-excluded")
        saved = []

        async def summarize(text, m, e):
            saved.append(text)
            return "early-summary"

        ui.agent.summarize = summarize
        ui.http.patch(
            "settings", json={"branch_summary": {"harness_id": "fake", "model": "fixed"}}
        ).raise_for_status()
        ui.agent.windows[COMBO["model"]] = 1000
        ui.agent.failure = "CODEX_UNREACHABLE"
        child = ui.fork(b2, "C1")
        c = child["branch_id"]
        text = ui.agent.calls[-1][-1]
        assert len(saved) == 1 and early in saved[0] and "A2" in saved[0]
        assert "B1" not in saved[0] and "B2" not in saved[0]
        assert "excluded" not in saved[0] + text
        assert early not in text and "A2" not in text
        assert "历史摘要\nearly-summary\n\n历史原文\n问题：B1" in text
        assert text.count("B2") == 1
        ui.agent.failure = None
        retry = ui.post(f"runs/{child['run_id']}/retry")
        c1 = ui.wait("runs/" + retry["run_id"])
        assert c1["status"] == "completed" and ui.agent.calls[-1][-1] == text
        assert len(saved) == 1
        snapshot = exported(ui, c)
        assert snapshot["summary_turns"] == 2 and snapshot["summary"] == "early-summary"
        backup = ui.post("backups", status=200)
        assert backup["schema_version"] == CURRENT_SCHEMA_VERSION
        ui.post(f"backups/{backup['id']}/restore", {"confirm": True}, 200)
        assert exported(ui, c) == snapshot

    with Browser(tmp_path) as ui:
        ui.ask(c, "C2-excluded")
        rebuilt = ui.agent.calls[-1][-1]
        assert "early-summary" in rebuilt and early not in rebuilt
        assert rebuilt.count("B1") == rebuilt.count("B2") == 1
        ui.fork(c1, "D1")
        prompt = ui.agent.calls[-1][-1]
        assert not ui.agent.summaries
        assert all(prompt.count(t) == 1 for t in (early, "A2", "B1", "B2", "C1"))
        assert "excluded" not in prompt and "early-summary" not in prompt


def test_0010_legacy_session_keeps_summary_only_new_forks_recover_originals(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        root = ui.root()
        ui.ask(root, "old-original")
        source = ui.ask(root, "old-source")
        b1 = ui.fork(source, "B1")
        b = b1["branch_id"]
    # A 0010 database has a saved summary but no indication of raw coverage.
    with closing(sqlite3.connect(Settings(data=tmp_path).path)) as conn, conn:
        conn.execute("alter table branches drop column summary_turns")
        conn.execute("update branches set summary='legacy-summary' where id=?", (b,))
        conn.execute("update alembic_version set version_num='0010'")
    with Browser(tmp_path) as ui:
        assert exported(ui, b)["summary_turns"] is None
        ui.ask(b, "later")
        prompt = ui.agent.calls[-1][-1]
        assert "legacy-summary" in prompt and "old-original" not in prompt
        ui.fork(b1, "new")
        prompt = ui.agent.calls[-1][-1]
        assert "legacy-summary" not in prompt and "later" not in prompt
        assert prompt.count("old-original") == prompt.count("old-source") == 1
        assert not ui.agent.summaries
        assert exported(ui, b)["summary"] == "legacy-summary"


def test_no_fallback_when_pinned_ancestor_is_invalid(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        first_answer = ui.ask(a, "early")
        b1 = ui.fork(ui.ask(a, "source"), "B1")
    # A pinned turn no longer qualifies as completed. Never send that text,
    # silently drop the turn or fall back to a stored summary.
    with closing(sqlite3.connect(Settings(data=tmp_path).path)) as conn, conn:
        conn.execute(
            "UPDATE runs SET cancelled_by_user=1 WHERE id=?", (first_answer["run_id"],)
        )
    with Browser(tmp_path) as ui:
        assert ui.child(b1, "child", 422)["code"] == "INVALID_ANCHOR"
        assert not ui.agent.summaries and not ui.agent.calls
        assert ui.get("trees")[0]["branch_count"] == 2

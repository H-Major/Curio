"""HB scenarios using separately instrumented providers, never real credentials."""

import asyncio
import time
from threading import Event

import pytest
from test_api import COMBO, Browser

from context import compress
from db import Fault, uid
from providers import FakeAgentProvider


def adapter(h):
    result = FakeAgentProvider()
    result.harness_id = h
    return result


def child_body(ui, r):
    return {
        "question": "child",
        "revision": ui.branch(r["branch_id"])["revision"],
        "anchor": {
            "message_version_id": r["answer_version_id"],
            "start_offset": 0,
            "end_offset": 2,
            "exact_text": "递归",
            "prefix": "",
            "suffix": " 🌱",
            "normalization_version": 1,
        },
    }


@pytest.mark.parametrize("kind", ["selection", "answer"])
def test_mixed_tree(tmp_path, kind):
    b, c = adapter("second"), adapter("codex")
    with Browser(tmp_path, (b, c)) as ui:
        ui.confirm()
        key = uid()
        root = ui.post("trees", {"title": "legacy"}, 201, key)["root_branch"]
        assert root["harness_id"] == "codex"
        assert (
            ui.post("trees", {"title": "legacy"}, 201, key)["root_branch"]["id"]
            == root["id"]
        )
        a = root["id"]
        ui.ask(a, "early")
        source = ui.ask(a, "source")
        ui.ask(a, "excluded")
        c.caps["connection_status"] = "disconnected"
        body = {**child_body(ui, source), **COMBO, "harness_id": "second"}
        if kind == "answer":
            body["anchor"] = {"kind": kind, "message_version_id": source["answer_version_id"]}
        accepted = ui.post(f"branches/{a}/children", body)
        branch = ui.wait("requests/" + accepted["request_id"])
        assert branch["status"] == "ready"
        rid = branch["run_id"]
        assert ui.wait("runs/" + rid)["harness_id"] == "second"
        assert not ui.agent.summaries and not b.summaries
        assert "early" in b.calls[-1][-1] and "历史原文" in b.calls[-1][-1]
        assert "excluded" not in b.calls[-1][-1] and "source" in b.calls[-1][-1]
        assert ("划词片段" in b.calls[-1][-1]) == (kind == "selection")
        assert ui.get("settings")["last_root_harness_id"] == "codex"
        child = branch["branch_id"]
        assert ui.branch(child)["harness_id"] == "second"
        assert (
            ui.post(
                f"branches/{child}/questions",
                {"question": "x", "tip_version_id": None, "harness_id": "codex"},
                422,
            )["code"]
            == "HARNESS_MISMATCH"
        )
        assert (
            ui.post(f"runs/{rid}/retry", {"harness_id": "fake"}, 422)["code"]
            == "HARNESS_MISMATCH"
        )
        assert (
            ui.post(
                f"messages/{source['question_message_id']}/regenerate",
                {
                    "answer_version_id": source["answer_version_id"],
                    "harness_id": "fake",
                },
                422,
            )["code"]
            == "HARNESS_MISMATCH"
        )
        assert len(b.calls) == 1
        ui.http.patch(
            f"branches/{child}/preferences",
            json={"model": "fixed", "effort": None, "preference_revision": 1},
        ).raise_for_status()
        assert ui.branch(a)["next_model"] == COMBO["model"]
        assert ui.branch(child)["next_model"] == "fixed"
    with Browser(tmp_path) as ui:
        assert ui.branch(child)["next_model"] == "fixed"
        assert ui.branch(child)["harness_id"] == "second"
        assert ui.submit(child, "offline", 422)["code"] == "HARNESS_UNAVAILABLE"


def test_independent_limits(tmp_path):
    b = adapter("second")
    with Browser(tmp_path, (b,)) as ui:
        ui.confirm()
        ui.app.state.jobs.limits["fake"] = asyncio.Semaphore(0)
        a = ui.post("trees", {"title": "A", "harness_id": "fake"}, 201)["root_branch"][
            "id"
        ]
        blocked = ui.submit(a, "waiting")
        other = ui.post("trees", {"title": "other", "harness_id": "second"}, 201)[
            "root_branch"
        ]["id"]
        ui.ask(other, "go")
        assert len(b.calls) == 1 and not ui.agent.calls
        assert ui.get("runs/" + blocked["run_id"])["status"] == "queued"
        ui.post("runs/" + blocked["run_id"] + "/cancel", {"displayed_seq": 0}, 200)


def test_cancel_and_hidden_summary(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        first = ui.ask(a, "first")
        ui.http.patch("settings", json={"branch_summary": None}).raise_for_status()
        ui.fork(first, "empty")
        r = ui.ask(a, "second")
        ui.app.state.jobs.cfg.budget = 400
        assert ui.child(r, "missing")["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        ui.http.patch(
            "settings",
            json={
                "hidden_models": ["fixed"],
                "branch_summary": {"harness_id": "fake", "model": "fixed"},
            },
        ).raise_for_status()
        ui.agent.summary_delay = 1
        rid = ui.post(f"branches/{a}/children", child_body(ui, r))["request_id"]
        for _ in range(100):
            snap = ui.get("requests/" + rid)
            if snap["compression"]:
                break
            time.sleep(0.005)
        assert ui.get("requests/" + rid)["compression"]["calls_used"] == 1
        assert (
            ui.post(f"requests/{rid}/cancel", {}, 200)["error"]["code"]
            == "SUMMARY_CANCELLED"
        )
        assert ui.get("trees")[0]["branch_count"] == 2


def test_branch_summary_effort_persists_and_is_used_for_every_batch(tmp_path):
    config = {"harness_id": "second", "model": COMBO["model"], "effort": "high"}
    with Browser(tmp_path, (adapter("second"),)) as ui:
        ui.confirm()
        ui.http.patch("settings", json={"branch_summary": config}).raise_for_status()
        for invalid in (dict(config, effort="unknown"), dict(config, model="fixed")):
            result = ui.http.patch("settings", json={"branch_summary": invalid})
            assert (
                result.status_code == 422
                and result.json()["code"] == "UNSUPPORTED_EFFORT"
            )

    service = adapter("second")
    used = []
    started, resume = Event(), Event()

    async def summarize(text, m, e):
        used.append((m, e))
        if len(used) == 1:
            started.set()
            assert await asyncio.to_thread(resume.wait, 5)
        return "short"

    service.summarize = summarize
    with Browser(tmp_path, (service,)) as ui:
        service.windows[config["model"]] = 1200
        assert ui.get("settings")["branch_summary"] == config
        root = ui.post("trees", {"title": "T", "harness_id": "fake"}, 201)[
            "root_branch"
        ]["id"]
        ui.ask(root, "early" * 410)
        source = ui.ask(root, "source")
        ui.agent.windows[COMBO["model"]] = 1200
        request = ui.post(
            f"branches/{root}/children",
            dict(child_body(ui, source), **COMBO, harness_id="fake"),
        )
        # Editing settings after submission must not redirect later batches.
        try:
            assert started.wait(5)
            ui.http.patch("settings", json={"branch_summary": None}).raise_for_status()
        finally:
            resume.set()
        child = ui.wait("requests/" + request["request_id"])
        assert child["status"] == "ready"
        ui.wait("runs/" + child["run_id"])
        assert len(used) > 1 and set(used) == {(config["model"], "high")}
        assert ui.agent.calls[-1][2] == COMBO["effort"]
        assert ui.child(source, "new")["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        ui.http.patch("settings", json={"branch_summary": config}).raise_for_status()
        used.clear()
        cap = next(m for m in service.caps["models"] if m["id"] == config["model"])
        cap["efforts"] = [{"value": "low", "label": "low"}]
        stale = ui.child(source, "stale", harness_id="fake")
        assert stale["error"]["code"] == "SUMMARY_UNAVAILABLE"
        assert not used


def test_branch_summary_without_effort_keeps_legacy_selection(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        root = ui.root()
        ui.ask(root, "early")
        source = ui.ask(root, "source")
        used = []

        async def summarize(text, m, e):
            used.append(e)
            return "short"

        ui.agent.summarize = summarize
        ui.app.state.jobs.cfg.budget = 400
        ui.fork(source, "legacy")
        cap = next(m for m in ui.agent.caps["models"] if m["id"] == COMBO["model"])
        cap["efforts"].append({"value": "default", "label": "default"})
        ui.fork(source, "native default")
        ui.http.patch(
            "settings",
            json={
                "branch_summary": {
                    "harness_id": "fake",
                    "model": "fixed",
                    "effort": None,
                }
            },
        ).raise_for_status()
        ui.fork(source, "fixed")
        assert used == ["low", "default", None]


def test_rebuild_uses_current_model(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        ui.ask(a, "延迟 5 ms 更正为 3 ms " + "long" * 500)
    with Browser(tmp_path) as ui:
        ui.agent.windows[COMBO["model"]] = 1200
        ui.http.patch("settings", json={"branch_summary": None}).raise_for_status()
        calls = []

        async def summarize(text, m, e):
            calls.append((m, e))
            return "short"

        ui.agent.summarize = summarize
        ui.ask(a, "rebuild")
        assert len(calls) > 1 and set(calls) == {(COMBO["model"], "low")}
        assert "short" in ui.agent.calls[-1][-1]
        ui.ask(a, "next")
        assert ui.agent.calls[-1][0] == ui.agent.calls[-2][0]


async def test_summary_budget():
    events = []

    async def shrink(text):
        return "值"

    assert await compress(["甲乙" * 12], 60, 6, shrink, events.append)
    assert events[-1]["calls_used"] == 12
    with pytest.raises(Fault, match="SUMMARY_CALL_LIMIT"):
        await compress(["甲乙" * 13], 60, 6, shrink)

    async def stall(text):
        await asyncio.sleep(1)

    with pytest.raises(Fault, match="SUMMARY_TIMEOUT"):
        await compress(["abc"], 10, 10, stall, timeout=0.001)
    with pytest.raises(Fault, match="SUMMARY_NO_PROGRESS"):
        await compress(["abc"], 1, 10, shrink)
    assert await compress(["a" * 40], 4, 20, shrink) == "值"


async def test_summary_does_not_compare_measurements_or_corrections():
    async def outdated(_):
        return "延迟为 5 ms"

    assert await compress(["延迟为 5 ms，后更正为 3 ms"], 120, 120, outdated) == "延迟为 5 ms"


def test_blank_session_harness_locks_on_first_accepted_question(tmp_path):
    other = adapter("second")
    body = {"title": "新建会话", "reuse_blank": True, "harness_id": "fake"}
    with Browser(tmp_path, (other,)) as ui:
        ui.confirm()
        root = ui.post("trees", body, 201)["root_branch"]["id"]
        assert ui.get("settings")["last_root_harness_id"] is None
        path = f"branches/{root}/preferences"
        ui.get(f"branches/{root}/usage")
        pref = {**COMBO, "harness_id": "second", "preference_revision": 1}
        assert (
            ui.http.patch(path, json=pref)
            .raise_for_status()
            .json()["preference_revision"]
            == 2
        )
        assert ui.http.patch(path, json=pref).status_code == 409
        assert ui.post("trees", body, 201)["root_branch"]["harness_id"] == "second"
        assert ui.get("settings")["last_root_harness_id"] is None
        stale = {"tip_version_id": None, "question": "stale", "harness_id": "fake"}
        assert (
            ui.post(f"branches/{root}/questions", stale, 422)["code"]
            == "HARNESS_MISMATCH"
        )
        assert ui.branch(root)["turns"] == []
        ui.app.state.jobs.limits["second"] = asyncio.Semaphore(0)
        run = ui.submit(root, "新建会话")
        assert ui.get("settings")["last_root_harness_id"] == "second"
        assert ui.get("runs/" + run["run_id"])["harness_id"] == "second"
        change = {**COMBO, "harness_id": "fake", "preference_revision": 2}
        assert ui.http.patch(path, json=change).json()["code"] == "HARNESS_MISMATCH"
        ui.post("runs/" + run["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
        assert ui.http.patch(path, json=change).json()["code"] == "HARNESS_MISMATCH"
        assert ui.post("trees", body, 201)["root_branch"]["id"] != root
        assert not ui.agent.calls and not other.calls

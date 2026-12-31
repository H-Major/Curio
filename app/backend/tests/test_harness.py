"""Account summary and cancellation with an instrumented provider."""

import asyncio
import time
from threading import Event

import pytest
from test_api import COMBO, Browser

from context import compress
from db import Fault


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


def test_cancel_and_hidden_summary(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        first = ui.ask(a, "first " * 60)
        ui.patch_settings({"branch_summary": None}).raise_for_status()
        ui.fork(first, "empty")
        r = ui.ask(a, "second")
        ui.app.state.jobs.cfg.budget = 400
        assert ui.child(r, "missing")["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        ui.patch_settings({
                "harness_preferences":{"fake":{"hidden_models":["fixed"]}},
                "branch_summary": {"harness_id": "fake", "model": "fixed","effort":None},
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
    config = {"harness_id": "fake", "model": COMBO["model"], "effort": "high"}
    with Browser(tmp_path) as ui:
        ui.confirm()
        ui.patch_settings({"branch_summary": config}).raise_for_status()
        for invalid in (dict(config, effort="unknown"), dict(config, model="fixed")):
            result = ui.patch_settings({"branch_summary": invalid})
            assert (
                result.status_code == 422
                and result.json()["code"] == "UNSUPPORTED_EFFORT"
            )

    used = []
    started, resume = Event(), Event()

    async def summarize(text, m, e, max_bytes):
        used.append((m, e))
        if len(used) == 1:
            started.set()
            assert await asyncio.to_thread(resume.wait, 5)
        return "short"

    with Browser(tmp_path) as ui:
        service = ui.agent
        service.summarize = summarize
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
            ui.patch_settings({"branch_summary": None}).raise_for_status()
        finally:
            resume.set()
        child = ui.wait("requests/" + request["request_id"])
        assert child["status"] == "ready"
        ui.wait("runs/" + child["run_id"])
        assert len(used) > 1 and set(used) == {(config["model"], "high")}
        assert ui.agent.calls[-1][2] == COMBO["effort"]
        assert ui.child(source, "new")["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        ui.patch_settings({"branch_summary": config}).raise_for_status()
        used.clear()
        cap = next(m for m in service.caps["models"] if m["id"] == config["model"])
        cap["efforts"] = [{"value": "low", "label": "low"}]
        stale = ui.child(source, "stale", harness_id="fake")
        assert stale["error"]["code"] == "SUMMARY_UNAVAILABLE"
        assert not used


def test_rebuild_uses_current_model(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        ui.ask(a, "延迟 5 ms 更正为 3 ms " + "long" * 500)
    with Browser(tmp_path) as ui:
        ui.agent.windows[COMBO["model"]] = 1200
        ui.patch_settings({"branch_summary": None}).raise_for_status()
        calls = []

        async def summarize(text, m, e, max_bytes):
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

    async def shrink(text, max_bytes):
        return "值"

    assert await compress(["甲乙" * 12], 60, 6, shrink, events.append)
    assert events[-1]["calls_used"] == 12
    with pytest.raises(Fault, match="SUMMARY_CALL_LIMIT"):
        await compress(["甲乙" * 13], 60, 6, shrink)

    async def stall(text, max_bytes):
        await asyncio.sleep(1)

    with pytest.raises(Fault, match="SUMMARY_TIMEOUT"):
        await compress(["abc"], 10, 10, stall, timeout=0.001)
    with pytest.raises(Fault, match="SUMMARY_NO_PROGRESS"):
        await compress(["abc"], 1, 10, shrink)
    assert await compress(["a" * 40], 4, 20, shrink) == "值"


async def test_summary_does_not_compare_measurements_or_corrections():
    async def outdated(_, max_bytes):
        return "延迟为 5 ms"

    assert await compress(["延迟为 5 ms，后更正为 3 ms"], 120, 120, outdated) == "延迟为 5 ms"

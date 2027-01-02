import time

import pytest
from sqlalchemy import event
from test_api import COMBO, Browser, subscribe

from db import uid
from preview import excerpt


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as browser:
        browser.confirm()
        browser.app.state.jobs.cfg.approval_timeout = 5
        yield browser


def preview(ui, b):
    return ui.get(f"branches/{b}/preview")


@pytest.mark.parametrize("limit", [160, 240, 320])
def test_excerpt(limit):
    exact = "🌱" * (limit - 2) + " 树"
    assert excerpt(" \n" + exact.replace(" ", "\t　\r\n") + "  ", limit) == {
        "text": exact,
        "truncated": False,
    }
    assert excerpt(exact + "木", limit) == {"text": exact, "truncated": True}


def test_root_and_normalized_preview(ui):
    b = ui.root()
    detail = ui.branch(b)
    empty = preview(ui, b)
    assert empty == {
        "branch_id": b,
        "tree_id": detail["tree_id"],
        "revision": 1,
        "source_quote": None,
        "first_turn": None,
        "latest_turn": None,
    }
    ui.agent.response = "**" + "🌱" * 320 + "**"
    ui.agent.delay = 0
    first = ui.ask(b, "**" + "树" * 159 + "🌱** 后")
    p = preview(ui, b)
    assert (
        p["first_turn"]
        == p["latest_turn"]
        == {
            "question_message_id": first["question_message_id"],
            "question": {"text": "树" * 159 + "🌱", "truncated": True},
            "answer": {"text": "🌱" * 320, "truncated": False},
            "visible_status": "completed",
            "run_id": first["run_id"],
            "seq": ui.get("runs/" + first["run_id"])["seq"],
        }
    )
    ui.agent.response = "A" + " " * 500 + "B" + "🌱" * 330
    ui.ask(b, "第二问")
    assert preview(ui, b)["latest_turn"]["answer"] == {
        "text": "A B" + "🌱" * 317,
        "truncated": True,
    }
    missing = ui.http.get(f"branches/{uid()}/preview")
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"


def test_child_rename_and_cascade(ui):
    root = ui.root()
    child = ui.fork(ui.ask(root, "父"), "子")
    b = child["branch_id"]
    grand = ui.fork(child, "孙")["branch_id"]
    p = preview(ui, b)
    assert p["source_quote"] == {"text": "递归", "truncated": False}
    assert p["first_turn"]["question"]["text"] == "子"
    path = f"branches/{b}"
    rev = p["revision"]
    renamed = (
        ui.http.patch(path, json={"title": "新标题", "revision": rev})
        .raise_for_status()
        .json()
    )
    assert renamed["revision"] == rev + 1
    nodes = ui.get("trees/" + p["tree_id"])["branches"]
    assert next(n for n in nodes if n["id"] == b)["title"] == "新标题"
    for response in (
        ui.http.patch(path, json={"title": "过期", "revision": rev}),
        ui.http.delete(path, headers={"If-Match": str(rev)}),
    ):
        assert (
            response.status_code == 409
            and response.json()["code"] == "REVISION_CONFLICT"
        )
    headers = {"If-Match": str(rev + 1)}
    assert ui.http.delete("branches/" + root, headers=headers).status_code == 403
    assert ui.http.delete(path, headers=headers).status_code == 204
    for deleted in (b, grand):
        assert ui.http.get(f"branches/{deleted}/preview").status_code == 404
    assert preview(ui, root)["revision"] == rev + 2


def test_live_regen_and_history(ui):
    b = ui.root()
    first = ui.ask(b, "A")
    ui.ask(b, "B")
    ui.ask(b, "C")
    original = preview(ui, b)
    ui.patch_settings({"approval_mode": "manual"}).raise_for_status()
    ui.agent.approval = True
    ui.agent.response = "新  答案"
    with ui.socket() as ws:
        subscribe(ws, b)
        run = ui.regen(first)["run_id"]
        while (msg := ws.receive_json())["type"] != "approval.requested":
            pass
        deadline = time.monotonic() + 2
        while not (snap := ui.get("runs/" + run))["text"]:
            assert time.monotonic() < deadline, "partial text did not reach a checkpoint"
            time.sleep(0.005)
        p = preview(ui, b)
        assert p["latest_turn"] == original["latest_turn"]
        assert p["first_turn"]["answer"]["text"] == "新 答"
        assert p["first_turn"]["seq"] == snap["seq"]
        assert p["first_turn"]["answer"]["text"] == " ".join(snap["text"].split())
        assert p["first_turn"]["run_id"] == run
        assert p["first_turn"]["visible_status"] == "running"
        node = ui.get("trees/" + p["tree_id"])["branches"][0]
        assert node["active_run"]["has_pending_approval"]
        assert node["last_visible_status"] == "running"
        ui.post(
            "approvals/" + msg["approval_id"] + "/reply",
            {"decision": "allow_once"},
            200,
        )
        ui.wait("runs/" + run)
    final = preview(ui, b)
    assert final["first_turn"] == final["latest_turn"]
    assert final["first_turn"]["answer"]["text"] == "新 答案"
    assert ui.get("versions/" + first["answer_version_id"])["is_historical"]
    assert preview(ui, b) == final
    ui.agent.approval = False
    ui.agent.failure = "CODEX_UNREACHABLE"
    ui.wait(
        "runs/"
        + ui.regen(
            first | {"answer_version_id": ui.branch(b)["current_tip_version_id"]}
        )["run_id"]
    )
    assert preview(ui, b) == final


@pytest.mark.parametrize(
    "failure,status", [("INTERRUPTED", "interrupted"), ("CODEX_UNREACHABLE", "failed")]
)
def test_partial_and_retry(ui, failure, status):
    b = ui.root()
    ui.agent.failure = failure
    run = ui.submit(b, "问题")["run_id"]
    snap = ui.wait("runs/" + run)
    turn = preview(ui, b)["latest_turn"]
    assert turn["visible_status"] == status and turn["answer"]["text"] == snap["text"]
    ui.agent.failure = None
    ui.patch_settings({"approval_mode": "manual"}).raise_for_status()
    ui.agent.approval = True
    with ui.socket() as ws:
        subscribe(ws, b)
        retry = ui.post("runs/" + run + "/retry")["run_id"]
        while ws.receive_json()["type"] != "approval.requested":
            pass
        assert preview(ui, b)["first_turn"]["run_id"] == retry
        ui.post("runs/" + retry + "/cancel", {"displayed_seq": 0}, 200)
        ui.wait("runs/" + retry)
    p = preview(ui, b)
    assert p["first_turn"] == p["latest_turn"]
    assert p["first_turn"]["visible_status"] == "cancelled"
    assert p["first_turn"]["answer"]["text"] == snap["text"]


def test_late_cancel_and_constant_queries(ui):
    b = ui.root()
    first = ui.ask(b, "Q")
    run = first["run_id"]
    ui.post(f"runs/{run}/cancel", {"displayed_seq": 0}, 200)
    cancelled = preview(ui, b)["first_turn"]
    assert cancelled["visible_status"] == "cancelled"
    assert cancelled["answer"]["text"] == ui.agent.response
    engine = ui.app.state.jobs.db.engine.sync_engine

    def count():
        statements = []

        def record(conn, cursor, statement, *args):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            preview(ui, b)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return len(statements)

    initial = count()
    ui.agent.delay = 0
    for i in range(12):
        ui.ask(b, str(i))
    assert count() == initial  # Query count must not grow with the number of turns.


def test_queued_and_cancel_without_output(ui, monkeypatch):
    monkeypatch.setattr(ui.site.state.gateway.tasks.pool("fake"), "capacity", 0)
    b = ui.root()
    run = ui.submit(b, "排队")["run_id"]
    p = preview(ui, b)
    assert p["first_turn"]["visible_status"] == "queued"
    assert p["first_turn"]["answer"] is None
    node = ui.get("trees/" + p["tree_id"])["branches"][0]
    assert node["active_run"]["run_id"] == run
    assert node["active_run"]["status"] == "queued"
    ui.post("runs/" + run + "/cancel", {"displayed_seq": 0}, 200)
    turn = preview(ui, b)["latest_turn"]
    assert turn["visible_status"] == "cancelled"
    assert turn["answer"] is None
    node = ui.get("trees/" + p["tree_id"])["branches"][0]
    assert node["active_run"] is None and node["last_visible_status"] == "cancelled"


def test_long_child_quote_keeps_original_anchor(ui):
    b = ui.root()
    quote = "🌱" * 239 + "树木"
    ui.agent.delay = 0
    ui.agent.response = quote
    first = ui.ask(b, "来源")
    request = ui.post(
        f"branches/{b}/children",
        {
            **COMBO,
            "question": "选中内容",
            "title": "子节点",
            "revision": 1,
            "anchor": {
                "message_version_id": first["answer_version_id"],
                "normalization_version": 1,
                "exact_text": quote,
                "start_offset": 0,
                "end_offset": len(quote),
                "prefix": "",
                "suffix": "",
            },
        },
    )
    child = ui.wait("requests/" + request["request_id"])
    ui.wait("runs/" + child["run_id"])
    branch = child["branch_id"]
    assert preview(ui, branch)["source_quote"] == {
        "text": quote[:240],
        "truncated": True,
    }
    assert ui.branch(branch)["source"]["anchor"]["exact_text"] == quote

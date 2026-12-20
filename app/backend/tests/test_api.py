import time

import catalog_client as catalog
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from workspace_client import build

from db import Settings, uid
from providers import FakeAgentProvider

ORIGIN = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000/api/v1/ws"
COMBO = {"model": "gpt-6-luna", "effort": "low"}


class Browser:
    def __init__(self, path, adapters=()):
        self.agent = FakeAgentProvider()
        self.agent.delay = 0.002
        self.app = build(
            Settings(
                data=path, provider="fake", approval_timeout=0.15, flush_interval=0.03
            ),
            self.agent, adapters=adapters,
        )
        self.http = TestClient(
            self.app, base_url=ORIGIN + "/api/v1", headers={"origin": ORIGIN}
        )

    def __enter__(self):
        self.http.__enter__()
        self.get("settings")
        self.pid=catalog.workspace(self.http)
        self.revisions={}
        return self

    def __exit__(self, *args):
        self.http.__exit__(*args)

    def get(self, url):
        if url=="trees":
            return self.get(f"trees?project_id={self.pid}")["trees"]
        return self.http.get(url).raise_for_status().json()

    def post(self, url, payload=None, status=202, key=None):
        headers={"Idempotency-Key": key or uid()}
        if url=="trees" and status!=403:
            rev=self.revisions.setdefault(headers["Idempotency-Key"],str(self.get("projects")["catalog_revision"]))
            headers["X-Catalog-Revision"]=rev
            payload=dict(project_id=self.pid,**(payload or {}))
        res = self.http.post(
            url, json=payload or {}, headers=headers
        )
        assert res.status_code == status, res.text
        if url.endswith("/restore") and res.is_success:
            self.pid=catalog.workspace(self.http)
        return res.json()

    def wait(self, url):
        for _ in range(300):
            data = self.get(url)
            if data["status"] not in ("queued", "running", "cancelling", "preparing"):
                return data
            time.sleep(0.005)
        raise AssertionError(url)

    def root(self):
        t = self.post("trees", {"title": "T"}, 201)["tree"]
        return t["root_branch_id"]

    def branch(self, b):
        return self.get("branches/" + b)

    def submit(self, b, q, code=202):
        return self.post(
            f"branches/{b}/questions",
            dict(
                **COMBO,
                question=q,
                tip_version_id=self.branch(b)["current_tip_version_id"],
            ),
            code,
        )

    def ask(self, b, q):
        r = self.submit(b, q)
        assert self.wait("runs/" + r["run_id"])["status"] == "completed"
        return r

    def child(self, r, q, code=202, title=None, *, harness_id=None):
        b = r["branch_id"]
        a = {
            "message_version_id": r["answer_version_id"],
            "start_offset": 0,
            "end_offset": 2,
            "exact_text": "递归",
            "prefix": "",
            "suffix": " 🌱",
            "normalization_version": 1,
        }
        data = dict(
            **COMBO,
            question=q,
            revision=self.branch(b)["revision"],
            title=q if title is None else title,
            anchor=a,
        )
        if harness_id is not None:
            data["harness_id"] = harness_id
        result = self.post(f"branches/{b}/children", data, code)
        if code != 202:
            return result
        return self.wait("requests/" + result["request_id"])

    def fork(self, r, q):
        result = self.child(r, q)
        assert result["status"] == "ready", result
        return self.wait("runs/" + result["run_id"])

    def regen(self, r, status=202, **combo):
        return self.post(
            "messages/" + r["question_message_id"] + "/regenerate",
            dict(answer_version_id=r["answer_version_id"], **combo),
            status,
        )

    def confirm(self):
        self.http.patch(
            "settings", json=dict(**COMBO, first_use_confirmed=True,branch_summary={"harness_id":"fake","model":COMBO["model"]})
        ).raise_for_status()


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as browser:
        browser.confirm()
        yield browser


def test_creation_checks_active_harness(ui):
    harness = ui.get("capabilities")["harness_id"]
    assert harness == "fake"
    rejected = ui.post("trees", {"title": "T", "harness_id": "codex"}, 422)
    assert rejected["code"] == "HARNESS_UNAVAILABLE"
    assert ui.get("trees") == []
    root = ui.post("trees", {"title": "T", "harness_id": harness}, 201)["root_branch"]
    answer = ui.ask(root["id"], "A")
    rejected = ui.child(answer, "B", 422, harness_id="codex")
    assert rejected["code"] == "HARNESS_UNAVAILABLE"
    assert ui.get("trees")[0]["branch_count"] == 1
    assert ui.child(answer, "B", harness_id=harness)["status"] == "ready"


def test_recursive_isolation_and_delete(ui):
    a = ui.root()
    a1, a2, a3 = [ui.ask(a, q) for q in ("A1", "A2", "A3")]
    first = ui.fork(a2, "B1")
    b = first["branch_id"]
    ui.fork(a2, "sibling")
    assert len(ui.get("versions/" + a2["answer_version_id"])["version"]["anchors"]) == 2
    b2 = ui.ask(b, "B2")
    ui.ask(b, "B3")
    c = ui.fork(b2, "C1")
    prompt = ui.agent.calls[-1][-1]
    assert not ui.agent.summaries and "历史摘要" not in prompt
    for text in ["A1", "A2", "B1", "B2"]:
        assert prompt.count(text) == 1
    for text in ["A3", "B3", "sibling"]:
        assert text not in prompt
    labels = ["历史原文", "A1", "A2", "B1", "来源问题", "B2", "来源回答", "划词片段", "本次提问", "C1"]
    assert [prompt.index(k) for k in labels] == sorted(prompt.index(k) for k in labels)
    ui.fork(c, "D1")
    ui.ask(a, "A4")
    a4_prompt = ui.agent.calls[-1][-1]
    assert (
        "A4" in a4_prompt
        and "A1" not in a4_prompt
        and "来源问题" not in a4_prompt
        and ui.agent.calls[-1][0] == ui.agent.calls[0][0]
    )
    assert (
        ui.regen(a1, 409)["code"]
        == ui.regen(a2, 409)["code"]
        == "HAS_DESCENDANT_ANCHOR"
    )
    assert ui.wait("runs/" + ui.regen(a3)["run_id"])["status"] == "completed"
    assert ui.branch(b)["source"]["parent_branch_id"] == a
    ui.agent.delay = 0.2
    ui.submit(c["branch_id"], "C2")
    rev = ui.branch(b)["revision"]
    assert (
        ui.http.delete("branches/" + b, headers={"If-Match": str(rev)}).status_code
        == 204
    )
    assert ui.http.get("branches/" + c["branch_id"]).status_code == 404
    assert len(ui.get("versions/" + a2["answer_version_id"])["version"]["anchors"]) == 1
    assert (
        ui.http.delete("branches/" + a, headers={"If-Match": str(rev + 1)}).status_code
        == 403
    )


def test_versions_backup_and_restore(ui):
    a = ui.root()
    a1, a2, a3 = [ui.ask(a, q) for q in ("Q1", "Q2", "Q3")]
    b = ui.fork(a1, "child")["branch_id"]
    newer = ui.wait("runs/" + ui.regen(a2, model="fixed", effort=None)["run_id"])
    assert newer["model"] == "fixed" and ui.get("settings")["model"] == COMBO["model"]
    assert len(ui.branch(a)["turns"]) == 2
    for r in (a2, a3):
        assert ui.get("versions/" + r["answer_version_id"])["is_historical"]
        assert (
            ui.child(r, "x", 409)["code"]
            == ui.regen(r, 409)["code"]
            == "HISTORICAL_VERSION_READ_ONLY"
        )
    assert (
        ui.get("versions/" + a2["answer_version_id"])["subsequent_turns"][0][
            "question_text"
        ]
        == "Q3"
    )
    assert (
        ui.post(
            f"branches/{a}/questions",
            dict(**COMBO, question="q", tip_version_id=a3["answer_version_id"]),
            409,
        )["code"]
        == "HISTORICAL_VERSION_READ_ONLY"
    )
    ui.ask(a, "Q4")
    assert "Q3" not in ui.agent.calls[-2][-1]
    ui.root()
    t = ui.branch(a)["tree_id"]
    data = ui.get(f"projects/{ui.pid}/export")["trees"][1]
    assert len(data["branches"]) == 2 and "provider_session_id" not in str(data)
    backup = ui.post("backups", status=200)["id"]
    assert ui.get("backups")[0]["compatible"]
    op=catalog.delete(ui.http,t)
    url = "backups/" + backup + "/restore"
    ui.post(url, {"confirm": False}, 422)
    assert len(ui.get("trees")) == 1
    assert ui.post(url,{"confirm":True},409)["code"]=="PENDING_DELETIONS"
    catalog.undo(ui.http,op)
    assert ui.post(url, {"confirm": True}, 200)["tree_count"] == 2
    assert ui.get(f"projects/{ui.pid}/export")["trees"][1]["branches"] == data["branches"]
    assert ui.get("versions/" + a3["answer_version_id"])["is_historical"]
    assert ui.branch(b)["source"]["anchor"]["exact_text"] == "递归"
    ui.ask(b, "after")
    assert "Q1" in ui.agent.calls[-1][-1] and "Q2" not in ui.agent.calls[-1][-1]


@pytest.mark.parametrize(
    "reason", ["SEARCH_UNAVAILABLE", "CODEX_UNREACHABLE", "INTERRUPTED"]
)
def test_residual_retry(ui, reason):
    a = ui.root()
    r = ui.ask(a, "A")
    ui.agent.failure = reason
    fail = ui.fork(r, "first")
    assert fail["text"] and fail["error"]["code"] == reason
    assert ui.child(fail, "bad", 422)["code"] == "INVALID_ANCHOR"
    ui.agent.failure = None
    retry = ui.post("runs/" + fail["run_id"] + "/retry")
    assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
    turns = ui.branch(fail["branch_id"])["turns"]
    assert len(turns) == 1 and len(turns[0]["answer_versions"]) == 2
    assert ui.agent.calls[-1][-1] == ui.agent.calls[-2][-1]


def test_limits_and_summary_failure(ui):
    a = ui.root()
    ui.ask(a, "A1")
    a2 = ui.ask(a, "A2")
    ui.agent.summary_failure = True
    ui.app.state.jobs.cfg.budget = 400
    assert ui.child(a2, "x")["error"]["code"] == "SUMMARY_FAILED"
    assert ui.child(a2, "a" * 200000, 422)["code"] == "INPUT_TOO_LONG"
    assert ui.submit(a, "a" * 200001, 422)["code"] == "INPUT_TOO_LONG"
    assert ui.get("trees")[0]["branch_count"] == 1
    assert ui.branch(a)["turns"][0]["can_regenerate"]


def subscribe(ws, b):
    ws.send_json({"type": "subscribe", "branch_ids": [b]})
    assert ws.receive_json() == {"type": "subscribed", "branch_ids": [b]}


def test_websocket_snapshot_and_quota(ui):
    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.05
    with ui.http.websocket_connect(WS) as ws:
        subscribe(ws, a)
        i = ui.submit(a, "Q")["run_id"]
        while (event := ws.receive_json())["type"] != "run.delta":
            pass
        assert ui.get("runs/" + i)["text"].startswith(event["delta"])
    with ui.http.websocket_connect(WS) as ws:
        subscribe(ws, a)
        snap = ui.get("runs/" + i)
        seq, text = snap["seq"], snap["text"]
        while snap["status"] == "running":
            event = ws.receive_json()
            if "run_id" not in event or event["seq"] <= seq:
                continue
            assert event["seq"] == seq + 1
            seq += 1
            if event["type"] == "run.status":
                break
            text += event["delta"]
        assert text == ui.agent.response == ui.get("runs/" + i)["text"]
    x, y = [ui.get(f"branches/{branch}/usage") for branch in (a, b)]
    assert (
        x["quota"] == y["quota"]
        and x["context"]["remaining_percent"] == 68
        and y["context"]["remaining_percent"] is None
    )


@pytest.mark.parametrize("decision", ["allow_once", "deny", "disconnect", "timeout"])
def test_approval(ui, decision):
    a = ui.root()
    ui.agent.approval = True
    with ui.http.websocket_connect(WS) as ws:
        subscribe(ws, a)
        i = ui.submit(a, "Q")["run_id"]
        while (event := ws.receive_json())["type"] != "approval.requested":
            pass
        path = "approvals/" + event["approval_id"] + "/reply"
        if decision in ["allow_once", "deny"]:
            ui.post(path, {"decision": decision}, 200)
        if decision != "disconnect":
            ui.wait("runs/" + i)
    result = ui.wait("runs/" + i)
    assert (result["status"] == "completed") == (decision == "allow_once")
    ui.post(path, {"decision": "allow_once"}, 403)


def test_guard_settings_restart(tmp_path):
    with Browser(tmp_path) as ui:
        a = ui.root()
        assert ui.submit(a, "Q", 503)["code"] == "MODEL_UNAVAILABLE"
        ui.confirm()
        assert (
            ui.http.patch("settings", json={"effort": "persistent"}).status_code == 422
        )
        assert (
            ui.http.patch("settings", json={"search_enabled": False}).status_code == 200
        )
        assert ui.post("connection/check", status=200)["auth_status"] == "authenticated"
        assert ui.http.get("settings", headers={"host": "bad"}).status_code == 403
        assert (
            ui.http.get("settings", headers={"origin": "https://bad"}).status_code
            == 403
        )
        with (
            pytest.raises(WebSocketDisconnect),
            ui.http.websocket_connect(WS, headers={"origin": "https://bad"}),
        ):
            pass
        ui.agent.delay = 0.12
        i = ui.submit(a, "Q")["run_id"]
        time.sleep(0.2)
        ui.http.cookies.clear()
        ui.post("trees", {"title": "no"}, 403)
    with Browser(tmp_path) as ui:
        assert not ui.get("settings")["search_enabled"]
        r = ui.get("runs/" + i)
        assert r["status"] == "interrupted" and r["text"]
        assert not ui.agent.calls
        assert ui.child(r, "X", 422)["code"] == "INVALID_ANCHOR"
        retry = ui.post(f"runs/{i}/retry")
        assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
        (turn,) = ui.branch(a)["turns"]
        assert turn["question_message_id"] == r["message_id"]
        old, new = turn["answer_versions"]
        assert old["status"] == "interrupted" and old["raw_text"] == r["text"]
        assert new["id"] == turn["active_answer_version_id"] == retry["answer_version_id"]
        assert ui.post(f"runs/{i}/retry", status=409)["code"] == "HISTORICAL_VERSION_READ_ONLY"


@pytest.mark.parametrize("kind", ["selection", "answer"])
def test_stale_preparation_and_conflicting_regeneration(ui, kind):
    a = ui.root()
    a1 = ui.ask(a, "one")
    a2 = ui.ask(a, "two")
    ui.agent.summary_delay = 0.35
    ui.app.state.jobs.cfg.budget = 400
    anchor = {
        "message_version_id": a2["answer_version_id"],
        "start_offset": 0,
        "end_offset": 2,
        "exact_text": "递归",
        "prefix": "",
        "suffix": "",
        "normalization_version": 1,
    }
    if kind == "answer":
        anchor = {"kind": "answer", "message_version_id": a2["answer_version_id"]}
    body = dict(**COMBO, anchor=anchor, question="q", revision=1, title="b")
    key = uid()
    req = ui.post(f"branches/{a}/children", body, key=key)
    assert ui.post(f"branches/{a}/children", body, key=key) == req
    ui.wait("runs/" + ui.regen(a1)["run_id"])
    result = ui.wait("requests/" + req["request_id"])
    assert result["error"]["code"] == "HISTORICAL_VERSION_READ_ONLY"
    assert ui.post(f"branches/{a}/children", body, 409)["code"] == "HISTORICAL_VERSION_READ_ONLY"
    draft = {"kind": "child", "anchor": anchor}
    assert ui.post(f"branches/{a}/drafts", draft, 409)["code"] == "HISTORICAL_VERSION_READ_ONLY"
    assert ui.get("trees")[0]["branch_count"] == 1
    assert len(ui.agent.sessions) == 1
    newest = ui.ask(a, "new")
    ui.agent.delay = 0.08
    regen = ui.regen(newest)
    assert ui.child(newest, "conflict", 409)["code"] == "BRANCH_BUSY"
    ui.post("runs/" + regen["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + regen["run_id"])
    assert ui.branch(a)["current_tip_version_id"] == newest["answer_version_id"]


def test_rebuild_usage_and_session_loss(ui):
    a = ui.root()
    r = ui.ask(a, "allowed")
    ui.ask(a, "forbidden")
    b = ui.fork(r, "first")["branch_id"]
    ui.ask(b, "second")
    ui.agent.context_full_once = True
    ui.ask(b, "third")
    before, after = ui.agent.calls[-2:]
    assert (
        before[0] != after[0]
        and "third" in before[-1]
        and "second" not in before[-1]
        and "来源问题" not in before[-1]
    )
    for text in ["递归", "first", "allowed", "second", "third"]:
        assert text in after[-1]
    assert "forbidden" not in after[-1]
    ui.agent.sessions.pop(after[0])
    ui.ask(b, "fourth")
    assert "third" in ui.agent.calls[-1][-1]
    assert ui.get(f"branches/{b}/usage")["generation"] == 3


def test_revision_and_recalculation(ui):
    a = ui.root()
    t = ui.branch(a)["tree_id"]
    with ui.http.websocket_connect(WS) as ws:
        assert (
            ui.http.patch("trees/" + t, json={"title": "new", "revision": 1},headers={"Idempotency-Key":uid()}).json()["tree"][
                "revision"
            ]
            == 2
        )
        assert ws.receive_json()["type"] == "catalog.changed"
        assert ws.receive_json()["type"] == "tree.changed"
    assert (
        ui.http.patch("branches/" + a, json={"title": "A", "revision": 1}).status_code
        == 409
    )
    assert (
        ui.http.patch("branches/" + a, json={"title": "A", "revision": 2}).status_code
        == 200
    )
    r = ui.ask(a, "q")
    b = ui.fork(r, "child")["branch_id"]
    assert not ui.branch(a)["turns"][0]["can_regenerate"]
    assert ui.http.delete("branches/" + b, headers={"If-Match": "4"}).status_code == 204
    assert ui.branch(a)["turns"][0]["can_regenerate"]
    assert ui.get("trees/" + t)["revision"] == 5


def test_invalid_backup_and_online_writes(ui, tmp_path):
    a = ui.root()
    ui.agent.delay = 0.06
    i = ui.submit(a, "Q")["run_id"]
    saved = ui.post("backups", status=200)
    route = "backups/" + saved["id"] + "/restore"
    ui.post(route, {"confirm": True}, 409)
    assert ui.wait("runs/" + i)["status"] == "completed"
    ui.post(route, {"confirm": True}, 200)
    assert ui.get("runs/" + i)["status"] == "interrupted"
    (tmp_path / "backups" / saved["id"] / "learning.sqlite3").write_bytes(b"broken")
    ui.post(route, {"confirm": True}, 422)
    assert ui.branch(a)["turns"][0]["question_text"] == "Q"


def test_model_validation_and_freeze(ui):
    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.04
    ids = [ui.submit(branch, "q")["run_id"] for branch in (a, b)]
    assert all(ui.get("runs/" + i)["status"] == "running" for i in ids)
    assert (
        ui.http.patch("settings", json={"model": "fixed", "effort": None}).status_code
        == 200
    )
    for i in ids:
        snap = ui.wait("runs/" + i)
        assert snap["effort"] == "low" and snap["model"] == "gpt-6-luna"
    assert (
        ui.post(
            f"branches/{b}/questions",
            {
                "model": "fixed",
                "effort": "low",
                "question": "Q",
                "tip_version_id": None,
            },
            422,
        )["code"]
        == "UNSUPPORTED_EFFORT"
    )
    r = ui.ask(a, "next")
    assert (
        ui.regen(r, 422, model="fixed", effort="high")["code"] == "UNSUPPORTED_EFFORT"
    )
    ui.agent.matrix.pop("gpt-6-luna")
    ui.post("connection/check", status=200)
    assert ui.submit(a, "q", 503)["code"] == "MODEL_UNAVAILABLE"


def test_late_cancel_regen(ui):
    a = ui.root()
    r = ui.ask(a, "Q")
    old = ui.ask(a, "Q2")
    new = ui.wait("runs/" + ui.regen(r)["run_id"])
    route = "runs/" + new["run_id"] + "/cancel"
    assert (
        ui.post(route, {"displayed_seq": new["seq"]}, 200)["visible_status"]
        == "completed"
    )
    late = ui.post(route, {"displayed_seq": new["seq"] - 1}, 200)
    assert late["visible_status"] == "cancelled"
    assert ui.post(route, {"displayed_seq": 0}, 200) == late
    assert ui.branch(a)["current_tip_version_id"] == old["answer_version_id"]
    assert ui.child(late, "x", 422)["code"] == "INVALID_ANCHOR"


@pytest.mark.parametrize("mode", ["question", "regenerate", "retry"])
def test_stream_matches_displayed_bubble(ui, mode):
    original = {}
    b = ui.root()
    before = None
    if mode == "regenerate":
        original = ui.ask(b, "Q")
        before = original["answer_version_id"]
    elif mode == "retry":
        ui.agent.failure = "CODEX_UNREACHABLE"
        original = ui.submit(b, "Q")
        ui.wait("runs/" + original["run_id"])
        ui.agent.failure = None
    ui.agent.delay = 0.08
    with ui.http.websocket_connect(WS) as ws:
        subscribe(ws, b)
        if mode == "question":
            accepted = ui.submit(b, "Q")
        elif mode == "regenerate":
            accepted = ui.regen(original)
        else:
            accepted = ui.post("runs/" + original["run_id"] + "/retry")
        url = "runs/" + accepted["run_id"]
        text = ""
        while len(text) < 8:
            event = ws.receive_json()
            if event["type"] != "run.delta":
                continue
            text += event["delta"]
            detail = ui.branch(b)
            turn = detail["turns"][0]
            assert detail["current_tip_version_id"] == before
            for snapshot in [detail["active_run"], ui.get(url)]:
                assert snapshot["status"] == "running"
                assert snapshot["message_id"] == turn["question_message_id"]
                assert snapshot["answer_version_id"] == turn["active_answer_version_id"]
                assert snapshot["text"].startswith(text)
                assert snapshot["text"] != ui.agent.response
        final = ui.wait(url)
        assert final["message_id"] == ui.branch(b)["turns"][0]["question_message_id"]
        assert final["text"] == ui.agent.response


def test_table_anchor_after_upgrade_and_restore(tmp_path):
    import sqlite3
    from contextlib import closing

    from maintenance import Backups

    raw = "| 名称 | 示例 |\n|---|---|\n| A | B |\n\n学习递归概念"
    with Browser(tmp_path) as ui:
        ui.confirm()
        ui.agent.response = raw
        b = ui.root()
        v = ui.ask(b, "表格")["answer_version_id"]

    # Simulate 0001 storing Markdown table separators in the derived text.
    cfg = Settings(data=tmp_path)
    with closing(sqlite3.connect(cfg.path)) as conn, conn:
        ddl = conn.execute(
            "select sql from sqlite_master where name='immutable_message_versions'"
        ).fetchone()[0]
        conn.execute("drop trigger immutable_message_versions")
        conn.execute(
            "update message_versions set normalized_text=? where id=?", (raw, v)
        )
        conn.execute(ddl)
        for trigger in ("tree_owner_update","tree_owner_insert"):
            conn.execute(f"drop trigger {trigger}")
        for index in ("tree_position","tree_list"):
            conn.execute(f"drop index {index}")
        for column in ("state","position","project_id"):
            conn.execute(f"alter table trees drop column {column}")
        for table in ("tree_legacy_titles","projects","catalog_commands","catalog_operations","catalog_state"):
            conn.execute(f"drop table {table}")
        for tbl in (
            "question_focus",
            "question_attachments",
            "draft_focus",
            "attachments",
            "draft_uploads",
            "drafts",
            "attachment_blobs",
        ):
            conn.execute(f"drop table if exists {tbl}")
        conn.execute("alter table sessions drop column last_remaining_percent")
        conn.execute("alter table branches drop column summary_turns")
        conn.execute("update alembic_version set version_num='0001'")
    backup = Backups(cfg).create()

    with Browser(tmp_path) as ui:
        for restore in [False, True]:
            if restore:
                ui.post("backups/" + backup["id"] + "/restore", {"confirm": True}, 200)
            item = ui.get("versions/" + v)["version"]
            assert item["raw_text"] == raw
            assert item["normalized_text"] == "名称\n示例\nA\nB\n学习递归概念"
            anchor = {
                "message_version_id": v,
                "start_offset": 12,
                "end_offset": 14,
                "exact_text": "递归",
                "prefix": "名称\n示例\nA\nB\n学习",
                "suffix": "概念",
                "normalization_version": 1,
            }
            body = dict(
                **COMBO,
                revision=1,
                title="递归",
                question="什么是递归？",
                anchor=anchor,
            )
            url = f"branches/{b}/children"
            assert (
                ui.post(url, dict(body, anchor=dict(anchor, start_offset=11)), 422)[
                    "code"
                ]
                == "INVALID_ANCHOR"
            )
            req = ui.post(url, body)
            result = ui.wait("requests/" + req["request_id"])
            assert result["status"] == "ready"
            ui.wait("runs/" + result["run_id"])
            source = ui.branch(result["branch_id"])["source"]["anchor"]
            assert all(source[k] == value for k, value in anchor.items())
    with (
        closing(sqlite3.connect(cfg.path)) as conn,
        pytest.raises(sqlite3.IntegrityError),
    ):
        conn.execute("update message_versions set body='changed' where id=?", (v,))


def test_hidden_models_persist_and_protect_both_defaults(tmp_path):
    with Browser(tmp_path) as ui:
        assert ui.get("settings")["hidden_models"] == []
        blocked = ui.http.patch("settings", json={"hidden_models": [COMBO["model"]]})
        assert blocked.status_code == 422
        assert blocked.json()["code"] == "MODEL_VISIBILITY_CONFLICT"
        ui.confirm()
        ui.http.patch("settings", json={"auxiliary_model": "fixed"}).raise_for_status()
        before = ui.get("settings")
        for model in ("fixed", COMBO["model"]):
            blocked = ui.http.patch(
                "settings", json={"hidden_models": [model], "search_enabled": False}
            )
            assert blocked.status_code == 422
            assert ui.get("settings") == before
        ui.http.patch("settings", json={"auxiliary_model": None}).raise_for_status()
        hidden = {"hidden_models": ["fixed", "fixed"]}
        saved = ui.http.patch("settings", json=hidden).raise_for_status().json()
        assert saved["hidden_models"] == ["fixed"]
        for patch in ({"model": "fixed", "effort": None}, {"auxiliary_model": "fixed"}):
            assert ui.http.patch("settings", json=patch).status_code == 422

    with Browser(tmp_path) as ui:
        assert ui.get("settings") == saved
        assert "fixed" in [m["id"] for m in ui.get("capabilities")["models"]]
        ui.http.patch("settings", json={"hidden_models": []}).raise_for_status()
        ui.http.patch("settings", json={"model": "fixed", "effort": None}).raise_for_status()
        ui.http.patch("settings", json={"hidden_models": [COMBO["model"]]}).raise_for_status()


def test_auxiliary_model_preference(tmp_path):
    with Browser(tmp_path) as ui:
        initial = ui.get("settings")
        assert initial["auxiliary_model"] is None
        combo = {"auxiliary_model": COMBO["model"], "auxiliary_effort": "low"}
        saved = initial | combo
        assert ui.http.patch("settings", json=combo).json() == saved
        bad = ui.http.patch(
            "settings", json={"auxiliary_model": "missing", "search_enabled": False}
        )
        assert bad.status_code == 503 and bad.json()["code"] == "MODEL_UNAVAILABLE"
        bad = ui.http.patch("settings", json={"auxiliary_effort": "invalid"})
        assert bad.status_code == 422 and bad.json()["code"] == "UNSUPPORTED_EFFORT"
    with Browser(tmp_path) as ui:
        assert ui.get("settings") == saved
        fixed = {"auxiliary_model": "fixed", "auxiliary_effort": None}
        assert ui.http.patch("settings", json=fixed).json() == initial | fixed
        clear = {"auxiliary_model": None, "auxiliary_effort": None}
        assert ui.http.patch("settings", json=clear).json() == initial
        assert (
            ui.http.patch("settings", json={"auxiliary_effort": "low"}).status_code
            == 422
        )


def test_background_titles(ui):
    ui.http.patch(
        "settings", json={"auxiliary_model": "fixed", "auxiliary_effort": None}
    ).raise_for_status()
    root = ui.root()
    first = ui.ask(root, "树的遍历方式")
    assert ui.branch(root)["title"] == "T"
    result = ui.child(first, "递归终止条件", title="")
    child = result["branch_id"]
    for _ in range(100):
        if ui.branch(child)["title"] == "递归终止条件":
            break
        time.sleep(0.01)
    assert ui.branch(child)["title"] == "递归终止条件"
    assert (
        ui.get("versions/" + first["answer_version_id"])["version"]["anchors"][0][
            "child_branch_title"
        ]
        == "递归终止条件"
    )


def test_manual_title_wins_while_answer_finishes(ui, monkeypatch):
    import asyncio

    async def slow(*args):
        await asyncio.sleep(0.4)
        return "迟到标题"

    monkeypatch.setattr(ui.agent, "private_prompt", slow)
    root = ui.root()
    first = ui.ask(root, "根问题")
    ui.http.patch(
        "settings", json={"auxiliary_model": "fixed", "auxiliary_effort": None}
    ).raise_for_status()
    result = ui.child(first, "子问题", title="")
    child = result["branch_id"]
    assert ui.wait("runs/" + result["run_id"])["status"] == "completed"
    data = ui.branch(child)
    assert data["title"] == "递归…"
    ui.http.patch(
        "branches/" + child, json={"title": "手动标题", "revision": data["revision"]}
    ).raise_for_status()
    time.sleep(0.45)
    assert ui.branch(child)["title"] == "手动标题"


def test_context_reading_after_restart(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        branch = ui.root()
        ui.ask(branch, "Q")
        url = f"branches/{branch}/usage"
        assert ui.get(url)["context"]["remaining_percent"] == 68
    with Browser(tmp_path) as ui:
        context = ui.get(url)["context"]
        assert context["remaining_percent"] is None
        assert context["last_remaining_percent"] == 68
        assert (
            ui.get(f"branches/{ui.root()}/usage")["context"]["last_remaining_percent"]
            is None
        )


def test_response_verbosity_setting_and_prompt_injection(ui):
    initial = ui.get("settings")
    assert initial["response_verbosity"] == "balanced"
    assert ui.http.patch("settings", json={"response_verbosity": "invalid"}).status_code == 422

    b = ui.root()
    ui.ask(b, "问题均衡")
    assert "均衡" in ui.agent.calls[-1][-1]
    assert "问题均衡" in ui.agent.calls[-1][-1]

    patched = ui.http.patch("settings", json={"response_verbosity": "concise"})
    assert patched.status_code == 200
    assert patched.json()["response_verbosity"] == "concise"

    ui.ask(b, "问题简洁")
    assert "简洁" in ui.agent.calls[-1][-1]
    assert "问题简洁" in ui.agent.calls[-1][-1]
    # Reuses same session while updating per-turn verbosity directive
    assert ui.agent.calls[-1][0] == ui.agent.calls[-2][0]

    ui.http.patch("settings", json={"response_verbosity": "detailed"}).raise_for_status()
    ui.ask(b, "问题详尽")
    assert "详尽" in ui.agent.calls[-1][-1]
    # Persisted user question text remains clean without injected directive
    turns = ui.branch(b)["turns"]
    assert [t["question_text"] for t in turns] == ["问题均衡", "问题简洁", "问题详尽"]


def test_per_request_response_verbosity_overrides(ui):
    # Global default stays balanced
    assert ui.get("settings")["response_verbosity"] == "balanced"
    b = ui.root()

    # 1. Question-level override to concise
    q1 = ui.post(
        f"branches/{b}/questions",
        {
            **COMBO,
            "question": "输入框指定简洁",
            "tip_version_id": None,
            "response_verbosity": "concise",
        },
    )
    ui.wait(f"runs/{q1['run_id']}")
    assert "简洁" in ui.agent.calls[-1][-1]
    assert ui.get("settings")["response_verbosity"] == "balanced"

    # 2. Child branch creation override to detailed
    branch_data = ui.branch(b)
    turn0 = branch_data["turns"][0]
    ver0 = turn0["answer_versions"][0]
    req_child = ui.post(
        f"branches/{b}/children",
        {
            **COMBO,
            "revision": ui.get("trees")[0]["revision"],
            "title": "子分支详尽",
            "question": "新分支指定详尽",
            "response_verbosity": "detailed",
            "anchor": {
                "message_version_id": ver0["id"],
                "start_offset": 0,
                "end_offset": 1,
                "exact_text": ver0["normalized_text"][:1],
                "prefix": "",
                "suffix": "",
                "normalization_version": 1,
            },
        },
    )
    ready = ui.wait(f"requests/{req_child['request_id']}")
    assert ready["status"] == "ready"
    ui.wait(f"runs/{ready['run_id']}")
    assert "详尽" in ui.agent.calls[-1][-1]

    # 3. Regenerate override on child branch turn to concise (without mutating global balanced)
    child_id = ready["branch_id"]
    child_turn0 = ui.branch(child_id)["turns"][0]
    regen = ui.post(
        f"messages/{child_turn0['question_message_id']}/regenerate",
        {
            **COMBO,
            "answer_version_id": child_turn0["active_answer_version_id"],
            "response_verbosity": "concise",
        },
    )
    ui.wait(f"runs/{regen['run_id']}")
    assert "简洁" in ui.agent.calls[-1][-1]
    assert ui.get("settings")["response_verbosity"] == "balanced"


def test_rich_selection_upgrade_and_child_drafts(tmp_path):
    import sqlite3
    from contextlib import closing

    cfg = Settings(data=tmp_path)
    raw = "前🌱$x^2$后\n\n```ts\nlet a = 1;\nfoo()\n```\n\n```mermaid\ngraph TD\nA-->B\n```\n\n末"
    expected = "前🌱后\n末\nx^2\nlet a = 1;\nfoo()\ngraph TD\nA-->B"
    with Browser(tmp_path) as ui:
        ui.confirm()
        ui.agent.response = raw
        b = ui.root()
        v = ui.ask(b, "演示")["answer_version_id"]
        assert ui.get("versions/" + v)["version"]["normalized_text"] == expected

        def anchor(start, quote):
            return {
                "message_version_id": v,
                "normalization_version": 1,
                "start_offset": start,
                "end_offset": start + len(quote),
                "exact_text": quote,
                "prefix": "",
                "suffix": "",
            }

        def create_child(ui, a):
            response = ui.post(
                f"branches/{b}/children",
                dict(
                    **COMBO,
                    question="解释",
                    title="解释",
                    revision=ui.branch(b)["revision"],
                    anchor=a,
                ),
            )
            req = ui.wait("requests/" + response["request_id"])
            assert req["status"] == "ready"
            ui.wait("runs/" + req["run_id"])
            return req["branch_id"]

        old = create_child(ui, anchor(4, "末"))

    with closing(sqlite3.connect(cfg.path)) as conn, conn:
        ddl = conn.execute(
            "select sql from sqlite_master where name='immutable_message_versions'"
        ).fetchone()[0]
        conn.execute("drop trigger immutable_message_versions")
        conn.execute(
            "update message_versions set normalized_text=? where id=?",
            ("前🌱后\n末", v),
        )
        conn.execute(ddl)
        for trigger in ("tree_owner_update","tree_owner_insert"):
            conn.execute(f"drop trigger {trigger}")
        for index in ("tree_position","tree_list"):
            conn.execute(f"drop index {index}")
        for column in ("state","position","project_id"):
            conn.execute(f"alter table trees drop column {column}")
        for table in ("tree_legacy_titles","projects","catalog_commands","catalog_operations","catalog_state"):
            conn.execute(f"drop table {table}")
        conn.execute("alter table branches drop column summary_turns")
        conn.execute("update alembic_version set version_num='0005'")

    with Browser(tmp_path) as ui:
        assert ui.branch(old)["source"]["anchor"]["start_offset"] == 4
        assert ui.get("versions/" + v)["version"]["normalized_text"] == expected
        for bad in (anchor(1, "🌱后"), anchor(6, "x^2\nlet"), anchor(6, "foo()")):
            res = ui.http.post(
                f"branches/{b}/drafts", json={"kind": "child", "anchor": bad}
            )
            assert res.status_code == 422 and res.json()["code"] == "INVALID_ANCHOR"
        for quote in ("x^2", "1;\nfoo()", "A-->B"):
            a = anchor(expected.index(quote), quote)
            draft = ui.http.post(
                f"branches/{b}/drafts", json={"kind": "child", "anchor": a}
            )
            assert draft.raise_for_status().json()["anchor"]["exact_text"] == quote
            child = create_child(ui, a)
            assert ui.branch(child)["source"]["anchor"]["exact_text"] == quote


def test_lan_access_toggle_and_persisted_gating(tmp_path):
    from ipaddress import IPv4Address

    from fastapi.testclient import TestClient
    from workspace_client import build

    local_origin = "http://127.0.0.1:5173"
    lan_origin = "http://192.168.1.10:5173"
    ws_url = "ws://127.0.0.1:5173/api/v1/ws"

    def make_app():
        return build(Settings(data=tmp_path, lan_addresses=[IPv4Address("192.168.1.10")]))

    with TestClient(make_app(), base_url=local_origin, headers={"origin": local_origin}) as local_client:
        caps = local_client.get("/api/v1/capabilities").raise_for_status().json()
        assert caps["lan_urls"] == [lan_origin]
        assert local_client.get("/api/v1/settings").raise_for_status().json()["lan_access_enabled"] is True

        # Fresh LAN client (separate cookie jar, no with-block so lifespan stays alive)
        lan_client = TestClient(local_client.app, base_url=local_origin)
        lan_headers = {"origin": lan_origin, "x-curio-remote": "1"}
        lan_get_headers = {"x-curio-remote": "1"}
        assert lan_client.get("/api/v1/settings", headers=lan_get_headers).status_code == 200
        # Remote clients cannot toggle lan_access_enabled
        assert (
            lan_client.patch(
                "/api/v1/settings",
                json={"lan_access_enabled": False},
                headers=lan_headers,
            ).status_code
            == 403
        )
        assert (
            lan_client.patch(
                "/api/v1/settings",
                json={"lan_access_enabled": False},
                headers={"origin": local_origin, "x-curio-remote": "1"},
            ).status_code
            == 403
        )
        # Non-host settings remain editable from LAN while enabled
        assert (
            lan_client.patch(
                "/api/v1/settings",
                json={"response_verbosity": "concise"},
                headers=lan_headers,
            ).status_code
            == 200
        )

        # Open a remote WebSocket, then disable LAN access locally and verify immediate disconnect
        with lan_client.websocket_connect(
            ws_url,
            headers={"origin": lan_origin, "x-curio-remote": "1"},
        ) as remote_ws:
            remote_ws.send_json({"type": "subscribe", "branch_ids": []})
            assert remote_ws.receive_json()["type"] == "subscribed"

            disabled = local_client.patch(
                "/api/v1/settings", json={"lan_access_enabled": False}
            )
            assert disabled.status_code == 200
            assert disabled.json()["lan_access_enabled"] is False

            with pytest.raises(WebSocketDisconnect):
                remote_ws.receive_json()

        # Remote GET (even without Origin) and Origin-bearing requests are rejected
        assert lan_client.get("/api/v1/settings", headers=lan_get_headers).status_code == 403
        assert lan_client.get("/api/v1/trees", headers=lan_get_headers).status_code == 403
        assert (
            lan_client.patch(
                "/api/v1/settings",
                json={"response_verbosity": "balanced"},
                headers=lan_headers,
            ).status_code
            == 403
        )
        with pytest.raises(WebSocketDisconnect), lan_client.websocket_connect(
            ws_url, headers={"origin": lan_origin, "x-curio-remote": "1"}
        ):
            pass
        # Fresh unauthenticated LAN client cannot bootstrap either
        fresh_lan = TestClient(local_client.app, base_url=local_origin)
        assert fresh_lan.get("/api/v1/settings", headers=lan_get_headers).status_code == 403
        # Local client remains unaffected
        assert local_client.get("/api/v1/settings").status_code == 200

    # Restart app and verify persisted lan_access_enabled=False blocks LAN immediately
    with TestClient(make_app(), base_url=local_origin, headers={"origin": local_origin}) as restarted:
        assert restarted.get("/api/v1/settings").raise_for_status().json()["lan_access_enabled"] is False
        assert restarted.get("/api/v1/settings", headers={"x-curio-remote": "1"}).status_code == 403
        with pytest.raises(WebSocketDisconnect), restarted.websocket_connect(
            ws_url, headers={"origin": lan_origin, "x-curio-remote": "1"}
        ):
            pass

        # Re-enable locally and verify LAN works again immediately
        enabled = restarted.patch("/api/v1/settings", json={"lan_access_enabled": True})
        assert enabled.status_code == 200
        assert enabled.json()["lan_access_enabled"] is True
        assert restarted.get("/api/v1/settings", headers={"x-curio-remote": "1"}).status_code == 200
        with restarted.websocket_connect(
            ws_url, headers={"origin": lan_origin, "x-curio-remote": "1"}
        ) as remote_ws:
            remote_ws.send_json({"type": "subscribe", "branch_ids": []})
            assert remote_ws.receive_json()["type"] == "subscribed"


def test_custom_backend_and_frontend_ports(tmp_path):
    from ipaddress import IPv4Address

    from fastapi.testclient import TestClient
    from workspace_client import build

    frontend_origin = "http://127.0.0.1:5299"
    lan_origin = "http://192.168.1.10:5299"
    app = build(
        Settings(
            data=tmp_path,
            port=8123,
            frontend_port=5299,
            lan_addresses=[IPv4Address("192.168.1.10")],
        )
    )
    with TestClient(app, base_url=frontend_origin, headers={"origin": frontend_origin}) as client:
        caps = client.get("/api/v1/capabilities").raise_for_status().json()
        assert caps["lan_urls"] == [lan_origin]
        assert client.get("/api/v1/settings").status_code == 200
        assert (
            client.get(
                "/api/v1/settings",
                headers={"origin": "http://127.0.0.1:5173"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/settings",
                headers={"origin": lan_origin, "x-curio-remote": "1"},
            ).status_code
            == 200
        )
        with client.websocket_connect(
            "ws://127.0.0.1:5299/api/v1/ws", headers={"origin": frontend_origin}
        ) as ws:
            ws.send_json({"type": "subscribe", "branch_ids": []})
            assert ws.receive_json()["type"] == "subscribed"

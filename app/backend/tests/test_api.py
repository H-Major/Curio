import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api import build
from db import Settings, uid
from providers import FakeAgentProvider

ORIGIN = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000/api/v1/ws"
COMBO = {"model": "gpt-6-luna", "effort": "low"}


class Browser:
    def __init__(self, path):
        self.agent = FakeAgentProvider()
        self.agent.delay = 0.002
        self.app = build(
            Settings(
                data=path, provider="fake", approval_timeout=0.15, flush_interval=0.03
            ),
            self.agent,
        )
        self.http = TestClient(
            self.app, base_url=ORIGIN + "/api/v1", headers={"origin": ORIGIN}
        )

    def __enter__(self):
        self.http.__enter__()
        self.get("settings")
        return self

    def __exit__(self, *args):
        self.http.__exit__(*args)

    def get(self, url):
        return self.http.get(url).raise_for_status().json()

    def post(self, url, payload=None, status=202, key=None):
        res = self.http.post(
            url, json=payload or {}, headers={"Idempotency-Key": key or uid()}
        )
        assert res.status_code == status, res.text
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

    def child(self, r, q, code=202):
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
            **COMBO, question=q, revision=self.branch(b)["revision"], title=q, anchor=a
        )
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
            "settings", json=dict(**COMBO, first_use_confirmed=True)
        ).raise_for_status()


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as browser:
        browser.confirm()
        yield browser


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
    for text in ["A1", "A2", "B1"]:
        assert text in ui.agent.summaries[-1]
    for text in ["B2", "A3", "B3", "sibling"]:
        assert text not in ui.agent.summaries[-1]
    for text in ["A3", "B3", "sibling"]:
        assert text not in prompt
    labels = ["历史摘要", "来源问题", "B2", "来源回答", "划词片段", "本次提问", "C1"]
    assert [prompt.index(k) for k in labels] == sorted(prompt.index(k) for k in labels)
    ui.fork(c, "D1")
    ui.ask(a, "A4")
    assert (
        ui.agent.calls[-1][-1] == "A4" and ui.agent.calls[-1][0] == ui.agent.calls[0][0]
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
    data = ui.get(f"trees/{t}/export")
    assert len(data["branches"]) == 2 and "provider_session_id" not in str(data)
    backup = ui.post("backups", status=200)["id"]
    assert ui.get("backups")[0]["compatible"]
    assert ui.http.delete("trees/" + t, headers={"If-Match": "2"}).status_code == 204
    url = "backups/" + backup + "/restore"
    ui.post(url, {"confirm": False}, 422)
    assert len(ui.get("trees")) == 1
    assert ui.post(url, {"confirm": True}, 200)["tree_count"] == 2
    assert ui.get(f"trees/{t}/export")["branches"] == data["branches"]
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


def test_stale_preparation_and_conflicting_regeneration(ui):
    a = ui.root()
    a1 = ui.ask(a, "one")
    a2 = ui.ask(a, "two")
    ui.agent.summary_delay = 0.35
    anchor = {
        "message_version_id": a2["answer_version_id"],
        "start_offset": 0,
        "end_offset": 2,
        "exact_text": "递归",
        "prefix": "",
        "suffix": "",
        "normalization_version": 1,
    }
    body = dict(**COMBO, anchor=anchor, question="q", revision=1, title="b")
    key = uid()
    req = ui.post(f"branches/{a}/children", body, key=key)
    assert ui.post(f"branches/{a}/children", body, key=key) == req
    ui.wait("runs/" + ui.regen(a1)["run_id"])
    result = ui.wait("requests/" + req["request_id"])
    assert result["error"]["code"] == "HISTORICAL_VERSION_READ_ONLY"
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
    assert before[0] != after[0] and before[-1] == "third"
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
            ui.http.patch("trees/" + t, json={"title": "new", "revision": 1}).json()[
                "revision"
            ]
            == 2
        )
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
    (tmp_path / "backups" / (saved["id"] + ".sqlite3")).write_bytes(b"broken")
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

import asyncio
import time
from contextlib import contextmanager
from threading import Event

import catalog_client as catalog
import pytest
from account_client import API, LOCAL, application, browser, initialize, login

from db import Settings, uid

ORIGIN = LOCAL
WS = "wss://localhost:8000/api/v1/ws"
COMBO = {"model": "gpt-6-luna", "effort": "low"}


TEST_PASSWORD = "test-only-password-1"


@contextmanager
def pause_child_preparation(ui, monkeypatch):
    jobs = ui.app.state.jobs
    prepare = jobs.prepare
    entered, release = Event(), Event()

    async def wait_to_prepare(*args, **kwargs):
        entered.set()
        assert await asyncio.to_thread(release.wait, 5), "child preparation did not resume"
        return await prepare(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(jobs, "prepare", wait_to_prepare)
        try:
            yield entered
        finally:
            release.set()


class Browser:
    def __init__(self, path, **options):
        self.site = application(
            path,
            settings=Settings(
                data=path / "state",
                provider="fake",
                approval_timeout=0.15,
                flush_interval=0.03,
                **options,
            ),
        )
        self.http = browser(self.site)

    def __enter__(self):
        self.http.__enter__()
        try:
            pwd = TEST_PASSWORD
            view = (
                initialize(self.http, pwd)
                if self.site.state.identity.registration_needed
                else login(self.http, "admin@example.org", pwd)
            )
            self.http.base_url = LOCAL + API + "/"
            self.http.headers.update(
                {
                    "origin": LOCAL,
                    "x-harness-contract": "2",
                    "x-session-id": view["session"]["id"],
                    "x-csrf-token": view["csrf_token"],
                }
            )
            self.pid = catalog.workspace(self.http)
            self.handle = self.site.state.workspaces.registry.slots[
                view["user"]["id"]
            ].future.result()
            self.cfg = self.handle.cfg
            self.agent.delay = 0.002
            self.revisions = {}
            return self
        except BaseException:
            self.http.__exit__(None, None, None)
            raise

    @property
    def app(self):
        return self.handle.app

    @property
    def agent(self):
        return self.app.state.jobs.providers["fake"]

    @contextmanager
    def socket(self):
        with self.http.websocket_connect(WS) as ws:
            h = self.http.headers
            ws.send_json(
                {
                    "type": "auth",
                    "session_id": h["x-session-id"],
                    "csrf_token": h["x-csrf-token"],
                    "library_id": h["x-library-id"],
                }
            )
            assert ws.receive_json()["type"] == "auth.ok"
            yield ws

    def __exit__(self, *args):
        self.http.__exit__(*args)

    def get(self, url):
        if url == "trees":
            return self.get(f"trees?project_id={self.pid}")["trees"]
        return self.http.get(url).raise_for_status().json()

    def post(self, url, payload=None, status=202, key=None):
        headers = {"Idempotency-Key": key or uid()}
        if url == "trees" and status != 403:
            rev = self.revisions.setdefault(
                headers["Idempotency-Key"],
                str(self.get("projects")["catalog_revision"]),
            )
            headers["X-Catalog-Revision"] = rev
            payload = {"project_id": self.pid, "harness_id": "fake", **(payload or {})}
        if url.endswith("/questions"):
            payload = {"harness_id": "fake", **(payload or {})}
        res = self.http.post(url, json=payload or {}, headers=headers)
        assert res.status_code == status, res.text
        if url.endswith("/restore") and res.is_success:
            self.http.headers.pop("x-library-id", None)
            self.pid = catalog.workspace(self.http)
            self.handle = self.site.state.workspaces.registry.slots[
                self.cfg.owner_id
            ].future.result()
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

    def patch_settings(self, data):
        revision = self.get("settings")["settings_revision"]
        return self.http.patch(
            "settings", json=data, headers={"if-match": f'"{revision}"'}
        )

    def confirm(self):
        selected = {"harness_id": "fake", **COMBO}
        self.patch_settings(
            {"confirm_selection": selected, "branch_summary": selected}
        ).raise_for_status()


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as browser:
        browser.confirm()
        yield browser


def test_command_receipt_races_and_scope(ui):
    a, other = ui.root(), ui.root()
    path = f"branches/{a}/receipt"
    question = dict(**COMBO, question="A", tip_version_id=None)
    query = {"operation": "questions"}
    close = {**query, "close_if_missing": True}
    key = uid()
    assert ui.post(path, query, 200, key) == {"status": "missing"}
    # Closing wins, including when its own response was dropped.
    for body in (close, close, query):
        assert ui.post(path, body, 200, key) == {"status": "closed"}
    assert ui.post(f"branches/{a}/questions", question, 409, key)["code"] == "OPERATION_CLOSED"
    assert not ui.branch(a)["turns"]

    # Admission wins. A replay, lookup or late close all return the same run.
    key = uid()
    first = ui.post(f"branches/{a}/questions", question, key=key)
    assert ui.post(f"branches/{a}/questions", question, key=key) == first
    for body in (query, close):
        assert ui.post(path, body, 200, key) == {"status": "accepted", "receipt": first}
    assert ui.post(f"branches/{other}/receipt", close, 409, key)["code"] == "KEY_CONFLICT"
    assert ui.post(path, {"operation": "retry"}, 409, key)["code"] == "KEY_CONFLICT"
    assert ui.wait("runs/" + first["run_id"])["status"] == "completed"
    assert len(ui.branch(a)["turns"]) == 1

    key = uid()
    rerun = ui.post(
        "messages/" + first["question_message_id"] + "/regenerate",
        {"answer_version_id": first["answer_version_id"]}, key=key,
    )
    assert ui.post(path, {"operation": "regenerate"}, 200, key)["receipt"] == rerun
    ui.wait("runs/" + rerun["run_id"])
    key = uid()
    child = ui.post(
        f"branches/{a}/children",
        dict(**COMBO, question="B", revision=ui.branch(a)["revision"],
             anchor={"kind": "answer", "message_version_id": rerun["answer_version_id"]}),
        key=key,
    )
    assert ui.wait("requests/" + child["request_id"])["status"] == "ready"
    assert ui.post(path, {"operation": "children"}, 200, key)["receipt"] == child


def test_creation_checks_active_harness(ui):
    harness = ui.get("capabilities")["harnesses"][0]["harness_id"]
    assert harness == "fake"
    rejected = ui.post("trees", {"title": "T", "harness_id": "codex"}, 503)
    assert rejected["code"] == "HARNESS_UNAVAILABLE"
    assert ui.get("trees") == []
    root = ui.post("trees", {"title": "T", "harness_id": harness}, 201)["root_branch"]
    answer = ui.ask(root["id"], "A")
    rejected = ui.child(answer, "B", 503, harness_id="codex")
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


def test_followup_with_an_earlier_answer_appends_to_the_current_tip(ui):
    branch = ui.root()
    first = ui.ask(branch, "第一轮")
    second = ui.ask(branch, "另一设备先提交的续问")
    url = f"branches/{branch}/questions"
    body = dict(**COMBO, question="这台设备随后发的续问")
    assert ui.post(url, {**body, "tip_version_id": None}, 409)["code"] == (
        "QUESTION_CONTEXT_CHANGED"
    )
    body["tip_version_id"] = first["answer_version_id"]
    key = uid()
    result = ui.post(url, body, key=key)
    assert ui.wait("runs/" + result["run_id"])["status"] == "completed"
    assert ui.post(url, body, key=key) == result
    turns = ui.branch(branch)["turns"]
    assert [turn["active_answer_version_id"] for turn in turns] == [
        first["answer_version_id"],
        second["answer_version_id"],
        result["answer_version_id"],
    ]


def test_versions_backup_and_restore(ui):
    a = ui.root()
    a1, a2, a3 = [ui.ask(a, q) for q in ("Q1", "Q2", "Q3")]
    b = ui.fork(a1, "child")["branch_id"]
    newer = ui.wait("runs/" + ui.regen(a2, model="fixed", effort=None)["run_id"])
    assert newer["model"] == "fixed"
    assert ui.get("settings")["harness_preferences"]["fake"]["default"] == COMBO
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
        == "QUESTION_CONTEXT_CHANGED"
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
    # The prior turn must actually exceed the remaining raw history budget.
    ui.ask(a, "Earlier context " * 65)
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


def test_auto_approval_without_subscriber(ui):
    assert ui.get("settings")["approval_mode"] == "auto"
    assert ui.patch_settings({"approval_mode": "default"}).status_code == 422
    ui.agent.approval = True
    run = ui.submit(ui.root(), "Q")["run_id"]
    assert ui.wait("runs/" + run)["status"] == "completed"


def test_approval_change_notifies_other_pages_and_reconnect_keeps_request(ui):
    with ui.socket() as ws:
        saved = ui.patch_settings({"approval_mode": "manual"}).json()
        assert ws.receive_json() == {
            "type": "approval_mode.changed",
            "settings_revision": saved["settings_revision"],
        }
    ui.cfg.approval_timeout = 3
    ui.agent.approval = True
    run = ui.submit(ui.root(), "Q")["run_id"]
    pending = None
    for _ in range(100):
        pending = ui.get("runs/" + run)["pending_approval"]
        if pending:
            break
        time.sleep(0.005)
    assert pending and pending["capability"] == "search"
    with ui.socket() as ws:
        subscribe(ws, pending["branch_id"])
        assert ui.get("runs/" + run)["pending_approval"] == pending
        ui.post("approvals/" + pending["approval_id"] + "/reply", {"decision": "allow_once"}, 200)
    assert ui.wait("runs/" + run)["status"] == "completed"


def append_text(event):
    if event["type"] != "timeline.batch":
        return ""
    return "".join(
        c["body"]["append"] for c in event["changes"] if c["type"] == "text.delta"
    )


def test_websocket_snapshot_and_quota(ui):
    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.05
    with ui.socket() as ws:
        subscribe(ws, a)
        i = ui.submit(a, "Q")["run_id"]
        initial = False
        while not (text := append_text(event := ws.receive_json())):
            if event["type"] == "usage.updated" and event["context"]["initial"]:
                assert event["context"]["remaining_percent"] is None
                initial = True
        assert initial
        assert ui.get("runs/" + i)["text"].startswith(text)
    with ui.socket() as ws:
        subscribe(ws, a)
        snap = ui.get("executions/" + i + "/timeline")
        cursor = snap["cursor"]
        text = "".join(c["body"]["text"] for c in snap["items"] if c["kind"] == "text")
        while snap["head"]["status"] == "running":
            event = ws.receive_json()
            if (
                event["type"] != "timeline.batch"
                or event["execution_id"] != i
                or event["to_cursor"] <= cursor
            ):
                continue
            assert event["from_cursor"] == cursor
            cursor += 1
            text += append_text(event)
            for change in event["changes"]:
                if change["type"] == "text.closed":
                    assert change["body"]["text"].startswith(text)
                    text = change["body"]["text"]
            if event["head"]["phase"] == "ended":
                break
        assert text == ui.agent.response == ui.get("runs/" + i)["text"]
    x, y = [ui.get(f"branches/{branch}/usage") for branch in (a, b)]
    assert (
        x["quota"] == y["quota"]
        and not x["context"]["initial"]
        and x["context"]["remaining_percent"] == 68
        and y["context"]["remaining_percent"] is None
    )


@pytest.mark.parametrize("decision", ["allow_once", "deny", "disconnect", "timeout"])
def test_approval(ui, decision):
    a = ui.root()
    ui.patch_settings({"approval_mode": "manual"}).raise_for_status()
    ui.agent.approval = True
    with ui.socket() as ws:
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


@pytest.mark.parametrize("kind", ["selection", "answer"])
def test_stale_preparation_and_conflicting_regeneration(ui, kind, monkeypatch):
    a = ui.root()
    a1 = ui.ask(a, "one")
    a2 = ui.ask(a, "two")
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
    with pause_child_preparation(ui, monkeypatch) as entered:
        req = ui.post(f"branches/{a}/children", body, key=key)
        assert entered.wait(2)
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
    with ui.socket() as ws:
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
    # Keep account ownership readable and invalidate only the backup checksum.
    path = ui.cfg.data / "backups" / saved["id"] / "learning.sqlite3"
    with path.open("ab") as stream:
        stream.write(b"corrupt")
    assert ui.post(route, {"confirm": True}, 422)["code"] == "INVALID_BACKUP"
    assert ui.branch(a)["turns"][0]["question_text"] == "Q"


def test_model_validation_and_freeze(ui):
    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.04
    ids = [ui.submit(branch, "q")["run_id"] for branch in (a, b)]
    assert all(ui.get("runs/" + i)["status"] == "running" for i in ids)
    assert (
        ui.patch_settings({"harness_preferences":{"fake":{"default":{"model": "fixed", "effort": None}}}}).status_code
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
    ui.http.portal.call(ui.agent.check, {})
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
    with ui.socket() as ws:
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
            if not append_text(event):
                continue
            text += append_text(event)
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


def test_table_anchor_after_restart_and_restore(tmp_path):
    import sqlite3
    from contextlib import closing


    raw = "| 名称 | 示例 |\n|---|---|\n| A | B |\n\n学习递归概念"
    with Browser(tmp_path) as ui:
        ui.confirm()
        ui.agent.response = raw
        b = ui.root()
        v = ui.ask(b, "表格")["answer_version_id"]

        backup = ui.post("backups", status=200)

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
        closing(sqlite3.connect(ui.cfg.path)) as conn,
        pytest.raises(sqlite3.IntegrityError),
    ):
        conn.execute("update message_versions set body='changed' where id=?", (v,))


def test_background_titles(ui):
    ui.patch_settings(
        {"title_config": {"harness_id": "fake", "model": "fixed", "effort": None}}
    ).raise_for_status()
    ui.patch_settings(
        {"harness_preferences": {"fake": {"hidden_models": ["fixed"]}}}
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
    ui.patch_settings({"title_config":{"harness_id":"fake","model":"fixed","effort":None}}
    ).raise_for_status()
    result = ui.child(first, "子问题", title="")
    child = result["branch_id"]
    assert ui.wait("runs/" + result["run_id"])["status"] == "completed"
    data = ui.branch(child)
    assert data["title"] == "递归"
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


def test_selection_context_only_changes_current_model_input(ui):
    b = ui.root()
    plain = "普通问题中提及【引用原文】\n> 仍按原样发送"
    ui.ask(b, plain)
    assert ui.agent.calls[-1][-1] == plain

    question = (
        "【引用原文】\n> 第一段\n> \n> 补充：这仍是原文\n补充：解释第一段"
        "\n\n【引用原文】\n> 第二段\n\n两段有什么区别？"
    )
    ui.ask(b, question)
    prompt = ui.agent.calls[-1][-1]
    assert prompt.endswith(
        "【引用 1】\n> 第一段\n> \n> 补充：这仍是原文\n用户评论：解释第一段"
        "\n\n【引用 2】\n> 第二段\n\n【用户提问】\n两段有什么区别？"
    )
    assert ui.branch(b)["turns"][-1]["question_text"] == question

    # Force history reconstruction. Old quotes must not become fresh requests.
    ui.agent.sessions.clear()
    ui.ask(b, "【引用原文】\n> 四分之一")
    rebuilt = ui.agent.calls[-1][-1]
    assert question in rebuilt and "【引用 2】" not in rebuilt
    assert "解释" in rebuilt.split(question)[-1]
    assert rebuilt.endswith("【引用 1】\n> 四分之一")


def test_response_verbosity_setting_and_prompt_injection(ui):
    initial = ui.get("settings")
    assert initial["response_verbosity"] == "default"
    assert ui.patch_settings({"response_verbosity": "invalid"}).status_code == 422

    b = ui.root()
    ui.ask(b, "问题一")
    assert ui.agent.calls[-1][-1] == "问题一"

    patched = ui.patch_settings({"response_verbosity": "concise"})
    assert patched.status_code == 200
    assert patched.json()["response_verbosity"] == "concise"

    ui.ask(b, "问题简洁")
    assert "简洁" in ui.agent.calls[-1][-1]
    assert "问题简洁" in ui.agent.calls[-1][-1]
    # Reuses same session while updating per-turn verbosity directive
    assert ui.agent.calls[-1][0] == ui.agent.calls[-2][0]

    ui.patch_settings({"response_verbosity": "detailed"}).raise_for_status()
    ui.ask(b, "问题详尽")
    assert "详尽" in ui.agent.calls[-1][-1]
    # Persisted user question text remains clean without injected directive
    turns = ui.branch(b)["turns"]
    assert [t["question_text"] for t in turns] == ["问题一", "问题简洁", "问题详尽"]


def test_per_request_response_verbosity_overrides(ui):
    ui.patch_settings({"response_verbosity": "balanced"}).raise_for_status()
    assert ui.get("settings")["response_verbosity"] == "balanced"
    b = ui.root()

    # 1. Explicit default suppresses even a configured global instruction
    q1 = ui.post(
        f"branches/{b}/questions",
        {
            **COMBO,
            "question": "原样发送",
            "tip_version_id": None,
            "response_verbosity": "default",
        },
    )
    ui.wait(f"runs/{q1['run_id']}")
    assert ui.agent.calls[-1][-1] == "原样发送"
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


def test_rich_selection_restart_and_child_drafts(tmp_path):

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


def test_cancel_first_question_then_continue_and_retry(ui):
    branch = ui.root()
    ui.agent.delay = 0.08
    with ui.socket() as ws:
        subscribe(ws, branch)
        first = ui.submit(branch, "原始任务")
        while not append_text(event := ws.receive_json()):
            pass
        route = "runs/" + first["run_id"]
        ui.post(route + "/cancel", {"displayed_seq": 0}, 200)
        cancelled = ui.wait(route)
        assert cancelled["visible_status"] == "cancelled"
        assert cancelled["text"].startswith(append_text(event))
    ui.agent.delay = 0
    second = ui.ask(branch, "补充条件")
    prompt = ui.agent.calls[-1][-1]
    question_at = prompt.index("原始任务")
    answer_at = prompt.index(cancelled["text"])
    assert question_at < answer_at < prompt.index("补充条件")
    assert prompt.count(cancelled["text"]) == 1
    route = "runs/" + second["run_id"]
    ui.post(route + "/cancel", {"displayed_seq": 0}, 200)
    retry = ui.post(route + "/retry")
    assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
    assert ui.agent.calls[-1][-1] == prompt


def test_long_cancelled_reply_uses_history_budget(tmp_path):
    with Browser(tmp_path, budget=512) as ui:
        branch = ui.root()
        original = ui.agent.response
        ui.agent.delay = 0
        ui.agent.response = "长回复待续" * 60
        first = ui.ask(branch, "原始任务")
        route = "runs/" + first["run_id"]
        ui.post(route + "/cancel", {"displayed_seq": 0}, 200)
        ui.agent.response = original
        ui.ask(branch, "请继续任务")
        assert "长回复待续" in "\n".join(ui.agent.summaries)
        prompt = ui.agent.calls[-1][-1]
        assert "摘要：" in prompt and "请继续任务" in prompt
        assert len(prompt.encode()) <= 512

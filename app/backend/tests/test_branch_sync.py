"""Exercise the wire contract against the pre-existing, full-detail reference."""

from concurrent.futures import ThreadPoolExecutor

import catalog_client
import pytest
from test_api import Browser
from test_catalog import add, archive

from db import uid

CAPABILITY = "X-Curio-Branch-Sync"
BASE = "X-Branch-Base"
LIBRARY = "X-Library-Id"


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as client:
        client.confirm()
        client.agent.delay = 0
        yield client


def sync(ui, b, token=None, mode="tail", at=None, **headers):
    if token:
        headers[BASE] = token
    params = {"mode": mode}
    if at:
        params["at"] = at
    response = ui.http.get(f"branches/{b}/sync", params=params, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["branch_id"] == b and data["library_id"] == ui.http.headers[LIBRARY]
    if mode != "activity":
        assert data["base"] == token
        assert (data["token"] == token) == (data["kind"] == "same")
        assert ("changes" in data) == (data["kind"] != "same")
    return data


def equivalent(view, result, full, positions):
    """Independently merge by key and compare every displayed field with BranchDetail."""
    if result["kind"] == "reset":
        view.clear()
        assert result["changes"]["removed"] == []
    changes = result.get("changes", {})
    for name in ("head", "source", "active_run"):
        if name in changes:
            view[name] = changes[name]
    for name in ("turns", "questions", "answers"):
        table = view.setdefault(name, {})
        for q in changes.get("removed", []):
            table.pop(q, None)
        key = "id" if name == "answers" else "question_version_id"
        table.update((item[key], item) for item in changes.get(name, []))
    turns = full["turns"]
    assert view["head"] == dict(
        {
            k: v
            for k, v in full.items()
            if k not in ("id", "turns", "active_run", "source")
        },
        total_turns=len(turns),
        first_question_version_id=turns[0]["question_version_id"] if turns else None,
    )
    assert view["source"] == full["source"]
    assert view["active_run"] == full["active_run"]
    assert sorted(t["position"] for t in view["turns"].values()) == list(positions)
    for p in positions:
        expected = turns[p - 1]
        q = expected["question_version_id"]
        item = view["turns"][q]
        assert view["questions"][q]["question_text"] == expected["question_text"]
        assert item["versions"] == [
            {k: v[k] for k in ("id", "version_index", "run_id", "status")}
            for v in expected["answer_versions"]
        ]
        assert {
            k: v
            for k, v in item.items()
            if k not in ("position", "versions", "display")
        } == {
            k: v
            for k, v in expected.items()
            if k not in ("question_text", "answer_versions")
        }
        if display := item["display"]:
            version = next(
                a
                for a in expected["answer_versions"]
                if a["id"] == item["active_answer_version_id"]
            )
            assert {**display, **view["answers"][display["id"]]} == version
        else:
            assert item["active_answer_version_id"] is None


def test_reference_pages_sparse_location_reset_and_reusable_markers(ui):
    b = ui.root()
    assert ui.http.get("projects").headers[CAPABILITY] == "1"
    assert ui.http.get("projects?state=active").headers[CAPABILITY] == "1"
    assert CAPABILITY not in ui.http.get("projects?state=archived").headers
    view = {}
    full = page = None
    for n in range(101):
        if n:
            ui.agent.response = f"正文 {n} 🌱"
            ui.ask(b, f"题目 {n}")
        if n in (0, 1, 19, 20, 21, 100):
            full = ui.branch(b)
            page = sync(ui, b)
            assert page["kind"] == "reset"
            equivalent(view, page, full, range(max(1, n - 19), n + 1))

    assert full and page

    def q(i):
        return full["turns"][i - 1]["question_version_id"]

    token = page["token"]
    assert "正文" not in repr(ui.app.state.branch_index.entries)
    with ThreadPoolExecutor(2) as pool:
        pages = list(pool.map(lambda _: sync(ui, b, token, "before", q(81)), range(2)))
    assert pages[0]["changes"] == pages[1]["changes"]
    assert pages[0]["token"] != pages[1]["token"]
    assert sync(ui, b, token)["kind"] == "same"
    page = pages[0]
    assert len(page["changes"]["questions"]) == 20
    equivalent(view, page, full, range(61, 101))
    target = full["turns"][4]["active_answer_version_id"]
    page = sync(ui, b, page["token"], "locate", target)
    assert page["target"] == {
        "view": "current",
        "version_id": target,
        "question_version_id": q(5),
    }
    equivalent(view, page, full, [*range(1, 21), *range(61, 101)])
    for boundary in (20, 40):
        page = sync(ui, b, page["token"], "after", q(boundary))
        equivalent(
            view, page, full, sorted(set(range(1, boundary + 21)) | set(range(61, 101)))
        )
    for mode, at in (("locate", q(5)), ("before", q(1)), ("after", q(100))):
        assert sync(ui, b, page["token"], mode, at)["kind"] == "same"
    page = sync(ui, b, uid(), "before", q(41))
    equivalent(view, page, full, [*range(21, 42), *range(81, 101)])
    ui.app.state.branch_index.limit = 1
    another = sync(ui, b)
    assert sync(ui, b, page["token"])["kind"] == "reset"
    assert sync(ui, b, another["token"])["kind"] == "reset"
    ui.app.state.branch_index.ttl = 0
    assert sync(ui, b, sync(ui, b)["token"])["kind"] == "reset"


def test_regeneration_path_change_and_lazy_history(ui):
    b = ui.root()
    data = []
    for n in range(1, 22):
        ui.agent.response = f"原版 {n}。"
        data.append(ui.ask(b, str(n)))
    original = data[4]
    selected = original.copy()
    view = {}
    page = sync(ui, b)
    equivalent(view, page, ui.branch(b), range(2, 22))
    for n in range(4):
        ui.agent.response = f"改写 {n}。"
        task = ui.regen(selected)
        assert ui.wait("runs/" + task["run_id"])["status"] == "completed"
        selected["answer_version_id"] = task["answer_version_id"]
        page = sync(ui, b, page["token"])
        assert len(page["changes"].get("removed", [])) == (0 if n else 16)
        assert "原版 5。" not in str(page)
        equivalent(view, page, ui.branch(b), range(1, 6))
    reset = sync(ui, b)
    assert len(reset["changes"]["turns"][-1]["versions"]) == 5
    assert "原版 5。" not in str(reset) and "改写 0。" not in str(reset)
    for at in (original["answer_version_id"], data[-1]["question_version_id"]):
        located = sync(ui, b, page["token"], "locate", at)
        assert located["kind"] == "same" and located["target"]["view"] == "history"
    url = "versions/" + original["answer_version_id"]
    assert len(ui.get(url)["subsequent_turns"]) == 16
    assert (
        ui.http.get(url, headers={LIBRARY: uid()}).json()["code"] == "LIBRARY_CHANGED"
    )
    r = ui.http.get(
        f"branches/{b}/sync?mode=before&at=" + data[-1]["question_version_id"]
    )
    assert r.status_code == 409 and r.json()["code"] == "REVISION_CONFLICT"


def test_no_repeated_text_on_append_anchor_or_rename(ui):
    b = ui.root()
    first = ui.ask(b, "original question")
    page = sync(ui, b)
    later = ui.ask(b, "second")
    page = sync(ui, b, page["token"])
    assert len(page["changes"]["answers"]) == len(page["changes"]["questions"]) == 1
    assert "original question" not in str(page)
    child = ui.fork(later, "child")["branch_id"]
    page = sync(ui, b, page["token"])
    assert set(page["changes"]) == {"head", "turns"}
    assert all(not t["can_regenerate"] for t in page["changes"]["turns"])
    assert (
        page["changes"]["turns"][1]["display"]["anchors"][0]["child_branch_id"] == child
    )
    assert ui.regen(first, 409)["code"] == "HAS_DESCENDANT_ANCHOR"
    cp = sync(ui, child)
    ui.http.patch(
        f"branches/{b}", json={"title": "更新", "revision": ui.branch(b)["revision"]}
    ).raise_for_status()
    cp = sync(ui, child, cp["token"])
    assert set(cp["changes"]) == {"head", "source"}
    assert cp["changes"]["source"]["parent_branch_title"] == "更新"
    assert sync(ui, child, page["token"])["kind"] == "reset"
    assert (
        ui.http.get(
            f"branches/{child}/sync?mode=locate&at=" + first["answer_version_id"]
        ).status_code
        == 404
    )


def test_activity_live_preview_cancellation_retry_and_failure(ui):
    b = ui.root()
    ui.agent.delay = 0.12
    q = ui.submit(b, "开头")
    live = sync(ui, b)
    run = live["changes"]["active_run"]
    assert run["answer_version_id"] == q["answer_version_id"]
    assert run["message_id"] == q["question_message_id"]
    assert not live["changes"]["answers"]
    activity = sync(ui, b, mode="activity")
    assert set(activity) == {"branch_id", "library_id", "active_run"}
    assert activity["active_run"]["run_id"] == q["run_id"]
    ui.post(f"runs/{q['run_id']}/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + q["run_id"])
    final = sync(ui, b, live["token"])["changes"]
    assert (
        final["active_run"] is None
        and final["answers"][0]["id"] == q["answer_version_id"]
    )
    assert sync(ui, b, mode="activity")["active_run"] is None
    ui.agent.delay = 0
    retried = ui.post(f"runs/{q['run_id']}/retry")
    assert ui.wait("runs/" + retried["run_id"])["status"] == "completed"
    q.update(answer_version_id=retried["answer_version_id"])
    ui.ask(b, "下一轮")
    ui.agent.delay = 0.07
    ui.agent.failure = "CODEX_UNREACHABLE"
    reg = ui.regen(q)
    page = sync(ui, b)
    original = q["answer_version_id"]
    assert sync(ui, b, page["token"], "locate", original)["target"]["view"] == "history"
    assert ui.get(f"versions/{original}")["is_historical"]
    assert (
        page["changes"]["turns"][0]["active_answer_version_id"]
        == reg["answer_version_id"]
    )
    assert len(page["changes"]["answers"]) == 1
    assert ui.wait("runs/" + reg["run_id"])["status"] == "failed"
    assert not ui.get(f"versions/{original}")["is_historical"]
    result = sync(ui, b, page["token"])["changes"]
    assert (
        result["active_run"] is None
        and result["answers"][0]["id"] == q["answer_version_id"]
    )
    assert "questions" not in result


def test_reject_invalid_or_unauthorized_reads_even_if_same(ui):
    b = ui.root()
    url = f"branches/{b}/sync"
    token = sync(ui, b)["token"]
    for query in (
        "?mode=x",
        "?mode=before",
        "?at=y",
        "?mode=after&at=",
        "?x=1",
        "?mode=tail&mode=tail",
        "?mode=locate&at=x&at=x",
        "?mode=activity",
    ):
        res = ui.http.get(url + query, headers={BASE: token})
        assert res.status_code == 422 and res.json()["code"] == "VALIDATION_ERROR"
    for headers in ({BASE: "invalid"}, {LIBRARY: ""}):
        assert ui.http.get(url, headers=headers).status_code == 422
    assert (
        ui.http.get(url, headers={LIBRARY: uid(), BASE: token}).json()["code"]
        == "LIBRARY_CHANGED"
    )
    assert ui.http.get(f"branches/{uid()}/sync?mode=activity").status_code == 404
    library = ui.http.headers.pop(LIBRARY)
    assert ui.http.get(url).status_code == 422
    assert ui.http.get(f"branches/{b}").status_code == 200
    ui.http.headers[LIBRARY] = library
    assert sync(ui, b, token, **{"X-Curio-Remote": "1"})["kind"] == "reset"
    add(ui, "other")
    op = archive(ui, ui.pid)
    assert ui.http.get(url, headers={BASE: token}).json()["code"] == "PROJECT_ARCHIVED"
    catalog_client.undo(ui.http, op)
    assert sync(ui, b, token)["kind"] == "reset"
    op = catalog_client.delete(ui.http, ui.branch(b)["tree_id"])
    assert ui.http.get(url, headers={BASE: token}).json()["code"] == "PENDING_DELETE"
    catalog_client.undo(ui.http, op)
    ui.http.cookies.clear()
    assert ui.http.get(url, headers={BASE: token}).status_code == 403


def test_unloaded_anchor_protection_matches_database(ui):
    import records

    b = ui.root()
    first = ui.ask(b, "first")
    for n in range(20):
        ui.ask(b, str(n))
    pinned = ui.ask(b, "pinned")
    for n in range(25):
        ui.ask(b, str(n))
    page = sync(ui, b)
    q = first["question_version_id"]
    page = sync(ui, b, page["token"], "locate", q)
    assert page["changes"]["turns"][0]["can_regenerate"]
    ui.fork(pinned, "child")
    changed = sync(ui, b, page["token"])
    assert not set(changed["changes"]) & {"questions", "answers"}
    assert len(changed["changes"]["turns"]) == 20
    assert all(not row["can_regenerate"] for row in changed["changes"]["turns"])

    def check(d):
        path = records.PathView(d, b)
        for key in path.selections():
            assert (key in path.protected_versions) == d.protected(key)

    ui.http.portal.call(ui.app.state.jobs.db.read, check)
    assert ui.regen(first, 409)["code"] == "HAS_DESCENDANT_ANCHOR"


def test_capability_can_be_disabled_without_breaking_existing_tabs(tmp_path):
    from fastapi.testclient import TestClient
    from test_api import ORIGIN
    from workspace_client import build

    from db import Settings

    app = build(
        Settings(data=tmp_path / "disabled", provider="fake"),
        compression=False,
        branch_sync=False,
    )
    with TestClient(
        app, base_url=ORIGIN + "/api/v1", headers={"origin": ORIGIN}
    ) as client:
        assert CAPABILITY not in client.get("projects").headers
        root = catalog_client.create(client, "Legacy")["tree"]["root_branch_id"]
        assert client.get(f"branches/{root}").is_success
        assert client.get(f"branches/{root}/sync").json()["kind"] == "reset"
        assert not app.state.json_encoding.enabled


def test_archive_can_finish_during_encoding_and_blocks_the_old_response(
    ui, monkeypatch
):
    import gzip
    from threading import Event

    b = ui.root()
    ui.ask(b, "不可返回的正文")
    add(ui, "new")
    entered, release = Event(), Event()
    original = gzip.compress

    def slow(body, **kwargs):
        if "不可返回的正文".encode() in body:
            entered.set()
            assert release.wait(10)
        return original(body, **kwargs)

    monkeypatch.setattr(gzip, "compress", slow)
    with ThreadPoolExecutor(1) as pool:
        reply = pool.submit(
            ui.http.get, f"branches/{b}/sync", headers={"Accept-Encoding": "gzip"}
        )
        try:
            assert entered.wait(10)
            archive(ui, ui.pid)
        finally:
            release.set()
        result = reply.result()
    assert result.status_code == 409
    assert result.json()["code"] == "PROJECT_ARCHIVED"
    assert "不可返回的正文" not in result.text

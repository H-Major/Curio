"""Project directory integration tests with isolated databases and fake providers."""

import asyncio
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from threading import Event

import catalog_client as client
import pytest
from test_api import COMBO, Browser, pause_child_preparation
from test_harness import child_body

import lifecycle
import project_export
from db import uid
from workspaces.study import ProjectDownload


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as browser:
        browser.confirm()
        yield browser


def headers(ui):
    return {
        "Idempotency-Key": uid(),
        "X-Catalog-Revision": str(ui.get("projects")["catalog_revision"]),
    }


def add(ui, title):
    return (
        ui.http.post("projects", json={"title": title}, headers=headers(ui))
        .raise_for_status()
        .json()["project"]["id"]
    )


def impact(ui, pid, action="archive_project"):
    view = ui.get(f"projects/{pid}/impact?action={action}")
    return {"X-Impact-Digest": view["impact_digest"], "Idempotency-Key": uid()}


def archive(ui, pid):
    return (
        ui.http.post(f"projects/{pid}/archive", headers=impact(ui, pid))
        .raise_for_status()
        .json()["operation"]
    )


def move(ui, t, pid):
    response = ui.http.post(
        f"trees/{t['id']}/move",
        headers={**headers(ui), "If-Match": str(t["revision"])},
        json={"source_project_id": t["project_id"], "target_project_id": pid},
    )
    assert response.status_code == 200, response.text
    return response.json()["tree"]


def ids(items):
    return [i["id"] for i in items]


def test_initial_sidebar(ui):
    def initial(hint, path="projects"):
        response = ui.http.get(path, headers={"X-Curio-Sidebar": hint})
        return response.raise_for_status().json()

    (first,) = initial("flat,first")["sidebar"]
    assert first["project_id"] == ui.pid and first["flat"]["total"] == 0
    assert not first["partial"] and "sidebar" not in ui.get("projects")
    for _ in range(7):
        ui.root()
    other = add(ui, "closed")
    body = {"project_id": "chats", "title": "新建对话", "reuse_blank": True}
    blank = ui.post("trees", body, 201)["tree"]
    full = ui.get(f"trees?project_id={ui.pid}&flat_limit=6")
    data = initial(f"flat,{ui.pid},archived-chats,unknown")
    project, chats = data["sidebar"]
    assert project["catalog_revision"] == data["catalog_revision"]
    assert project["library_id"] == data["library_id"]
    assert project["partial"] and len(project["trees"]) == 6
    assert project["flat"] == full["flat"]
    assert set(ids(project["trees"])) == {r["tree_id"] for r in full["flat"]["rows"]}
    assert chats["chat_draft"] == blank and not chats["trees"]
    tree = initial(f"tree,{ui.pid}")["sidebar"][0]
    assert tree["flat"] is None and tree["trees"] == full["trees"][:6]
    archive(ui, other)
    assert "sidebar" not in initial("flat,first", "projects?state=archived")
    assert [g["project_id"] for g in initial(f"tree,{other}")["sidebar"]] == ["chats"]


def test_catalog_contract_and_replay(ui):
    assert ui.http.get("trees").status_code == 422
    h = headers(ui)
    assert ui.http.post("trees", json={"title": "x"}, headers=h).status_code == 422
    assert (
        ui.http.post(
            "projects", json={"title": "x"}, headers={**h, "X-Library-Id": "old"}
        ).status_code
        == 409
    )
    body = {"harness_id":"fake","project_id": ui.pid, "title": "a"}
    with ui.socket() as ws:
        created = ui.http.post("trees", json=body, headers=h).json()
        tree = created["tree"]
        event = ws.receive_json()
        assert (
            event["type"] == "catalog.changed"
            and event["catalog_revision"] == created["catalog_revision"]
        )
    assert (
        ui.http.post(
            "trees", json=body, headers={**h, "Idempotency-Key": uid()}
        ).json()["code"]
        == "CATALOG_CONFLICT"
    )
    target = add(ui, " Å ")
    duplicate = add(ui, "Å")
    assert duplicate != target
    other = add(ui, "a\u030a")
    renamed = (
        ui.http.patch(f"projects/{other}", json={"title": " Å "}, headers=headers(ui))
        .raise_for_status()
        .json()["project"]
    )
    assert renamed["id"] == other and renamed["title"] == "Å"
    assert {p["id"] for p in ui.get("projects")["projects"] if p["title"] == "Å"} == {
        target, duplicate, other
    }
    assert ui.get(f"projects/{target}/export")["trees"] == []
    moved = move(ui, tree, target)
    assert moved["id"] == tree["id"] and not ui.get("trees")
    assert (
        ui.http.post("trees", json=dict(body, project_id=target), headers=h).json()[
            "code"
        ]
        == "KEY_CONFLICT"
    )
    replay = ui.http.post("trees", json=body, headers=h).json()
    assert replay["replayed"] and replay["tree"] == moved
    op = client.delete(ui.http, tree["id"])
    assert not ui.http.post("trees", json=body, headers=h).json()["tree"]
    assert (
        ui.http.get(f"projects/{target}/impact?action=archive_project").json()["code"]
        == "PENDING_DELETIONS"
    )
    client.undo(ui.http, op)
    assert (
        ui.http.post(
            "catalog-operations/" + op["id"] + "/undo", headers=headers(ui)
        ).status_code
        == 409
    )


def test_root_rename_only_changes_revisions_once(ui):
    t = ui.post("trees", {"title": "T"}, 201)["tree"]
    version = ui.get("projects")["catalog_revision"]
    for revision in (1, 2):
        result = (
            ui.http.patch(
                f"trees/{t['id']}",
                json={"revision": revision, "title": " New "},
                headers=headers(ui),
            )
            .raise_for_status()
            .json()
        )
        assert result["tree"]["revision"] == 2
        assert result["catalog_revision"] == version + 1
        assert result["root_branch"]["title"] == result["tree"]["title"] == "New"
    assert (
        ui.http.patch(
            f"trees/{t['id']}",
            json={"revision": 1, "title": "New"},
            headers=headers(ui),
        ).status_code
        == 409
    )


def test_recent_activity_across_branches_and_drafts(ui, monkeypatch):
    tree = ui.post("trees", {"title": "A"}, 201)["tree"]
    root = tree["root_branch_id"]
    answer = ui.ask(root, "first")
    other = ui.post("trees", {"title": "B"}, 201)["tree"]
    a, b = tree["id"], other["id"]
    assert ids(ui.get("trees")) == [b, a]
    child = ui.fork(answer, "child")["branch_id"]
    assert ids(ui.get("trees")) == [a, b]
    second = ui.ask(other["root_branch_id"], "second")
    assert ids(ui.get("trees")) == [b, a]

    def flat(limit=6, target=""):
        return ui.get(f"trees?project_id={ui.pid}&flat_limit={limit}&flat_target={target}")["flat"]

    page = flat(1)
    assert page["total"] == 3 and page["branches"] == []
    assert page["rows"][0]["branch_id"] == other["root_branch_id"]
    assert [r["branch_id"] for r in flat(1, root)["rows"]] == [other["root_branch_id"], child, root]
    revision = ui.branch(child)["revision"]
    other_pid = add(ui, "recent")
    catalog = ui.get("projects")["catalog_revision"]
    draft = ui.post(f"branches/{child}/drafts", {"kind": "question"}, 201)

    def save(draft, question):
        return (
            ui.http.patch(
                "drafts/" + draft["draft_id"],
                json={"question": question},
                headers={"If-Match": str(draft["draft_revision"])},
            )
            .raise_for_status()
            .json()
        )

    # Reading a deep branch, allocating an empty draft and whitespace are inert.
    ui.get("trees/" + a)
    draft = save(draft, "  \n")
    assert ids(ui.get("trees")) == [b, a]
    assert ui.get("projects")["catalog_revision"] == catalog
    with ui.socket() as ws:
        draft = save(draft, "draft")
        assert ids(ui.get("projects")["projects"]) == [ui.pid, other_pid]
        assert ids(ui.get("trees")) == [a, b]
        event = ws.receive_json()
        assert event["type"] == "catalog.changed"
        assert event["catalog_revision"] == catalog + 1
        assert event["project_ids"] == [ui.pid] and event["tree_ids"] == [a]
    first_use = ui.get("projects")["projects"][0]["used_at"]
    draft = save(draft, "edited")
    assert ui.get("projects")["projects"][0]["used_at"] > first_use
    assert flat()["rows"][0]["used_at"] > first_use
    assert ui.branch(child)["revision"] == revision
    assert ui.get("projects")["catalog_revision"] == catalog + 1

    assert ids(flat(1)["branches"]) == [child]
    ui.ask(root, "return to parent")
    assert [r["branch_id"] for r in flat()["rows"]] == [root, child, other["root_branch_id"]]
    draft = save(draft, "same tree")
    assert [r["branch_id"] for r in flat()["rows"]] == [child, root, other["root_branch_id"]]
    # Hold generation until another tree and project have overtaken it.
    release = Event()
    stream = ui.agent.stream

    async def delayed(*args, **kwargs):
        assert await asyncio.to_thread(release.wait, 5)
        await stream(*args, **kwargs)

    monkeypatch.setattr(ui.agent, "stream", delayed)
    bid = other["root_branch_id"]
    with ui.socket() as ws:
        ws.send_json({"type": "subscribe", "branch_ids": [bid]})
        assert ws.receive_json()["branch_ids"] == [bid]
        ws.send_json({"type": "branch.viewing", "branch_ids": [bid]})
        run = ui.regen(second)
        assert ids(ui.get("trees")) == [b, a]
        draft = save(draft, "updated during foreground generation")
        assert ids(ui.get("trees")) == [a, b]
        release.set()
        assert ui.wait("runs/" + run["run_id"])["status"] == "completed"
        assert ids(ui.get("trees")) == [a, b]
        # Viewing is not an acknowledgement.
        assert ui.branch(bid)["unread"] == "completed"
    release.clear()
    run = ui.submit(bid, "background")
    save(draft, "updated while generating")
    latest = add(ui, "latest")
    assert ids(ui.get("trees")) == [a, b]
    assert flat(1)["rows"][0]["branch_id"] == child
    release.set()
    assert ui.wait("runs/" + run["run_id"])["status"] == "completed"
    assert ids(ui.get("projects")["projects"])[:2] == [ui.pid, latest]
    assert ids(ui.get("trees")) == [b, a]
    row = flat(1)["rows"][0]
    assert row["branch_id"] == bid
    detail = ui.branch(bid)
    assert detail["unread"] == "completed"
    ui.post(f"branches/{bid}/read", {"event_version": detail["event_version"]}, 200)
    assert flat(1)["rows"][0] == row


def test_child_draft_attachment_and_replayed_actions(ui):
    root = ui.root()
    path = f"branches/{root}/questions"
    data = dict(**COMBO, harness_id="fake", question="anchor", tip_version_id=None)
    key = uid()
    answer = ui.post(path, data, key=key)
    ui.wait("runs/" + answer["run_id"])
    a = ui.branch(root)["tree_id"]
    other = ui.root()
    b = ui.branch(other)["tree_id"]
    assert ui.post(path, data, key=key)["run_id"] == answer["run_id"]
    anchor = {"kind": "answer", "message_version_id": answer["answer_version_id"]}
    draft = ui.post(f"branches/{root}/drafts", {"kind": "child", "anchor": anchor}, 201)
    url = f"drafts/{draft['draft_id']}"
    ui.http.patch(
        url,
        json={"model": COMBO["model"]},
        headers={"If-Match": str(draft["draft_revision"])},
    ).raise_for_status()
    assert ids(ui.get("trees")) == [b, a]

    def hinted():
        return ui.get(f"trees?project_id={ui.pid}")["root_child_draft_tree_ids"]

    assert hinted() == []
    upload = f"{url}/uploads/{uid()}"
    info = {"name": "note.txt", "size_bytes": 3}
    ui.http.put(upload, json=info).raise_for_status()
    assert ids(ui.get("trees")) == [a, b]
    assert hinted() == [a]

    def flat_ids():
        rows = ui.get(f"trees?project_id={ui.pid}&flat_limit=6")["flat"]["rows"]
        return [r["draft_id"] or r["branch_id"] for r in rows]

    assert flat_ids() == [draft["draft_id"], other, root]
    ui.ask(other, "more recent")
    ui.http.put(upload, json=info).raise_for_status()
    ui.http.put(
        upload + "/content",
        content=b"abc",
        headers={"Content-Type": "application/octet-stream"},
    ).raise_for_status()
    assert ids(ui.get("trees")) == [b, a]
    assert flat_ids() == [other, draft["draft_id"], root]
    ui.http.delete(upload).raise_for_status()
    assert flat_ids() == [other, root]
    assert hinted() == []
    assert ids(ui.get("trees")) == [a, b]


def test_order_reserves_hidden_slots(ui):
    a, b, c = [ui.post("trees", {"title": title}, 201)["target_id"] for title in "abc"]
    op = client.delete(ui.http, b)
    path = f"projects/{ui.pid}/tree-order"
    removed = ui.http.put(path, json={"tree_ids": [a, c]}, headers=headers(ui))
    assert removed.status_code in (404, 405)
    ui.ask(ui.get("trees/" + a)["root_branch_id"], "recent")
    assert ids(ui.get("trees")) == [a, c]
    client.undo(ui.http, op)
    assert ids(ui.get("trees")) == [a, b, c]
    middle = add(ui, "middle")
    first = add(ui, "first")
    archive(ui, middle)
    assert (
        ui.http.put(
            "projects/order", json={"project_ids": [first, first]}, headers=headers(ui)
        ).json()["code"]
        == "INVALID_ORDER"
    )
    h = headers(ui)
    body = {"project_ids": [ui.pid, first]}
    denied = ui.http.put("projects/order", json=body, headers=h)
    assert denied.status_code == 409 and denied.json()["code"] == "PROJECT_ORDER_MANAGED"
    before = ui.get("projects")
    assert str(before["catalog_revision"]) == h["X-Catalog-Revision"]
    assert ids(before["projects"]) == [first, ui.pid]
    # The tree is already first. Only its project moves, skipping the archived slot.
    with ui.socket() as ws:
        ui.ask(ui.get("trees/" + a)["root_branch_id"], "first tree again")
        event = ws.receive_json()
        # Admission may first clear this branch's unread state.
        if event["type"] == "branch.unread":
            assert event["tree_id"] == a and event["unread"] is None
            event = ws.receive_json()
        assert event["type"] == "catalog.changed"
        assert event["project_ids"] == [ui.pid] and event["tree_ids"] == []
        assert event["catalog_revision"] == before["catalog_revision"] + 1
    assert ids(ui.get("projects")["projects"]) == [ui.pid, first]
    assert ui.http.post(f"projects/{middle}/restore", headers=headers(ui)).is_success
    assert ids(ui.get("projects")["projects"]) == [ui.pid, middle, first]


def test_project_drag_preserves_hidden_slots_and_other_projects(ui):
    middle = add(ui, "middle")
    first = add(ui, "first")
    archive(ui, middle)
    top = add(ui, "top")
    h = headers(ui)
    body = {"project_ids": [ui.pid, top, first], "moved_project_id": ui.pid}
    invalid = dict(body, moved_project_id=top)
    assert ui.http.put("projects/order", json=invalid, headers=h).json()["code"] == "INVALID_ORDER"
    with ui.socket() as ws:
        result = ui.http.put("projects/order", json=body, headers=h).raise_for_status().json()
        event = ws.receive_json()
        assert event["type"] == "catalog.changed"
        assert event["project_ids"] == [ui.pid] and event["tree_ids"] == []
    assert result["catalog_revision"] == int(h["X-Catalog-Revision"]) + 1
    assert ui.http.put("projects/order", json=body, headers=h).json()["replayed"]
    assert ids(ui.get("projects")["projects"]) == body["project_ids"]
    assert ui.http.post(f"projects/{middle}/restore", headers=headers(ui)).is_success
    assert ids(ui.get("projects")["projects"]) == [ui.pid, top, middle, first]


def test_legacy_project_order_replay(ui):
    snap = ui.get("projects")
    library, rev = snap["library_id"], snap["catalog_revision"]
    h = headers(ui)
    body = {"project_ids": [ui.pid]}
    digest = lifecycle.digest([library, "project_order", None, body, rev, None, None])
    with closing(sqlite3.connect(ui.cfg.path)) as conn, conn:
        conn.execute(
            """insert into catalog_commands
            (key,payload_hash,kind,target_id,result_revision,created_at)
            values (?,?,'project_order',?,?,?)""",
            (h["Idempotency-Key"], digest, library, rev, snap["server_time"]),
        )
    other = add(ui, "next")
    replay = ui.http.put("projects/order", json=body, headers=h).raise_for_status().json()
    assert replay["replayed"] and replay["target_id"] == library
    assert ids(ui.get("projects")["projects"]) == [other, ui.pid]
    conflict = ui.http.put("projects/order", json={"project_ids": [other]}, headers=h)
    assert conflict.json()["code"] == "KEY_CONFLICT"
    missing = ui.http.put("projects/order", json={"project_ids": [uid()]}, headers=h)
    assert missing.status_code == 404


def test_concurrent_last_active_protection(ui):
    other = add(ui, "other")
    reqs = [(f"projects/{p}/archive", impact(ui, p)) for p in (ui.pid, other)]
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda x: ui.http.post(x[0], headers=x[1]), reqs))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert (
        next(r for r in responses if not r.is_success).json()["code"]
        == "LAST_ACTIVE_PROJECT"
    )
    assert len(ui.get("projects")["projects"]) == 1


def test_archive_freezes_access_keeps_accepted_work_and_backup(ui):
    root = ui.root()
    tree = ui.get("trees")[0]
    add(ui, "other")
    ui.agent.delay = 0.045
    run = ui.submit(root, "Q")
    op = archive(ui, ui.pid)
    for path in [
        f"branches/{root}",
        f"branches/{root}/preview",
        f"runs/{run['run_id']}",
        f"projects/{ui.pid}/export",
        f"trees/{tree['id']}",
        f"trees/{tree['id']}/child-drafts",
    ]:
        assert ui.http.get(path).json()["code"] == "PROJECT_ARCHIVED"
    assert (
        ui.http.post(f"branches/{root}/questions", json={}).json()["code"]
        == "PROJECT_ARCHIVED"
    )
    with ui.socket() as ws:
        ws.send_json({"type": "subscribe", "branch_ids": [root]})
        assert ws.receive_json()["branch_ids"] == []
    backup = ui.post("backups", status=200)
    client.undo(ui.http, op)
    assert ui.wait("runs/" + run["run_id"])["status"] == "completed"
    ui.post("backups/" + backup["id"] + "/restore", {"confirm": True}, 200)
    assert ui.get("projects")["operations"] == []
    assert ui.get("projects?state=archived")["projects"][0]["branch_count"] == 1


def test_impact_and_cancelled_run_undo(ui):
    root = ui.root()
    tid = ui.get("trees")[0]["id"]
    view = ui.get(f"trees/{tid}/impact?action=delete_tree")
    ui.ask(root, "saved")
    bad = ui.http.delete(
        f"trees/{tid}",
        headers={
            "X-Impact-Digest": view["impact_digest"],
            "Idempotency-Key": uid(),
            "If-Match": "1",
        },
    )
    assert bad.json()["code"] == "IMPACT_CHANGED"
    ui.agent.delay = 0.2
    run = ui.submit(root, "pending")
    time.sleep(0.05)
    project = ui.get(f"projects/{ui.pid}/export")
    versions = project["trees"][0]["branches"][0]["versions"]
    assert len(versions) == 3 and versions[-1]["role"] == "user"
    assert run["answer_version_id"] not in str(project)
    op = client.delete(ui.http, tid)
    client.undo(ui.http, op)
    assert ui.get("runs/" + run["run_id"])["status"] == "cancelled"
    ui.agent.delay = 0.002
    ui.ask(root, "new")


def test_move_preserves_preparing_child(ui, monkeypatch):
    root = ui.root()
    ui.ask(root, "first")
    second = ui.ask(root, "second")
    target = add(ui, "new")
    with pause_child_preparation(ui, monkeypatch) as entered:
        req = ui.post(f"branches/{root}/children", child_body(ui, second))
        assert entered.wait(2)
        move(ui, ui.get("trees")[0], target)
    child = ui.wait("requests/" + req["request_id"])
    assert child["status"] == "ready"
    assert ui.get("trees/" + child["tree_id"])["project_id"] == target


@pytest.mark.parametrize("ms", [4999, 5000, 5001])
def test_cutoff(ui, monkeypatch, ms):
    ui.root()
    op = client.delete(ui.http, ui.get("trees")[0]["id"])
    instant = datetime.fromisoformat(op["created_at"]) + timedelta(milliseconds=ms)
    monkeypatch.setattr(lifecycle, "now", lambda: instant.isoformat())
    r = ui.http.post("catalog-operations/" + op["id"] + "/undo", headers=headers(ui))
    assert r.status_code == (200 if ms < 5000 else 410)


def test_restart_cleanup_and_retry(tmp_path, monkeypatch):
    with Browser(tmp_path) as ui:
        ui.confirm()
        ui.fork(ui.ask(ui.root(), "first"), "child")
        ui.root()
        pid = ui.pid
        add(ui, "keep")
        old = archive(ui, pid)
        op = ui.http.delete(
            "projects/" + pid, headers=impact(ui, pid, "delete_project")
        ).json()["operation"]
        assert (
            ui.http.post(
                "catalog-operations/" + old["id"] + "/undo", headers=headers(ui)
            ).json()["code"]
            == "OPERATION_CLOSED"
        )
        client.undo(ui.http, op)
        assert ui.get("projects?state=archived")["projects"][0]["branch_count"] == 3
        op = ui.http.delete(
            "projects/" + pid, headers=impact(ui, pid, "delete_project")
        ).json()["operation"]
    path = ui.cfg.path
    with closing(sqlite3.connect(path)) as d, d:
        d.execute(
            "update catalog_operations set expires_at='2000-01-01T00:00:00+00:00' where state='open'"
        )

    finalize = lifecycle.finalize

    def fail_delete(d, oid):
        finalize(d, oid)
        raise sqlite3.OperationalError("simulated failure before commit")

    with monkeypatch.context() as patch:
        patch.setattr(lifecycle, "finalize", fail_delete)
        with Browser(tmp_path) as ui:
            assert ui.get("projects")["pending_delete_count"] == 1
            assert ui.post("backups", status=409)["code"] == "PENDING_DELETIONS"
            assert (
                ui.http.post(
                    "catalog-operations/" + op["id"] + "/undo", headers=headers(ui)
                ).status_code
                == 410
            )
    with closing(sqlite3.connect(path)) as d, d:
        assert d.execute("select count(*) from branches").fetchone() == (3,)
        attempts, = d.execute(
            "select attempts from catalog_operations where id=?", (op["id"],)
        ).fetchone()
        assert attempts > 0
        d.execute("update catalog_operations set next_retry_at=null")
    with Browser(tmp_path) as ui:
        assert not ui.get("projects")["pending_delete_count"]
        assert ui.post("backups", status=200)["tree_count"] == 0


def test_shared_files_survive_reaping_and_older_backup_recovers(tmp_path):
    payload = b"one shared file"
    with Browser(tmp_path) as ui:

        def save_draft():
            branch = ui.root()
            draft = ui.post(
                "branches/" + branch + "/drafts",
                {"kind": "question", "anchor": None},
                201,
            )["draft_id"]
            path = f"drafts/{draft}/uploads/{uid()}"
            ui.http.put(
                path, json={"name": "note.txt", "size_bytes": len(payload)}
            ).raise_for_status()
            attachment = (
                ui.http.put(path + "/content", content=payload,headers={"content-type":"application/octet-stream"})
                .raise_for_status()
                .json()["attachment"]["attachment_id"]
            )
            return branch, draft, attachment

        old, first, _ = save_draft()
        keep, second, aid = save_draft()
        backup = ui.post("backups", status=200)
        assert backup["attachment_count"] == 1
        tid = ui.branch(old)["tree_id"]
        op = client.delete(ui.http, tid)
        assert ui.http.get("drafts/" + first).status_code == 409
        assert ui.get("drafts/" + second)["uploads"][0]["state"] == "ready"
    with closing(sqlite3.connect(ui.cfg.path)) as db, db:
        db.execute(
            "update catalog_operations set expires_at='2000-01-01T00:00:00+00:00' where id=?",
            (op["id"],),
        )
    with Browser(tmp_path) as ui:
        assert ui.http.get(f"trees/{tid}").status_code == 404
        assert ui.http.get("drafts/" + first).status_code == 404
        assert (
            ui.http.get(
                f"branches/{keep}/attachments/{aid}/content?draft_id={second}"
            ).content
            == payload
        )
        assert ui.post("backups", status=200)["tree_count"] == 1
        ui.post("backups/" + backup["id"] + "/restore", {"confirm": True}, 200)
        assert ui.get("drafts/" + first)["uploads"][0]["state"] == "ready"


def test_concurrent_move_and_export_is_one_snapshot(ui, tmp_path, monkeypatch):
    other = add(ui, "other")
    root = ui.root()
    ui.fork(ui.ask(root, "original"), "branch")
    t = ui.get("trees")[0]
    ready, release = Event(), Event()
    original = project_export.write_tree

    def paused(*args):
        ready.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(project_export, "write_tree", paused)
    with ThreadPoolExecutor(1) as pool:
        request = pool.submit(ui.get, f"projects/{ui.pid}/export")
        try:
            assert ready.wait(10)
            move(ui, t, other)
            ui.ask(root, "exclusive to target")
        finally:
            release.set()
        result = request.result()
    assert ids(result["trees"]) == [t["id"]]
    parent, child = result["trees"][0]["branches"]
    assert child["source_anchor"]["message_version_id"] == parent["active_tip_id"]
    assert "exclusive to target" not in str(result)
    assert ui.get(f"projects/{ui.pid}/export")["trees"] == []
    assert "exclusive to target" in str(ui.get(f"projects/{other}/export"))
    assert not list((ui.cfg.data / "exports").iterdir())


@pytest.mark.asyncio
async def test_disconnect_removes_export(tmp_path):
    dest = tmp_path / "tmp.json"
    dest.write_bytes(b"{}")

    async def disconnected(*args):
        raise OSError("disconnected")

    with pytest.raises(OSError, match="disconnected"):
        await ProjectDownload(dest)(
            {
                "type": "http",
                "asgi": {"spec_version": "2.4"},
                "method": "GET",
                "headers": [],
            },
            disconnected,
            disconnected,
        )
    assert not dest.exists()


def test_standalone_chat_draft_archive_restore_and_move(ui):
    def chats():
        return ui.get("trees?project_id=chats&flat_limit=10")

    body = {"project_id": "chats", "title": "新建对话", "reuse_blank": True}
    assert not chats()["trees"] and not ui.get("projects")["has_chats"]
    blank = ui.post("trees", body, 201)["tree"]
    root = blank["root_branch_id"]
    assert ui.post("trees", body, 201)["reused"]
    assert chats()["chat_draft"] == blank and not chats()["trees"]
    assert ui.get("projects")["has_chats"] and not ui.get("trees")
    assert ui.http.post(
        f"trees/{blank['id']}/move",
        headers={**headers(ui), "If-Match": str(blank["revision"])},
        json={"source_project_id": "chats", "target_project_id": ui.pid},
    ).json()["code"] == "INVALID_PROJECT_STATE"
    assert ui.http.get("projects/chats/export").status_code == 404
    assert ui.http.get("projects/chats/impact?action=archive_project").status_code == 404
    assert ui.http.post(
        f"projects/{ui.pid}/archive", headers=impact(ui, ui.pid)
    ).json()["code"] == "LAST_ACTIVE_PROJECT"
    # A real project may have the same name. Chat activity never promotes it.
    destination = ui.pid
    other = add(ui, "聊天")
    before = chats()["catalog_revision"]
    answer = ui.ask(root, "新建对话")
    assert chats()["catalog_revision"] > before and not chats()["chat_draft"]
    child = ui.fork(answer, "子分支")["branch_id"]
    next_draft = ui.post("trees", body, 201)["tree"]
    draft = ui.post(f"branches/{next_draft['root_branch_id']}/drafts", {"kind": "question"}, 201)
    path = "drafts/" + draft["draft_id"]
    ui.http.patch(path, json={"question": "未发送"}, headers={
        "If-Match": str(draft["draft_revision"]),
    }).raise_for_status()
    next_draft = chats()["chat_draft"]
    assert next_draft["id"] != blank["id"]
    assert ids(chats()["trees"]) == [blank["id"]]
    assert [r["branch_id"] for r in chats()["flat"]["rows"]] == [child, root]
    assert ui.http.get(f"trees/{next_draft['id']}/impact?action=delete_tree").json()[
        "code"
    ] == "INVALID_PROJECT_STATE"
    op = client.delete(ui.http, blank["id"])
    assert not chats()["trees"] and chats()["chat_draft"] == next_draft
    client.undo(ui.http, op)
    assert chats()["trees"][0]["branch_count"] == 2
    assert move(ui, chats()["trees"][0], "archived-chats") is None
    assert not chats()["trees"] and chats()["chat_draft"] == next_draft
    assert chats()["flat"]["total"] == 0
    assert ui.http.get(f"branches/{child}").json()["code"] == "PROJECT_ARCHIVED"
    archived = ui.get("projects?state=archived")
    assert not archived["projects"] and ids(archived["archived_chats"]) == [blank["id"]]
    assert ui.http.post("projects/archived-chats/restore", headers=headers(ui)).status_code == 404
    backup = ui.post("backups", status=200)
    ui.post("backups/" + backup["id"] + "/restore", {"confirm": True}, 200)
    restored_draft = chats()["chat_draft"]
    assert restored_draft["id"] == next_draft["id"]
    assert restored_draft["root_branch_id"] == next_draft["root_branch_id"]
    assert ui.get(path)["question"] == "未发送"
    assert ui.get("projects?state=archived")["archived_chats"] == archived["archived_chats"]
    restored = move(ui, dict(archived["archived_chats"][0], project_id="archived-chats"), "chats")
    assert restored["branch_count"] == 2 and restored["root_branch_id"] == root
    assert not ui.get("projects?state=archived")["archived_chats"]
    assert move(ui, restored, destination)["id"] == blank["id"]
    assert ids(ui.get("projects")["projects"]) == [other, destination]
    assert not chats()["trees"]
    moved = ui.get(f"trees?project_id={destination}&flat_limit=6")
    assert moved["trees"][0]["branch_count"] == 2
    assert [r["branch_id"] for r in moved["flat"]["rows"]] == [child, root]
    assert ui.branch(child)["tree_id"] == blank["id"]


def test_blank_session_reuse_is_project_scoped_and_atomic(ui):
    pid = add(ui, "B")
    body = {"harness_id":"fake","project_id": ui.pid, "title": "新建会话", "reuse_blank": True}
    req = headers(ui)

    def click(_):
        return ui.http.post(
            "trees", json=body, headers={**req, "Idempotency-Key": uid()}
        )

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(click, range(2)))
    assert sorted(r.status_code for r in responses) == [201, 409]
    tree = ui.get("trees")[0]
    assert ids(ui.get("projects")["projects"]) == [ui.pid, pid]
    rev = ui.get("projects")["catalog_revision"]
    result = ui.post("trees", {"title": "新建会话", "reuse_blank": True}, 201)
    assert result["tree"]["id"] == tree["id"]
    assert result["catalog_revision"] == rev
    assert len(ui.get("trees")) == 1
    second = ui.http.post(
        "trees", json={**body, "project_id": pid}, headers=headers(ui)
    )
    assert second.raise_for_status().json()["tree"]["id"] != tree["id"]
    assert ids(ui.get("projects")["projects"]) == [pid, ui.pid]
    reused = ui.http.post("trees", json=body, headers=headers(ui)).raise_for_status().json()
    assert reused["reused"] and ids(ui.get("projects")["projects"]) == [pid, ui.pid]
    ui.ask(tree["root_branch_id"], "我的首问\n  继续提问")
    saved = ui.get("trees")[0]
    assert saved["title"] == saved["root"]["title"] == "我的首问 继续提问"
    assert (
        ui.post("trees", {"title": "新建会话", "reuse_blank": True}, 201)["tree"]["id"]
        != tree["id"]
    )
    with (
        closing(sqlite3.connect(ui.app.state.jobs.cfg.path)) as con,
        pytest.raises(sqlite3.IntegrityError, match="immutable harness"),
    ):
        con.execute(
            "update branches set harness_id='other' where id=?",
            (tree["root_branch_id"],),
        )


@pytest.mark.parametrize("outcome", ["generated", "failed", "manual"])
def test_blank_session_title_fallback_and_manual_override(ui, monkeypatch, outcome):
    import asyncio

    release = Event()
    calls = []

    async def generate(prompt, model, effort):
        calls.append((model, effort))
        while not release.is_set():
            await asyncio.sleep(0.005)
        if outcome == "failed":
            raise RuntimeError("unavailable")
        return "递归原理"

    monkeypatch.setattr(ui.agent, "private_prompt", generate)
    ui.patch_settings({"title_config":{"harness_id":"fake","model":"fixed","effort":None}}).raise_for_status()
    tree = ui.post("trees", {"title": "新建会话", "reuse_blank": True}, 201)["tree"]
    root = tree["root_branch_id"]
    question = "请用一个简短的例子解释递归原理和如何终止递归调用"
    try:
        ui.ask(root, question)
        current = ui.branch(root)
        assert current["title"] == question[:20]
        if outcome == "manual":
            ui.http.patch(
                "trees/" + tree["id"],
                json={"revision": current["revision"], "title": "我的标题"},
                headers=headers(ui),
            ).raise_for_status()
    finally:
        release.set()
    for _ in range(100):
        if root not in ui.app.state.jobs.title_tasks:
            break
        time.sleep(0.01)
    assert root not in ui.app.state.jobs.title_tasks
    expected = {"generated": "递归原理", "failed": question[:20], "manual": "我的标题"}
    ui.ask(root, "第二个问题")
    saved = ui.get("trees")[0]
    assert saved["title"] == saved["root"]["title"] == expected[outcome]
    assert calls == [("fixed", None)]


def test_project_colors_and_replay(ui):
    first = ui.get("projects")["projects"][0]
    h = headers(ui)
    body = {"title": "颜色"}
    p = (
        ui.http.post("projects", headers=h, json=body)
        .raise_for_status()
        .json()["project"]
    )
    assert p["icon_color"] != first["icon_color"]
    assert ui.http.post("projects", headers=h, json=body).json()["project"] == p
    path = f"projects/{p['id']}"
    for invalid in ("#123", "var(--accent)", "#fff00000", None):
        assert (
            ui.http.patch(
                path, headers=headers(ui), json={"icon_color": invalid}
            ).status_code
            == 422
        )
    h = headers(ui)
    with ui.socket() as ws:
        changed = (
            ui.http.patch(path, headers=h, json={"icon_color": "random"})
            .raise_for_status()
            .json()
        )
        event = ws.receive_json()
        assert event["type"] == "catalog.changed" and event["project_ids"] == [p["id"]]
    assert changed["project"]["icon_color"] not in (
        first["icon_color"],
        p["icon_color"],
    )
    replay = ui.http.patch(path, headers=h, json={"icon_color": "random"}).json()
    assert replay["replayed"] and replay["project"] == changed["project"]
    manual = {"icon_color": first["icon_color"].lower()}
    saved = (
        ui.http.patch(path, headers=headers(ui), json=manual).raise_for_status().json()
    )
    same = (
        ui.http.patch(path, headers=headers(ui), json=manual).raise_for_status().json()
    )
    assert same["catalog_revision"] == saved["catalog_revision"]
    renamed = ui.http.patch(path, headers=headers(ui), json={"title": "新名字"}).json()
    assert renamed["project"]["icon_color"] == first["icon_color"]
    archive(ui, p["id"])
    assert (
        ui.get("projects?state=archived")["projects"][0]["icon_color"]
        == first["icon_color"]
    )
    assert ui.http.patch(path, headers=headers(ui), json=manual).status_code == 409
    restored = (
        ui.http.post(path + "/restore", headers=headers(ui)).raise_for_status().json()
    )
    assert restored["project"]["icon_color"] == first["icon_color"]

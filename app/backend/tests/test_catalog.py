"""Project directory integration tests with isolated databases and fake providers."""

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from threading import Event

import catalog_client as client
import pytest
from alembic import command
from alembic.config import Config
from test_api import COMBO, WS, Browser
from test_harness import child_body

import lifecycle
import project_export
from db import ROOT, Fault, Settings, migrate, uid
from maintenance import Backups, copy_db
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
    return (
        ui.http.post(
            f"trees/{t['id']}/move",
            headers={**headers(ui), "If-Match": str(t["revision"])},
            json={"source_project_id": t["project_id"], "target_project_id": pid},
        )
        .raise_for_status()
        .json()["tree"]
    )


def ids(items):
    return [i["id"] for i in items]


def test_upgrade_and_legacy_titles_and_real_0007_bundle(tmp_path):
    cfg = Settings(data=tmp_path)
    acfg = Config(str(ROOT / "alembic.ini"))
    acfg.attributes["path"] = cfg.path
    command.upgrade(acfg, "0007")
    with closing(sqlite3.connect(cfg.path)) as con, con:
        con.execute("pragma foreign_keys=on")
        for tid in ("b", "a"):
            con.execute("insert into trees values(?,?,1,'','')", (tid, "旧树" + tid))
            con.execute(
                "insert into branches(id,title,tree_id,harness_id,created_at,updated_at) values(?,?,?,'fake','','')",
                ("root" + tid, "旧根" + tid, tid),
            )
        con.execute("insert into root_keys values('old','hash','a')")
    backup = Backups(cfg).create()
    assert backup["schema_version"] == "0007"
    migrate(cfg.path)
    with closing(sqlite3.connect(str(cfg.path) + ".pre-migration")) as old:
        assert old.execute("select version_num from alembic_version").fetchone() == (
            "0007",
        )
    with Browser(tmp_path) as ui:
        assert ids(ui.get("trees")) == ["a", "b"]
        assert ui.get("trees/a")["branches"][0]["title"] == "旧树a"
        assert ui.http.patch(
            "branches/roota", json={"title": "新", "revision": 1}
        ).is_success
        assert ui.get("trees/a")["title"] == "新"
        assert ui.get("trees/a/legacy-titles") == {
            "tree_title": "旧树a",
            "root_title": "旧根a",
        }
        assert ui.post("trees", {"title": "new"}, 409, "old")["code"] == "KEY_CONFLICT"
        ui.post("backups/" + backup["id"] + "/restore", {"confirm": True}, 200)
        assert ui.get("trees/a")["title"] == "旧树a"
        pid = ui.pid
    with Browser(tmp_path) as again:
        assert again.pid == pid and len(again.get("projects")["projects"]) == 1


def test_recent_order_seeded_once_on_upgrade_and_restore(tmp_path):
    cfg = Settings(data=tmp_path)
    with Browser(tmp_path) as ui:
        ui.confirm()
        a, b, c = [ui.post("trees", {"title": name}, 201)["tree"] for name in "ABC"]
        ui.ask(a["root_branch_id"], "first")
        draft = ui.post(
            f"branches/{b['root_branch_id']}/drafts", {"kind": "question"}, 201
        )
        ui.http.patch(
            "drafts/" + draft["draft_id"],
            json={"question": "pending"},
            headers={"If-Match": str(draft["draft_revision"])},
        ).raise_for_status()
        revision = ui.get("projects")["catalog_revision"]

    # Recreate a manual order and independent background timestamps on 0011.
    acfg = Config(str(ROOT / "alembic.ini"))
    acfg.attributes["path"] = cfg.path
    command.downgrade(acfg, "0011")
    with closing(sqlite3.connect(cfg.path)) as db, db:
        db.execute("update trees set position=-position-1, created_at='2026-01-01'")
        db.executemany(
            "update trees set position=? where id=?", enumerate(ids([c, b, a]))
        )
        db.execute("update requests set created_at='2026-01-02'")
        db.execute("update drafts set updated_at='2026-01-03'")
        db.execute("update trees set updated_at='2026-01-04' where id=?", (c["id"],))
    backup = Backups(cfg).create()
    assert backup["schema_version"] == "0011"
    with Browser(tmp_path) as ui:
        assert ids(ui.get("trees")) == ids([b, a, c])
        assert ui.get("projects")["catalog_revision"] == revision + 1
        ui.post(f"backups/{backup['id']}/restore", {"confirm": True}, 200)
        assert ids(ui.get("trees")) == ids([b, a, c])
        path = "drafts/" + draft["draft_id"]
        restored = ui.get(path)
        assert restored["question"] == "pending"
        ui.http.delete(
            path, headers={"If-Match": str(restored["draft_revision"])}
        ).raise_for_status()
    with Browser(tmp_path) as ui:
        assert ids(ui.get("trees")) == ids([b, a, c])


def test_invalid_legacy_rolls_back(tmp_path):
    cfg = Settings(data=tmp_path)
    acfg = Config(str(ROOT / "alembic.ini"))
    acfg.attributes["path"] = cfg.path
    command.upgrade(acfg, "0007")
    with closing(sqlite3.connect(cfg.path)) as con, con:
        con.execute("insert into trees values('bad','no root',1,'','')")
    with pytest.raises(RuntimeError, match="Migration aborted"):
        migrate(cfg.path)
    with closing(sqlite3.connect(cfg.path)) as con:
        assert con.execute("select version_num from alembic_version").fetchone() == (
            "0007",
        )
        assert not con.execute(
            "select name from sqlite_master where name='projects'"
        ).fetchall()
        assert con.execute("select title from trees").fetchone() == ("no root",)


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
    body = {"project_id": ui.pid, "title": "a"}
    with ui.http.websocket_connect(WS) as ws:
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
    assert (
        ui.http.post("projects", json={"title": "a\u030a"}, headers=headers(ui)).json()[
            "code"
        ]
        == "PROJECT_TITLE_TAKEN"
    )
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


def test_recent_activity_across_branches_and_drafts(ui):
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
    revision = ui.branch(child)["revision"]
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
    with ui.http.websocket_connect(WS) as ws:
        draft = save(draft, "draft")
        assert ids(ui.get("trees")) == [a, b]
        event = ws.receive_json()
        assert event["type"] == "catalog.changed"
        assert event["catalog_revision"] == catalog + 1
        assert event["project_ids"] == [ui.pid] and event["tree_ids"] == [a]
    draft = save(draft, "edited")
    assert ui.branch(child)["revision"] == revision
    assert ui.get("projects")["catalog_revision"] == catalog + 1

    run = ui.regen(second)
    assert ids(ui.get("trees")) == [b, a]
    draft = save(draft, "edited")
    assert ids(ui.get("trees")) == [b, a]
    save(draft, "updated while generating")
    assert ui.wait("runs/" + run["run_id"])["status"] == "completed"
    assert ids(ui.get("trees")) == [a, b]


def test_child_draft_attachment_and_replayed_actions(ui):
    root = ui.root()
    path = f"branches/{root}/questions"
    data = dict(**COMBO, question="anchor", tip_version_id=None)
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

    upload = f"{url}/uploads/{uid()}"
    info = {"name": "note.txt", "size_bytes": 3}
    ui.http.put(upload, json=info).raise_for_status()
    assert ids(ui.get("trees")) == [a, b]
    ui.ask(other, "more recent")
    ui.http.put(upload, json=info).raise_for_status()
    ui.http.put(upload + "/content", content=b"abc").raise_for_status()
    assert ids(ui.get("trees")) == [b, a]
    ui.http.delete(upload).raise_for_status()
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
    assert ui.http.put(
        "projects/order", json={"project_ids": [ui.pid, first]}, headers=headers(ui)
    ).is_success
    assert ui.http.post(f"projects/{middle}/restore", headers=headers(ui)).is_success
    assert ids(ui.get("projects")["projects"]) == [ui.pid, middle, first]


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
    with ui.http.websocket_connect(WS) as ws:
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


def test_move_preserves_preparing_child(ui):
    root = ui.root()
    ui.ask(root, "first")
    second = ui.ask(root, "second")
    target = add(ui, "new")
    ui.agent.summary_delay = 0.15
    ui.app.state.jobs.cfg.budget = 400
    req = ui.post(f"branches/{root}/children", child_body(ui, second))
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


def test_restart_cleanup_and_retry(tmp_path):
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
    path = Settings(data=tmp_path).path
    with closing(sqlite3.connect(path)) as d, d:
        d.execute(
            "update catalog_operations set expires_at='2000-01-01T00:00:00+00:00' where state='open'"
        )
        d.execute(
            "create trigger fail_delete before delete on projects begin select raise(abort,'simulated failure');end"
        )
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
        d.execute("drop trigger fail_delete")
        d.execute("update catalog_operations set next_retry_at=null")
    with Browser(tmp_path) as ui:
        assert not ui.get("projects")["pending_delete_count"]
        assert ui.post("backups", status=200)["tree_count"] == 0


@pytest.mark.parametrize("version", [f"{i:04}" for i in range(1, 12)])
def test_empty_backup_versions(tmp_path, version):
    cfg = Settings(data=tmp_path)
    backups = Backups(cfg)
    acfg = Config(str(ROOT / "alembic.ini"))
    bid = uid()
    acfg.attributes["path"] = (
        backups.folder / f"{bid}.sqlite3" if version < "0004" else cfg.path
    )
    command.upgrade(acfg, version)
    if version >= "0004":
        bid = backups.create()["id"]
    with Browser(tmp_path) as ui:
        ui.root()
        ui.post(f"backups/{bid}/restore", {"confirm": True}, 200)
        assert not ui.get("trees")
        first = ui.get("projects")
        assert len(first["projects"]) == 1
    with Browser(tmp_path) as ui:
        assert ui.pid == first["projects"][0]["id"]


def test_shared_files_survive_reaping_and_older_backup_recovers(tmp_path):
    cfg = Settings(data=tmp_path)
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
                ui.http.put(path + "/content", content=payload)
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
    with closing(sqlite3.connect(cfg.path)) as db, db:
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


def test_recover_interrupted_swap_keeps_journal_until_objects_verified(
    tmp_path, monkeypatch
):
    cfg = Settings(data=tmp_path)
    with Browser(tmp_path) as ui:
        root = ui.root()
        library = ui.get("projects")["library_id"]
    backups = Backups(cfg)
    rb = cfg.path.with_suffix(".rollback")
    copy_db(cfg.path, rb)
    objects = backups.store.root / ".rollback-objects-test"
    objects.mkdir()
    (objects / "blob").write_bytes(b"original")
    backups.journal_path.write_text(
        json.dumps({"rollback_db": str(rb), "rollback_objects": str(objects)})
    )
    with closing(sqlite3.connect(cfg.path)) as db, db:
        db.execute("update catalog_state set library_id='partial'")
    with monkeypatch.context() as patch:
        patch.setattr("maintenance.verify_file_sha256", lambda *args: False)
        with pytest.raises(Fault, match="INVALID_BACKUP"):
            backups.recover_interrupted_restore()
    assert backups.journal_path.exists() and rb.exists() and objects.exists()
    backups.recover_interrupted_restore()
    assert (
        not backups.journal_path.exists() and not rb.exists() and not objects.exists()
    )
    assert (backups.store.objects_dir / "blob").read_bytes() == b"original"
    with Browser(tmp_path) as ui:
        assert ui.get("projects")["library_id"] == library
        assert ui.branch(root)["id"] == root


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
    assert not list((tmp_path / "exports").iterdir())


@pytest.mark.asyncio
async def test_disconnect_and_write_failure_leave_no_export(tmp_path, monkeypatch):
    cfg = Settings(data=tmp_path)
    dest = tmp_path / "tmp.json"
    with Browser(tmp_path) as ui:
        ui.root()
        pid = ui.pid

    def fail(*args):
        raise OSError("simulated")

    monkeypatch.setattr(project_export, "write_tree", fail)
    with pytest.raises(OSError, match="simulated"):
        project_export.export(cfg.path, pid, dest)
    assert not dest.exists()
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


def test_blank_session_reuse_is_project_scoped_and_atomic(ui):
    pid = add(ui, "B")
    body = {"project_id": ui.pid, "title": "新建会话", "reuse_blank": True}
    req = headers(ui)

    def click(_):
        return ui.http.post(
            "trees", json=body, headers={**req, "Idempotency-Key": uid()}
        )

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(click, range(2)))
    assert sorted(r.status_code for r in responses) == [201, 409]
    tree = ui.get("trees")[0]
    rev = ui.get("projects")["catalog_revision"]
    result = ui.post("trees", {"title": "新建会话", "reuse_blank": True}, 201)
    assert result["tree"]["id"] == tree["id"]
    assert result["catalog_revision"] == rev
    assert len(ui.get("trees")) == 1
    second = ui.http.post(
        "trees", json={**body, "project_id": pid}, headers=headers(ui)
    )
    assert second.raise_for_status().json()["tree"]["id"] != tree["id"]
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
    ui.http.patch(
        "settings", json={"auxiliary_model": "fixed", "auxiliary_effort": None}
    ).raise_for_status()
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

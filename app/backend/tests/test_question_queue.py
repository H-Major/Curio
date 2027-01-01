"""AC-48: verify actual admission, identities, version links and dispatch over HTTP."""

import time

import pytest
from test_api import COMBO, Browser
from test_attachments_api import ClientHelper, make_png_bytes

from db import uid


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as client:
        client.confirm()
        yield client


def wait_for(read):
    for _ in range(240):
        if value := read():
            return value
        time.sleep(0.01)
    raise AssertionError("queue did not advance")


def add(ui, b, question, run, *, key=None, files=None, **changes):
    url = f"branches/{b}/question-queue"
    draft = (
        ui.http.post(f"branches/{b}/drafts", json={"kind": "question"})
        .raise_for_status()
        .json()
    )
    draft = (
        ui.http.patch(
            "drafts/" + draft["draft_id"],
            headers={"If-Match": str(draft["draft_revision"])},
            json={
                "question": question,
                "path_spans": changes.get("path_spans", []),
                "focus_attachment_ids": files or [],
                **(
                    {"harness_id": changes["harness_id"], **COMBO}
                    if "harness_id" in changes
                    else {}
                ),
            },
        )
        .raise_for_status()
        .json()
    )
    body = dict(
        **COMBO,
        question=question,
        harness_id="fake",
        expected_run_id=run,
        tip_version_id=ui.branch(b)["current_tip_version_id"],
        queue_revision=ui.get(url)["queue_revision"],
        draft_id=draft["draft_id"],
        draft_revision=draft["draft_revision"],
        attachment_ids=files or [],
        focus_attachment_ids=files or [],
    )
    body.update(changes)
    result = ui.post(url, body, key=key)
    if key:
        assert ui.post(url, body, key=key) == result
    return result


def test_fifo_and_pause(ui):
    b = ui.root()
    ui.agent.delay = 0.12
    a = ui.submit(b, "A")
    url = f"branches/{b}/question-queue"
    key = uid()
    first = add(ui, b, "B", a["run_id"], key=key)
    add(ui, b, "C", a["run_id"])
    assert len(ui.branch(b)["turns"]) == 1
    assert [q["question"] for q in ui.get(url)["items"]] == ["B", "C"]
    ui.agent.delay = 0.001
    ui.post("runs/" + a["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + a["run_id"])
    q = ui.get(url)
    assert q["paused"]
    ui.post(
        url + "/resume",
        {k: q[k] for k in ("queue_revision", "after_run_id", "tip_version_id")},
    )
    wait_for(lambda: len(ui.branch(b)["turns"]) == 3 and not ui.branch(b)["active_run"])
    assert not ui.get(url)["items"]
    received = ui.post(
        "branches/" + b + "/receipt", {"operation": "queue_add"}, 200, key
    )
    assert received["receipt"] == first and received["progress"]["state"] == "started"
    assert [t["question_text"] for t in ui.branch(b)["turns"]] == ["A", "B", "C"]


def test_withdraw_and_draft(ui):
    b = ui.root()
    ui.agent.delay = 0.14
    a = ui.submit(b, "A")
    url = f"branches/{b}/question-queue"
    spans = [{"start": 1, "end": 3, "kind": "directory"}]
    item = add(ui, b, "📁B/", a["run_id"], path_spans=spans)
    path = url + "/" + item["item_id"]
    ui.post(path + "/withdraw", {"queue_revision": item["queue_revision"]}, 200)
    q = ui.get(url)
    assert not q["items"] and q["withdrawn"][0]["path_spans"] == spans
    result = ui.post(path + "/restore", {"queue_revision": q["queue_revision"]}, 200)
    restored = ui.get("drafts/" + result["draft_id"])
    assert restored["question"] == "📁B/" and restored["path_spans"] == spans
    assert not ui.branch(b)["has_queue_items"]


@pytest.mark.parametrize("automatic", [False, True])
def test_guide_skips_fifo_and_stays_in_history(ui, automatic):
    b = ui.root()
    ui.agent.delay = 0.15
    a = ui.submit(b, "A")
    rid = a["run_id"]
    url = f"branches/{b}/question-queue"
    key = uid()
    if automatic:
        assert ui.get("capabilities")["queue_prefer_steer"]
        # Once steering is available, a different choice must still queue.
        wait_for(lambda: ui.app.state.jobs.followups.accepting(rid))
        add(ui, b, "B", rid, prefer_steer=True, response_verbosity="detailed")
        assert not ui.get(url)["items"][0]["can_steer"]
        c = add(ui, b, "C", rid, prefer_steer=True, key=key)
        assert c["target_run_id"] == rid
    else:
        add(ui, b, "B", rid)
        c = add(ui, b, "C", rid)
        wait_for(lambda: ui.get(url)["items"][-1]["can_steer"])
        body = {"queue_revision": c["queue_revision"], "expected_run_id": rid}
        path = url + "/" + c["item_id"] + "/steer"
        first = ui.post(path, body, key=key)
        assert ui.post(path, body, key=key) == first
    wait_for(lambda: len(ui.get(url)["items"]) == 1)
    assert len(ui.agent.steers) == 1
    ui.agent.delay = 0.001
    wait_for(lambda: len(ui.branch(b)["turns"]) == 2 and not ui.branch(b)["active_run"])
    turns = ui.branch(b)["turns"]
    assert [t["question_text"] for t in turns] == ["A", "B"]
    assert turns[0]["answer_versions"][0]["guidance"][0]["question"] == "C"
    assert ui.agent.calls[-1][-1].count("C") == 1


def test_inline_guidance_not_sent_keeps_add_receipt_and_position(ui, monkeypatch):
    from acp_proxy.steering import Window

    exchange = Window.exchange

    async def decline(window, packet):
        if packet["method"] == "initialize":
            return await exchange(window, packet)
        return {"jsonrpc": "2.0", "id": packet["id"], "result": {"outcome": "not_sent"}}

    monkeypatch.setattr(Window, "exchange", decline)
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.2
    rid = ui.submit(b, "A")["run_id"]
    add(ui, b, "B", rid)
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    key = uid()
    c = add(ui, b, "C", rid, prefer_steer=True, key=key)
    assert c["target_run_id"] == rid
    wait_for(lambda: ui.get(url)["items"][-1]["state"] == "waiting")

    def progress():
        return ui.post(
            "branches/" + b + "/receipt", {"operation": "queue_add"}, 200, key
        )["progress"]["state"]

    assert progress() == "waiting"
    ui.agent.delay = 0.001
    wait_for(lambda: progress() == "started")
    assert [t["question_text"] for t in ui.branch(b)["turns"]] == ["A", "B", "C"]


def test_selection_comment_in_guidance_and_regeneration(ui):
    b = ui.root()
    ui.agent.delay = 0.2
    a = ui.submit(b, "初始问题")
    rid = a["run_id"]
    url = f"branches/{b}/question-queue"
    text = "【引用原文】\n> 示例\n补充：请举反例"
    item = add(ui, b, text, rid)
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    ui.post(
        url + "/" + item["item_id"] + "/steer",
        {"expected_run_id": rid, "queue_revision": item["queue_revision"]},
    )
    wait_for(lambda: ui.agent.steers)
    sent = ui.agent.steers[0][1][0]["text"]
    assert sent.endswith("【引用 1】\n> 示例\n用户评论：请举反例")
    assert "【用户提问】" not in sent
    ui.agent.delay = 0.001
    ui.wait("runs/" + rid)
    again = ui.regen(a)
    assert ui.wait("runs/" + again["run_id"])["status"] == "completed"
    assert ui.agent.calls[-1][-1].count(sent) == 1
    assert ui.branch(b)["turns"][0]["answer_versions"][0]["guidance"][0]["question"] == text


def test_first_files_on_guidance_and_regeneration(ui):
    b = ui.root()
    url = f"branches/{b}/question-queue"
    old = ui.ask(b, "old")
    ui.agent.delay = 0.3
    a = ui.submit(b, "please review")
    rid = a["run_id"]
    draft = ui.post(f"branches/{b}/drafts", {"kind": "question"}, 201)
    img, _ = ClientHelper.upload_file(
        ui, draft["draft_id"], "frame.png", make_png_bytes()
    )
    fid = img["attachment"]["attachment_id"]
    q = add(ui, b, "see image", rid, files=[fid])
    content = f"branches/{b}/attachments/{fid}/content"
    assert ui.http.get(content, params={"queue_item_id": q["item_id"]}).is_success
    assert ui.http.get(content, params={"run_id": rid}).status_code == 404
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    ui.post(
        url + "/" + q["item_id"] + "/steer",
        {"expected_run_id": rid, "queue_revision": q["queue_revision"]},
    )
    wait_for(lambda: ui.agent.steers)
    ui.agent.delay = 0.001
    assert ui.wait("runs/" + rid)["status"] == "completed"
    assert ui.agent.steers[0][1][1]["type"] == "image"
    assert ui.http.get(content, params={"run_id": rid}).is_success
    assert (
        ui.http.get(
            content, params={"version_id": old["answer_version_id"]}
        ).status_code
        == 404
    )
    assert (
        ui.http.get(
            content, params={"version_id": a["question_version_id"]}
        ).status_code
        == 404
    )
    assert ui.get("branches/" + b + "/attachments")["items"][0]["source_run_id"] == rid
    again = ui.regen(a)
    assert ui.wait("runs/" + again["run_id"])["status"] == "completed"
    assert (
        len(ui.agent.image_calls[-1]) == 1
        and ui.agent.calls[-1][-1].count("see image") == 1
    )
    assert len(ui.agent.steers) == 1


def test_failed_turn_stops_queue_and_retry_resumes(ui):
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.5
    ui.agent.failure = "MODEL_UNAVAILABLE"
    a = ui.submit(b, "a")
    add(ui, b, "b", a["run_id"])
    assert ui.wait("runs/" + a["run_id"])["status"] == "failed"
    assert ui.get(url)["paused"]
    ui.agent.failure = None
    ui.agent.delay = 0.001
    ui.post("runs/" + a["run_id"] + "/retry")
    wait_for(lambda: len(ui.branch(b)["turns"]) == 2 and not ui.branch(b)["active_run"])
    assert not ui.get(url)["items"]


def test_edit_cancelled_question_keeps_guidance_and_excludes_superseded_input(ui):
    b = ui.root()
    ui.agent.delay = 0.4
    run = ui.submit(b, "superseded")["run_id"]
    url = f"branches/{b}/question-queue"
    spans = [{"start": 5, "end": 13, "kind": "file"}]
    item = add(ui, b, "keep guidance", run, path_spans=spans)
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    ui.post(
        url + "/" + item["item_id"] + "/steer",
        {"queue_revision": item["queue_revision"], "expected_run_id": run},
    )
    wait_for(lambda: not ui.get(url)["items"])
    ui.post(f"runs/{run}/cancel", {"displayed_seq": 0}, 200)
    ui.wait(f"runs/{run}")
    ui.agent.delay = 0.001
    edited = ui.post(f"runs/{run}/retry", {"edit": {"question": "replacement", "path_spans": [{"start": 0, "end": 11, "kind": "file"}]}})
    turn = ui.branch(b)["turns"][0]
    assert turn["path_spans"][0]["end"] == 11
    assert turn["answer_versions"][-1]["guidance"][0]["path_spans"] == spans
    assert ui.wait("runs/" + edited["run_id"])["status"] == "completed"
    prompt = ui.agent.calls[-1][-1]
    assert "replacement" in prompt and prompt.count("keep guidance") == 1
    # Cancel at the last visible sequence and continue from only the revised input.
    ui.post("runs/" + edited["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
    ui.ask(b, "continue")
    assert "replacement" in ui.agent.calls[-1][-1]
    assert "superseded" not in ui.agent.calls[-1][-1]


def test_restart_retry_and_receipt(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        b = ui.root()
        url = f"branches/{b}/question-queue"
        ui.agent.delay = 0.4
        ui.agent.failure = "MODEL_UNAVAILABLE"
        run = ui.submit(b, "first")["run_id"]
        key = uid()
        queued = add(ui, b, "second", run, key=key)
        assert ui.wait("runs/" + run)["status"] == "failed"
    with Browser(tmp_path) as ui:
        assert ui.get(url)["paused"] and not ui.agent.calls
        receipt = ui.post(
            "branches/" + b + "/receipt", {"operation": "queue_add"}, 200, key
        )
        assert receipt["receipt"] == queued
        ui.post("runs/" + run + "/retry")
        wait_for(
            lambda: len(ui.branch(b)["turns"]) == 2 and not ui.branch(b)["active_run"]
        )
        assert not ui.get(url)["items"]
        assert len(ui.agent.calls) == 2


def test_switch_harness_moves_only_pending_suffix(ui, monkeypatch):
    from dataclasses import replace

    from providers import FakeAgentProvider
    from sessions import Sessions

    jobs = ui.app.state.jobs
    authority = jobs.authority
    other = FakeAgentProvider()
    other.harness_id = "opencode"
    generate = other.generate

    async def generate_as_opencode(*args, replace=None, **kwargs):
        # Real OpenCode accepts replacement deltas; this fake only emits appends.
        return await generate(*args, **kwargs)

    monkeypatch.setattr(other, "generate", generate_as_opencode)
    monkeypatch.setitem(jobs.providers, other.harness_id, other)
    monkeypatch.setitem(
        jobs.pools,
        other.harness_id,
        Sessions(other, jobs.emit, allowed=jobs.callback_allowed),
    )
    version = authority._version
    target = authority.target
    monkeypatch.setattr(authority, "_version", lambda jobs, h: version(jobs, "fake"))
    monkeypatch.setattr(
        authority,
        "target",
        lambda jobs, h, m, p, **kw: replace(
            target(jobs, "fake", m, p, **kw), harness_id=h
        ),
    )
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.35
    first = ui.submit(b, "A")
    key = uid()
    add(ui, b, "B", first["run_id"], key=key, harness_id="opencode")
    add(ui, b, "C", first["run_id"], harness_id="opencode")
    assert not ui.get(url)["items"][0]["can_steer"]
    ui.agent.delay = 0.001
    wait_for(lambda: not ui.get(url)["items"] or ui.get(url)["paused"])
    assert not ui.get(url)["paused"], ui.get(url)
    receipt = ui.post(
        "branches/" + b + "/receipt", {"operation": "queue_add"}, 200, key
    )
    dest = receipt["progress"]["current_branch_id"]
    assert dest != b
    wait_for(
        lambda: len(ui.branch(dest)["turns"]) == 2 and not ui.branch(dest)["active_run"]
    )
    assert [x["question_text"] for x in ui.branch(dest)["turns"]] == ["B", "C"]
    assert ui.branch(dest)["parent_branch_id"] == b
    assert len(ui.agent.calls) == 1 and len(other.calls) == 2
    assert "A" in other.calls[0][-1]


def test_unknown_delivery_does_not_replay(ui, monkeypatch):
    from acp_proxy.steering import Window

    async def lost(window, packet):
        if packet["method"] == "initialize":
            return await exchange(window, packet)
        window.sent = True
        raise TimeoutError

    exchange = Window.exchange
    monkeypatch.setattr(Window, "exchange", lost)
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.3
    run = ui.submit(b, "A")["run_id"]
    add(ui, b, "B", run)
    q = add(ui, b, "C", run)
    wait_for(lambda: ui.get(url)["items"][-1]["can_steer"])
    path = url + "/" + q["item_id"]
    ui.post(
        path + "/steer", {"queue_revision": q["queue_revision"], "expected_run_id": run}
    )
    wait_for(lambda: ui.get(url)["paused"])
    ui.agent.delay = 0.001
    assert ui.wait("runs/" + run)["status"] == "completed"
    state = ui.get(url)
    assert state["items"][-1]["state"] == "uncertain" and len(ui.agent.calls) == 1
    ui.post(
        path + "/resolve",
        {"decision": "skip", "queue_revision": state["queue_revision"]},
        200,
    )
    wait_for(lambda: len(ui.branch(b)["turns"]) == 2)
    assert ui.get(url)["withdrawn"][0]["question"] == "C"
    assert not ui.get(url)["items"]


def test_backup_keeps_notes_and_pauses_waiting_items(ui):
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.4
    run = ui.submit(b, "question")["run_id"]
    q = add(ui, b, "extra", run)
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    ui.post(
        url + "/" + q["item_id"] + "/steer",
        {"queue_revision": q["queue_revision"], "expected_run_id": run},
    )
    wait_for(lambda: not ui.get(url)["items"])
    ui.agent.delay = 0.001
    assert ui.wait("runs/" + run)["status"] == "completed"
    ui.agent.delay = 0.5
    second = ui.submit(b, "another")["run_id"]
    add(ui, b, "pending", second)
    ui.post("runs/" + second + "/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + second)
    backup = ui.post("backups", status=200)["id"]
    ui.post("backups/" + backup + "/restore", {"confirm": True}, 200)
    assert ui.get(url)["paused"] and ui.get(url)["items"][0]["question"] == "pending"
    assert (
        ui.branch(b)["turns"][0]["answer_versions"][0]["guidance"][0]["question"]
        == "extra"
    )
    assert not ui.branch(b)["active_run"]


async def test_queue_stays_with_owner_and_does_not_restart_on_reenable(tmp_path):
    from leased_client import accounts

    async with accounts(tmp_path, demo=True) as (admin, user):
        _, b = await user.tree()
        url = f"/branches/{b}/question-queue"
        user.jobs.providers["fake"].delay = 0.8
        first = await user.submit(b, "first")
        did = await user.draft(b)
        draft = await user.get("/drafts/" + did)
        saved = await user.request(
            "PATCH",
            "/drafts/" + did,
            {"question": "private"},
            headers={"if-match": str(draft["draft_revision"])},
        )
        key = uid()
        await user.request(
            "POST",
            url,
            dict(
                question="private",
                harness_id="fake",
                **user.combo,
                expected_run_id=first["run_id"],
                tip_version_id=None,
                queue_revision=0,
                draft_id=did,
                draft_revision=saved["draft_revision"],
                attachment_ids=[],
                focus_attachment_ids=[],
            ),
            headers={"idempotency-key": key},
            status=202,
        )
        assert (await admin.send("GET", url)).status_code == 404
        await admin.device.demo(False)
        await user.wait_jobs()
        await admin.device.demo(True)
        assert not user.jobs.followups.permits
        snapshot = await user.workspace.db.read(lambda d: d.get("branches", b))
        assert snapshot["queue_paused_reason"] == "revoked"
        assert (
            len(
                await user.workspace.db.read(
                    lambda d: d.rows("SELECT id FROM runs WHERE branch_id=?", b)
                )
            )
            == 1
        )


def test_guidance_stream_and_rejection_of_late_or_duplicate_operations(ui):
    b = ui.root()
    url = f"branches/{b}/question-queue"
    ui.agent.delay = 0.3
    rid = ui.submit(b, "A")["run_id"]
    with ui.socket() as ws:
        ws.send_json({"type": "subscribe", "question_queue": 1, "branch_ids": [b]})
        assert ws.receive_json()["type"] == "subscribed"
        item = add(ui, b, "B", rid)
        path = url + "/" + item["item_id"] + "/steer"
        wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
        body = {"queue_revision": item["queue_revision"], "expected_run_id": rid}
        ui.post(path, {**body, "expected_run_id": uid()}, 409)
        key = uid()
        assert (
            ui.post(
                "branches/" + b + "/receipt",
                {"operation": "queue_steer", "close_if_missing": True},
                200,
                key,
            )["status"]
            == "closed"
        )
        assert ui.post(path, body, 409, key)["code"] == "OPERATION_CLOSED"
        ui.post(path, body)
        assert ui.post(path, body, 409)["code"] == "QUEUE_CHANGED"
        while (frame := ws.receive_json())["type"] != "run.guidance":
            if frame["type"] == "queue.changed":
                assert "question" not in frame
            assert frame.get("status") != "completed"
        assert (
            frame["run_id"] == rid and frame["guidance"]["item_id"] == item["item_id"]
        )
        assert len(ui.agent.steers) == 1


def test_guidance_reader_only_gets_selected_files_for_this_run(ui, monkeypatch):
    jobs = ui.app.state.jobs
    broker = jobs.broker

    # Exercise the real grant check with a fake parser on machines without an OCR sandbox.
    async def read(grant, item, clean):
        return {"ok": True}

    monkeypatch.setattr(type(broker), "ready", property(lambda self: True))
    monkeypatch.setattr(broker, "_read", read)
    b = ui.root()
    ui.agent.delay = 0.5
    rid = ui.submit(b, "A")["run_id"]
    url = f"branches/{b}/question-queue"

    def attach(text):
        draft = ui.post(f"branches/{b}/drafts", {"kind": "question"}, 201)
        upload, _ = ClientHelper.upload_file(
            ui, draft["draft_id"], "note.txt", text.encode()
        )
        aid = upload["attachment"]["attachment_id"]
        return aid, add(ui, b, text, rid, files=[aid])

    waiting, _ = attach("waiting")
    selected, q = attach("selected")
    wait_for(lambda: ui.get(url)["items"][-1]["can_steer"])
    token = jobs.followups.channels[rid].reader_token
    assert token

    def allowed(aid):
        return ui.http.portal.call(broker.invoke, token, {"attachment_id": aid})["ok"]

    assert not allowed(waiting) and not allowed(selected)
    ui.post(
        url + "/" + q["item_id"] + "/steer",
        {"queue_revision": q["queue_revision"], "expected_run_id": rid},
    )
    wait_for(lambda: len(ui.get(url)["items"]) == 1)
    assert allowed(selected) and not allowed(waiting)
    ui.post("runs/" + rid + "/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + rid)
    assert not allowed(selected)


def test_guidance_records_answer_offset_breaks_paragraph_and_resets_on_regenerate(
    ui, tmp_path
):
    import asyncio
    import sqlite3
    from contextlib import closing

    from alembic import command
    from alembic.config import Config

    import owned_library
    from db import ROOT
    from db import uid as new_uid

    b = ui.root()
    url = f"branches/{b}/question-queue"
    proceed = asyncio.Event()
    prefix = "👋先分析目录结构。"
    suffix = "好的，暂不修改数据库。"

    async def phased_generate(
        sid, model, effort, prompt, delta, usage, approve, *, images=None, activity=None
    ):
        from acp_proxy.steering import current, foreground

        ui.agent.calls.append((sid, model, effort, prompt))
        handle = current.get()

        async def accept(operation, blocks):
            ui.agent.steers.append((sid, blocks))
            assert handle is not None
            handle.mark_offset(break_next=True)
            proceed.set()
            return "observed"

        async with foreground(accept, images=True):
            delta(prefix)
            if "先别改数据库" not in prompt:
                await asyncio.wait_for(proceed.wait(), timeout=5)
                delta(suffix)
            usage(16, 100)

    ui.agent.generate = phased_generate
    a = ui.submit(b, "分析项目")
    rid = a["run_id"]
    wait_for(lambda: ui.get("runs/" + rid)["text"] == prefix)
    q = add(ui, b, "先别改数据库", rid)
    wait_for(lambda: ui.get(url)["items"][0]["can_steer"])
    ui.post(
        url + "/" + q["item_id"] + "/steer",
        {"queue_revision": q["queue_revision"], "expected_run_id": rid},
    )
    assert ui.wait("runs/" + rid)["status"] == "completed"
    version = ui.branch(b)["turns"][0]["answer_versions"][0]
    assert version["raw_text"] == prefix + "\n\n" + suffix
    assert version["guidance"][0]["answer_offset"] == len(prefix)

    again = ui.regen(a)
    assert ui.wait("runs/" + again["run_id"])["status"] == "completed"
    regen_version = ui.branch(b)["turns"][0]["answer_versions"][-1]
    assert regen_version["guidance"][0]["question"] == "先别改数据库"
    assert regen_version["guidance"][0]["answer_offset"] == 0

    # Verify staged upgrade from a 0017 personal library with existing run_guidance.
    from account_data import sample_id, seed

    owner = new_uid()
    legacy = tmp_path / "legacy0017.sqlite3"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(path=legacy, owner_id=owner, staged=True)
    command.upgrade(cfg, "0017")
    seed(legacy)
    rid0 = sample_id("run")
    qid = new_uid()
    with closing(sqlite3.connect(legacy)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        bid = db.execute("SELECT branch_id FROM runs WHERE id=?", (rid0,)).fetchone()[0]
        db.execute(
            """INSERT INTO queue_items(id,branch_id,position,state,question,choice_json,target_run_id,created_at,updated_at)
               VALUES(?,?,1,'guided','old','{"harness_id":"fake","model":"m","effort":null,"response_verbosity":"balanced","approval":"auto","search":false,"development_id":null,"title_config":null,"branch_summary":null}',?,'t','t')""",
            (qid, bid, rid0),
        )
        db.execute(
            "INSERT INTO run_guidance(run_id,ordinal,item_id,delivery,accepted_at) VALUES(?,1,?,'observed','t')",
            (rid0, qid),
        )
    upgraded = owned_library.prepare_library(legacy, owner)
    assert upgraded["source_version"] == "0017"
    assert upgraded["schema_version"] == owned_library.VERSION
    with closing(sqlite3.connect(legacy)) as db:
        assert db.execute(
            "SELECT answer_offset FROM run_guidance WHERE run_id=?", (rid0,)
        ).fetchone() == (0,)


def test_selected_path_is_only_display_metadata(ui):
    b = ui.root()
    text = "📁src/ src/"
    spans = [{"start": 6, "end": 10, "kind": "directory"}]
    body = dict(**COMBO, question=text, tip_version_id=None, path_spans=spans)
    endpoint = f"branches/{b}/questions"
    ui.post(endpoint, dict(body, path_spans=spans * 2), 422)
    r = ui.post(endpoint, body)
    run = ui.wait("runs/" + r["run_id"])
    assert run["path_spans"] == spans
    turn = ui.branch(b)["turns"][0]
    assert turn["question_text"] == text and turn["path_spans"] == spans
    assert not turn["question_files"]["attachments"]
    assert ui.agent.calls[-1][-1].count(text) == 1

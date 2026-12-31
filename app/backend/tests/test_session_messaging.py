import json

import pytest
from test_api import COMBO, Browser
from test_question_queue import wait_for

from db import Fault, task_check
from session_messaging import store
from session_messaging.bridge import invoke


@pytest.fixture
def ui(tmp_path):
    with Browser(tmp_path) as client:
        client.confirm()
        yield client


def share(ui, b, targets):
    return ui.post(
        f"branches/{b}/questions",
        dict(
            **COMBO,
            question="请联系引用的会话",
            references=targets,
            tip_version_id=ui.branch(b)["current_tip_version_id"],
        ),
    )


def tool(ui, run, name, **args):
    jobs = ui.app.state.jobs

    async def execute():
        ticket = jobs.tickets[run["run_id"]]
        task_check.set(ticket.check)
        return await invoke(ticket, name, args)

    wait_for(lambda: ui.get("runs/" + run["run_id"])["status"] == "running")
    return ui.http.portal.call(execute)


def test_send_reply_and_revoke(ui):
    a, b, c = ui.root(), ui.root(), ui.root()
    ui.http.patch(
        f"branches/{b}/preferences",
        json={
            "harness_id": "fake",
            "model": "fixed",
            "effort": None,
            "preference_revision": ui.branch(b)["preference_revision"],
        },
    ).raise_for_status()
    rows = {row["address"]: row for row in ui.get("branches")}
    assert {a, b, c} <= rows.keys()
    assert rows[b]["model"] == {"native_id": "fixed"}
    ui.agent.delay = 0.15
    first = share(ui, a, [b, c])
    refs = json.loads(tool(ui, first, "list_references"))
    assert not ui.branch(b)["turns"]
    with pytest.raises(Fault):
        tool(ui, first, "list_references", sender=c)
    draft = ui.post(f"branches/{b}/drafts", {"kind": "question"}, 201)
    ui.http.patch(
        "drafts/" + draft["draft_id"],
        headers={"If-Match": str(draft["draft_revision"])},
        json={"question": "保留草稿"},
    ).raise_for_status()
    tool(
        ui,
        first,
        "send_message",
        to=refs[0]["reference"],
        content="一\n二\n三\n四",
        references=[refs[1]["reference"]],
    )
    turn = wait_for(lambda: ui.branch(b)["turns"])[0]
    incoming = turn["question_files"]["session_message"]
    assert incoming["direction"] == "received"
    assert incoming["model"] == {"native_id": COMBO["model"]}
    assert incoming["project"] == rows[a]["project"]
    assert incoming["icon_color"] == rows[a]["icon_color"]
    assert "remote_device" not in incoming
    assert incoming["reference_sessions"][0]["project"] == rows[c]["project"]
    assert ui.get(f"branches/{b}/drafts")[0]["question"] == "保留草稿"
    reply = turn["answer_versions"][0]
    targets = ui.get(f"branches/{b}/references")
    assert {t["address"] for t in targets} == {a, c}
    tool(ui, reply, "send_message", to=targets[0]["reference"], content="收到")
    url = f"branches/{b}/references/" + targets[1]["reference"]
    ui.http.delete(url).raise_for_status()
    with pytest.raises(Fault):
        tool(ui, reply, "send_message", to=targets[1]["reference"], content="撤销")
    assert ui.wait("runs/" + first["run_id"])["status"] == "completed"
    assert ui.wait("runs/" + reply["run_id"])["status"] == "completed"
    first_turn = ui.branch(a)["turns"][0]
    shared = first_turn["question_files"]["session_message"]
    assert shared["reference_sessions"][0]["model"] == {"native_id": "fixed"}
    assert shared["reference_sessions"][0]["icon_color"] == rows[b]["icon_color"]
    original = first_turn["answer_versions"][0]
    assert original["sent_messages"][0]["content"] == "一\n二\n三\n四"
    assert original["sent_messages"][0]["model"] == {"native_id": "fixed"}
    assert original["sent_messages"][0]["project"] == rows[b]["project"]
    response = original["guidance"][0]["session_message"]
    assert response["content"] == "收到"
    assert response["model"] == {"native_id": "fixed"}
    assert response["project"] == rows[b]["project"]
    assert len(ui.branch(a)["turns"]) == 1


def test_replayed_send_does_not_wake_peer_again(ui):
    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.4
    first = share(ui, a, [b])
    ref_b = ui.get(f"branches/{a}/references")[0]["reference"]
    original = {"to": ref_b, "content": "ping"}
    assert "无需等待回执" in tool(ui, first, "send_message", **original)
    assert "无需再发" in tool(ui, first, "send_message", **original)
    ui.wait("runs/" + first["run_id"])
    received = wait_for(lambda: ui.branch(b)["turns"])[0]
    ui.wait("runs/" + received["answer_versions"][0]["run_id"])

    reply = ui.submit(b, "明确授权回信一次")
    ref_a = ui.get(f"branches/{b}/references")[0]["reference"]
    tool(ui, reply, "send_message", to=ref_a, content="pong")
    auto = wait_for(lambda: ui.branch(a)["active_run"])
    assert "无需再发" in tool(ui, auto, "send_message", **original)
    ui.wait("runs/" + auto["run_id"])
    ui.wait("runs/" + reply["run_id"])

    outgoing = [
        m["content"]
        for branch in (a, b)
        for turn in ui.branch(branch)["turns"]
        for answer in turn["answer_versions"]
        for m in answer.get("sent_messages", [])
    ]
    assert outgoing == ["ping", "pong"]
    assert len(ui.branch(b)["turns"]) == 2

    explicit = ui.submit(a, "把同样的消息再发一次")
    assert "无需等待回执" in tool(ui, explicit, "send_message", **original)
    repeated = wait_for(
        lambda: next(
            (t for t in ui.branch(b)["turns"][2:] if t["question_text"] == "ping"),
            None,
        )
    )
    assert repeated["question_files"]["session_message"]["direction"] == "received"


def test_inherit_only_current_references_at_fork(ui):
    a, b = ui.root(), ui.root()
    before = ui.ask(a, "before")
    after = share(ui, a, [b])
    ui.wait("runs/" + after["run_id"])

    def inherited(turn):
        branch = ui.child(turn, "fork")["branch_id"]
        return [t["address"] for t in ui.get(f"branches/{branch}/references")]

    assert not inherited(before)
    assert inherited(after) == [b]
    ref = ui.get(f"branches/{a}/references")[0]["reference"]
    ui.http.delete(f"branches/{a}/references/{ref}").raise_for_status()
    assert not inherited(after)


def test_inbox_dedup_deadline_and_restart(tmp_path):
    import time

    from db import uid

    with Browser(tmp_path) as ui:
        ui.confirm()
        a, b = ui.root(), ui.root()
        run = ui.ask(a, "start")
        db = ui.handle.db

        def seed(d):
            epoch = json.loads(
                d.value(
                    "SELECT execution_json FROM requests WHERE result_id=?",
                    run["run_id"],
                )
            )["task_epoch"]

            def mail():
                return {
                    "id": uid(),
                    "source": store.local(d, a),
                    "target": store.local(d, b),
                    "content": "hello",
                    "references": [],
                }

            for at in (0, 10, 25):
                msg = mail()
                store.receive(d, msg, epoch, "local")
                d.execute(
                    "UPDATE session_mail SET state='started',wake=? WHERE state='inbox'",
                    at,
                )
            assert store.window(d, b, a, 40) == 60
            assert store.window(d, b, a, 60) is None
            assert store.window(d, a, b, 40) is None
            d.execute("UPDATE session_mail SET wake=wake+?", time.time() - 59.4)
            msg = mail()
            assert store.receive(d, msg, epoch, "local") == "accepted"
            assert store.receive(d, msg, epoch, "local", cancel=True) == "accepted"
            assert d.value("SELECT COUNT(*) FROM session_mail WHERE state='inbox'") == 1
            return msg, epoch

        msg, epoch = ui.http.portal.call(db.call, seed)
    with Browser(tmp_path) as restarted:
        turn = wait_for(lambda: restarted.branch(b)["turns"])[0]
        restarted.wait("runs/" + turn["answer_versions"][0]["run_id"])
        assert (
            restarted.http.portal.call(
                restarted.handle.db.call, store.receive, msg, epoch, "local"
            )
            == "accepted"
        )
        assert len(restarted.branch(b)["turns"]) == 1


def test_stopped_user_queue_remains_paused(ui):
    from test_question_queue import add

    a, b = ui.root(), ui.root()
    ui.agent.delay = 0.25
    task = ui.submit(b, "stop")
    add(ui, b, "leave queued", task["run_id"])
    ui.post("runs/" + task["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
    ui.wait("runs/" + task["run_id"])
    start = share(ui, a, [b])
    ref = ui.get(f"branches/{a}/references")[0]["reference"]
    tool(ui, start, "send_message", to=ref, content="new mail")
    wait_for(lambda: len(ui.branch(b)["turns"]) == 2)
    queue = ui.get(f"branches/{b}/question-queue")
    assert queue["paused"] and queue["items"][0]["question"] == "leave queued"

import asyncio
import time
from threading import Event

from test_api import COMBO, Browser

from db import uid


def send(ui, chat, text, files=None):
    data = {
        "revision": chat["revision"],
        "operation": uid(),
        "files": files or [],
        "draft": dict(harness_id="fake", **COMBO, question=text),
    }
    url = f"side-chats/{chat['id']}/turns"
    result = ui.post(url, data)
    assert ui.post(url, data)["turns"][-1]["id"] == result["turns"][-1]["id"]
    return result


def wait(ui, chat):
    for _ in range(100):
        state = ui.get(f"side-chats/{chat['id']}")
        if state["turns"][-1]["status"] != "running":
            return state
        time.sleep(0.02)
    raise AssertionError("side answer did not settle")


def test_active_snapshot_and_delete(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        b = ui.root()
        release = Event()
        stream = ui.agent.stream

        async def controlled(prompt, delta, *args):
            if prompt.endswith("main-first"):
                delta("visible-prefix")
                while not release.is_set():
                    await asyncio.sleep(0.01)
                delta("late-output")
            else:
                await stream(prompt, delta, *args)

        ui.agent.stream = controlled
        main = ui.submit(b, "main-first")
        url = f"branches/{b}/side-chats"
        a = ui.post(url, {}, 201)
        btab = ui.post(url, {}, 201)
        for _ in range(100):
            if "visible-prefix" in ui.get("runs/" + main["run_id"])["text"]:
                break
            time.sleep(0.01)
        a = send(ui, a, "side-only")
        assert a["origin"]["running"]
        btab = send(ui, btab, "other")
        ui.http.delete(f"side-chats/{btab['id']}").raise_for_status()
        result = wait(ui, a)
        assert result["turns"][-1]["status"] == "completed", result
        release.set()
        assert ui.wait("runs/" + main["run_id"])["status"] == "completed"
        ui.ask(b, "main-later")
        result = wait(ui, send(ui, result, "follow-up"))
        prompt = next(p for _, _, _, p in ui.agent.calls if "follow-up" in p)
        assert "main-first" in prompt and "side-only" in prompt
        assert "visible-prefix" in prompt and "late-output" not in prompt
        assert "main-later" not in prompt and "other" not in prompt
        assert ui.http.get(f"side-chats/{btab['id']}").status_code == 404
        assert ui.branch(b)["current_tip_version_id"] != main["answer_version_id"]


def test_resume_files_stop_and_backup(tmp_path):
    from project_export import connection

    with Browser(tmp_path) as ui:
        ui.confirm()
        b = ui.root()
        ui.ask(b, "main")
        chat = ui.post(f"branches/{b}/side-chats", {}, 201)
        path = f"side-chats/{chat['id']}"
        draft = dict(harness_id="fake", **COMBO, question="pending")
        ui.http.patch(path, json={"draft": draft, "revision": 0}).raise_for_status()
        assert (
            ui.http.patch(path, json={"draft": draft, "revision": 0}).status_code == 409
        )
        item = ui.post(path + "/uploads", {"name": "side.html", "size_bytes": 3}, 200)
        ui.http.put(
            path + "/uploads/" + item["id"] + "/content",
            content=b"abc",
            headers={"content-type": "application/octet-stream"},
        ).raise_for_status()
    with Browser(tmp_path) as ui:
        chat = ui.get(path)
        assert chat["draft"]["question"] == "pending"
        ui.agent.delay = 0.05
        result = send(ui, chat, "use file", [item["id"]])
        assert result["origin"]["number"] == 1 and not result["origin"]["running"]
        url = path + "/turns/" + result["turns"][-1]["id"]
        part = ui.get(url)
        assert not part.get("done")
        if not part["text"]:
            part = ui.get(url + "?after=" + part["after"] + "&offset=0")
        assert part["text"] and part["end"] == len(part["text"])
        assert "side.html" in ui.agent.calls[-1][3]
        assert "read_attachment" not in ui.agent.calls[-1][3]
        ui.http.post(url + "/stop", json={}).raise_for_status()
        ended = wait(ui, result)["turns"][-1]
        assert ended["status"] == "cancelled" and ended["answer"].startswith(
            part["text"]
        )
        assert ui.get(url)["turn"] == ended
        backup = ui.post("backups", status=200)
        with connection(
            ui.cfg.data / "backups" / backup["id"] / "learning.sqlite3"
        ) as d:
            for table in ("side_chats", "side_turns", "side_files", "attachments"):
                assert not d.value(f"SELECT 1 FROM {table}")
        assert ui.get(path)["files"]
        ui.http.delete(path).raise_for_status()
        ui.http.delete(path).raise_for_status()
        assert (
            ui.http.patch(path, json={"draft": draft, "revision": 2}).status_code == 404
        )


def test_quote_from_old_answer_uses_first_send_cutoff(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        branch = ui.root()
        first = ui.ask(branch, "earlier")
        chat = ui.post(f"branches/{branch}/side-chats", {}, 201)
        later = ui.ask(branch, "newer-before-side-send")
        quote = {
            "text": "old-selection",
            "branch_id": branch,
            "version": first["answer_version_id"],
        }
        draft = {
            "harness_id": "fake",
            **COMBO,
            "question": "revisit",
            "quotes": [quote],
        }
        result = ui.post(
            f"side-chats/{chat['id']}/turns",
            {"operation": uid(), "draft": draft, "revision": 0},
        )
        assert wait(ui, result)["origin"]["version"] == later["answer_version_id"]
        prompt = next(p for _, _, _, p in ui.agent.calls if "revisit" in p)
        assert "newer-before-side-send" in prompt and "old-selection" in prompt
        assert len(ui.branch(branch)["turns"]) == 2

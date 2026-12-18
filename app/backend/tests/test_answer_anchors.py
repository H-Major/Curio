"""AC-01a: answer-only branches and selection branches on the same path."""

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from alembic import command
from alembic.config import Config
from test_api import COMBO, Browser

from db import ROOT, Settings, migrate, uid
from maintenance import Backups


def answer(run):
    return {"kind": "answer", "message_version_id": run["answer_version_id"]}


def selection(run):
    return {
        "message_version_id": run["answer_version_id"],
        "start_offset": 0,
        "end_offset": 2,
        "exact_text": "递归",
        "prefix": "",
        "suffix": " 🌱",
        "normalization_version": 1,
    }


def fork(ui, run, question, *, anchor=None, title=""):
    parent = run["branch_id"]
    path = f"branches/{parent}/children"
    body = dict(
        **COMBO,
        question=question,
        revision=ui.branch(parent)["revision"],
        title=title,
        anchor=anchor or answer(run),
    )
    key = uid()
    request = ui.post(path, body, key=key)
    assert ui.post(path, body, key=key) == request
    if anchor:
        # The same pre-0010 selection key also accepts an explicit discriminator.
        explicit = dict(body, anchor=dict(anchor, kind="selection"))
        assert ui.post(path, explicit, key=key) == request
        assert (
            ui.post(path, dict(body, anchor=answer(run)), 409, key)["code"]
            == "KEY_CONFLICT"
        )
    ready = ui.wait("requests/" + request["request_id"])
    assert ready["status"] == "ready", ready
    return ui.wait("runs/" + ready["run_id"])


def test_mixed_branches_context_protection_and_restore(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        a = ui.root()
        a1 = ui.ask(a, "A1")
        ui.agent.response = "递归 🌱 A2-完整回答"
        a2 = ui.ask(a, "A2-问题")
        ui.agent.response = "递归 🌱 A3-未来内容"
        ui.ask(a, "A3")
        ui.agent.response = "递归 🌱 子回答"
        title = "从  当前问题  出发，继续追问更长的问题🌱"
        first = fork(ui, a2, title)
        b = first["branch_id"]
        assert first["status"] == "completed"
        assert ui.branch(b)["title"] == " ".join(title.split())[:18] + "…"
        source = ui.branch(b)["source"]
        assert source["parent_branch_id"] == a
        assert source["anchor"]["kind"] == "answer"
        assert set(source["anchor"]) == {
            "kind",
            "message_version_id",
            "id",
            "child_branch_id",
            "child_branch_title",
            "created_at",
        }
        assert source["anchor"]["message_version_id"] == a2["answer_version_id"]
        assert ui.get(f"branches/{b}/preview")["source_quote"] is None
        prompt = ui.agent.calls[-1][-1]
        assert not ui.agent.summaries and "历史摘要" not in prompt
        assert "历史原文" in prompt and "A1" in prompt
        assert "A3" not in prompt and "划词片段" not in prompt and "四段" not in prompt
        assert prompt.count("A2-问题") == prompt.count("A2-完整回答") == 1
        assert (
            ui.regen(a1, 409)["code"]
            == ui.regen(a2, 409)["code"]
            == "HAS_DESCENDANT_ANCHOR"
        )
        c = fork(ui, a2, "C", anchor=selection(a2))["branch_id"]
        assert "划词片段\n递归" in ui.agent.calls[-1][-1]
        assert ui.get(f"branches/{c}/preview")["source_quote"] is not None
        d = fork(ui, a2, "D", title="手动标题")["branch_id"]
        assert ui.branch(d)["title"] == "手动标题"
        anchors = ui.get("versions/" + a2["answer_version_id"])["version"]["anchors"]
        assert {x["child_branch_id"]: x["kind"] for x in anchors} == {
            b: "answer",
            c: "selection",
            d: "answer",
        }
        grandchild = ui.fork(first, "下一层")["branch_id"]
        snapshot = ui.get(f"projects/{ui.pid}/export")
        assert snapshot["export_version"] == 4
        exported = {
            n["id"]: n["source_anchor"] for n in snapshot["trees"][0]["branches"]
        }
        assert exported[b] == source["anchor"] and exported[a] is None
        assert exported[c]["exact_text"] == "递归"
        backup = ui.post("backups", status=200)
        for child in (c, b, d):
            assert ui.regen(a2, 409)["code"] == "HAS_DESCENDANT_ANCHOR"
            rev = ui.branch(child)["revision"]
            ui.http.delete(
                f"branches/{child}", headers={"If-Match": str(rev)}
            ).raise_for_status()
        assert ui.wait("runs/" + ui.regen(a2)["run_id"])["status"] == "completed"
        ui.post(f"backups/{backup['id']}/restore", {"confirm": True}, 200)

    with Browser(tmp_path) as ui:
        assert ui.branch(b)["source"] == source
        assert ui.branch(grandchild)["source"]["parent_branch_id"] == b
        ui.ask(b, "重启后续问")
        prompt = ui.agent.calls[-1][-1]
        assert "A3" not in prompt and "划词片段" not in prompt
        assert prompt.count("A2-完整回答") == 1 and "重启后续问" in prompt
        assert ui.regen(a1, 409)["code"] == "HAS_DESCENDANT_ANCHOR"


def test_no_selection_retry_and_auxiliary_title(tmp_path, monkeypatch):
    with Browser(tmp_path) as ui:
        ui.confirm()
        titles = []

        async def save_title(prompt, *_):
            titles.append(prompt)
            return "新标题"

        monkeypatch.setattr(ui.agent, "private_prompt", save_title)
        ui.http.patch(
            "settings", json={"auxiliary_model": "fixed", "auxiliary_effort": None}
        ).raise_for_status()
        a1 = ui.ask(ui.root(), "来源问题内容")
        monkeypatch.setattr(ui.agent, "failure", "CONTEXT_FULL")
        failed = fork(ui, a1, "我的首问")
        assert failed["status"] == "failed"
        assert not ui.agent.summaries
        assert len(titles) == 1 and "我的首问" in titles[0]
        assert "选文" not in titles[0] and "来源问题内容" not in titles[0]
        assert ui.branch(failed["branch_id"])["title"] == "新标题"
        prompt = ui.agent.calls[-1][-1]
        assert "划词片段" not in prompt
        ui.agent.failure = None
        retry = ui.post("runs/" + failed["run_id"] + "/retry")
        assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
        assert ui.agent.calls[-1][-1] == prompt


def test_unsubmitted_child_does_not_protect_the_answer_or_follow_regeneration(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        parent = ui.root()
        run = ui.ask(parent, "来源")
        anchor = answer(run)
        draft = ui.post(
            f"branches/{parent}/drafts", {"kind": "child", "anchor": anchor}, 201
        )
        url = "drafts/" + draft["draft_id"]
        updated = (
            ui.http.patch(
                url,
                json={"question": "原稿"},
                headers={"If-Match": str(draft["draft_revision"])},
            )
            .raise_for_status()
            .json()
        )
        assert ui.wait("runs/" + ui.regen(run)["run_id"])["status"] == "completed"
        item = ui.get(url)
        assert item["anchor"] == anchor and item["is_stale"]
        headers = {"If-Match": str(updated["draft_revision"])}
        rejected = ui.http.patch(url, json={"question": "修改"}, headers=headers)
        assert rejected.json()["code"] == "HISTORICAL_VERSION_READ_ONLY"
        assert ui.get(url)["question"] == "原稿"
        ui.http.delete(url, headers=headers).raise_for_status()
        assert not ui.get(f"trees/{ui.branch(parent)['tree_id']}/child-drafts")


def test_child_index_excludes_empty_inputs_and_consumed_drafts(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        parent = ui.root()
        run = ui.ask(parent, "来源")
        branch = ui.branch(parent)
        index = f"trees/{branch['tree_id']}/child-drafts"
        url = f"branches/{parent}/drafts"
        draft = ui.post(url, {"kind": "child", "anchor": answer(run)}, 201)
        ordinary = ui.post(url, {"kind": "question"}, 201)

        def patch(d, text):
            return (
                ui.http.patch(
                    f"drafts/{d['draft_id']}",
                    json={"question": text},
                    headers={"If-Match": str(d["draft_revision"])},
                )
                .raise_for_status()
                .json()
            )

        patch(ordinary, "父会话的草稿")
        draft = patch(draft, "\t\r\n\ufeff\u3000\xa0")
        assert ui.get(index) == []
        draft = patch(draft, "首问")
        assert ui.get(index) == [
            {
                k: draft[k]
                for k in ("branch_id", "draft_id", "draft_revision", "updated_at")
            }
        ]
        assert ui.branch(parent)["revision"] == branch["revision"]
        accepted = ui.post(
            f"branches/{parent}/children",
            dict(
                **COMBO,
                question="首问",
                anchor=answer(run),
                revision=branch["revision"],
                draft_id=draft["draft_id"],
                draft_revision=draft["draft_revision"],
                attachment_ids=[],
                focus_attachment_ids=[],
            ),
        )
        ready = ui.wait("requests/" + accepted["request_id"])
        assert ready["status"] == "ready"
        assert ui.branch(ready["branch_id"])["title"] == "首问…"
        assert not ui.get(index)
        assert ui.get(url)[0]["draft_id"] == ordinary["draft_id"]


def test_strict_anchor_shapes_and_draft_isolation(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        parent = ui.root()
        a = ui.ask(parent, "A")
        other = ui.ask(ui.root(), "其他父节点")
        draft_url = f"branches/{parent}/drafts"
        url = f"branches/{parent}/children"
        body = dict(**COMBO, revision=ui.branch(parent)["revision"], question="Q")
        ui.post(url, dict(body, anchor=answer(a), question="  "), 422)
        ui.agent.delay = 0.1
        pending = ui.submit(parent, "未完成")
        ui.post(url, dict(body, anchor=answer(pending)), 422)
        ui.post("runs/" + pending["run_id"] + "/cancel", {"displayed_seq": 0}, 200)
        ui.wait("runs/" + pending["run_id"])
        for invalid in (
            None,
            {},
            {"message_version_id": a["answer_version_id"]},
            answer(other),
            answer(pending),
            dict(answer(a), message_version_id=a["question_version_id"]),
            dict(answer(a), exact_text=None),
            dict(selection(a), kind="answer"),
            dict(selection(a), end_offset=0, exact_text=""),
            dict(selection(a), exact_text=""),
        ):
            ui.post(url, dict(body, anchor=invalid), 422)
            ui.post(draft_url, {"kind": "child", "anchor": invalid}, 422)
        assert not ui.get(draft_url)
        first = ui.post(draft_url, {"kind": "child", "anchor": answer(a)}, 201)
        assert first["anchor"] == answer(a)
        assert ui.post(draft_url, {"kind": "child", "anchor": answer(a)}, 200) == first
        second = ui.post(draft_url, {"kind": "child", "anchor": selection(a)}, 201)
        assert first["draft_id"] != second["draft_id"]
        index = f"trees/{ui.branch(parent)['tree_id']}/child-drafts"
        assert not ui.get(index)
        links = {}
        for draft in (first, second):
            path = f"drafts/{draft['draft_id']}/uploads/{uid()}"
            content = draft["anchor"]["kind"].encode()
            ui.http.put(
                path, json={"name": "file.txt", "size_bytes": len(content)}
            ).raise_for_status()
            res = ui.http.put(path + "/content", content=content).raise_for_status()
            links[draft["draft_id"]] = {
                "draft_id": draft["draft_id"],
                "draft_revision": int(res.headers["X-Draft-Revision"]),
                "attachment_ids": [res.json()["attachment"]["attachment_id"]],
                "focus_attachment_ids": [],
            }
        rows = ui.get(index)
        assert [row["draft_id"] for row in rows] == [
            second["draft_id"],
            first["draft_id"],
        ]
        assert set(rows[0]) == {"branch_id", "draft_id", "draft_revision", "updated_at"}
        assert not ui.get(
            f"trees/{ui.branch(other['branch_id'])['tree_id']}/child-drafts"
        )
        wrong = dict(body, anchor=answer(a), **links[second["draft_id"]])
        assert ui.post(url, wrong, 422)["code"] == "INVALID_ANCHOR"
        ui.http.delete(
            "drafts/" + first["draft_id"],
            headers={"If-Match": str(links[first["draft_id"]]["draft_revision"])},
        ).raise_for_status()
        assert ui.get(index) == rows[:1]
        remaining = ui.get(draft_url)
        assert len(remaining) == 1 and remaining[0]["draft_id"] == second["draft_id"]
        assert (
            remaining[0]["uploads"][0]["attachment"]["attachment_id"]
            == links[second["draft_id"]]["attachment_ids"][0]
        )


def test_0009_migration_preserves_selection_draft_and_legacy_replay(tmp_path):
    cfg = Settings(data=tmp_path)
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["path"] = cfg.path
    command.upgrade(config, "0009")
    old = selection({"answer_version_id": "v"})
    request = dict(**COMBO, title="C", question="Q", revision=1, anchor=old)
    digest = hashlib.sha256(
        json.dumps(["children", "a", request], sort_keys=True).encode()
    ).hexdigest()
    backups = Backups(cfg)
    blob = uid()
    backups.store.object_path(blob).write_bytes(b"abc")
    with closing(sqlite3.connect(cfg.path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(
            "INSERT INTO trees(id,title,created_at,updated_at,project_id,position) SELECT 't','A','','',id,0 FROM projects"
        )
        db.execute("""INSERT INTO branches(id,tree_id,parent_id,title,created_at,updated_at,harness_id)
            VALUES ('a','t',NULL,'A','','','fake'),('c','t','a','C','','','fake')""")
        db.execute("INSERT INTO messages VALUES('q','a','user',NULL,'')")
        db.execute("INSERT INTO message_versions VALUES('qv','q',1,'问题','问题',1,'')")
        db.execute("INSERT INTO messages VALUES('m','a','assistant','qv','')")
        db.execute(
            "INSERT INTO message_versions VALUES('v','m',1,'递归 🌱','递归 🌱',1,'')"
        )
        db.execute("UPDATE branches SET active_tip_id='v' WHERE id='a'")
        db.execute("""INSERT INTO runs(id,branch_id,question_version_id,answer_version_id,planned_id,
                   message_id,status,search_enabled,created_at,updated_at)
                   VALUES ('run','a','qv','v','v','m','completed',0,'','')""")
        db.execute(
            "INSERT INTO anchors VALUES('c','original','v',0,2,'递归','',' 🌱',1,'')"
        )
        db.execute(
            """INSERT INTO requests(id,key,operation,payload_hash,state,parent_id,created_at)
            VALUES('legacy','old-key','children',?,'ready','a',''),('lock','another','children','','preparing','a','')""",
            (digest,),
        )
        db.execute("""INSERT INTO drafts(id,branch_id,kind,anchor_version_id,start_offset,end_offset,
            exact_text,prefix,suffix,normalization_version,question,title,draft_revision,updated_at,preparing_request_id,harness_id)
            VALUES ('d','a','child','v',0,2,'递归','',' 🌱',1,'草稿','标题',5,'','lock','fake')""")
        db.execute(
            "INSERT INTO drafts(id,branch_id,kind,updated_at) VALUES ('ordinary','a','question','')"
        )
        db.execute(
            "INSERT INTO draft_uploads VALUES('up','d','a.txt',3,'ready',NULL,'','')"
        )
        db.execute(
            "INSERT INTO attachment_blobs VALUES(?,?,3,'available','')",
            (blob, hashlib.sha256(b"abc").hexdigest()),
        )
        db.execute(
            "INSERT INTO attachments VALUES('file',?,'a.txt','txt','text/plain','text','','up')",
            (blob,),
        )
        db.execute("INSERT INTO draft_focus VALUES ('d','file')")
    backup = backups.create()
    migrate(cfg.path)
    with closing(sqlite3.connect(cfg.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.execute(
            "SELECT anchor_kind,preparing_request_id,draft_revision FROM drafts WHERE id='d'"
        ).fetchone() == ("selection", "lock", 5)
        assert db.execute(
            "SELECT anchor_kind FROM drafts WHERE id='ordinary'"
        ).fetchone() == (None,)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE drafts SET anchor_kind='answer' WHERE id='d'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE drafts SET normalization_version=NULL WHERE id='d'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE anchors SET anchor_kind='answer'")
        with pytest.raises(sqlite3.IntegrityError, match="invalid anchor"):
            db.execute(
                "INSERT INTO anchors(child_branch_id,id,message_version_id,created_at,anchor_kind) VALUES('c','new','qv','','answer')"
            )
    with Browser(tmp_path) as ui:
        for restore in (False, True):
            if restore:
                ui.post(f"backups/{backup['id']}/restore", {"confirm": True}, 200)
            assert ui.branch("c")["source"]["anchor"]["id"] == "original"
            assert ui.branch("c")["source"]["anchor"]["exact_text"] == "递归"
            saved = ui.get("drafts/d")
            assert saved["anchor"] == dict(old, kind="selection")
            assert saved["title"] == "标题" and saved["question"] == "草稿"
            assert saved["uploads"][0]["attachment"]["attachment_id"] == "file"
            assert saved["focus_attachment_ids"] == ["file"]
            assert (
                ui.post("branches/a/children", request, key="old-key")["request_id"]
                == "legacy"
            )

import hashlib
import json

from context import first, fit, rebuild
from db import ACTIVE, now, require, uid
from maintenance import preferences
from records import PathView, active, bump, error, question, run_row, version, visible
from sessions import bind
from titles import source


def recover(d):
    d.execute(
        f"update runs set status='interrupted',seq=seq+1,updated_at=? where status in {ACTIVE}",
        now(),
    )
    d.execute(
        "update requests set state='failed',error_code='CODEX_UNREACHABLE' where state='preparing'"
    )
    d.execute("update sessions set state='stale'")
    return preferences(d)


def accepted(d, req):
    if req["operation"] == "children":
        return {"request_id": req["id"], "status": "preparing"}
    r = d.get("runs", req["result_id"])
    return {
        "run_id": r["id"],
        "branch_id": r["branch_id"],
        "question_message_id": d.get("message_versions", r["question_version_id"])[
            "message_id"
        ],
        "question_version_id": r["question_version_id"],
        "answer_version_id": r["planned_id"],
    }


def request_status(d, i):
    req = d.get("requests", i)
    r = d.get("runs", req["result_id"]) if req["result_id"] else {}
    return {
        "request_id": i,
        "status": req["state"],
        "tree_id": d.get("branches", req["parent_id"])["tree_id"],
        "branch_id": r.get("branch_id"),
        "run_id": req["result_id"],
        "revision": req["revision"],
        "error": error(req["error_code"]),
    }


def enqueue(d, req, b, q, target, combo):
    ts = now()
    rid = uid()
    d.insert(
        "runs",
        id=rid,
        question_version_id=q,
        branch_id=b,
        previous_tip=d.get("branches", b)["active_tip_id"],
        target=target,
        message_id=d.value(
            "select id from messages where role='assistant' and predecessor_version_id=?",
            q,
        ),
        planned_id=uid(),
        status="queued",
        model=combo[0],
        effort=combo[1],
        search_enabled=combo[2],
        created_at=ts,
        updated_at=ts,
    )
    d.update("requests", req, state="ready", result_id=rid)
    d.update("branches", b, updated_at=ts)
    return run_row(d, rid)


def admit(d, provider, budget, op, i, data, key):
    digest = hashlib.sha256(
        json.dumps([op, i, data], sort_keys=True).encode()
    ).hexdigest()
    old = d.rows("select * from requests where key=?", key)
    if old:
        require(old[0]["payload_hash"] == digest, "KEY_CONFLICT")
        return accepted(d, old[0]), None
    prefs = preferences(d)
    require(prefs["first_use_confirmed"], "MODEL_UNAVAILABLE", 503)
    target = None
    q = None
    b = i
    if op == "retry":
        r = d.get("runs", i)
        b = r["branch_id"]
        q, target = r["question_version_id"], r["target"]
        combo = r["model"], r["effort"], r["search_enabled"]
    else:
        if op == "regenerate":
            b = d.get("messages", i)["branch_id"]
            target = data["answer_version_id"]
            q = d.value("select id from message_versions where message_id=?", i)
        combo = (
            data.get("model", prefs["model"]),
            data.get("effort", prefs["effort"]),
            prefs["search_enabled"],
        )
    provider.validate(*combo[:2])
    p = PathView(d, b)
    req = uid()
    d.insert(
        "requests",
        id=req,
        key=key,
        payload_hash=digest,
        operation=op,
        parent_id=b,
        state="preparing",
        created_at=now(),
    )
    if op == "children":
        history, source = p.validate(data["anchor"])
        require(
            d.get("trees", p.b["tree_id"])["revision"] == data["revision"],
            "REVISION_CONFLICT",
        )
        room = budget - len(fit(first("", source, data["question"]), budget).encode())
        return accepted(d, d.get("requests", req)), (b, data, combo, history, room)
    require(not active(d, b), "BRANCH_BUSY")
    if op == "retry":
        r = d.get("runs", i)
        require(
            visible(r) in ("failed", "cancelled", "interrupted")
            and p.tip == r["previous_tip"]
            and p.runs[-1]["id"] == i
        )
    if target is not None:
        require(
            target in p.path
            and p.versions[target]["predecessor_version_id"] == q
            and p.versions[target]["role"] == "assistant"
        )
        require(not d.protected(q), "HAS_DESCENDANT_ANCHOR")
    if op == "questions":
        require(p.tip == data["tip_version_id"])
        rebuild([], p.quote, data["question"], budget)
        q = question(d, b, data["question"], p.tip)
    require(q)
    run = enqueue(d, req, b, q, target, combo)
    if op == "questions" and p.b["created_at"] == p.b["updated_at"]:
        schedule_title(d, run, prefs)
    return accepted(d, d.get("requests", req)), run


def schedule_title(d, run, prefs):
    if prefs["auxiliary_model"]:
        run["title_job"] = (
            source(d, run["branch_id"]),
            prefs["auxiliary_model"],
            prefs["auxiliary_effort"],
        )


def commit_child(d, req, b, data, combo, summary, sid):
    p = PathView(d, b)
    p.validate(data["anchor"])
    t = p.b["tree_id"]
    info = bump(d, t, data["revision"])
    child = uid()
    d.insert(
        "branches",
        id=child,
        tree_id=t,
        parent_id=b,
        title=data["title"].strip()
        or " ".join(data["anchor"]["exact_text"].split())[:18] + "…",
        summary=summary,
        depth=p.b["depth"] + 1,
        created_at=now(),
        updated_at=now(),
    )
    d.insert(
        "anchors", id=uid(), child_branch_id=child, created_at=now(), **data["anchor"]
    )
    q = question(d, child, data["question"], None)
    bind(d, child, sid, None, combo[2])
    d.update("requests", req, revision=info["revision"])
    run = enqueue(d, req, child, q, None, combo)
    if not data["title"].strip():
        schedule_title(d, run, preferences(d))
    return run, t, info["revision"]


def plan(d, r, live, budget, force=False):
    b = r["branch_id"]
    p = PathView(d, b)
    q = p.versions[r["question_version_id"]]
    previous = q["predecessor_version_id"]
    sid = d.value(
        "select provider_session_id from sessions where branch_id=? and state='active' and path_tip_id is ? and search_enabled=?",
        b,
        previous,
        r["search_enabled"],
    )
    if force or sid != live:
        sid = None
    if not previous and p.source:
        prompt = first(p.b["summary"], p.source, q["body"])
    elif sid:
        prompt = q["body"]
    else:
        prompt = rebuild(p.history(previous), p.quote, q["body"], budget)
    return sid, fit(prompt, budget), previous


def finish(d, r):
    b = r["branch_id"]
    if r["status"] == "completed":
        require(d.get("branches", b)["active_tip_id"] == r["previous_tip"])
        v = r["planned_id"]
        version(d, r["message_id"], v, r["partial_text"])
        d.update("branches", b, active_tip_id=v, updated_at=now())
        d.execute(
            "update sessions set path_tip_id=?,last_remaining_percent=? where branch_id=? and state='active'",
            v,
            r.get("remaining_percent"),
            b,
        )
        r["answer_version_id"] = v
    else:
        d.execute("update sessions set state='stale' where branch_id=?", b)
    d.update(
        "runs",
        r["id"],
        **{
            k: r[k]
            for k in (
                "status",
                "partial_text",
                "seq",
                "answer_version_id",
                "error_code",
                "updated_at",
                "cancelled_by_user",
            )
        },
    )


def late_cancel(d, rid, seq):
    r = run_row(d, rid)
    if r["status"] == "completed" and seq < r["seq"] and not r["cancelled_by_user"]:
        b = r["branch_id"]
        require(
            d.get("branches", b)["active_tip_id"] == r["answer_version_id"]
            and not active(d, b)
        )
        require(not d.protected(r["question_version_id"]), "HAS_DESCENDANT_ANCHOR")
        d.update("branches", b, active_tip_id=r["previous_tip"])
        d.execute("update sessions set state='stale' where branch_id=?", b)
        d.update("runs", rid, cancelled_by_user=1, seq=r["seq"] + 1, updated_at=now())
        return run_row(d, rid), True
    return r, False

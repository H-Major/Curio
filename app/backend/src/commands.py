import hashlib
import json

import drafts
import path_spans
import project_choices
import sidebar_activity
from acp_proxy.history import CannotResume
from context import (
    BranchHistory,
    first,
    fit,
    format_materials_block,
    format_quoted_question,
    rebuild,
    with_response_verbosity,
)
from db import ACTIVE, Fault, now, remote_request, require, uid
from development import bindings
from maintenance import preferences
from question_queue import storage as followups
from records import (
    PathView,
    active,
    anchor_columns,
    batch_question_files,
    bump,
    error,
    mark_tree_used,
    pending_inputs,
    question,
    rename,
    revise_question,
    run_row,
    unread_event,
    version,
    visible,
)
from session_messaging import store as links
from sessions import bind
from timeline import store as timeline_store
from titles import source

MAX_NATIVE_IMAGES_PER_TURN = 4
MAX_NATIVE_IMAGE_TOTAL_BYTES = 12 * 1024 * 1024


def recover(d):
    if d.value("SELECT 1 FROM sqlite_schema WHERE name='side_chats'"):
        d.execute("UPDATE side_turns SET status='interrupted' WHERE status='running'")
        d.execute("DELETE FROM side_files WHERE attachment_id IS NULL")
    followups.recover(d)
    ts = now()
    d.execute(
        f"update runs set status=case when cancelled_by_user then 'cancelled' else 'interrupted' end,seq=seq+1,updated_at=? where status in {ACTIVE}",
        ts,
    )
    timeline_store.recover(d)
    # Unlock drafts tied to unfinished preparing requests
    locked = d.rows(
        """select dr.id from drafts dr join requests r on r.id=dr.preparing_request_id
           where r.state='preparing'"""
    )
    for row in locked:
        d.execute(
            "update drafts set preparing_request_id=null,draft_revision=draft_revision+1,updated_at=? where id=?",
            ts,
            row["id"],
        )
    d.execute(
        "update requests set state='failed',error_code='CODEX_UNREACHABLE' where state='preparing'"
    )
    # Mark interrupted in-flight uploads as failed so users can reselect/retry
    stale_uploads = d.rows(
        "select id, draft_id from draft_uploads where state in ('reserved','uploading')"
    )
    touched_drafts = set()
    for up in stale_uploads:
        d.update(
            "draft_uploads",
            up["id"],
            state="failed",
            error_code="UPLOAD_INTERRUPTED",
            updated_at=ts,
        )
        touched_drafts.add(up["draft_id"])
    for did in touched_drafts:
        d.execute(
            "update drafts set draft_revision=draft_revision+1,updated_at=? where id=?",
            ts,
            did,
        )
    d.execute("update sessions set state='stale'")
    return preferences(d)


def unlock_child_draft(d, req_id):
    followups.failed_prepare(d, req_id)
    ts = now()
    rows = d.rows("select id from drafts where preparing_request_id=?", req_id)
    for row in rows:
        d.execute(
            "update drafts set preparing_request_id=null,draft_revision=draft_revision+1,updated_at=? where id=?",
            ts,
            row["id"],
        )


def accepted(d, req):
    if req["operation"] == "children":
        return {"request_id": req["id"], "status": "preparing"}
    r = d.get("runs", req["result_id"])
    receipt = {
        "run_id": r["id"],
        "branch_id": r["branch_id"],
        "answer_version_id": r["planned_id"],
    }
    if req["operation"] != "questions":
        return receipt
    return {
        **receipt,
        "question_message_id": d.get("message_versions", r["question_version_id"])[
            "message_id"
        ],
        "question_version_id": r["question_version_id"],
    }


def resolve_receipt(d, branch, key, query):
    """Serialize close-if-absent with admit. Missing alone is never a rejection."""
    rows = d.rows("SELECT * FROM requests WHERE key=?", key)
    if rows:
        req = rows[0]
        require(
            req["parent_id"] == branch and req["operation"] == query.operation,
            "KEY_CONFLICT",
        )
        if req["error_code"] == "OPERATION_CLOSED":
            return {"status": "closed"}
        if query.operation.startswith("queue_"):
            from question_queue.service import receipt

            return receipt(d, req["id"])
        return {"status": "accepted", "receipt": accepted(d, req)}
    if not query.close_if_missing:
        return {"status": "missing"}
    # A non-digest sentinel also prevents older admit implementations from
    # ever treating this record as a successful replay.
    d.insert(
        "requests",
        id=uid(),
        key=key,
        operation=query.operation,
        parent_id=branch,
        payload_hash="closed",
        state="failed",
        error_code="OPERATION_CLOSED",
        created_at=now(),
    )
    return {"status": "closed"}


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


def enqueue(d, req, b, q, target, combo, response_verbosity):
    ts = now()
    rid = uid()
    d.insert(
        "runs",
        id=rid,
        harness_id=d.get("branches", b)["harness_id"],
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
        search_enabled=bool(combo[2]),
        response_verbosity=response_verbosity,
        created_at=ts,
        updated_at=ts,
    )
    d.update("requests", req, state="ready", result_id=rid)
    d.execute(
        "update branches set updated_at=?,read_version=event_version,unread_kind=null where id=?",
        ts,
        b,
    )
    row = run_row(d, rid)
    row.update(path_spans.fields(d.get("message_versions", q)))
    row["question_files"] = batch_question_files(d, [q])[q]
    d.emit(
        unread_event(
            d,
            b,
            include_status=True,
            last_visible_status="queued",
            active_run={
                "run_id": rid,
                "status": "queued",
                "visible_status": "queued",
                "has_pending_approval": False,
            },
        )
    )
    return row


def _canonical_payload(op, i, data):
    norm = dict(data)
    # Preserve pre-0010 idempotency keys for selections, including explicit ones.
    if op == "children" and norm["anchor"].get("kind") == "selection":
        norm["anchor"] = dict(norm["anchor"])
        del norm["anchor"]["kind"]
    if norm.get("focus_attachment_ids") is not None:
        norm["focus_attachment_ids"] = sorted(norm["focus_attachment_ids"])
    return hashlib.sha256(
        json.dumps([op, i, norm], sort_keys=True).encode()
    ).hexdigest()


def _extract_draft_tuple(data):
    keys = ("draft_id", "draft_revision", "attachment_ids", "focus_attachment_ids")
    present = [k for k in keys if data.get(k) is not None]
    if not present:
        return None
    require(len(present) == 4, "INVALID_ATTACHMENT_INPUT", 422)
    return (
        data["draft_id"],
        data["draft_revision"],
        list(data["attachment_ids"]),
        list(data["focus_attachment_ids"]),
    )


def defaults(provider, prefs):
    item = prefs["harness_preferences"].get(provider.harness_id, {})
    if default := item.get("default"):
        return default["model"], default["effort"]
    caps = provider.caps
    if caps["default_model"] in item.get("hidden_models", ()):
        return None, None
    return caps["default_model"], caps["default_effort"]


def remember_question(d, prefs, harness, choice, *, first_root=False):
    """Persist only the admitted answer choice, alongside its question and run."""
    items = prefs["harness_preferences"]
    item = items.get(harness, {"hidden_models": []})
    patch: dict = {} if prefs["first_use_confirmed"] else {"first_use_confirmed": True}
    if first_root:
        patch.update(last_root_harness_id=harness, last_root_combo=choice)
    if (
        choice
        and choice != item.get("default")
        and choice["model"] not in item["hidden_models"]
    ):
        patch["harness_preferences"] = {
            **items,
            harness: {**item, "default": choice},
        }
    if patch:
        preferences(d, patch)


def check_switch(d, path, data):
    if not data.get("origin"):
        return
    b = path.b["id"]
    require(not active(d, b), "BRANCH_BUSY")
    require(
        data.get("harness_id") and data["harness_id"] != path.b["harness_id"],
        "HARNESS_MISMATCH",
        422,
    )
    require(
        data.get("model")
        and (data.get("draft_id") or data.get("_queue"))
        and not data.get("title"),
        "VALIDATION_ERROR",
        422,
    )
    require(data["anchor"].get("kind") == "answer", "INVALID_ANCHOR", 422)
    require(
        path.tip and path.tip == data["anchor"]["message_version_id"],
        "REVISION_CONFLICT",
    )
    if item := data.get("_queue"):
        row = d.get("queue_items", item)
        require(
            row["branch_id"] == b
            and row["state"] == "preparing"
            and row["question"] == data["question"],
            "QUEUE_CHANGED",
        )
        return
    draft = d.get("drafts", data["draft_id"])
    require(
        all(
            draft[key] == data.get(key)
            for key in ("question", "harness_id", "model", "effort")
        )
        and path_spans.fields(draft).get("path_spans", []) == data.get("path_spans", [])
        and set(data["focus_attachment_ids"])
        == set(drafts.format_draft(d, draft, path)["focus_attachment_ids"]),
        "DRAFT_CONFLICT",
    )


def admit(d, scheduler, op, i, data, key):
    digest = _canonical_payload(op, i, data)
    old = d.rows("select * from requests where key=?", key)
    if old:
        require(old[0]["error_code"] != "OPERATION_CLOSED", "OPERATION_CLOSED")
    drafts.check_targets(
        d, op, i, data, replay=bool(old and old[0]["payload_hash"] == digest)
    )
    if old:
        require(old[0]["payload_hash"] == digest, "KEY_CONFLICT")
        return accepted(d, old[0]), None
    prefs = preferences(d)
    b = (
        d.get("runs", i)["branch_id"]
        if op == "retry"
        else d.get("messages", i)["branch_id"]
        if op == "regenerate"
        else i
    )
    node = d.get("branches", b)
    item = data.get("_queue")
    mail = data.get("_mail")
    network = getattr(scheduler, "network", None)
    if data.get("references"):
        data["_targets"] = links.selected(d, None if op=="children" else b, data["references"], network)
    if (
        not item
        and not mail
        and (op != "children" or data.get("origin"))
        and followups.pending(d, b)
    ):
        require(
            op == "retry"
            and node["queue_paused_reason"]
            and node["queue_after_run_id"] == i
            and not any(x["state"] != "waiting" for x in followups.pending(d, b)),
            "BRANCH_BUSY",
        )
    owner = node["harness_id"]
    selected = data.get("harness_id")
    require(owner, "HARNESS_REQUIRED", 422)
    if op == "questions" and node["parent_id"] is None and not node["active_tip_id"]:
        require(selected, "HARNESS_REQUIRED", 422)
    require(
        op == "children" or selected is None or selected == owner,
        "HARNESS_MISMATCH",
        422,
    )
    development = bindings.snapshot(d, node, data, op, i)
    harness = owner if selected is None else selected
    provider = (
        scheduler.resolve(harness, development=True)
        if development
        else scheduler.resolve(harness)
    )
    # An explicit submission confirms exactly the choice the composer displayed.
    require(
        development
        or prefs["first_use_confirmed"]
        or (op in ("questions", "children") and data.get("model")),
        "MODEL_CONFIRMATION_REQUIRED",
    )
    target = None
    q = None
    if op == "retry":
        r = d.get("runs", i)
        require(r.get("harness_id") in (None, owner), "HARNESS_MISMATCH", 422)
        b = r["branch_id"]
        q, target = r["question_version_id"], r["target"]
        combo = (
            r["model"],
            r["effort"],
            r["search_enabled"]
            and prefs["search_enabled"]
            and provider.supports_search(r["model"]),
        )
        verbosity = r["response_verbosity"]
    else:
        if op == "regenerate":
            b = d.get("messages", i)["branch_id"]
            target = data["answer_version_id"]
            q = d.value(
                "select id from message_versions where message_id=? order by ordinal desc limit 1",
                i,
            )
        if "model" in data:
            model, effort = data["model"], None
        elif provider.harness_id == owner and node["next_model"]:
            model, effort = node["next_model"], node["next_effort"]
        else:
            pid = d.value("SELECT project_id FROM trees WHERE id=?", node["tree_id"])
            saved = project_choices.read(d, pid).get("by_harness", {}).get(harness)
            if saved:
                model, effort = saved["model"], saved["effort"]
            else:
                model, effort = defaults(
                    provider.managed if development else provider, prefs
                )
            require(model, "MODEL_UNAVAILABLE", 422)
        combo = (
            model,
            data.get("effort", effort),
            prefs["search_enabled"] and provider.supports_search(model),
        )
        verbosity = data.get("response_verbosity") or prefs["response_verbosity"]
    queued = d.get("queue_items", item) if item else None
    previous_default = None
    if queued:
        frozen = json.loads(queued["choice_json"])
        previous_default = frozen.get("previous_default")
        require(
            not frozen["search"] or provider.supports_search(combo[0]),
            "SEARCH_UNAVAILABLE",
            422,
        )
        combo = (*combo[:2], frozen["search"])
        prefs = dict(
            prefs,
            title_config=frozen["title_config"],
            branch_summary=frozen["branch_summary"],
        )
    if op != "retry":
        scheduler.check_visible(provider, prefs, combo[0])
    provider.validate(*combo[:2])
    budget = scheduler.budget(combo[0], provider)
    p = PathView(d, b)
    req = uid()
    first_root = op == "questions" and node["parent_id"] is None and not p.versions
    name_root = not mail and first_root and node["title"] in ("新建对话", "新建会话")
    title = prefs["title_config"]
    if not name_root and (op != "children" or data.get("title", "").strip()):
        title = None
    execution = {
        "harness_id": provider.harness_id,
        "combo": combo,
        "remote": remote_request.get(),
        "title": title,
        "summary": None,
    }
    if not mail and op == "questions" and (inputs := pending_inputs(d, b, p.tip)):
        execution["cancelled_inputs"] = [item["run_id"] for item in inputs]
    if op != "children":
        require(not active(d, b), "BRANCH_BUSY")
    if op == "retry":
        require(
            visible(r) in ("failed", "cancelled", "interrupted")
            and p.tip == r["previous_tip"]
            and p.runs[-1]["id"] == i
        )
        if edit := data.get("edit"):
            require(target is None and q not in p.incoming)
            rebuild([], p.quote, format_quoted_question(edit["question"]), budget)
            revised = revise_question(d, p.versions[q], edit)
            if revised != q and (prior := p.cancelled.get(q)):
                execution["cancelled_inputs"] = [entry["run_id"] for entry in prior]
            q = revised
    choice = {"model": combo[0], "effort": combo[1]}
    if development:
        if combo[0] != bindings.DEFAULT:
            development.pop("native_model", None)
        execution["development"] = development
        if bindings.is_native(combo[0]) or (
            provider.managed.resolve(combo[0])[1].get("catalog_status") == "unconfirmed"
        ):
            choice = None
    elif hasattr(provider, "resolve"):
        # The opaque model ID also binds retries to this non-reusable identity.
        binding, model_info = provider.resolve(combo[0])
        execution["connection_id"] = binding.id
        if model_info.get("catalog_status") == "unconfirmed":
            choice = None
    admitted = now()
    choice_time = queued["created_at"] if queued else admitted
    d.insert(
        "requests",
        id=req,
        key=key,
        payload_hash=digest,
        execution_json=json.dumps(execution),
        operation=op,
        parent_id=b,
        state="preparing",
        created_at=admitted,
    )
    if op == "children":
        if item:
            d.update("queue_items", item, state="preparing", preparation_request_id=req)
        check_switch(d, p, data)
        history, source_info = p.validate(data["anchor"])
        d.update("requests", req, revision=data["revision"])
        require(
            d.get("trees", p.b["tree_id"])["revision"] == data["revision"],
            "REVISION_CONFLICT",
        )
        dtuple = _extract_draft_tuple(data)
        if dtuple is not None:
            draft_id, draft_rev, att_ids, focus_ids = dtuple
            drafts.validate_submission_draft(
                d,
                branch_id=b,
                kind="question" if data.get("origin") else "child",
                draft_id=draft_id,
                draft_revision=draft_rev,
                attachment_ids=att_ids,
                focus_attachment_ids=focus_ids,
                anchor=data["anchor"],
            )
            # Lock child draft during preparing phase
            d.execute(
                "update drafts set preparing_request_id=?,draft_revision=draft_revision+1,updated_at=? where id=?",
                req,
                now(),
                draft_id,
            )
        room = budget - len(
            fit(
                with_response_verbosity(
                    first("", source_info, format_quoted_question(data["question"])),
                    verbosity,
                ),
                budget,
            ).encode()
        )
        child_data = dict(
            data,
            harness_id=provider.harness_id,
            title_config=title,
        )
        if queued:
            child_data["_choice_time"] = choice_time
            child_data["_has_files"] = bool(
                d.value("SELECT 1 FROM queue_files WHERE item_id=? LIMIT 1", item)
            )
        child_data["response_verbosity"] = verbosity
        child_data["same_harness"] = harness == owner
        # Use the same attachment binding, permissions and prompt as the final
        # transaction. Roll back before releasing the DB lock for any model calls.
        if (
            dtuple
            or item
            or drafts.compute_materials(
                d, b, fork_version_id=data["anchor"]["message_version_id"]
            )[0]["items"]
        ):
            d.execute("SAVEPOINT child_budget")
            trial, _, _ = commit_child(d, req, b, child_data, combo, "", None)
            room = check_child_prompt(d, trial, provider, budget)
            d.execute("ROLLBACK TO child_budget")
            d.execute("RELEASE child_budget")
            d.events.clear()  # trial tree changes were rolled back
        background = BranchHistory(history, room)
        child_data["native_room"] = room + sum(len(t.encode()) for t in source_info[:2])
        if background.covered:
            execution["summary"] = prefs["branch_summary"]
            d.update("requests", req, execution_json=json.dumps(execution))
        child_data["branch_summary"] = execution["summary"]
        if choice:
            child_data["project_choice"] = choice
        if not development and not prefs["first_use_confirmed"]:
            child_data["confirm_first"] = True
        if choice and not development:
            # Only a real child commit may update the default. A later choice
            # made during preparation takes precedence over this request.
            defaults_for_provider = prefs["harness_preferences"].get(
                provider.harness_id, {}
            )
            child_data["previous_default"] = (
                previous_default if queued else defaults_for_provider.get("default")
            )
        # Count admission, not a later background completion or the budget trial.
        mark_tree_used(
            d,
            b,
            child=True,
            draft_id=dtuple[0] if dtuple and not data.get("origin") else None,
        )
        return accepted(d, d.get("requests", req)), (
            b,
            child_data,
            combo,
            background,
        )
    if target is not None:
        require(
            target in p.path
            and target not in p.imported
            and p.versions[target]["predecessor_version_id"] == q
            and p.versions[target]["role"] == "assistant"
        )
        require(not d.protected(q), "HAS_DESCENDANT_ANCHOR")
    if op == "questions":
        seen_tip = data["tip_version_id"]
        if seen_tip != p.tip:
            require(
                seen_tip in p.path and p.versions[seen_tip]["role"] == "assistant",
                "QUESTION_CONTEXT_CHANGED",
            )
        dtuple = _extract_draft_tuple(data)
        if dtuple is not None:
            draft_id, draft_rev, att_ids, focus_ids = dtuple
            draft = drafts.validate_submission_draft(
                d,
                branch_id=b,
                kind="question",
                draft_id=draft_id,
                draft_revision=draft_rev,
                attachment_ids=att_ids,
                focus_attachment_ids=focus_ids,
            )
            require(not draft["harness_id"], "HARNESS_MISMATCH", 422)
        text = data["question"]
        rebuild([], p.quote, text if mail else format_quoted_question(text), budget)
        if choice and not mail:
            project_choices.remember(d, node["tree_id"], owner, choice, choice_time)
        if (
            not development
            and not mail
            and (
                not queued
                or prefs["harness_preferences"].get(owner, {}).get("default")
                == previous_default
            )
        ):
            remember_question(d, prefs, owner, choice, first_root=first_root)
        if name_root:
            # Persist a fallback even if the optional title task never finishes.
            tree = d.get("trees", node["tree_id"])
            label = fallback_title(data["question"])
            rename(d, "trees", tree["id"], label, tree["revision"])
        q = question(d, b, data["question"], p.tip, data.get("path_spans", []))
        links.attach(d, b, q, data.get("_targets"))
        if mail:
            d.update("session_mail", mail, question_id=q, state="started")
        if dtuple is not None:
            draft_id, _, att_ids, focus_ids = dtuple
            drafts.bind_and_consume_draft(
                d,
                draft_id=draft_id,
                question_version_id=q,
                attachment_ids=att_ids,
                focus_attachment_ids=focus_ids,
            )
        if item:
            followups.bind(d, item, q)
    require(q)
    run = enqueue(d, req, b, q, target, combo, verbosity)
    if item:
        followups.started(d, item, b, run, req)
    if op in ("retry", "regenerate"):
        original = i if op == "retry" else p.attempts[target]["id"]
        followups.inherit(d, original, run["id"])
        if op == "retry" and followups.pending(d, b):
            d.update(
                "branches", b, queue_after_run_id=run["id"], queue_paused_reason=None
            )
            followups.changed(d, b)
    mark_tree_used(d, b, first_root=first_root)
    if name_root:
        schedule_title(d, run, title)
    return accepted(d, d.get("requests", req)), run


def fallback_title(text: str) -> str:
    return " ".join(text.split())[:20].rstrip()


def schedule_title(d, run, title):
    if title:
        run["title_job"] = (source(d, run["branch_id"]), title)


def commit_child(d, req, b, data, combo, summary, sid, *, background=None):
    p = PathView(d, b)
    check_switch(d, p, data)
    history, _ = p.validate(data["anchor"])
    if background is not None:
        require(history == background.turns, "REVISION_CONFLICT")
    dtuple = _extract_draft_tuple(data)
    if dtuple is not None:
        draft_id, draft_rev, att_ids, focus_ids = dtuple
        drafts.validate_submission_draft(
            d,
            branch_id=b,
            kind="question" if data.get("origin") else "child",
            draft_id=draft_id,
            draft_revision=draft_rev,
            attachment_ids=att_ids,
            focus_attachment_ids=focus_ids,
            anchor=data["anchor"],
            expected_request_id=req,
        )
    t = p.b["tree_id"]
    request = d.get("requests", req)
    info = bump(d, t, request["revision"])
    child = uid()
    fallback = data["anchor"].get("exact_text", data["question"])
    d.insert(
        "branches",
        id=child,
        harness_id=data["harness_id"],
        next_model=combo[0],
        next_effort=combo[1],
        tree_id=t,
        parent_id=b,
        title=data["title"].strip() or fallback_title(fallback),
        summary=summary,
        summary_turns=background.covered if background is not None else None,
        depth=p.b["depth"] + 1,
        created_at=now(),
        updated_at=now(),
    )
    d.insert(
        "anchors",
        id=uid(),
        child_branch_id=child,
        created_at=now(),
        message_version_id=data["anchor"]["message_version_id"],
        is_harness_switch=int(bool(data.get("origin"))),
        **anchor_columns(data["anchor"]),
    )
    sidebar_activity.touch(
        d,
        t,
        child,
        replace=dtuple[0] if dtuple and not data.get("origin") else None,
        admitted_at=request["created_at"],
    )
    q = question(d, child, data["question"], None, data.get("path_spans", []))
    anchor_time = p.versions[data["anchor"]["message_version_id"]]["created_at"]
    for target in links.held(d, b, None, until=anchor_time):
        links.grant(d, child, target)
    links.attach(d, child, q, data.get("_targets"))
    if dtuple is not None:
        draft_id, _, att_ids, focus_ids = dtuple
        drafts.bind_and_consume_draft(
            d,
            draft_id=draft_id,
            question_version_id=q,
            attachment_ids=att_ids,
            focus_attachment_ids=focus_ids,
        )
    item = data.get("_queue")
    if item:
        require(
            d.get("queue_items", item)["preparation_request_id"] == req, "QUEUE_CHANGED"
        )
        followups.bind(d, item, q)
    if sid:
        bind(d, child, sid, None, combo[2])
    d.update("requests", req, revision=info["revision"])
    run = enqueue(d, req, child, q, None, combo, data["response_verbosity"])
    if item:
        followups.started(d, item, b, run, req)
    if "project_choice" in data:
        project_choices.remember(
            d,
            t,
            data["harness_id"],
            data["project_choice"],
            data.get("_choice_time", request["created_at"]),
        )
    if data.get("confirm_first") and not preferences(d)["first_use_confirmed"]:
        preferences(d, {"first_use_confirmed": True})
    if "previous_default" in data:
        prefs = preferences(d)
        harness = data["harness_id"]
        current = prefs["harness_preferences"].get(harness, {})
        if current.get("default") == data["previous_default"]:
            remember_question(
                d, prefs, harness, {"model": combo[0], "effort": combo[1]}
            )
    if not data["title"].strip():
        schedule_title(d, run, data.get("title_config"))
    return run, t, info["revision"]


def check_child_prompt(d, r, provider, budget, native=None):
    files = provider.caps.get("files") or {}
    caps = provider.model_files(r["model"])
    _, text, _, _, _, _, images = plan(
        d,
        r,
        None,
        None,
        budget,
        native=native,
        native_image_exts=caps["native_image_extensions"],
        reader_ready=files.get("reader_ready", False),
        ocr_ready=files.get("ocr_ready", False),
    )
    if not isinstance(text, str):
        raise Fault("INPUT_TOO_LONG", 422)
    return budget - len(text.encode()) - 2048 * len(images)


def plan(
    d,
    r,
    live,
    live_auth_sig,
    budget,
    force=False,
    *,
    native=None,
    native_image_exts=(),
    reader_ready=True,
    ocr_ready=False,
):
    b = r["branch_id"]
    p = PathView(d, b)
    qv = r["question_version_id"]
    notes = followups.guidance(d, [r["id"]]).get(r["id"], [])
    q = p.versions[qv]
    prior = p.prior_turns(qv)
    question = followups.joined(
        links.question_prompt(d, qv, q["body"], has_prior=bool(prior)),
        notes,
        current=True,
    )
    previous = q["predecessor_version_id"]

    mats_resp, internal = drafts.compute_materials(d, b, run_id=r["id"])
    items = mats_resp["items"]
    focus_ids = [
        row["attachment_id"]
        for row in d.rows(
            "select attachment_id from question_focus where question_version_id=? order by rowid asc",
            qv,
        )
    ]
    for note in notes:
        focus_ids.extend(note["question_files"]["focus_attachment_ids"])
    auth_sig = frozenset(
        (m["attachment_id"], internal[m["attachment_id"]]["blob_id"], m["availability"])
        for m in items
    )
    # Search is frozen at admission. File access is scoped separately by auth_sig.
    effective_search = bool(r["search_enabled"])

    sid = d.value(
        "select provider_session_id from sessions where branch_id=? and state='active' and path_tip_id is ? and search_enabled=?",
        b,
        previous,
        int(effective_search),
    )
    if force or sid != live or live_auth_sig != auth_sig:
        sid = None

    # Select native image inputs within budget (prioritize focus & new images)
    native_set = set(native_image_exts)
    native_image_ids: set[str] = set()
    if native_set and items:
        focus_set = set(focus_ids)
        ordered = sorted(
            items,
            key=lambda m: (
                0 if m["attachment_id"] in focus_set else 1,
                0 if m["origin"] == "new" else 1,
            ),
        )
        img_bytes = 0
        for m in ordered:
            if (
                m["availability"] == "available"
                and m["extension"] in native_set
                and len(native_image_ids) < MAX_NATIVE_IMAGES_PER_TURN
                and img_bytes + m["size_bytes"] <= MAX_NATIVE_IMAGE_TOTAL_BYTES
            ):
                native_image_ids.add(m["attachment_id"])
                img_bytes += m["size_bytes"]

    materials_block = format_materials_block(
        items,
        focus_ids,
        search_enabled=effective_search,
        native_image_ids=native_image_ids,
        reader_ready=reader_ready,
        ocr_ready=ocr_ready,
    )

    # A preopened child session has a handle but has seen no history yet.
    # Use the stored branch background on its first prompt.
    has_live_history = bool(sid and previous)
    history, tail = [], ""
    if native or has_live_history:
        if native and not native.allows(auth_sig):
            raise CannotResume
        parts = [materials_block] if materials_block else []
        if native and not previous and p.source:
            if p.quote:
                parts.insert(0, f"划词片段\n{p.quote}")
            parts.append("本次提问\n" + "\n\n".join([*prior, question]))
        else:
            parts.extend([*prior, question])
        prompt = "\n\n".join(parts)
    elif not previous and p.source:
        prompt = first(
            p.b["summary"],
            p.source,
            "\n\n".join([*prior, question]),
            materials_block,
            raw=p.inherited_raw(),
        )
    else:
        history = [*p.history(previous), *prior]
        tail = rebuild([], p.quote, question, budget, materials_block)
        prompt = "\n\n".join([*history, tail])

    effective_verbosity = r["response_verbosity"]
    budget -= 2048 * len(native_image_ids)
    prompt = with_response_verbosity(prompt, effective_verbosity)
    if native or has_live_history:
        if len(prompt.encode()) + (native.size if native else 0) > budget:
            raise CannotResume
    elif len(prompt.encode()) > budget:
        if not previous and p.source:
            # An earlier native summary can disappear after the creation
            # transaction. Rebuild on the admitted model, retaining the anchor.
            history = p.inherited_raw()
            if p.b["summary"]:
                history.insert(0, p.b["summary"])
            history.extend(prior)
            tail = first("", p.source, question, materials_block)
        required = with_response_verbosity(tail, effective_verbosity)
        room = budget - len(required.encode()) - 2
        require(room > 0 and history, "INPUT_TOO_LONG", 422)
        prompt = (history, room, required)

    return (
        sid,
        fit(prompt, budget) if isinstance(prompt, str) else prompt,
        previous,
        effective_search,
        auth_sig,
        internal,
        native_image_ids,
    )


def revoke_job(d, request_id, snapshot, library_id, seq):
    """A revoked task can only retire its own still-active row. No content writes."""
    if d.value("select library_id from catalog_state") != library_id:
        return
    request = d.rows(
        "select state,result_id from requests where id=? and execution_json=?",
        request_id,
        snapshot,
    )
    if not request:
        return
    if request[0]["state"] == "preparing":
        d.update("requests", request_id, state="failed", error_code="SUMMARY_CANCELLED")
        unlock_child_draft(d, request_id)
        return
    run_id = request[0]["result_id"]
    stopped = d.execute(
        f"""update runs set status='cancelled',seq=max(seq,?)+1,updated_at=?
            where id=? and status in {ACTIVE}""",
        seq,
        now(),
        run_id,
    )
    if stopped.rowcount:
        followups.interrupt(d, run_id)
        followups.pause(d, d.get("runs", run_id)["branch_id"], "revoked")
        d.execute(
            "update sessions set state='stale' where branch_id=(select branch_id from runs where id=?) and state='active'",
            run_id,
        )
        timeline_store.recover(d, run_id)
        return d.one("select id,branch_id,seq from runs where id=?", run_id)


def finish(d, r, viewed: bool):
    b = r["branch_id"]
    followups.interrupt(d, r["id"])
    require(
        d.value(f"select 1 from runs where id=? and status in {ACTIVE}", r["id"]),
        "INTERRUPTED",
    )
    bindings.remember_model(d, r)
    if r["status"] == "completed":
        require(d.get("branches", b)["active_tip_id"] == r["previous_tip"])
        v = r["planned_id"]
        version(d, r["message_id"], v, r["partial_text"])
        if files := r.get("_files"):
            files.save(d, v)
        d.update("branches", b, active_tip_id=v, updated_at=now())
        d.execute(
            "update sessions set path_tip_id=?,last_remaining_percent=? where branch_id=? and state='active'",
            v,
            r.get("remaining_percent"),
            b,
        )
        r["answer_version_id"] = v
        drafts.prune_question_draft_focus(d, b)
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
    timeline_store.checkpoint(d, r)
    followups.finish(d, r)
    vis = visible(r)
    unread_kind = (
        "completed"
        if vis == "completed"
        else "danger"
        if vis in ("failed", "interrupted")
        else None
    )
    if unread_kind is not None:
        d.execute(
            "update branches set event_version=event_version+1,unread_kind=? where id=?",
            unread_kind,
            b,
        )
    event = unread_event(
        d, b, include_status=True, last_visible_status=vis, active_run=None
    )
    d.emit(event)
    # Presence affects ordering only. Only a read receipt clears this version.
    if event and unread_kind == "completed" and not viewed:
        mark_tree_used(d, b)


def mark_read(d, branch_id, event_version):
    b = d.get("branches", branch_id)
    target = min(event_version, b["event_version"])
    if target > b["read_version"]:
        unread = None if target == b["event_version"] else b["unread_kind"]
        d.update("branches", branch_id, read_version=target, unread_kind=unread)
        d.emit(unread_event(d, branch_id))
        read_version = target
    else:
        read_version = b["read_version"]
        unread = b["unread_kind"]
    return {
        "branch_id": branch_id,
        "event_version": b["event_version"],
        "read_version": read_version,
        "unread": unread,
    }


def late_cancel(d, rid, seq):
    r = run_row(d, rid)
    if r["status"] == "completed" and seq < r["seq"] and not r["cancelled_by_user"]:
        b = r["branch_id"]
        require(
            d.get("branches", b)["active_tip_id"] == r["answer_version_id"]
            and not active(d, b)
            and not d.value(
                "SELECT 1 FROM queue_items WHERE branch_id=? AND state='preparing'", b
            )
        )
        require(not d.protected(r["question_version_id"]), "HAS_DESCENDANT_ANCHOR")
        d.update("branches", b, active_tip_id=r["previous_tip"])
        if followups.pending(d, b):
            d.update("branches", b, queue_tip_id=r["previous_tip"])
            followups.pause(d, b, "cancelled")
        d.execute(
            "update branches set read_version=event_version,unread_kind=null where id=? and read_version<event_version",
            b,
        )
        d.execute("update sessions set state='stale' where branch_id=?", b)
        d.update("runs", rid, cancelled_by_user=1, seq=r["seq"] + 1, updated_at=now())
        drafts.prune_question_draft_focus(d, b)
        updated = run_row(d, rid)
        timeline_store.visibility(d, updated)
        d.emit(
            unread_event(
                d,
                b,
                include_status=True,
                last_visible_status=visible(updated),
                active_run=None,
            )
        )
        return updated, True
    return r, False

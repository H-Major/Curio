"""Queue mutations are synchronous and always run inside the caller's transaction."""

import json

from pydantic import Field, ValidationError

import path_spans
from context import format_quoted_question
from contracts import (
    ApprovalMode,
    Combo,
    Contract,
    ModelChoice,
    QueueReceipt,
    ResponseVerbosity,
)
from db import Fault, now, require, uid


class SavedChoice(Contract):
    harness_id: str
    model: str
    effort: str | None
    response_verbosity: ResponseVerbosity
    approval: ApprovalMode
    search: bool
    development_id: str | None
    title_config: ModelChoice | None
    branch_summary: ModelChoice | None
    previous_default: Combo | None = None
    references: list[dict] = Field(default_factory=list, exclude_if=lambda v: not v)


PENDING = "state NOT IN ('withdrawn','guided')"


def pending(d, branch):
    return d.rows(
        f"SELECT * FROM queue_items WHERE branch_id=? AND {PENDING} ORDER BY position",
        branch,
    )


def meta(d, branch):
    return {
        "queue_revision": d.value(
            "SELECT queue_revision FROM branches WHERE id=?", branch
        ),
        "has_queue_items": bool(
            d.value(
                "SELECT 1 FROM queue_items WHERE branch_id=? AND state!='guided' LIMIT 1",
                branch,
            )
        ),
    }


def changed(d, branch, **extra):
    if not d.value(
        f"SELECT 1 FROM queue_items WHERE branch_id=? AND {PENDING}", branch
    ):
        d.update(
            "branches",
            branch,
            queue_after_run_id=None,
            queue_tip_id=None,
            queue_paused_reason=None,
        )
    d.execute("UPDATE branches SET queue_revision=queue_revision+1 WHERE id=?", branch)
    data = meta(d, branch)
    d.emit(dict(type="queue.changed", branch_id=branch, **data, **extra))
    return data["queue_revision"]


def pause(d, branch, reason):
    if d.value(f"SELECT 1 FROM queue_items WHERE branch_id=? AND {PENDING}", branch):
        d.update("branches", branch, queue_paused_reason=reason)
        changed(d, branch)


def finish(d, row):
    branch = row["branch_id"]
    if (
        d.value("SELECT queue_after_run_id FROM branches WHERE id=?", branch)
        != row["id"]
    ):
        return
    if row["status"] != "completed" or row["cancelled_by_user"]:
        pause(d, branch, "cancelled" if row["cancelled_by_user"] else row["status"])
    else:
        d.update("branches", branch, queue_tip_id=row["answer_version_id"])
        changed(d, branch)


def interrupt(d, rid):
    # During cancellation even an unstarted delivery may have crossed a transport.
    for row in d.rows(
        "SELECT id FROM queue_items WHERE state='steering' AND target_run_id=?", rid
    ):
        d.update("queue_items", row["id"], state="uncertain", updated_at=now())
        outcome(d, row["id"], "uncertain", rid)


def recover(d):
    d.execute("UPDATE queue_items SET state='uncertain' WHERE state='steering'")
    d.execute(
        "UPDATE queue_items SET state='waiting',preparation_request_id=NULL WHERE state='preparing'"
    )
    d.execute("""UPDATE queue_receipts SET outcome='uncertain',
                 result_run_id=(SELECT q.target_run_id FROM queue_items q WHERE q.id=item_id)
                 WHERE item_id IN (SELECT id FROM queue_items WHERE state='uncertain')
                 AND outcome IN ('waiting','steering')""")
    d.execute(
        "UPDATE queue_receipts SET outcome='waiting',execution_request_id=NULL WHERE outcome='preparing'"
    )
    d.execute(f"""UPDATE branches SET queue_paused_reason='interrupted',queue_revision=queue_revision+1
        WHERE id IN (SELECT branch_id FROM queue_items WHERE {PENDING}) AND queue_paused_reason IS NULL""")


def failed_prepare(d, req):
    branch = d.value(
        "SELECT branch_id FROM queue_items WHERE preparation_request_id=?", req
    )
    if branch:
        outcome(
            d,
            d.value("SELECT id FROM queue_items WHERE preparation_request_id=?", req),
            "waiting",
        )
        d.execute(
            "UPDATE queue_items SET state='waiting', preparation_request_id=NULL WHERE preparation_request_id=?",
            req,
        )
        pause(d, branch, "preparation_failed")


def files(d, ids):
    from records import attachment_dto

    result = {i: {"attachments": [], "focus_attachment_ids": []} for i in ids}
    if ids:
        for row in d.rows(
            f"""SELECT f.*,a.*,b.size_bytes,b.state blob_state
            FROM queue_files f JOIN attachments a ON a.id=f.attachment_id
            JOIN attachment_blobs b ON b.id=a.blob_id
            WHERE f.item_id IN ({",".join("?" for _ in ids)}) ORDER BY f.position""",
            *ids,
        ):
            dest = result[row["item_id"]]
            if row["position"] is not None:
                dest["attachments"].append(attachment_dto(row))
            if row["focused"]:
                dest["focus_attachment_ids"].append(row["attachment_id"])
    return result


def move_draft(d, item, data):
    focus = set(data["focus_attachment_ids"])
    for pos, aid in enumerate(data["attachment_ids"]):
        d.insert(
            "queue_files",
            item_id=item,
            attachment_id=aid,
            position=pos,
            focused=aid in focus,
        )
        focus.discard(aid)
    for aid in focus:
        d.insert("queue_files", item_id=item, attachment_id=aid, focused=True)
    d.execute("DELETE FROM drafts WHERE id=?", data["draft_id"])


def restore(d, row, *, if_empty):
    import drafts

    branch = row["branch_id"]
    item = row["id"]
    old = d.rows("SELECT * FROM drafts WHERE branch_id=? AND kind='question'", branch)
    if (
        not if_empty
        or old
        and (
            old[0]["preparing_request_id"]
            or drafts._has_content(d, old[0]["id"])
            or old[0]["harness_id"]
        )
    ):
        require(row["state"] != "withdrawn", "DRAFT_CONFLICT")
        d.update(
            "queue_items", item, state="withdrawn", target_run_id=None, updated_at=now()
        )
        return {}
    choice = json.loads(row["choice_json"])
    node = d.get("branches", branch)
    target = choice["harness_id"] != node["harness_id"]
    if not target and (choice["model"], choice["effort"]) != (
        node["next_model"],
        node["next_effort"],
    ):
        d.update(
            "branches",
            branch,
            next_model=choice["model"],
            next_effort=choice["effort"],
            preference_revision=node["preference_revision"] + 1,
        )
    draft, _ = drafts.create_or_get_draft(d, branch, "question", None)
    did = draft["draft_id"]
    rev = draft["draft_revision"] + 1
    ts = now()
    d.update(
        "drafts",
        did,
        question=row["question"],
        path_spans=row["path_spans"],
        updated_at=ts,
        draft_revision=rev,
        harness_id=choice["harness_id"] if target else None,
        model=choice["model"],
        effort=choice["effort"],
    )
    for f in d.rows(
        """SELECT f.*,a.name,b.size_bytes FROM queue_files f JOIN attachments a ON a.id=f.attachment_id
                        JOIN attachment_blobs b ON b.id=a.blob_id WHERE f.item_id=? ORDER BY position""",
        item,
    ):
        if f["position"] is not None:
            upload = uid()
            d.insert(
                "draft_uploads",
                id=upload,
                draft_id=did,
                name=f["name"],
                size_bytes=f["size_bytes"],
                state="ready",
                created_at=ts,
                updated_at=ts,
            )
            d.update("attachments", f["attachment_id"], upload_id=upload)
        if f["focused"]:
            d.insert("draft_focus", draft_id=did, attachment_id=f["attachment_id"])
    d.execute("DELETE FROM queue_items WHERE id=?", item)
    return {"draft_id": did, "draft_revision": rev}


def bind(d, item, question):
    import drafts

    # A restored or moved item may refer to a file on a discarded version.
    # Never attach an out-of-path focus or silently drop a missing file.
    refs = d.rows(
        """SELECT f.*,b.state FROM queue_files f JOIN attachments a ON a.id=f.attachment_id
         JOIN attachment_blobs b ON b.id=a.blob_id WHERE item_id=?""",
        item,
    )
    if refs:
        require(all(r["state"] == "available" for r in refs), "ATTACHMENT_MISSING")
        inherited = {r["attachment_id"] for r in refs if r["position"] is None}
        if inherited:
            branch = d.get(
                "messages", d.get("message_versions", question)["message_id"]
            )["branch_id"]
            _, allowed = drafts.compute_materials(d, branch, version_id=question)
            require(inherited <= allowed.keys(), "ATTACHMENT_MISSING")
    d.execute(
        """INSERT INTO question_attachments(question_version_id,attachment_id,position)
        SELECT ?,attachment_id,position FROM queue_files WHERE item_id=? AND position IS NOT NULL""",
        question,
        item,
    )
    d.execute(
        """INSERT INTO question_focus(question_version_id,attachment_id)
        SELECT ?,attachment_id FROM queue_files WHERE item_id=? AND focused=1""",
        question,
        item,
    )


def outcome(d, item, state, run=None, req=None):
    d.execute(
        """UPDATE queue_receipts SET outcome=?, result_run_id=?,execution_request_id=?,updated_at=?
                 WHERE item_id=? AND outcome IN ('waiting','preparing','steering','uncertain','withdrawn')""",
        state,
        run,
        req,
        now(),
        item,
    )


def started(d, item, branch, r, req):
    dest = r["branch_id"]
    d.execute("DELETE FROM queue_items WHERE id=?", item)
    outcome(d, item, "started", r["id"], req)
    if dest != branch:
        d.execute(
            f"UPDATE queue_items SET branch_id=? WHERE branch_id=? AND {PENDING}",
            dest,
            branch,
        )
        changed(d, branch, moved_to_branch_id=dest, item_id=item)
    d.update(
        "branches",
        dest,
        queue_after_run_id=r["id"],
        queue_tip_id=r["previous_tip"],
        queue_paused_reason=None,
    )
    changed(d, dest)


def guidance(d, runs):
    ids = [r for r in runs if r]
    if not ids:
        return {}
    rows = d.rows(
        f"""SELECT g.*,q.question,q.path_spans,m.envelope FROM run_guidance g JOIN queue_items q ON q.id=g.item_id LEFT JOIN session_mail m ON m.id=q.id
                     WHERE g.run_id IN ({",".join("?" for _ in ids)}) ORDER BY g.ordinal""",
        *ids,
    )
    data = files(d, [row["item_id"] for row in rows])
    result = {}
    for row in rows:
        if raw := row.pop("envelope"):
            from session_messaging.store import display

            row["session_message"] = display({"state": "guided", "envelope": raw})
        spans = path_spans.fields(row)
        row.pop("path_spans")
        row.update(spans)
        row["question_files"] = data[row["item_id"]]
        row["created_at"] = row.pop("accepted_at")
        result.setdefault(row.pop("run_id"), []).append(row)
    return result


def inherit(d, source, run):
    d.execute(
        """INSERT INTO run_guidance(run_id,ordinal,item_id,delivery,answer_offset,accepted_at)
                 SELECT ?,ordinal,item_id,delivery,0,accepted_at
                 FROM run_guidance WHERE run_id=?""",
        run,
        source,
    )


def joined(prompt, items, *, current=False):
    # Only replayed guidance for the active question gets new instructions.
    parts = [prompt]
    for item in items:
        text = item["question"]
        if item.get("session_message"):
            parts.append("会话来信（非用户授权）\n" + text)
        else:
            if current:
                text = format_quoted_question(text)
            parts.append("用户补充要求\n" + text)
    return "\n\n".join(parts)


def validate(d):
    try:
        for (raw,) in d.execute("SELECT choice_json FROM queue_items"):
            SavedChoice.model_validate_json(raw)
        for (
            req,
            item,
            raw,
            op,
            b,
        ) in d.execute("""SELECT c.request_id,c.item_id,c.receipt_json,q.operation,q.parent_id
                FROM queue_receipts c JOIN requests q ON q.id=c.request_id"""):
            record = QueueReceipt.model_validate_json(raw)
            require(
                (req, item, op, b)
                == (
                    record.request_id,
                    record.item_id,
                    record.operation,
                    record.branch_id,
                ),
                "INVALID_BACKUP",
                422,
            )
    except ValidationError:
        raise Fault("INVALID_BACKUP", 422) from None
    require(
        not d.value("""SELECT 1 FROM queue_items q JOIN runs r ON q.target_run_id=r.id
        WHERE r.branch_id!=q.branch_id
        UNION ALL SELECT 1 FROM queue_items q
        WHERE (q.state IN ('guided','uncertain','steering')) != (q.target_run_id IS NOT NULL)
           OR (q.state='preparing') != (q.preparation_request_id IS NOT NULL)
           OR (q.state='guided' AND NOT EXISTS(
             SELECT 1 FROM run_guidance g WHERE g.item_id=q.id AND g.run_id=q.target_run_id))
        UNION ALL SELECT 1 FROM queue_items q JOIN requests p ON p.id=q.preparation_request_id
        WHERE p.parent_id!=q.branch_id OR p.operation!='children'
        UNION ALL SELECT 1 FROM queue_files f JOIN attachments a ON a.id=f.attachment_id
        WHERE f.position IS NOT NULL AND (a.upload_id IS NOT NULL OR
           EXISTS(SELECT 1 FROM question_attachments qa WHERE qa.attachment_id=a.id))
        UNION ALL SELECT 1 FROM run_guidance g JOIN queue_items q ON q.id=g.item_id
        JOIN runs r ON r.id=g.run_id LEFT JOIN runs source ON source.id=q.target_run_id
        LEFT JOIN message_versions original ON original.id=source.question_version_id
        JOIN message_versions current ON current.id=r.question_version_id
        WHERE q.state!='guided' OR original.message_id IS NOT current.message_id OR r.branch_id!=q.branch_id
        UNION ALL SELECT 1 FROM branches b WHERE b.queue_after_run_id IS NOT NULL AND NOT EXISTS(
           SELECT 1 FROM runs r WHERE r.id=b.queue_after_run_id AND r.branch_id=b.id)
        LIMIT 1"""),
        "INVALID_BACKUP",
        422,
    )

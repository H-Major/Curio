"""Authenticated reads and single-claim actions on an existing execution."""

import json
from typing import Literal

from fastapi import Query, Response

import records
from attachments import require_available_blob
from db import Fault, current_principal, file_io, now, require
from development import bindings

from . import store
from .contracts import Id, Strict


class Operation(Strict):
    operation_id: Id


class Reply(Operation):
    answers: dict[str, str | list[str]]


def authorized(d, key):
    bindings.admin()
    row = d.get("timeline_executions", key)
    records.require_tree(d, d.get("branches", row["branch_id"])["tree_id"])
    return row


def branch_data(d, branch, page, jobs, old):
    who = current_principal.get()
    if not who or who.role != "admin":
        return {}
    runs = [
        t["display"]["run_id"]
        for t in page["turns"]
        if t["display"] and t["display"].get("run_id")
    ]
    if active := page.get("active_run"):
        runs.append(active["run_id"])
    rows = d.rows(
        """SELECT * FROM timeline_executions e WHERE branch_id=? AND
             (run_id IN (SELECT value FROM json_each(?)) OR phase!='ended'
             OR EXISTS (SELECT 1 FROM timeline_jobs WHERE execution_id=e.id AND ended_at IS NULL)
             OR (run_id IS NULL AND request_id IN (SELECT id FROM requests WHERE result_id IN
             (SELECT value FROM json_each(?))) AND EXISTS(SELECT 1 FROM timeline_items WHERE execution_id=e.id)))
             ORDER BY updated_at DESC""",
        branch,
        json.dumps(runs),
        json.dumps(runs),
    )
    result = {"timelines": [store.ref(row) for row in rows], "timeline_snapshots": []}
    from .runtime import auto_path, device

    work = d.rows(
        """SELECT w.*,t.project_id FROM timeline_workspaces w JOIN branches b ON b.id=w.branch_id
        JOIN trees t ON t.id=b.tree_id WHERE w.branch_id=? AND w.origin='auto' AND w.is_current=1
        AND w.directory_identity IS NOT NULL AND w.device_id=?""",
        branch,
        device(jobs),
    )
    if work:
        w = work[0]
        try:
            path = auto_path(jobs, jobs.network.library, w["id"], create=False)
            result["auto_workspace"] = {
                "id": w["id"],
                "path": str(path),
                "environment": "Curio",
                "project_id": w["project_id"],
            }
        except (OSError, Fault):
            pass
    remaining = 512 * 1024
    for row in rows:
        if old and old.timelines.get(row["id"]) == (row["epoch"], row["cursor"]):
            continue
        snap = store.snapshot(d, row)
        size = len(store.encode(snap).encode())
        if size <= remaining:
            result["timeline_snapshots"].append(snap)
            remaining -= size
    return result


def claim(d, key, scope, op, target):
    authorized(d, key)
    previous = d.rows(
        """SELECT * FROM timeline_receipts WHERE execution_id=? AND scope=? AND
       (operation_key=? OR target_id=?)""",
        key,
        scope,
        op,
        target,
    )
    if previous:
        require(
            previous[0]["operation_key"] == op
            and previous[0]["target_id"] == target
            and previous[0]["state"] == "confirmed",
            "REQUEST_RESOLVED",
        )
        return False
    d.insert(
        "timeline_receipts",
        execution_id=key,
        scope=scope,
        operation_key=op,
        target_id=target,
        state="claimed",
        updated_at=now(),
    )
    return True


def confirm(d, key, scope, op):
    d.execute(
        "UPDATE timeline_receipts SET state='confirmed',updated_at=? WHERE execution_id=? AND scope=? AND operation_key=?",
        now(),
        key,
        scope,
        op,
    )


def job_result(d, key, job, state):
    row = d.get("timeline_executions", key)
    items = d.rows(
        """SELECT i.* FROM timeline_items i JOIN timeline_jobs j USING(execution_id,item_id)
        WHERE j.execution_id=? AND j.job_id=? AND j.role='independent' AND j.ended_at IS NULL""",
        key,
        job,
    )
    if items:
        item = store.project_item(items[0], "")
        item["body"]["state"] = state
        store.commit(
            d, row, store.head_of(row), [store.write_item(d, key, item, "", now())]
        )


def register(router, runtime):
    @router.get("/executions/{id}/timeline")
    async def timeline(
        id: str,
        epoch: str | None = None,
        after: int | None = Query(None, ge=0, le=2**53 - 1),
        before: int | None = Query(None, ge=1, le=2**53 - 1),
    ):
        require(
            (epoch is None and after is None and before is None)
            or (epoch and (after is None) != (before is None)),
            "VALIDATION_ERROR",
            422,
        )
        return await runtime.jobs.db.read(
            lambda d: store.read(d, authorized(d, id), epoch, after, before)
        )

    @router.get("/executions/{id}/items/{item}/detail")
    async def detail(
        id: str, item: str, revision: int = Query(0, ge=0), offset: int = Query(0, ge=0)
    ):
        await runtime.jobs.db.read(authorized, id)
        trace = runtime.development.traces.get(id)
        e = trace.execution if trace else None
        require(e and item in e.details, "DETAIL_EXPIRED", 410)
        assert e
        tool = next(i for i in e.items.values() if i["item_id"] == item)
        command, output, diffs = e.details[item]
        text = output
        current = tool["body"]["detail_revision"]
        start = offset if revision == current else 0
        end = start + 16384
        return {
            "revision": current,
            "command": command,
            "text": text[start:end],
            "next": end if end < len(text) else None,
            "truncated": tool["body"]["truncated"],
            "diffs": diffs if not start else [],
        }

    @router.get("/executions/{id}/media/{media_id}")
    async def media(
        id: str, media_id: str, variant: Literal["thumb", "original"] = "thumb"
    ):
        def lookup(d):
            authorized(d, id)
            return d.one(
                """SELECT b.id,b.sha256,b.state,a.media_type FROM timeline_media m
                JOIN attachments a ON a.id=CASE WHEN ?='thumb' THEN m.thumb_id ELSE m.original_id END
                JOIN attachment_blobs b ON b.id=a.blob_id WHERE m.execution_id=? AND m.media_id=?
                AND m.state='available' AND (m.expires_at IS NULL OR m.expires_at>?)""",
                variant,
                id,
                media_id,
                now(),
            )

        blob = await runtime.jobs.db.read(lookup)
        require(
            blob["media_type"] in ("image/jpeg", "image/png", "image/webp", "image/gif"),
            "INVALID_FILE",
            422,
        )
        files = runtime.jobs.store
        async with files.leases.lease(blob["id"]):
            path = await file_io(
                require_available_blob, files, blob["id"], blob["sha256"], blob["state"]
            )
            raw = await file_io(path.read_bytes)
        return Response(
            raw,
            media_type=blob["media_type"],
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def question(d, id, interaction):
        authorized(d, id)
        r = d.one(
            "SELECT * FROM timeline_interactions WHERE execution_id=? AND interaction_id=?",
            id,
            interaction,
        )
        trace = runtime.development.traces.get(id)
        pair = trace.questions.get(interaction) if trace else None
        q = pair[0] if pair and not pair[1].done() else None
        return r, q

    @router.get("/executions/{id}/interactions/{interaction_id}")
    async def interaction(id: str, interaction_id: str):
        row, q = await runtime.jobs.db.read(question, id, interaction_id)
        fields = []
        if q:
            fields = q.get("fields") or [
                {
                    "id": "value",
                    "kind": "text" if q["text"] else "single",
                    "label": q["title"],
                    "required": True,
                    "choices": [
                        {"id": o["id"], "label": o["label"]} for o in q["options"]
                    ],
                }
            ]
        return {
            "state": row["state"],
            "expires_at": row["expires_at"],
            "can_reply": bool(q),
            "fields": fields,
            "prompt": "\n".join(
                filter(
                    None, [q.get(k) for k in ("title", "detail", "command", "warning")]
                )
            )
            if q
            else "",
        }

    @router.post("/executions/{id}/interactions/{interaction_id}/reply")
    async def reply(id: str, interaction_id: str, body: Reply):
        def accept(d):
            row, q = question(d, id, interaction_id)
            if not claim(d, id, "reply", body.operation_id, interaction_id):
                return None
            require(
                q and row["state"] == "open" and row["expires_at"] > now(),
                "REQUEST_RESOLVED",
            )
            return runtime.development.traces[id].validate_answers(
                interaction_id, body.answers
            )

        answer = await runtime.jobs.db.call(accept)
        if answer is not None:
            trace = runtime.development.traces[id]
            trace.reply(interaction_id, answer)
            await runtime.jobs.db.call(confirm, id, "reply", body.operation_id)
        return {"interaction_id": interaction_id, "state": "answered"}

    @router.post("/executions/{id}/jobs/{job_id}/stop")
    async def stop(id: str, job_id: str, body: Operation):
        def get(d):
            authorized(d, id)
            return json.loads(
                d.value(
                    """SELECT body_json FROM timeline_items JOIN timeline_jobs USING(execution_id,item_id)
              WHERE execution_id=? AND job_id=? AND role='independent'""",
                    id,
                    job_id,
                )
                or "null"
            )

        job = await runtime.jobs.db.read(get)
        require(job, "NOT_FOUND", 404)
        if job["state"] == "running" and await runtime.jobs.db.call(
            claim, id, "stop", body.operation_id, job_id
        ):
            term = runtime.development.terminals.get(job_id)
            require(term and term.run_id == id, "TERMINAL_EXITED")
            await term.stop()
            await runtime.jobs.db.call(job_result, id, job_id, "cancelled")
            await runtime.jobs.db.call(confirm, id, "stop", body.operation_id)
        return await runtime.jobs.db.read(get)

    @router.post("/executions/{id}/cancel")
    async def cancel(id: str, body: Operation):
        row = await runtime.jobs.db.read(authorized, id)
        require(row["purpose"] != "answer", "PERMISSION_DENIED", 403)
        if row["phase"] != "ended" and await runtime.jobs.db.call(
            claim, id, "cancel", body.operation_id, id
        ):
            e = runtime.jobs.auxiliaries.get(id)
            if e and e.task and e.clock.phase != "ended":
                e.task.cancel()
            await runtime.jobs.db.call(confirm, id, "cancel", body.operation_id)
        return store.ref(await runtime.jobs.db.read(authorized, id))

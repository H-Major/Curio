"""Transactional projections. The runs row remains the only durable answer text."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from db import now, require, uid

from .contracts import Batch, Ref
from .lifecycle import FINAL


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def future(days):
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def workspace(d, branch, binding, device):
    prior = d.rows(
        "SELECT * FROM timeline_workspaces WHERE branch_id=? AND is_current=1", branch
    )
    if prior and prior[0]["binding_id"] == binding and prior[0]["device_id"] == device:
        return prior[0]["id"]
    d.execute(
        "UPDATE timeline_workspaces SET is_current=0 WHERE branch_id=? AND is_current=1",
        branch,
    )
    generation = d.value(
        "SELECT coalesce(max(generation),0)+1 FROM timeline_workspaces WHERE branch_id=?",
        branch,
    )
    key = uid()
    d.insert(
        "timeline_workspaces",
        id=key,
        branch_id=branch,
        device_id=device,
        origin="bound" if binding else "auto",
        binding_id=binding,
        generation=generation,
        is_current=1,
        created_at=now(),
    )
    return key


def head_of(row):
    return json.loads(row["summary_json"])


def validate(d):
    """Do not accept an execution attached to another branch or an inconsistent media reference."""
    require(
        not d.value("""SELECT 1 FROM timeline_executions e JOIN runs r ON e.run_id=r.id
        JOIN requests q ON q.id=e.request_id WHERE q.result_id IS NOT r.id OR e.branch_id!=r.branch_id
        UNION ALL SELECT 1 FROM timeline_items i JOIN timeline_items p ON p.execution_id=i.execution_id
        AND p.item_id=i.parent_item_id WHERE p.position>=i.position
        UNION ALL SELECT 1 FROM timeline_media m JOIN timeline_items i USING(execution_id,item_id)
        WHERE i.kind!='image' OR m.state!=json_extract(i.body_json,'$.state')
        OR m.media_id!=json_extract(i.body_json,'$.media_id')
        UNION ALL SELECT 1 FROM timeline_media m JOIN attachments a ON a.id IN (m.original_id,m.thumb_id)
        JOIN attachment_blobs b ON b.id=a.blob_id WHERE a.upload_id IS NOT NULL OR a.preview_kind!='image'
        OR a.media_type NOT IN ('image/jpeg','image/webp','image/png','image/gif') OR b.size_bytes>8388608 LIMIT 1"""),
        "INVALID_BACKUP",
        422,
    )
    for row in d.execute("SELECT * FROM timeline_executions").mappings():
        head = Ref.model_validate(ref(row)).head
        require(
            all(
                getattr(head, k) == row[k]
                for k in (
                    "branch_id",
                    "run_id",
                    "request_id",
                    "harness_id",
                    "purpose",
                    "phase",
                    "status",
                    "run_seq",
                )
            ),
            "INVALID_BACKUP",
            422,
        )
    for key, epoch, cursor, payload in d.execute(
        "SELECT execution_id,epoch,cursor,payload_json FROM timeline_batches WHERE payload_json IS NOT NULL"
    ):
        batch = Batch.model_validate_json(payload)
        require(
            (batch.execution_id, batch.epoch, batch.to_cursor) == (key, epoch, cursor),
            "INVALID_BACKUP",
            422,
        )


def ref(row):
    return {
        "execution_id": row["id"],
        "epoch": row["epoch"],
        "cursor": row["cursor"],
        "head": head_of(row),
    }


def write_item(d, execution, item, text, stamp, replace=False):
    kind = item["kind"]
    key = item["item_id"]
    old = d.rows(
        "SELECT revision, start_cp, end_cp FROM timeline_items WHERE execution_id=? AND item_id=?",
        execution,
        key,
    )
    revision = old[0]["revision"] + 1 if old else 1
    body = item["body"].copy()
    start = body.pop("start_cp", None)
    end = body.pop("end_cp", None)
    fields = {k: item[k] for k in ("item_id", "parent_item_id", "agent_id", "position")}
    if old:
        d.execute(
            """UPDATE timeline_items SET revision=?, start_cp=?, end_cp=?, body_json=?, updated_at=?
                 WHERE execution_id=? AND item_id=?""",
            revision,
            start,
            end,
            encode(body),
            stamp,
            execution,
            key,
        )
    else:
        d.insert(
            "timeline_items",
            execution_id=execution,
            **fields,
            revision=revision,
            kind=kind,
            start_cp=start,
            end_cp=end,
            body_json=encode(body),
            updated_at=stamp,
        )
    state = body.get("state")
    action = "updated"
    if kind == "text":
        body["text"] = text[start:end]
        action = "closed" if body["closed"] else "replace"
        if not body["closed"] and not replace:
            offset = old[0]["end_cp"] if old else start
            if offset < end and (not old or old[0]["start_cp"] == start):
                body = {"channel": "assistant", "append": text[offset:end]}
                action = "delta"
    elif kind == "tool":
        action = (
            "finished"
            if state not in ("pending", "in_progress")
            else ("updated" if old else "started")
        )
    elif kind in ("background", "agent"):
        d.execute(
            """INSERT INTO timeline_jobs(job_id,execution_id,item_id,owner_generation,source_key,role,state,reason_code,last_progress_at,ended_at)
        VALUES(?,?,?,1,?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET
        state=excluded.state,reason_code=excluded.reason_code,role=excluded.role,
        last_progress_at=excluded.last_progress_at,ended_at=excluded.ended_at""",
            body["job_id"],
            execution,
            key,
            body["job_id"],
            body["role"],
            state,
            body["reason_code"],
            stamp,
            stamp if state in FINAL or state == "unconfirmed" else None,
        )
    elif kind == "interaction":
        action = "requested" if state == "open" else "resolved"
        d.execute(
            """INSERT INTO timeline_interactions VALUES(?,?,?,?,?,?,?)
          ON CONFLICT(interaction_id) DO UPDATE SET state=excluded.state,resolved_at=excluded.resolved_at""",
            body["interaction_id"],
            execution,
            key,
            body["kind"],
            state,
            body["expires_at"],
            None if state == "open" else stamp,
        )
    elif kind == "image":
        action = state if state in ("pending", "available") else "unavailable"
        if old:
            d.execute(
                "UPDATE timeline_media SET state=? WHERE media_id=? AND execution_id=?",
                state,
                body["media_id"],
                execution,
            )
        else:
            d.insert(
                "timeline_media",
                media_id=body["media_id"],
                execution_id=execution,
                item_id=key,
                origin=body["origin"],
                slot=body["slot"],
                state=state,
                created_at=stamp,
            )
    elif kind == "guidance":
        action = "accepted"
    return dict(**fields, revision=revision, type=f"{kind}.{action}", body=body)


def commit(d, row, head, changes):
    execution, epoch, cursor = row["id"], row["epoch"], row["cursor"]
    stamp = now()
    for role, name in (
        ("required", "required_count"),
        ("independent", "background_count"),
    ):
        head[name] = d.value(
            "SELECT count(*) FROM timeline_jobs WHERE execution_id=? AND role=? AND ended_at IS NULL",
            execution,
            role,
        )
    frame = {
        "type": "timeline.batch",
        "v": 1,
        "execution_id": execution,
        "epoch": epoch,
        "from_cursor": cursor,
        "to_cursor": cursor + 1,
        "committed_at": stamp,
        "head": head,
        "changes": changes,
    }
    raw = Batch.model_validate(frame).model_dump_json()
    size = len(raw.encode())
    if size > 16384:
        raw, size = None, 0
        frame = {
            "type": "timeline.invalidate",
            "v": 1,
            "branch_id": head["branch_id"],
            "execution_id": execution,
            "epoch": epoch,
            "to_cursor": cursor + 1,
            "reason": "oversize",
        }
    d.insert(
        "timeline_batches",
        execution_id=execution,
        epoch=epoch,
        cursor=cursor + 1,
        committed_at=stamp,
        payload_json=raw,
        byte_count=size,
    )
    floor = row["replay_floor"]
    if cursor >= 128 or not raw:
        floor = d.value(
            """SELECT coalesce(max(cursor),?) FROM (
          SELECT cursor,committed_at,payload_json,sum(byte_count) OVER (ORDER BY cursor DESC) bytes
          FROM timeline_batches WHERE execution_id=? AND epoch=?)
          WHERE bytes>? OR cursor<=? OR committed_at<? OR payload_json IS NULL""",
            floor,
            execution,
            epoch,
            2 * 1024**2,
            cursor + 1 - 512,
            future(-1),
        )
        d.execute(
            "DELETE FROM timeline_batches WHERE execution_id=? AND cursor<=?",
            execution,
            floor,
        )
    updated = d.execute(
        """UPDATE timeline_executions SET cursor=?, replay_floor=?, run_seq=?, status=?, phase=?,
          reason_code=?, started_at=?,finished_at=?,duration_ms=?,ticking=?,updated_at=?,summary_json=?
          WHERE id=? AND epoch=? AND cursor=?""",
        cursor + 1,
        floor,
        head["run_seq"],
        head["status"],
        head["phase"],
        head["reason_code"],
        head["started_at"],
        head["finished_at"],
        head["duration_ms"],
        int(head["ticking"]),
        stamp,
        encode(head),
        execution,
        epoch,
        cursor,
    )
    require(updated.rowcount == 1, "INTERRUPTED")
    d.emit(frame)


def save(d, execution, frozen):
    head, items, text = frozen
    key = execution.id
    ticket = execution.ticket
    require(
        ticket.grant.library_id == d.value("SELECT library_id FROM catalog_state"),
        "LIBRARY_CHANGED",
    )
    stamp = now()
    rows = d.rows("SELECT * FROM timeline_executions WHERE id=?", key)
    if not rows:
        req = d.get("requests", head["request_id"])
        if head["run_id"]:
            require(
                req["result_id"] == key
                and d.get("runs", key)["branch_id"] == head["branch_id"],
                "INTERRUPTED",
            )
        directory = json.loads(req["execution_json"] or "{}").get("development") or {}
        if (
            not directory
            and head["purpose"] == "answer"
            and req["operation"] in ("regenerate", "retry")
        ):
            d.execute(
                "UPDATE timeline_workspaces SET is_current=0 WHERE branch_id=?",
                head["branch_id"],
            )
        from .runtime import device

        wid = workspace(d, head["branch_id"], directory.get("id"), device(ticket.jobs))
        execution.work = wid
        attempt = d.value(
            "SELECT coalesce(max(attempt),0)+1 FROM timeline_executions WHERE request_id=? AND purpose=?",
            head["request_id"],
            head["purpose"],
        )
        d.insert(
            "timeline_executions",
            id=key,
            workspace_id=wid,
            epoch=execution.epoch,
            attempt=attempt,
            updated_at=stamp,
            summary_json="{}",
            status="queued",
            phase="queued",
            **{
                k: head[k]
                for k in (
                    "branch_id",
                    "request_id",
                    "run_id",
                    "run_seq",
                    "harness_id",
                    "purpose",
                    "parent_execution_id",
                )
            },
        )
    row = rows[0] if rows else d.get("timeline_executions", key)
    require(row["epoch"] == execution.epoch and row["phase"] != "ended", "INTERRUPTED")
    changes = []
    if not rows:
        changes.append({"type": "turn.started"})
    if head["phase"] == "active" and row["phase"] in ("queued", "starting"):
        d.execute(
            "INSERT OR IGNORE INTO timeline_receipts VALUES(?, 'input', ?, NULL,'claimed',NULL,?)",
            key,
            key,
            stamp,
        )
    for item in items:
        if (
            item["kind"] == "tool"
            and item["body"]["state"] not in ("pending", "in_progress")
            and not d.value(
                "SELECT 1 FROM timeline_items WHERE execution_id=? AND item_id=?",
                key,
                item["item_id"],
            )
        ):
            # A tool can start and finish inside one checkpoint interval.
            started = dict(
                item["body"],
                state="pending",
                duration_ms=None,
                end_ms=None,
                exit_code=None,
                detail_revision=0,
            )
            changes.append(write_item(d, key, dict(item, body=started), text, stamp))
        changes.append(
            write_item(d, key, item, text, stamp, item.get("corrected", False))
        )
    if head["phase"] == "ended":
        d.execute(
            "UPDATE timeline_receipts SET state=?,updated_at=? WHERE execution_id=? AND scope='input' AND state='claimed'",
            "confirmed" if head["status"] == "completed" else "unknown",
            stamp,
            key,
        )
        d.execute(
            "UPDATE timeline_media SET expires_at=? WHERE execution_id=? AND state='available'",
            future(30),
            key,
        )
        d.insert(
            "timeline_receipts",
            execution_id=key,
            scope="finish",
            operation_key=key,
            state="confirmed",
            result_code=head["status"],
            updated_at=stamp,
        )
        changes.append({"type": "turn.finished"})
    commit(d, row, head, changes or [{"type": "turn.updated"}])


def checkpoint(d, r, frozen=None):
    if e := r.get("_timeline"):
        if r["status"] in FINAL:
            # Keep the exact frozen batch until the enclosing transaction has
            # committed. A rolled back final write must not lose dirty items.
            if "_timeline_final" not in r:
                r["_timeline_final"] = e.freeze(r)
            frozen = r["_timeline_final"]
        save(d, e, frozen or e.freeze(r))


def project_item(row, text):
    body = json.loads(row["body_json"])
    fields = {
        k: row[k]
        for k in (
            "item_id",
            "kind",
            "position",
            "revision",
            "agent_id",
            "parent_item_id",
        )
    }
    if row["kind"] == "text":
        start, end = row["start_cp"], row["end_cp"]
        body["text"] = text[start:end]
        fields["range"] = {"start_cp": start, "end_cp": end}
    return dict(**fields, body=body)


def snapshot(d, row, before=None):
    key = row["id"]
    rows = d.rows(
        """SELECT * FROM timeline_items WHERE execution_id=? AND position<?
                   ORDER BY position DESC LIMIT 65""",
        key,
        before or 2**53,
    )
    more = rows[63]["position"] if len(rows) > 64 else None
    page = rows[:64]
    if more and before is None:
        page.extend(
            d.rows(
                """SELECT * FROM timeline_items WHERE execution_id=? AND position<? AND
            ((kind='tool' AND json_extract(body_json,'$.state') IN ('pending','in_progress'))
            OR item_id IN (SELECT item_id FROM timeline_interactions WHERE execution_id=? AND state='open')
            OR item_id IN (SELECT item_id FROM timeline_jobs WHERE execution_id=? AND ended_at IS NULL))""",
                key,
                more,
                key,
                key,
            )
        )
    by_id = {i["item_id"]: i for i in page}
    for item in page:
        if (parent := item["parent_item_id"]) and parent not in by_id:
            by_id[parent] = d.one(
                "SELECT * FROM timeline_items WHERE execution_id=? AND item_id=?",
                key,
                parent,
            )
            page.append(by_id[parent])
    text = d.value("SELECT partial_text FROM runs WHERE id=?", row["run_id"]) or ""
    return dict(
        **ref(row),
        mode="older" if before else "snapshot",
        before=more,
        items=[
            project_item(i, text) for i in sorted(page, key=lambda i: i["position"])
        ],
    )


def read(d, row, epoch, after, before):
    if epoch == row["epoch"]:
        if before:
            return snapshot(d, row, before)
        if after is not None and row["replay_floor"] <= after <= row["cursor"]:
            batches = []
            size = 0
            for cursor, payload, count in d.execute(
                """SELECT cursor,payload_json,byte_count FROM timeline_batches
                WHERE execution_id=? AND epoch=? AND cursor>? ORDER BY cursor LIMIT 64""",
                row["id"],
                epoch,
                after,
            ):
                if not payload or cursor != after + len(batches) + 1:
                    return snapshot(d, row)
                if size + count > 512 * 1024:
                    break
                batches.append(json.loads(payload))
                size += count
            if batches or after == row["cursor"]:
                return {
                    "mode": "delta",
                    "epoch": epoch,
                    "execution_id": row["id"],
                    "after": after,
                    "through": after + len(batches),
                    "head_cursor": row["cursor"],
                    "batches": batches,
                }
    return snapshot(d, row)


def visibility(d, r):
    for row in d.rows("SELECT * FROM timeline_executions WHERE run_id=?", r["id"]):
        head = head_of(row)
        head.update(
            visible_status="cancelled", completed_version_id=None, run_seq=r["seq"]
        )
        commit(d, row, head, [{"type": "turn.visibility"}])


def recover(d, run_id=None, auxiliary=None):
    """Only reconcile persisted facts. Never resume a program or replay a request."""
    for row in d.rows(
        """SELECT * FROM timeline_executions
       WHERE (? IS NULL OR run_id=?) AND (? IS NULL OR (id=? AND run_id IS NULL)) AND (phase!='ended' OR EXISTS
       (SELECT 1 FROM timeline_jobs WHERE execution_id=timeline_executions.id AND ended_at IS NULL))""",
        run_id,
        run_id,
        auxiliary,
        auxiliary,
    ):
        head = head_of(row)
        changes = []
        run = {}
        if head["phase"] != "ended":
            run = d.get("runs", row["run_id"]) if row["run_id"] else {}
            status = (
                "cancelled"
                if auxiliary
                or run.get("cancelled_by_user")
                or run.get("status") == "cancelled"
                else "interrupted"
            )
            head.update(
                status=status,
                visible_status=status,
                phase="ended",
                run_seq=run.get("seq"),
                reason_code="INTERRUPTED" if status == "interrupted" else None,
                finished_at=now(),
                ticking=False,
            )
            d.execute(
                "INSERT OR IGNORE INTO timeline_receipts VALUES(?,'finish',?,NULL,'confirmed',?,?)",
                row["id"],
                row["id"],
                status,
                now(),
            )
            changes.append({"type": "turn.finished"})
        for item in d.rows(
            "SELECT * FROM timeline_items WHERE execution_id=?", row["id"]
        ):
            body = json.loads(item["body_json"])
            state = body.get("state")
            if item["kind"] == "text" and not body["closed"]:
                body.update(
                    closed=True, start_cp=item["start_cp"], end_cp=item["end_cp"]
                )
            elif item["kind"] == "interaction" and state == "open":
                body.update(state="withdrawn")
            elif item["kind"] == "image" and state == "pending":
                body.update(state="missing")
            elif state in (
                "running",
                "waiting_user",
                "stopping",
                "pending",
                "in_progress",
            ):
                if item["kind"] == "tool" and body.get("start_ms") is not None:
                    body["end_ms"] = head["duration_ms"]
                body.update(
                    state="cancelled"
                    if head["status"] == "cancelled"
                    else "interrupted"
                )
            else:
                continue
            changes.append(
                write_item(
                    d,
                    row["id"],
                    dict(item, body=body),
                    run.get("partial_text", "") if row["phase"] != "ended" else "",
                    now(),
                )
            )
        if changes:
            commit(d, row, head, changes)
    if run_id is None and auxiliary is None:
        d.execute("UPDATE timeline_receipts SET state='unknown' WHERE state='claimed'")

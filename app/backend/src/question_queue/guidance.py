"""Prepare a scoped increment and settle its receipt before committing the answer."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import ExitStack

import commands
import drafts
import records
from acp_proxy.steering import METHOD
from attachments import READER_EXTENSIONS, VIDEO_EXTENSIONS
from context import format_materials_block, format_quoted_question
from db import Fault, now, require
from reader_broker import AuthorizedBlob
from session_messaging import store as links

from . import storage

logger = logging.getLogger(__name__)


def prepare(d, window, b, item, rid):
    row = d.one(
        "SELECT * FROM queue_items WHERE branch_id=? AND id=? AND state='steering' AND target_run_id=?",
        b,
        item,
        rid,
    )
    records.require_tree(d, d.get("branches", b)["tree_id"])
    data = storage.files(d, [item])[item]
    run = d.get("runs", rid)
    require(run["status"] == "running", "RUN_CHANGED")
    _, allowed = drafts.compute_materials(d, b, run_id=rid)
    added = {}
    for a in data["attachments"]:
        aid = a["attachment_id"]
        added[aid] = d.one(
            """SELECT a.*, a.id attachment_id, b.size_bytes,b.sha256,b.state blob_state
            FROM queue_files f JOIN attachments a ON f.attachment_id=a.id
            JOIN attachment_blobs b ON a.blob_id=b.id WHERE f.item_id=? AND a.id=? AND f.position IS NOT NULL""",
            item,
            aid,
        )
    focus = data["focus_attachment_ids"]
    materials = {**added, **{aid: allowed[aid] for aid in focus if aid in allowed}}
    require(
        set(focus) <= materials.keys()
        and all(m["blob_state"] == "available" for m in materials.values()),
        "ATTACHMENT_MISSING",
    )
    provider = window.provider
    caps = provider.model_files(run["model"])
    image_ids = set()
    size = window.image_bytes
    for aid, m in materials.items():
        if (
            window.images
            and m["extension"] in caps["native_image_extensions"]
            and window.image_count + len(image_ids)
            < commands.MAX_NATIVE_IMAGES_PER_TURN
            and size + m["size_bytes"] <= commands.MAX_NATIVE_IMAGE_TOTAL_BYTES
        ):
            image_ids.add(aid)
            size += m["size_bytes"]
    copies_available = (
        window.workspace
        and window.workspace.base
        and (not window.workspace.private or window.workspace.native_inputs)
    )
    if not copies_available:
        require(
            not any(m["extension"] in VIDEO_EXTENSIONS for m in materials.values()),
            "VIDEO_INPUT_UNAVAILABLE",
            422,
        )
        require(
            all(
                aid in image_ids or (window.reader_token and m["extension"] in READER_EXTENSIONS)
                for aid, m in materials.items()
            ),
            "FILE_READER_UNAVAILABLE",
        )
    display = [
        dict(
            records.attachment_dto(dict(m, id=aid)),
            origin="new" if aid in added else "inherited",
        )
        for aid, m in materials.items()
    ]
    files = provider.caps.get("files") or {}
    block = format_materials_block(
        display,
        focus,
        search_enabled=run["search_enabled"],
        native_image_ids=image_ids,
        reader_ready=bool(window.reader_token),
        ocr_ready=bool(files.get("ocr_ready")),
    )
    text = row["question"]
    raw = d.value("SELECT envelope FROM session_mail WHERE id=?", item)
    if raw:
        text = links.prompt(json.loads(raw), text)
    else:
        text = format_quoted_question(text)
    if not raw and (refs := json.loads(row["choice_json"]).get("references")):
        text = links.prompt(
            {
                "references": [
                    dict(
                        x,
                        reference=d.value(
                            "SELECT id FROM session_refs WHERE holder=? AND address=?",
                            b,
                            x["address"],
                        ),
                    )
                    for x in refs
                ]
            },
            text,
        )
    if text.lstrip().startswith("/"):
        text = "用户输入（按原文处理）\n" + text
    if block:
        text = block + "\n\n" + text
    cost = len(text.encode()) + 2048 * len(image_ids)
    require(cost <= window.budget, "INPUT_TOO_LONG")
    return text, added, materials, image_ids, size, cost


def settle(d, b, item, request, rid, outcome, answer_offset=0):
    if not d.value(
        "SELECT 1 FROM queue_items WHERE id=? AND state='steering' AND branch_id=? AND target_run_id=?",
        item,
        b,
        rid,
    ):
        return
    mail = d.value("SELECT id FROM session_mail WHERE id=? AND state='steering'", item)
    if mail and outcome == "not_sent":
        d.execute("DELETE FROM queue_items WHERE id=?", item)
        d.update("session_mail", item, state="inbox", attempt=rid)
        storage.changed(d, b)
        return
    if outcome in ("accepted", "observed"):
        if mail:
            d.update("session_mail", item, state="guided")
        d.update("queue_items", item, state="guided", updated_at=now())
        ordinal = d.value("SELECT count(*)+1 FROM run_guidance WHERE run_id=?", rid)
        prev = d.value(
            "SELECT coalesce(max(answer_offset),0) FROM run_guidance WHERE run_id=?",
            rid,
        )
        d.insert(
            "run_guidance",
            run_id=rid,
            ordinal=ordinal,
            item_id=item,
            delivery=outcome,
            answer_offset=max(prev, max(0, int(answer_offset))),
            accepted_at=now(),
        )
        storage.outcome(d, item, "guided", rid)
    elif outcome == "not_sent":
        d.update(
            "queue_items", item, state="waiting", target_run_id=None, updated_at=now()
        )
        # An inline attempt shares the add receipt, which tracks the queued item.
        d.execute(
            """UPDATE queue_receipts SET outcome=CASE
                 WHEN (SELECT operation FROM requests WHERE id=?)='queue_add'
                 THEN 'waiting' ELSE 'not_sent' END WHERE request_id=?""",
            request,
            request,
        )
    else:
        d.update("queue_items", item, state="uncertain", updated_at=now())
        d.execute(
            "UPDATE branches SET queue_paused_reason=coalesce(queue_paused_reason,'uncertain') WHERE id=?",
            b,
        )
        storage.outcome(d, item, "uncertain", rid)
    storage.changed(d, b)
    return storage.guidance(d, [rid]).get(rid, [])


async def deliver(queue, b, item, request, rid, window):
    jobs = queue.jobs
    outcome = "not_sent"
    answer_offset = 0
    stack = ExitStack()
    window.sent = False
    try:
        text, added, materials, ids, size, cost = await jobs.db.read(
            prepare, window, b, item, rid
        )
        for aid, meta in materials.items():
            if aid in ids:
                continue
            async with jobs.store.leases.lease(meta["blob_id"]):
                path = await asyncio.to_thread(
                    jobs.store.verify_or_quarantine, meta["blob_id"], meta["sha256"]
                )
                if not path:
                    await jobs.db.call(
                        lambda d, bid=meta["blob_id"]: d.update(
                            "attachment_blobs", bid, state="missing"
                        )
                    )
                    raise Fault("ATTACHMENT_MISSING", 410)
        images = await jobs._load_native_images(materials, ids)
        require(len(images) == len(ids), "ATTACHMENT_MISSING")
        blocks = [
            {"type": "text", "text": text},
            *[
                {"type": "image", "mimeType": i["mime_type"], "data": i["data"]}
                for i in images
            ],
        ]
        workspace = window.workspace
        if added and workspace and workspace.base:
            created = {}
            stack.callback(workspace.discard_inputs, created)
            await workspace.add_inputs(added, created=created)
        if window.reader_token and added:
            grants = [
                AuthorizedBlob(
                    aid, m["blob_id"], m["sha256"], m["extension"], m["blob_state"]
                )
                for aid, m in added.items()
                if m["extension"] in READER_EXTENSIONS
            ]
            if grants:
                stack.callback(jobs.broker.extend_run(rid, window.reader_token, grants))
        window.ticket.check()
        require(
            queue.channels.get(rid) is window
            and window.ready()
            and rid not in jobs.pending
            and jobs.runs[rid]["status"] == "running",
            "RUN_CHANGED",
        )
        row = jobs.runs.get(rid)
        fallback_offset = len(row["partial_text"]) if row else 0
        response = await window.client.call(
            METHOD, sessionId=window.client.session, operationId=request, prompt=blocks
        )
        outcome = response["outcome"]
        if outcome in ("observed", "accepted"):
            current = jobs.runs.get(rid)
            if window.offset is not None:
                answer_offset = window.offset
            elif not window.parallel and current is not None:
                answer_offset = len(current["partial_text"])
            else:
                answer_offset = fallback_offset
            stack.pop_all()
            window.received = True
            window.budget -= cost
            window.image_count += len(ids)
            window.image_bytes = size
            window.ticket.native.completed = None
    except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001 - no replay after transport handoff
        outcome = "uncertain" if window.sent else "not_sent"
        if not window.sent and isinstance(exc, Fault) and exc.code != "RUN_CHANGED":
            window.rejected[item] = exc.code
        if window.sent and window.parallel:
            window.error = (
                exc if isinstance(exc, Fault) else Fault("UNCONFIRMED_COMPLETION", 503)
            )
    finally:
        try:
            if outcome == "not_sent" and window.sent:
                window.rejected[item] = "not_sent"
            stack.close()
            notes = await jobs.db.call(
                settle, b, item, request, rid, outcome, answer_offset
            )
            row = jobs.runs.get(rid)
            if outcome in ("accepted", "observed") and notes:
                queue.forget(item)
                if row and row["status"] == "running":
                    row["guidance"] = notes
                    if e := row.get("_timeline"):
                        e.put(
                            "guidance",
                            item,
                            {
                                "queue_item_id": item,
                                "answer_offset": notes[-1]["answer_offset"],
                                "delivery": outcome,
                            },
                        )
                    jobs.emit(
                        dict(type="run.guidance", guidance=notes[-1], **jobs.tick(row))
                    )
        except Exception as exc:  # noqa: BLE001 - never expose adapter or database details
            logger.warning("Guidance settlement failed (%s)", type(exc).__name__)
            window.error = Fault("UNCONFIRMED_COMPLETION", 503)
        finally:
            queue.deliveries.pop(rid, None)
            window.status()
            jobs.mail.wake()

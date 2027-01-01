"""Draft lifecycle, three-phase upload state machine, recursive S(Q) authorization, and orphan GC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import answer_files
import path_spans
import sidebar_activity
from attachments import (
    MAX_FILE_BYTES,
    MAX_NEW_FILES,
    validate_filename,
)
from db import Fault, now, require, uid
from records import (
    PathView,
    anchor_columns,
    anchor_input,
    attachment_dto,
    batch_question_files,
    cancelled_inputs,
    cleanup_orphans,
    error,
    mark_tree_used,
    pending_inputs,
    require_tree,
    visible,
)
from workspaces.capacity import Upload, current_upload

__all__ = [
    "authorize_content",
    "batch_question_files",
    "begin_upload_content",
    "bind_and_consume_draft",
    "check_targets",
    "cleanup_orphans",
    "complete_upload_content",
    "compute_materials",
    "create_or_get_draft",
    "delete_draft",
    "delete_upload",
    "expire_stale_uploads",
    "fail_upload_content",
    "format_draft",
    "get_draft",
    "is_draft_stale",
    "list_branch_drafts",
    "list_child_drafts",
    "patch_draft",
    "prune_question_draft_focus",
    "reserve_upload",
    "validate_submission_draft",
]


def _branch_version(d, branch, version):
    if d.owner_id is not None:
        d.one(
            """select v.id from message_versions v join messages m on v.message_id=m.id
               where m.branch_id=?1 and v.id=?2 union all
               select planned_id from runs where branch_id=?1 and planned_id=?2""",
            branch,
            version,
        )


def check_targets(d, op, target, data, *, replay):
    """Check body references in this library before provider and receipt lookup."""
    if d.owner_id is None or replay:
        # An exact replay inside this owner's request table may reference an
        # already consumed draft. Changed payloads may not take this path.
        return
    if op == "regenerate":
        d.one(
            """select v.id from message_versions v join messages a on a.id=v.message_id
               join message_versions q on q.id=a.predecessor_version_id
               join messages m on q.message_id=m.id and m.branch_id=a.branch_id
               where v.id=? and m.id=? and m.role='user' and a.role='assistant'""",
            data["answer_version_id"],
            target,
        )
    if op not in ("children", "questions"):
        return
    anchor = data.get("anchor")
    version = anchor["message_version_id"] if anchor else data.get("tip_version_id")
    if version is not None:
        _branch_version(d, target, version)
    if draft_id := data.get("draft_id"):
        draft = d.get("drafts", draft_id)
        manual = op == "children" and not data.get("origin")
        require(
            draft["branch_id"] == target
            and draft["kind"] == ("child" if manual else "question")
            and (not manual or draft["anchor_version_id"] == version),
            "NOT_FOUND",
            404,
        )
        ready = {
            row["id"]
            for row in d.rows(
                """select a.id from attachments a join draft_uploads u on a.upload_id=u.id
                   where u.draft_id=? and u.state='ready'""",
                draft_id,
            )
        }
        require(ready.issuperset(data["attachment_ids"]), "NOT_FOUND", 404)
        if focus := data["focus_attachment_ids"]:
            available, missing = _allowed_focus_for_draft(d, draft)
            require((available | missing).issuperset(focus), "NOT_FOUND", 404)


def _upload_dto(d: Any, up: dict[str, Any]) -> dict[str, Any]:
    att = None
    if up["state"] == "ready":
        rows = d.rows(
            """SELECT a.id, a.name, a.extension, a.media_type, a.preview_kind,
                      b.size_bytes, b.state AS blob_state
               FROM attachments a JOIN attachment_blobs b ON b.id=a.blob_id
               WHERE a.upload_id=?""",
            up["id"],
        )
        if rows:
            att = attachment_dto(rows[0])
    return {
        "upload_id": up["id"],
        "name": up["name"],
        "size_bytes": up["size_bytes"],
        "state": up["state"],
        "attachment": att,
        "error": error(up["error_code"]) if up["state"] == "failed" else None,
    }


def _draft_anchor(row: dict[str, Any]) -> dict[str, Any] | None:
    if row["kind"] != "child" or not row["anchor_version_id"]:
        return None
    return anchor_input(row, "anchor_version_id")


def is_draft_stale(
    d: Any, row: dict[str, Any], path_view: PathView | None = None
) -> bool:
    if row["kind"] != "child":
        return False
    p = path_view or PathView(d, row["branch_id"])
    return row["anchor_version_id"] not in p.path


def _focus_ids(d: Any, draft_id: str) -> list[str]:
    return [
        r["attachment_id"]
        for r in d.rows(
            "SELECT attachment_id FROM draft_focus WHERE draft_id=? ORDER BY rowid ASC",
            draft_id,
        )
    ]


def format_draft(
    d: Any, row: dict[str, Any], path_view: PathView | None = None
) -> dict[str, Any]:
    uploads = d.rows(
        "SELECT * FROM draft_uploads WHERE draft_id=? ORDER BY created_at ASC, rowid ASC",
        row["id"],
    )
    return {
        "draft_id": row["id"],
        "branch_id": row["branch_id"],
        "kind": row["kind"],
        "anchor": _draft_anchor(row),
        **path_spans.fields(row),
        "question": row["question"],
        "title": row["title"] if row["kind"] == "child" else "",
        "harness_id": row["harness_id"],
        "model": row["model"],
        "effort": row["effort"],
        "focus_attachment_ids": _focus_ids(d, row["id"]),
        "uploads": [_upload_dto(d, u) for u in uploads],
        "draft_revision": row["draft_revision"],
        "updated_at": row["updated_at"],
        "preparing_request_id": row["preparing_request_id"],
        "is_stale": is_draft_stale(d, row, path_view),
    }


def _collect_question_chain(
    d: Any,
    branch_id: str,
    cutoff_qv: str | None,
    *,
    visited: set[str] | None = None,
    expected_tree_id: str | None = None,
) -> list[dict[str, Any]]:
    """Recursively collect ordered user question versions along ancestor fork points up to cutoff_qv."""
    seen = visited if visited is not None else set()
    if branch_id in seen:
        raise Fault("INVALID_BACKUP", 422)
    seen.add(branch_id)

    b = d.get("branches", branch_id)
    if expected_tree_id is not None and b["tree_id"] != expected_tree_id:
        if d.owner_id is not None:
            raise Fault("NOT_FOUND", 404)
        raise Fault("PERMISSION_DENIED", 403)
    tree_id = b["tree_id"]

    ancestor_chain: list[dict[str, Any]] = []
    if b["parent_id"]:
        anc = d.rows(
            "SELECT message_version_id FROM anchors WHERE child_branch_id=?", branch_id
        )
        if anc:
            parent_ans_vid = anc[0]["message_version_id"]
            parent_msg = d.one(
                """SELECT m.branch_id, m.role, m.predecessor_version_id
                   FROM message_versions v JOIN messages m ON m.id=v.message_id
                   WHERE v.id=?""",
                parent_ans_vid,
            )
            require(
                parent_msg["branch_id"] == b["parent_id"]
                and parent_msg["role"] == "assistant",
                "INVALID_BACKUP",
                422,
            )
            parent_qv = parent_msg["predecessor_version_id"]
            ancestor_chain = _collect_question_chain(
                d,
                b["parent_id"],
                parent_qv,
                visited=seen,
                expected_tree_id=tree_id,
            )

            if ancestor_chain:
                ancestor_chain[-1]["answer_id"] = parent_ans_vid

    if cutoff_qv is None:
        return ancestor_chain

    # Walk backwards from cutoff_qv within branch_id along predecessor_version_id
    rows = d.rows(
        """WITH RECURSIVE chain(vid, mid, role, pred, depth, answer_id) AS (
               SELECT v.id, m.id, m.role, m.predecessor_version_id, 0, NULL
               FROM message_versions v JOIN messages m ON m.id=v.message_id
               WHERE v.id=? AND m.branch_id=?
               UNION ALL
               SELECT pv.id, pm.id, pm.role, pm.predecessor_version_id, c.depth + 1, c.vid
               FROM chain c
               JOIN message_versions pv ON pv.id=c.pred
               JOIN messages pm ON pm.id=pv.message_id
               WHERE pm.branch_id=? AND c.depth < 10000
           )
           SELECT vid,mid,role,depth,answer_id
           FROM chain c WHERE role='user' ORDER BY depth DESC""",
        cutoff_qv,
        branch_id,
        branch_id,
    )
    local_chain = [
        {
            "branch_id": branch_id,
            "question_message_id": r["mid"],
            "answer_id": r["answer_id"],
            "question_version_id": r["vid"],
        }
        for r in rows
    ]
    prior = cancelled_inputs(d, branch_id)
    for item in local_chain:
        ancestor_chain.extend(prior.get(item["question_version_id"], []))
        ancestor_chain.append(item)
    return ancestor_chain


def _question_version_for_tip(
    d: Any, branch_id: str, tip_version_id: str | None
) -> str | None:
    if not tip_version_id:
        return None
    row = d.one(
        """SELECT v.id, m.branch_id, m.role, m.predecessor_version_id
           FROM message_versions v JOIN messages m ON m.id=v.message_id
           WHERE v.id=?""",
        tip_version_id,
    )
    require(row["branch_id"] == branch_id, "NOT_FOUND", 404)
    if row["role"] == "user":
        return row["id"]
    return row["predecessor_version_id"]


def compute_materials(
    d: Any,
    branch_id: str,
    *,
    version_id: str | None = None,
    fork_version_id: str | None = None,
    draft_id: str | None = None,
    run_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Compute S(Q) materials response and an internal map {attachment_id: blob_meta}."""
    provided = sum(
        1 for x in (version_id, fork_version_id, draft_id, run_id) if x is not None
    )
    require(provided <= 1, "INVALID_ATTACHMENT_INPUT", 422)

    b = d.get("branches", branch_id)
    new_qv: str | None = None
    tip_out: str | None = b["active_tip_id"]

    if run_id is not None:
        current = d.one(
            "SELECT question_version_id FROM runs WHERE id=? AND branch_id=?",
            run_id,
            branch_id,
        )
        version_id = current["question_version_id"]
    if version_id is not None:
        # Must be a real message_versions.id belonging to branch_id (never a pre-allocated planned_id)
        rows = d.rows(
            """SELECT v.id, m.branch_id, m.role, m.predecessor_version_id
               FROM message_versions v JOIN messages m ON m.id=v.message_id
               WHERE v.id=?""",
            version_id,
        )
        if not rows:
            # Distinguish planned_id (uncompleted run) from completely missing version
            planned = d.rows(
                "SELECT branch_id FROM runs WHERE planned_id=?", version_id
            )
            if planned:
                require(planned[0]["branch_id"] == branch_id, "NOT_FOUND", 404)
                raise Fault("INVALID_ATTACHMENT_INPUT", 422)
            raise Fault("NOT_FOUND", 404)
        vrow = rows[0]
        require(vrow["branch_id"] == branch_id, "NOT_FOUND", 404)
        target_qv = (
            vrow["id"] if vrow["role"] == "user" else vrow["predecessor_version_id"]
        )
        new_qv = target_qv
        tip_out = version_id
    elif fork_version_id is not None:
        _branch_version(d, branch_id, fork_version_id)
        p = PathView(d, branch_id)
        require(
            fork_version_id in p.attempts
            and visible(p.attempts[fork_version_id]) == "completed",
            "INVALID_ANCHOR",
            422,
        )
        require(fork_version_id in p.path, "HISTORICAL_VERSION_READ_ONLY", 409)
        target_qv = _question_version_for_tip(d, branch_id, fork_version_id)
        tip_out = fork_version_id
    elif draft_id is not None:
        draft = d.get("drafts", draft_id)
        require(draft["branch_id"] == branch_id, "NOT_FOUND", 404)
        if draft["kind"] == "child":
            target_qv = _question_version_for_tip(
                d, branch_id, draft["anchor_version_id"]
            )
            tip_out = draft["anchor_version_id"]
        else:
            target_qv = _question_version_for_tip(d, branch_id, b["active_tip_id"])
            tip_out = b["active_tip_id"]
    else:
        target_qv = _question_version_for_tip(d, branch_id, b["active_tip_id"])
        tip_out = b["active_tip_id"]

    chain = _collect_question_chain(d, branch_id, target_qv)
    if target_qv and tip_out != target_qv:
        chain[-1]["answer_id"] = tip_out
    if version_id is None and fork_version_id is None and (
        draft_id is None or draft["kind"] == "question"
    ):
        chain.extend(pending_inputs(d, branch_id, b["active_tip_id"]))
    if not chain:
        return (
            {
                "branch_id": branch_id,
                "tip_version_id": tip_out,
                "items": [],
                "available_count": 0,
            },
            {},
        )

    order_map = {item["question_version_id"]: idx for idx, item in enumerate(chain)}
    origin_meta = {item["question_version_id"]: item for item in chain}
    placeholders = ",".join("?" for _ in chain)
    rows = d.rows(
        f"""SELECT qa.question_version_id, qa.position,
                   a.id, a.blob_id, a.name, a.extension, a.media_type, a.preview_kind,
                   b.sha256, b.size_bytes, b.state AS blob_state
            FROM question_attachments qa
            JOIN attachments a ON a.id=qa.attachment_id
            JOIN attachment_blobs b ON b.id=a.blob_id
            WHERE qa.question_version_id IN ({placeholders})""",
        *[item["question_version_id"] for item in chain],
    )
    answers = [q["answer_id"] for q in chain if q.get("answer_id")]
    if answers or run_id:
        rows.extend(
            d.rows(
                f"""SELECT r.question_version_id, (10*g.ordinal+f.position) position,
                a.id,a.blob_id,a.name,a.extension,a.media_type,a.preview_kind,b.sha256,b.size_bytes,b.state AS blob_state,
                g.item_id, g.run_id, r.answer_version_id
            FROM run_guidance g JOIN runs r ON g.run_id=r.id
            JOIN queue_files f ON f.item_id=g.item_id AND f.position IS NOT NULL
            JOIN attachments a ON a.id=f.attachment_id JOIN attachment_blobs b ON b.id=a.blob_id
            WHERE r.id=? OR r.answer_version_id IN ({",".join("?" for _ in answers) or "NULL"})""",
                run_id,
                *answers,
            )
        )
    rows.sort(key=lambda r: (order_map[r["question_version_id"]], r["position"]))

    items: list[dict[str, Any]] = []
    internal: dict[str, dict[str, Any]] = {}
    seen_att: set[str] = set()
    available_count = 0
    for r in rows:
        aid = r["id"]
        if aid in seen_att:
            continue
        seen_att.add(aid)
        src = origin_meta[r["question_version_id"]]
        avail = "available" if r["blob_state"] == "available" else "missing"
        if avail == "available":
            available_count += 1
        items.append(
            {
                "attachment_id": aid,
                "name": r["name"],
                "extension": r["extension"],
                "media_type": r["media_type"],
                "size_bytes": r["size_bytes"],
                "availability": avail,
                "preview_kind": r["preview_kind"],
                "origin": "new"
                if (new_qv and r["question_version_id"] == new_qv)
                else "inherited",
                **(
                    {
                        "source_guidance_item_id": r["item_id"],
                        "source_run_id": r["run_id"],
                        "source_answer_version_id": r["answer_version_id"],
                    }
                    if "item_id" in r
                    else {}
                ),
                "source_branch_id": src["branch_id"],
                "source_question_message_id": src["question_message_id"],
                "source_question_version_id": src["question_version_id"],
            }
        )
        internal[aid] = {
            "attachment_id": aid,
            "blob_id": r["blob_id"],
            "sha256": r["sha256"],
            "extension": r["extension"],
            "media_type": r["media_type"],
            "preview_kind": r["preview_kind"],
            "size_bytes": r["size_bytes"],
            "blob_state": r["blob_state"],
            "name": r["name"],
        }

    for display, meta in answer_files.materials(d, branch_id, tip_out):
        items.append(display)
        internal[display["attachment_id"]] = meta
        available_count += int(display["availability"] == "available")
    return (
        {
            "branch_id": branch_id,
            "tip_version_id": tip_out,
            "items": items,
            "available_count": available_count,
        },
        internal,
    )


def authorize_content(
    d: Any,
    branch_id: str,
    attachment_id: str,
    *,
    version_id: str | None = None,
    fork_version_id: str | None = None,
    draft_id: str | None = None,
    run_id: str | None = None,
    queue_item_id: str | None = None,
    download: bool = False,
) -> dict[str, Any]:
    """Authorize before revealing existence, file type or missing content."""
    _, internal = compute_materials(
        d,
        branch_id,
        version_id=version_id,
        fork_version_id=fork_version_id,
        draft_id=draft_id,
        run_id=run_id,
    )
    if queue_item_id is not None:
        require(
            all(x is None for x in (version_id, fork_version_id, draft_id, run_id)),
            "INVALID_ATTACHMENT_INPUT",
            422,
        )
        internal = {
            r["attachment_id"]: r
            for r in d.rows(
                """SELECT a.id attachment_id,a.blob_id,a.name,a.extension,a.media_type,a.preview_kind,b.sha256,b.size_bytes,b.state blob_state
          FROM queue_files f JOIN queue_items q ON f.item_id=q.id JOIN attachments a ON a.id=f.attachment_id
          JOIN attachment_blobs b ON b.id=a.blob_id
          WHERE q.branch_id=? AND q.id=? AND q.state!='guided' AND f.position IS NOT NULL""",
                branch_id,
                queue_item_id,
            )
        }
    if draft_id is not None:
        # Draft mode additionally allows previewing this draft's own ready uploads
        draft_rows = d.rows(
            """SELECT a.id, a.blob_id, a.name, a.extension, a.media_type, a.preview_kind,
                      b.sha256, b.size_bytes, b.state AS blob_state
               FROM draft_uploads u
               JOIN attachments a ON a.upload_id=u.id
               JOIN attachment_blobs b ON b.id=a.blob_id
               WHERE u.draft_id=? AND u.state='ready'""",
            draft_id,
        )
        for r in draft_rows:
            internal[r["id"]] = {
                "attachment_id": r["id"],
                "blob_id": r["blob_id"],
                "sha256": r["sha256"],
                "extension": r["extension"],
                "media_type": r["media_type"],
                "preview_kind": r["preview_kind"],
                "size_bytes": r["size_bytes"],
                "blob_state": r["blob_state"],
                "name": r["name"],
            }

    meta = internal.get(attachment_id)
    if not meta:
        if d.owner_id is not None:
            raise Fault("NOT_FOUND", 404)
        raise Fault("PERMISSION_DENIED", 403)
    if meta["blob_state"] != "available":
        raise Fault("ATTACHMENT_MISSING", 410)
    if download:
        require(meta.get("generated"), "NOT_FOUND", 404)
    elif meta["preview_kind"] == "none":
        raise Fault("PREVIEW_UNAVAILABLE", 415)
    return meta


# SQLite's default trim only removes spaces. Match ECMAScript String.trim().
WHITESPACE = "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    chr(cp) for cp in range(0x2000, 0x200B)
)
VISIBLE_CONTENT = """(trim(d.question, ?) != '' OR d.preparing_request_id IS NOT NULL
         OR EXISTS (SELECT 1 FROM draft_focus WHERE draft_id=d.id)
         OR EXISTS (SELECT 1 FROM draft_uploads WHERE draft_id=d.id))"""


_VISIBLE_CHILD = "d.kind='child' AND " + VISIBLE_CONTENT


def roots_with_child_drafts(d, project_id: str) -> list[str]:
    rows = d.rows(
        f"""SELECT t.id FROM trees t
            WHERE t.project_id=? AND t.state='active' AND EXISTS (
                SELECT 1 FROM branches b JOIN drafts d ON d.branch_id=b.id
                WHERE b.tree_id=t.id AND b.parent_id IS NULL AND {_VISIBLE_CHILD}
            ) ORDER BY t.position""",
        project_id,
        WHITESPACE,
    )
    return [row["id"] for row in rows]


def list_child_drafts(d: Any, tree_id: str) -> list[dict[str, Any]]:
    require_tree(d, tree_id)
    return d.rows(
        f"""SELECT d.id draft_id, d.branch_id, d.draft_revision, d.updated_at
           FROM drafts d JOIN branches b ON b.id=d.branch_id
           WHERE b.tree_id=? AND {_VISIBLE_CHILD}
           ORDER BY d.updated_at DESC, d.rowid DESC""",
        tree_id,
        WHITESPACE,
    )


def list_branch_drafts(d: Any, branch_id: str) -> list[dict[str, Any]]:
    p = PathView(d, branch_id)
    rows = d.rows(
        "SELECT * FROM drafts WHERE branch_id=? ORDER BY updated_at DESC, rowid DESC",
        branch_id,
    )
    return [format_draft(d, r, p) for r in rows]


def create_or_get_draft(
    d: Any,
    branch_id: str,
    kind: str,
    anchor: dict[str, Any] | None,
) -> tuple[dict[str, Any], bool]:
    p = PathView(d, branch_id)
    if kind == "question":
        require(anchor is None, "INVALID_ATTACHMENT_INPUT", 422)
        existing = d.rows(
            "SELECT * FROM drafts WHERE branch_id=? AND kind='question'", branch_id
        )
        if existing:
            return format_draft(d, existing[0], p), False
        did = uid()
        ts = now()
        d.insert(
            "drafts",
            id=did,
            branch_id=branch_id,
            kind="question",
            question="",
            title="",
            draft_revision=1,
            updated_at=ts,
        )
        return format_draft(d, d.get("drafts", did), p), True

    # kind == "child"
    require(anchor is not None, "INVALID_ANCHOR", 422)
    assert anchor is not None
    _branch_version(d, branch_id, anchor["message_version_id"])
    v = p.validate_anchor(anchor)
    fields = anchor_columns(anchor)

    existing = d.rows(
        """SELECT * FROM drafts
           WHERE branch_id=? AND kind='child'
             AND anchor_version_id=? AND anchor_kind=? AND start_offset IS ?
             AND end_offset IS ? AND normalization_version IS ?""",
        branch_id,
        v,
        fields["anchor_kind"],
        fields["start_offset"],
        fields["end_offset"],
        fields["normalization_version"],
    )
    if existing:
        return format_draft(d, existing[0], p), False

    did = uid()
    ts = now()
    d.insert(
        "drafts",
        id=did,
        branch_id=branch_id,
        kind="child",
        anchor_version_id=v,
        **fields,
        question="",
        title="",
        draft_revision=1,
        updated_at=ts,
    )
    return format_draft(d, d.get("drafts", did), p), True


def get_draft(d: Any, draft_id: str) -> dict[str, Any]:
    row = d.get("drafts", draft_id)
    return format_draft(d, row)


def _allowed_focus_for_draft(
    d: Any, draft: dict[str, Any]
) -> tuple[set[str], set[str]]:
    """Returns (available_allowed_ids, missing_allowed_ids) for a draft."""
    mats, _ = compute_materials(d, draft["branch_id"], draft_id=draft["id"])
    avail: set[str] = set()
    missing: set[str] = set()
    for item in mats["items"]:
        if item["availability"] == "available":
            avail.add(item["attachment_id"])
        else:
            missing.add(item["attachment_id"])
    ready_rows = d.rows(
        """SELECT a.id, b.state AS blob_state
           FROM draft_uploads u
           JOIN attachments a ON a.upload_id=u.id
           JOIN attachment_blobs b ON b.id=a.blob_id
           WHERE u.draft_id=? AND u.state='ready'""",
        draft["id"],
    )
    for r in ready_rows:
        if r["blob_state"] == "available":
            avail.add(r["id"])
        else:
            missing.add(r["id"])
    return avail, missing


def patch_draft(
    d: Any,
    draft_id: str,
    patch: dict[str, Any],
    if_match: int,
) -> dict[str, Any]:
    row = d.get("drafts", draft_id)
    p = PathView(d, row["branch_id"])
    require(not is_draft_stale(d, row, p), "HISTORICAL_VERSION_READ_ONLY", 409)
    require(row["preparing_request_id"] is None, "DRAFT_LOCKED", 409)
    require(row["draft_revision"] == if_match, "DRAFT_CONFLICT", 409)

    edited = (
        "question" in patch
        and patch["question"] != row["question"]
        and bool((patch["question"] or "").strip())
    )
    if "focus_attachment_ids" in patch:
        unique_focus = list(dict.fromkeys(patch["focus_attachment_ids"] or []))
        avail_ids, missing_ids = _allowed_focus_for_draft(d, row)
        if d.owner_id is not None:
            require(
                (avail_ids | missing_ids).issuperset(unique_focus), "NOT_FOUND", 404
            )
        for fid in unique_focus:
            if fid in missing_ids:
                raise Fault("ATTACHMENT_MISSING", 410)
            if fid not in avail_ids:
                raise Fault("INVALID_ATTACHMENT_INPUT", 422)
        previous_focus = _focus_ids(d, draft_id)
        if unique_focus != previous_focus:
            edited = edited or set(unique_focus) != set(previous_focus)
            d.execute("DELETE FROM draft_focus WHERE draft_id=?", draft_id)
            for fid in unique_focus:
                d.insert("draft_focus", draft_id=draft_id, attachment_id=fid)

    updates: dict[str, Any] = {
        "draft_revision": row["draft_revision"] + 1,
        "updated_at": now(),
    }
    if "question" in patch:
        require(isinstance(patch["question"], str), "VALIDATION_ERROR", 422)
        updates["question"] = patch["question"]
    if "question" in patch or "path_spans" in patch:
        updates["path_spans"] = path_spans.encode(
            patch.get("question", row["question"]), patch.get("path_spans", [])
        )
    if "title" in patch:
        updates["title"] = patch["title"] if row["kind"] == "child" else ""
    if row["kind"] == "question" and (
        "harness_id" in patch
        or (row["harness_id"] and {"model", "effort"} & patch.keys())
    ):
        require(
            {"harness_id", "model", "effort"} <= patch.keys(), "HARNESS_MISMATCH", 422
        )
        h = patch["harness_id"]
        if h is None:
            require(
                patch["model"] is None and patch["effort"] is None,
                "HARNESS_MISMATCH",
                422,
            )
        else:
            require(
                h and h != p.b["harness_id"] and p.versions, "HARNESS_MISMATCH", 422
            )
        updates["harness_id"] = h
    elif patch.get("harness_id") is not None:
        updates["harness_id"] = patch["harness_id"]
    if "model" in patch:
        updates["model"] = patch["model"]
    if "effort" in patch:
        updates["effort"] = patch["effort"]

    if not edited and _has_content(d, draft_id):
        sidebar_activity.keep_legacy_use(d, row)
    d.update("drafts", draft_id, **updates)
    if edited:
        _mark_edit(d, row)
    elif (
        row["kind"] == "child"
        and row["question"].strip()
        and not _has_content(d, row["id"])
    ):
        _child_removed(d, row)
    return format_draft(d, d.get("drafts", draft_id), p)


def _mark_edit(d, row):
    child = row["kind"] == "child"
    mark_tree_used(d, row["branch_id"], child=child, draft_id=row["id"])
    # Removing the last file or focus hides even the leading draft.
    if child and not _has_content(d, row["id"]):
        _child_removed(d, row)


def _has_content(d, draft_id):
    return d.value(
        f"select 1 from drafts d where id=? and {VISIBLE_CONTENT}", draft_id, WHITESPACE
    )


def _child_removed(d, row):
    tree = d.one(
        "select t.id,t.project_id from trees t join branches b on b.tree_id=t.id where b.id=?",
        row["branch_id"],
    )
    sidebar_activity.forget_draft(d, tree["id"], row["id"])
    d.catalog_changed([tree["project_id"]], [tree["id"]])


def delete_draft(d: Any, draft_id: str, if_match: int) -> tuple[list[str], list[str]]:
    row = d.get("drafts", draft_id)
    require(row["preparing_request_id"] is None, "DRAFT_LOCKED", 409)
    require(row["draft_revision"] == if_match, "DRAFT_CONFLICT", 409)
    upload_ids = [
        r["id"]
        for r in d.rows("SELECT id FROM draft_uploads WHERE draft_id=?", draft_id)
    ]
    if row["kind"] == "child" and _has_content(d, draft_id):
        _child_removed(d, row)
    d.execute("DELETE FROM drafts WHERE id=?", draft_id)
    pending_blobs = cleanup_orphans(d)
    return upload_ids, pending_blobs


def reserve_upload(
    d: Any,
    draft_id: str,
    upload_id: str,
    name: str,
    size_bytes: int,
    allowed_extensions: list[str],
) -> tuple[dict[str, Any], int, bool]:
    row = d.get("drafts", draft_id)
    p = PathView(d, row["branch_id"])
    require(not is_draft_stale(d, row, p), "HISTORICAL_VERSION_READ_ONLY", 409)
    require(row["preparing_request_id"] is None, "DRAFT_LOCKED", 409)

    existing = d.rows("SELECT * FROM draft_uploads WHERE id=?", upload_id)
    if existing:
        ex = existing[0]
        if d.owner_id is not None:
            require(ex["draft_id"] == draft_id, "NOT_FOUND", 404)
        if (
            ex["draft_id"] == draft_id
            and ex["name"] == name.strip()
            and ex["size_bytes"] == size_bytes
        ):
            return _upload_dto(d, ex), row["draft_revision"], False
        raise Fault("KEY_CONFLICT", 409)

    if size_bytes <= 0:
        raise Fault("EMPTY_FILE", 422)
    if size_bytes > MAX_FILE_BYTES:
        raise Fault("FILE_TOO_LARGE", 413)
    clean_name, _ = validate_filename(name, allowed_extensions)

    active_count = d.value(
        """SELECT COUNT(*) FROM draft_uploads
           WHERE draft_id=? AND state IN ('reserved','uploading','ready')""",
        draft_id,
    )
    if active_count >= MAX_NEW_FILES:
        raise Fault("TOO_MANY_FILES", 422)

    ts = now()
    d.insert(
        "draft_uploads",
        id=upload_id,
        draft_id=draft_id,
        name=clean_name,
        size_bytes=size_bytes,
        state="reserved",
        error_code=None,
        created_at=ts,
        updated_at=ts,
    )
    new_rev = row["draft_revision"] + 1
    d.update("drafts", draft_id, draft_revision=new_rev, updated_at=ts)
    _mark_edit(d, row)
    return _upload_dto(d, d.get("draft_uploads", upload_id)), new_rev, True


def begin_upload_content(
    d: Any, draft_id: str, upload_id: str, allowed_extensions: list[str]
) -> tuple[int, str, str]:
    row = d.get("drafts", draft_id)
    p = PathView(d, row["branch_id"])
    require(not is_draft_stale(d, row, p), "HISTORICAL_VERSION_READ_ONLY", 409)
    require(row["preparing_request_id"] is None, "DRAFT_LOCKED", 409)

    ups = d.rows(
        "SELECT * FROM draft_uploads WHERE id=? AND draft_id=?", upload_id, draft_id
    )
    if not ups:
        raise Fault("NOT_FOUND", 404)
    up = ups[0]
    require(up["state"] == "reserved", "UPLOAD_CONFLICT", 409)
    if d.owner_id is not None:
        # The same client-generated ID may have been deleted and re-reserved
        # after ASGI admission. Never write more than the approved reservation.
        require(
            current_upload.get()
            == Upload(
                d.owner_id, draft_id, upload_id, up["size_bytes"], up["created_at"]
            ),
            "UPLOAD_CONFLICT",
        )
    clean_name, ext = validate_filename(up["name"], allowed_extensions)
    d.update("draft_uploads", upload_id, state="uploading", updated_at=now())
    return up["size_bytes"], ext, clean_name


def fail_upload_content(d: Any, draft_id: str, upload_id: str, error_code: str) -> None:
    ups = d.rows(
        "SELECT id, state FROM draft_uploads WHERE id=? AND draft_id=?",
        upload_id,
        draft_id,
    )
    if (
        not ups
        or ups[0]["state"] == "ready"
        or (d.owner_id is not None and ups[0]["state"] != "uploading")
    ):
        return
    ts = now()
    d.update(
        "draft_uploads", upload_id, state="failed", error_code=error_code, updated_at=ts
    )
    d.execute(
        "UPDATE drafts SET draft_revision=draft_revision+1, updated_at=? WHERE id=?",
        ts,
        draft_id,
    )


def complete_upload_content(
    d: Any,
    draft_id: str,
    upload_id: str,
    *,
    blob_id: str,
    sha256_hex: str,
    size_bytes: int,
    clean_name: str,
    ext: str,
    media_type: str,
    preview_kind: str,
) -> tuple[dict[str, Any], int]:
    drafts = d.rows("SELECT * FROM drafts WHERE id=?", draft_id)
    if not drafts:
        raise Fault("NOT_FOUND", 404)
    draft = drafts[0]
    require(draft["preparing_request_id"] is None, "DRAFT_LOCKED", 409)
    ups = d.rows(
        "SELECT * FROM draft_uploads WHERE id=? AND draft_id=?", upload_id, draft_id
    )
    if not ups or ups[0]["state"] != "uploading":
        raise Fault("NOT_FOUND", 404)
    if d.owner_id is not None:
        require(
            current_upload.get()
            == Upload(
                d.owner_id, draft_id, upload_id, size_bytes, ups[0]["created_at"]
            ),
            "UPLOAD_CONFLICT",
        )

    ts = now()
    existing_blob = d.rows("SELECT id FROM attachment_blobs WHERE sha256=?", sha256_hex)
    if existing_blob:
        actual_blob_id = existing_blob[0]["id"]
        d.update("attachment_blobs", actual_blob_id, state="available")
    else:
        actual_blob_id = blob_id
        d.insert(
            "attachment_blobs",
            id=actual_blob_id,
            sha256=sha256_hex,
            size_bytes=size_bytes,
            state="available",
            created_at=ts,
        )

    att_id = uid()
    d.insert(
        "attachments",
        id=att_id,
        blob_id=actual_blob_id,
        name=clean_name,
        extension=ext,
        media_type=media_type,
        preview_kind=preview_kind,
        created_at=ts,
        upload_id=upload_id,
    )
    d.update("draft_uploads", upload_id, state="ready", error_code=None, updated_at=ts)
    new_rev = draft["draft_revision"] + 1
    d.update("drafts", draft_id, draft_revision=new_rev, updated_at=ts)
    return _upload_dto(d, d.get("draft_uploads", upload_id)), new_rev


def delete_upload(d: Any, draft_id: str, upload_id: str) -> tuple[int, list[str]]:
    row = d.get("drafts", draft_id)
    require(row["preparing_request_id"] is None, "DRAFT_LOCKED", 409)
    ups = d.rows(
        "SELECT * FROM draft_uploads WHERE id=? AND draft_id=?", upload_id, draft_id
    )
    if not ups:
        if d.owner_id is not None:
            raise Fault("NOT_FOUND", 404)
        return row["draft_revision"], []

    # Remove focus references to the attachment owned by this upload
    atts = d.rows("SELECT id FROM attachments WHERE upload_id=?", upload_id)
    for a in atts:
        d.execute(
            "DELETE FROM draft_focus WHERE draft_id=? AND attachment_id=?",
            draft_id,
            a["id"],
        )
    d.execute("DELETE FROM draft_uploads WHERE id=?", upload_id)
    pending = cleanup_orphans(d)
    new_rev = row["draft_revision"] + 1
    d.update("drafts", draft_id, draft_revision=new_rev, updated_at=now())
    _mark_edit(d, row)
    return new_rev, pending


def prune_question_draft_focus(d: Any, branch_id: str) -> None:
    """When a branch's active path changes, strip revoked inherited focus items on its question draft."""
    rows = d.rows(
        "SELECT * FROM drafts WHERE branch_id=? AND kind='question'", branch_id
    )
    if not rows:
        return
    draft = rows[0]
    focus = _focus_ids(d, draft["id"])
    if not focus:
        return
    avail_ids, missing_ids = _allowed_focus_for_draft(d, draft)
    allowed = avail_ids | missing_ids
    revoked = [fid for fid in focus if fid not in allowed]
    if revoked:
        for fid in revoked:
            d.execute(
                "DELETE FROM draft_focus WHERE draft_id=? AND attachment_id=?",
                draft["id"],
                fid,
            )
        d.update(
            "drafts",
            draft["id"],
            draft_revision=draft["draft_revision"] + 1,
            updated_at=now(),
        )


def expire_stale_uploads(
    d: Any, timeout_seconds: float, active: set[Upload] | None = None
) -> int:
    """Mark reserved/uploading rows inactive longer than timeout_seconds as failed."""
    cutoff = (datetime.now(UTC) - timedelta(seconds=timeout_seconds)).isoformat()
    stale = d.rows(
        """SELECT id, draft_id, size_bytes, created_at FROM draft_uploads
           WHERE state IN ('reserved','uploading') AND updated_at < ?""",
        cutoff,
    )
    if active:
        stale = [
            row
            for row in stale
            if Upload(
                d.owner_id,
                row["draft_id"],
                row["id"],
                row["size_bytes"],
                row["created_at"],
            )
            not in active
        ]
    if not stale:
        return 0
    ts = now()
    touched_drafts: set[str] = set()
    for row in stale:
        d.update(
            "draft_uploads",
            row["id"],
            state="failed",
            error_code="UPLOAD_INTERRUPTED",
            updated_at=ts,
        )
        touched_drafts.add(row["draft_id"])
    for did in touched_drafts:
        d.execute(
            "UPDATE drafts SET draft_revision=draft_revision+1, updated_at=? WHERE id=?",
            ts,
            did,
        )
    return len(stale)


def validate_submission_draft(
    d: Any,
    *,
    branch_id: str,
    kind: str,
    draft_id: str,
    draft_revision: int,
    attachment_ids: list[str],
    focus_attachment_ids: list[str],
    anchor: dict[str, Any] | None = None,
    check_lock: bool = True,
    expected_request_id: str | None = None,
) -> dict[str, Any]:
    """Validate draft scope, revision, ready attachment set, availability, and focus subset."""
    draft = d.get("drafts", draft_id)
    if d.owner_id is not None:
        require(
            draft["branch_id"] == branch_id and draft["kind"] == kind,
            "NOT_FOUND",
            404,
        )
    require(
        draft["branch_id"] == branch_id and draft["kind"] == kind,
        "INVALID_ATTACHMENT_INPUT",
        422,
    )
    p = PathView(d, branch_id)
    require(not is_draft_stale(d, draft, p), "HISTORICAL_VERSION_READ_ONLY", 409)
    if check_lock:
        if expected_request_id is not None:
            require(
                draft["preparing_request_id"] == expected_request_id,
                "DRAFT_LOCKED",
                409,
            )
        else:
            require(draft["preparing_request_id"] is None, "DRAFT_LOCKED", 409)
            require(draft["draft_revision"] == draft_revision, "DRAFT_CONFLICT", 409)

    if kind == "child" and anchor is not None:
        require(
            draft["anchor_version_id"] == anchor["message_version_id"]
            and draft["anchor_kind"] == anchor.get("kind", "selection")
            and draft["start_offset"] == anchor.get("start_offset")
            and draft["end_offset"] == anchor.get("end_offset")
            and draft["normalization_version"] == anchor.get("normalization_version"),
            "INVALID_ANCHOR",
            422,
        )

    uploads = d.rows("SELECT * FROM draft_uploads WHERE draft_id=?", draft_id)
    for up in uploads:
        if up["state"] != "ready":
            raise Fault("ATTACHMENT_NOT_READY", 409)

    ready_rows = d.rows(
        """SELECT a.id, b.state AS blob_state
           FROM draft_uploads u
           JOIN attachments a ON a.upload_id=u.id
           JOIN attachment_blobs b ON b.id=a.blob_id
           WHERE u.draft_id=? AND u.state='ready'""",
        draft_id,
    )
    ready_map = {r["id"]: r["blob_state"] for r in ready_rows}
    if d.owner_id is not None:
        require(set(attachment_ids) <= ready_map.keys(), "NOT_FOUND", 404)
    if len(attachment_ids) != len(set(attachment_ids)) or set(attachment_ids) != set(
        ready_map.keys()
    ):
        raise Fault("INVALID_ATTACHMENT_INPUT", 422)
    if len(attachment_ids) > MAX_NEW_FILES:
        raise Fault("TOO_MANY_FILES", 422)
    for aid in attachment_ids:
        if ready_map[aid] != "available":
            raise Fault("ATTACHMENT_MISSING", 410)

    if len(focus_attachment_ids) != len(set(focus_attachment_ids)):
        raise Fault("INVALID_ATTACHMENT_INPUT", 422)
    avail_allowed, missing_allowed = _allowed_focus_for_draft(d, draft)
    if d.owner_id is not None:
        require(
            (avail_allowed | missing_allowed).issuperset(focus_attachment_ids),
            "NOT_FOUND",
            404,
        )
    for fid in focus_attachment_ids:
        if fid in missing_allowed:
            raise Fault("ATTACHMENT_MISSING", 410)
        if fid not in avail_allowed:
            raise Fault("INVALID_ATTACHMENT_INPUT", 422)

    return draft


def bind_and_consume_draft(
    d: Any,
    *,
    draft_id: str,
    question_version_id: str,
    attachment_ids: list[str],
    focus_attachment_ids: list[str],
) -> None:
    """Atomically bind ready attachments & focus to question_version_id, then delete draft."""
    for pos, aid in enumerate(attachment_ids):
        d.insert(
            "question_attachments",
            question_version_id=question_version_id,
            attachment_id=aid,
            position=pos,
        )
    for fid in focus_attachment_ids:
        d.insert(
            "question_focus",
            question_version_id=question_version_id,
            attachment_id=fid,
        )
    # Deleting draft cascades draft_uploads -> ON DELETE SET NULL clears attachments.upload_id
    d.execute("DELETE FROM drafts WHERE id=?", draft_id)

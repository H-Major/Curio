"""Read the two visible endpoint turns without loading a BranchDetail."""

from db import ACTIVE
from selectable import normalize

# Mirror PathView.turns: include an unanswered question only if its predecessor
# is still on the path. A late cancellation is not a successful attempt.
ENDPOINTS = f"""
WITH RECURSIVE path(id) AS (
    SELECT active_tip_id FROM branches WHERE id=? AND active_tip_id IS NOT NULL
    UNION
    SELECT m.predecessor_version_id FROM path p
    JOIN message_versions v ON v.id=p.id JOIN messages m ON m.id=v.message_id
    WHERE m.predecessor_version_id IS NOT NULL
), bounds AS (
    SELECT min(q.rowid) AS first, max(q.rowid) AS last
    FROM messages m JOIN message_versions q ON q.message_id=m.id
    WHERE m.branch_id=? AND m.role='user'
    AND NOT EXISTS (SELECT 1 FROM message_versions edit
                    WHERE edit.message_id=q.message_id AND edit.ordinal>q.ordinal)
    AND (
        q.id IN path OR (
            (m.predecessor_version_id IS NULL OR m.predecessor_version_id IN path)
            AND NOT EXISTS (
                SELECT 1 FROM runs r WHERE r.question_version_id=q.id
                AND r.status='completed' AND NOT r.cancelled_by_user
            )
        )
    )
), endpoints AS (
    SELECT first AS pos FROM bounds UNION SELECT last FROM bounds
)
SELECT q.message_id AS question_message_id, q.id AS question_version_id,
       r.id, r.branch_id, r.planned_id, r.answer_version_id, r.seq, r.status,
       r.cancelled_by_user, r.error_code, r.model, r.effort, r.updated_at,
       CASE WHEN r.answer_version_id IS NULL THEN r.partial_text ELSE '' END AS partial_text
FROM endpoints e JOIN message_versions q ON q.rowid=e.pos
JOIN runs r ON r.rowid=(
    SELECT x.rowid FROM runs x WHERE x.question_version_id=q.id
    ORDER BY (x.status IN {ACTIVE}) DESC, (x.planned_id IN path) DESC, x.rowid DESC LIMIT 1
)
ORDER BY e.pos
"""


def excerpt(text: str, limit: int):
    clean = " ".join(text.split())
    return {"text": clean[:limit], "truncated": len(clean) > limit}


def version_excerpts(d, rows):
    limits = {r["question_version_id"]: 160 for r in rows}
    limits.update({r["answer_version_id"]: 320 for r in rows if r["answer_version_id"]})
    result = {}
    # One batch for up to four fields. Only expand prefixes whose whitespace
    # prevents determining whether there is another non-blank code point.
    ids = list(limits)
    for projection in ("substr(normalized_text,1,321)", "normalized_text"):
        if not ids:
            break
        params = ",".join("?" for _ in ids)
        fields = d.rows(
            f"SELECT id,{projection} AS body FROM message_versions WHERE id IN ({params})",
            *ids,
        )
        ids = []
        for field in fields:
            key, body = field["id"], field["body"]
            result[key] = excerpt(body, limits[key])
            if len(body) == 321 and not result[key]["truncated"]:
                ids.append(key)
    return result


def read(d, branch_id, snapshot):
    meta = d.one(
        """SELECT b.tree_id,t.revision,a.exact_text
        FROM branches b JOIN trees t ON t.id=b.tree_id
        LEFT JOIN anchors a ON a.child_branch_id=b.id WHERE b.id=?""",
        branch_id,
    )
    rows = d.rows(ENDPOINTS, branch_id, branch_id)
    texts = version_excerpts(d, rows)
    turns = []
    for row in rows:
        run = snapshot(row)
        answer = texts.get(row["answer_version_id"])
        if answer is None and run["status"] != "queued" and run["text"]:
            answer = excerpt(normalize(run["text"]), 320)
        turns.append(
            {
                "question_message_id": row["question_message_id"],
                "question": texts[row["question_version_id"]],
                "answer": answer if answer and answer["text"] else None,
                "visible_status": run["visible_status"],
                "run_id": run["run_id"],
                "seq": run["seq"],
            }
        )
    quote = meta.pop("exact_text")
    return {
        **meta,
        "branch_id": branch_id,
        "source_quote": excerpt(quote, 240) if quote is not None else None,
        "first_turn": turns[0] if turns else None,
        "latest_turn": turns[-1] if turns else None,
    }

"""Write a complete, shareable project snapshot before starting the download."""

import json
from contextlib import contextmanager

from pydantic import TypeAdapter
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from contracts import AnchorRecord
from db import Query, now, require
from records import anchor_record, batch_question_files

anchor_adapter = TypeAdapter(AnchorRecord)


@contextmanager
def connection(path, *, write=False):
    engine = create_engine(URL.create("sqlite", database=str(path)), poolclass=NullPool)
    try:
        with Session(engine) as session, session.begin():
            d = Query(session)
            d.execute("pragma foreign_keys=on")
            if not write:
                d.execute("pragma query_only=on")
            d.execute("begin immediate" if write else "begin")
            yield d
    finally:
        engine.dispose()


def versions(d, bid):
    result = d.execute(
        """select v.id,v.message_id,m.branch_id,m.role,v.ordinal version_index,
        m.predecessor_version_id,v.body raw_text,v.normalized_text,v.normalization_version,v.created_at,
        case when r.cancelled_by_user then 'cancelled' else coalesce(r.status,'completed') end status,
        r.harness_id,r.model,r.effort,r.search_enabled
        from messages m join message_versions v on v.message_id=m.id
        left join runs r on r.answer_version_id=v.id where m.branch_id=? order by v.rowid""",
        bid,
    )
    for batch in result.mappings().partitions(128):
        files = batch_question_files(d, [v["id"] for v in batch if v["role"] == "user"])
        for row in batch:
            v = dict(row)
            if v["search_enabled"] is not None:
                v["search_enabled"] = bool(v["search_enabled"])
            v["question_files"] = files.get(v["id"])
            yield v


def write_tree(d, out, t):
    tid = t["id"]
    nodes = d.rows(
        """select id,title,parent_id parent_branch_id,summary,summary_turns,active_tip_id from branches
        where tree_id=? order by depth,created_at,id""",
        tid,
    )
    anchors = {
        a["child_branch_id"]: anchor_adapter.validate_python(
            anchor_record(a)
        ).model_dump()
        for a in d.rows(
            "select a.*,b.title child_branch_title from anchors a join branches b on b.id=a.child_branch_id where b.tree_id=?",
            tid,
        )
    }
    roots = [b["id"] for b in nodes if not b["parent_branch_id"]]
    require(len(roots) == 1, "INVALID_BACKUP", 422)
    out.write(encode(dict(**t, root_branch_id=roots[0]))[:-1] + ',"branches":[')
    known = {}
    refs = set()
    focus = set()
    for i, b in enumerate(nodes):
        anchor = anchors.get(b["id"])
        if b["parent_branch_id"]:
            require(
                anchor
                and known.get(anchor["message_version_id"]) == b["parent_branch_id"],
                "INVALID_BACKUP",
                422,
            )
        if i:
            out.write(",")
        out.write(encode(dict(**b, source_anchor=anchor))[:-1] + ',"versions":[')
        for j, v in enumerate(versions(d, b["id"])):
            pred = v["predecessor_version_id"]
            require(not pred or known.get(pred) == b["id"], "INVALID_BACKUP", 422)
            known[v["id"]] = b["id"]
            if files := v["question_files"]:
                refs.update(a["attachment_id"] for a in files["attachments"])
                focus.update(files["focus_attachment_ids"])
            if j:
                out.write(",")
            out.write(encode(v))
        require(
            not b["active_tip_id"] or known.get(b["active_tip_id"]) == b["id"],
            "INVALID_BACKUP",
            422,
        )
        out.write("]}")
    require(focus <= refs, "INVALID_BACKUP", 422)
    out.write("]}")


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def export(path, pid, destination):
    try:
        with connection(path) as d, destination.open("x", encoding="utf-8") as out:
            project = d.one("select id,title,state from projects where id=?", pid)
            state = project.pop("state")
            require(
                state == "active",
                "PROJECT_ARCHIVED" if state == "archived" else "PENDING_DELETE",
            )
            out.write(
                encode(
                    {
                        "kind": "project",
                        "export_version": 4,
                        "exported_at": now(),
                        "project": project,
                    }
                )[:-1]
                + ',"trees":['
            )
            for i, t in enumerate(
                d.rows(
                    "select id,title from trees where project_id=? and state='active' order by position",
                    pid,
                )
            ):
                if i:
                    out.write(",")
                write_tree(d, out, t)
            out.write("]}")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise

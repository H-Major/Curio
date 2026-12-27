"""Write a complete, shareable project snapshot before starting the download."""

import errno
import json
import os
from contextlib import contextmanager

from pydantic import TypeAdapter
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

import answer_files
from chat_groups import require_project
from contracts import AnchorRecord
from db import Fault, Query, now, require
from question_queue import storage as followups
from records import anchor_record, batch_question_files
from workspaces import paths
from workspaces.capacity import export_budget

anchor_adapter = TypeAdapter(AnchorRecord)


@contextmanager
def connection(path, *, write=False):
    engine = create_engine(URL.create("sqlite", database=str(path)), poolclass=NullPool)
    try:
        with Session(engine) as session, session.begin():
            d = Query(session)
            d.execute("pragma foreign_keys=on")
            d.execute("pragma trusted_schema=off")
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
        r.id run_id,r.harness_id,r.model,r.effort,r.search_enabled
        from messages m join message_versions v on v.message_id=m.id
        left join runs r on r.answer_version_id=v.id where m.branch_id=? order by v.rowid""",
        bid,
    )
    for batch in result.mappings().partitions(128):
        files = batch_question_files(d, [v["id"] for v in batch if v["role"] == "user"])
        outputs = answer_files.by_version(
            d, [v["id"] for v in batch if v["role"] == "assistant"]
        )
        notes = followups.guidance(d, [row["run_id"] for row in batch])
        for row in batch:
            v = dict(row)
            if parts := notes.get(v.pop("run_id")):
                v["guidance"] = [
                    {
                        k: x[k]
                        for k in (
                            "ordinal",
                            "question",
                            "question_files",
                            "answer_offset",
                        )
                    }
                    for x in parts
                ]
            if v["search_enabled"] is not None:
                v["search_enabled"] = bool(v["search_enabled"])
            v["question_files"] = files.get(v["id"])
            if v["id"] in outputs:
                v["answer_files"] = outputs[v["id"]]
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
            refs.update(a["attachment_id"] for a in v.get("answer_files", []))
            for note in v.get("guidance", []):
                refs.update(
                    a["attachment_id"] for a in note["question_files"]["attachments"]
                )
                focus.update(note["question_files"]["focus_attachment_ids"])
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


class Output:
    def __init__(self, file, grow):
        self.file, self.grow, self.size = file, grow, 0

    def write(self, text):
        block = text.encode("utf-8")
        self.size += len(block)
        if self.grow is not None:
            self.grow(self.size)
        self.file.write(block)


def export(path, pid, destination, owner_id=None):
    budget = export_budget.get()
    if owner_id is not None:
        from owned_library import verify_owner

        require(
            path.parent.name == owner_id
            and destination.parent == path.parent / "exports"
            and budget is not None,
            "WORKSPACE_UNAVAILABLE",
            503,
        )
        paths.directory(destination.parent)
        verify_owner(path, owner_id)
    created = False
    try:
        with connection(path) as d, destination.open("xb") as file:
            created = True
            if owner_id is not None:
                require(
                    d.value("select owner_id from catalog_state where id=1")
                    == owner_id,
                    "WORKSPACE_UNAVAILABLE",
                    503,
                )
                if os.name != "nt":
                    os.fchmod(file.fileno(), 0o600)
            else:
                require(
                    not d.value(
                        "select 1 from pragma_table_info('catalog_state') where name='owner_id'"
                    ),
                    "WORKSPACE_UNAVAILABLE",
                    503,
                )
            out = Output(file, budget)
            require_project(pid)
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
    except BaseException as exc:
        if created:
            destination.unlink(missing_ok=True)
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            raise Fault("STORAGE_LIMIT", 507) from None
        raise

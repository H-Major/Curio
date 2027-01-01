"""Read-only pages and immutable, short-lived comparisons of confirmed branch views."""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from dataclasses import field as data_field
from itertools import islice
from typing import Annotated, Literal

from fastapi import Header, Query, Request

import contracts as c
import path_spans
import records
from db import Fault, remote_request, require, uid
from question_queue import storage as followups

PAGE_SIZE = 20
ID_PATTERN = (
    r"^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$"
)


@dataclass(frozen=True)
class Scope:
    library: str
    branch: str
    host: str
    origin: str | None
    remote: bool


@dataclass(frozen=True)
class Baseline:
    scope: Scope
    fields: dict[str, bytes]
    rows: dict[str, dict[str, bytes]]
    timelines: dict[str, tuple[str, int]] = data_field(default_factory=dict)


class Index:
    """Owned by one app/session and its event loop. Never retain conversation content."""

    def __init__(self, limit=256, ttl=900):
        self.limit = limit
        self.ttl = ttl
        self.generation = 0
        self.entries: OrderedDict[str, tuple[float, Baseline]] = OrderedDict()

    def invalidate(self, *, branches=None, remote=False, hosts=None):
        self.generation += 1
        for token, (_, item) in list(self.entries.items()):
            if branches is not None and item.scope.branch not in branches:
                continue
            if remote and not item.scope.remote:
                continue
            if hosts is not None and item.scope.host not in hosts:
                continue
            del self.entries[token]

    def get(self, token, scope):
        now = time.monotonic()
        while self.entries and next(iter(self.entries.values()))[0] <= now:
            self.entries.popitem(last=False)
        entry = self.entries.get(token)
        if entry and entry[1].scope == scope:
            self.entries.move_to_end(token)
            self.entries[token] = (now + self.ttl, entry[1])
            return entry[1]
        return None

    def put(self, token, item):
        self.entries[token] = (time.monotonic() + self.ttl, item)
        while len(self.entries) > self.limit:
            self.entries.popitem(last=False)


def coverage(path, selected, old, mode, at):
    ids = list(selected)
    positions = {q: i for i, q in enumerate(ids, 1)}
    included = set(ids[-PAGE_SIZE:])
    if old:
        included.update(positions.keys() & old.rows["turns"].keys())
    target = None
    if at:
        if at in path.attempts:
            q = path.attempts[at]["question_version_id"]
        else:
            require(path.versions.get(at, {}).get("role") == "user", "NOT_FOUND", 404)
            q = at
        if mode == "locate":
            current = path.displayed(selected, q, at)
            target = {
                "version_id": at,
                "question_version_id": q,
                "view": "current" if current else "history",
            }
            if current:
                start = (positions[q] - 1) // PAGE_SIZE * PAGE_SIZE
                included.update(ids[start : start + PAGE_SIZE])
        else:
            require(at == q, "NOT_FOUND", 404)
            require(q in positions, "REVISION_CONFLICT")
            i = positions[q] - 1
            included.add(q)  # Preserve the scroll boundary on reset.
            if mode == "before":
                included.update(ids[max(0, i - PAGE_SIZE) : i])
            else:
                included.update(ids[i + 1 : i + 1 + PAGE_SIZE])
    return [(q, positions[q]) for q in ids if q in included], target


def project(d, jobs, scope, old, mode, at):
    """One authorized transaction. Freeze the task once, even for live regenerations."""
    runs = records.active(d, scope.branch)
    current = jobs.snapshot(runs[0], d) if runs else None
    if mode == "activity":
        return {
            "library_id": scope.library,
            "branch_id": scope.branch,
            "active_run": current,
        }
    path = records.PathView(d, scope.branch)
    selected = path.selections(current)
    page, target = coverage(path, selected, old, mode, at)
    fields = path.branch_fields()
    source = fields.pop("source")
    fields.update(
        total_turns=len(selected), first_question_version_id=next(iter(selected), None)
    )
    path.load_outputs([selected[q][1] for q, _ in page if selected[q][1]])
    files = records.batch_question_files(d, [q for q, _ in page])
    result = {
        "head": fields,
        "source": source,
        "active_run": current,
        "turns": [],
        "questions": [],
        "answers": [],
    }
    for q, position in page:
        turn = path.turn_fields(q, selected[q], files[q], current)
        v = turn["active_answer_version_id"]
        display = path.detail(v) if v else None
        if display:
            raw = display.pop("raw_text")
            normalized = display.pop("normalized_text")
            if not current or current["answer_version_id"] != v:
                result["answers"].append(
                    {"id": v, "raw_text": raw, "normalized_text": normalized}
                )
        result["turns"].append(
            dict(
                **turn,
                position=position,
                versions=[path.attempt_index(r) for r in path.turn_attempts(q)],
                display=display,
            )
        )
        result["questions"].append(
            {"question_version_id": q, "question_text": path.versions[q]["body"]}
        )
    return target, result


def digest(value):
    data = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode()).digest()


def compare(scope, old, page):
    """Off the DB lock. Hash exact groups independently from metadata and from each other."""
    fields = {}
    rows = {}
    changes = {}
    for field in ("head", "source", "active_run"):
        value = page[field]
        fields[field] = digest(value)
        if not old or old.fields[field] != fields[field]:
            changes[field] = value
    for name in ("turns", "questions", "answers"):
        key = "id" if name == "answers" else "question_version_id"
        rows[name] = {}
        changed = []
        for row in page[name]:
            identity = row[key]
            stamp = digest(row)
            rows[name][identity] = stamp
            if not old or old.rows[name].get(identity) != stamp:
                changed.append(row)
        if changed or not old:
            changes[name] = changed
    removed = [q for q in old.rows["turns"] if q not in rows["turns"]] if old else []
    if removed or not old:
        changes["removed"] = removed
    return Baseline(scope, fields, rows), changes


def inherited(d, child):
    """Newest first, never follow a manual edge or the current parent tail."""
    seen = {child["id"]}
    while edge := d.value(
        "SELECT message_version_id FROM anchors WHERE child_branch_id=? AND is_harness_switch=1",
        child["id"],
    ):
        parent = child["parent_id"]
        require(parent and parent not in seen, "NOT_FOUND", 404)
        seen.add(parent)
        path = records.PathView(d, parent)
        require(
            path.b["tree_id"] == child["tree_id"]
            and edge in path.path
            and path.b["harness_id"] != child["harness_id"],
            "NOT_FOUND",
            404,
        )
        end = path.path.index(edge) + 1
        require(end % 2 == 0, "INVALID_ANCHOR", 422)
        for pos in range(end - 2, -1, -2):
            q, a = path.path[pos : pos + 2]
            run = path.attempts.get(a)
            require(
                run
                and records.visible(run) == "completed"
                and run["question_version_id"] == q
                and run["answer_version_id"] == a,
                "INVALID_ANCHOR",
                422,
            )
            yield path, q, a, pos == 0
        child = path.b


def switch_page(d, branch, library, before, after, at):
    child = d.get("branches", branch)
    tree = records.require_tree(d, child["tree_id"])
    rows = inherited(d, child)
    cursor = before or after or at
    newer = deque(maxlen=PAGE_SIZE + 1)
    row = None
    if cursor:
        for row in rows:
            if row[1] == cursor:
                break
            newer.append(row)
        else:
            raise Fault("NOT_FOUND", 404)
    if after:
        page = list(newer)[-PAGE_SIZE:]
        has_before, has_after = True, len(newer) > PAGE_SIZE
    else:
        page = [row] if at and row is not None else []
        page.extend(islice(rows, PAGE_SIZE + 1 - len(page)))
        require(cursor or page, "NOT_FOUND", 404)
        has_before, has_after = len(page) > PAGE_SIZE, bool(before or newer)
        page = page[:PAGE_SIZE]
    files = records.batch_question_files(d, [q for _, q, _, _ in page])
    outputs = {}
    for path, _, a, _ in page:
        outputs.setdefault(path, []).append(a)
    for path, versions in outputs.items():
        path.load_outputs(versions)
    items = []
    for path, q, a, first in reversed(page):
        question = path.versions[q]
        items.append(
            {
                "branch_id": path.b["id"],
                "harness_id": path.b["harness_id"],
                "question_message_id": question["message_id"],
                "question_version_id": q,
                "question_created_at": question["created_at"],
                **path_spans.fields(question),
                "question_text": question["body"],
                "question_files": files[q],
                "answer": dict(path.detail(a), anchors=[]),
                "source": path.branch_fields()["source"] if first else None,
            }
        )
    return {
        "branch_id": branch,
        "library_id": library,
        "revision": tree["revision"],
        "items": items,
        "has_before": has_before,
        "has_after": has_after,
    }


def register(router, jobs, index: Index):
    @router.get("/branches/{id}/switch-history", response_model=c.SwitchPage)
    async def switch_history(
        id: str,
        request: Request,
        library: Annotated[str, Header(alias="X-Library-Id", min_length=1)],
        before: Annotated[str | None, Query(min_length=1)] = None,
        after: Annotated[str | None, Query(min_length=1)] = None,
        at: Annotated[str | None, Query(min_length=1)] = None,
    ):
        params = request.query_params
        require(
            len(params.multi_items()) <= 1
            and params.keys() <= {"before", "after", "at"},
            "VALIDATION_ERROR",
            422,
        )
        return await jobs.db.read(switch_page, id, library, before, after, at)

    @router.get(
        "/branches/{id}/sync",
        response_model=c.BranchSyncResponse | c.BranchActivityResponse,
        response_model_exclude_unset=True,
    )
    async def sync(
        id: str,
        request: Request,
        library: Annotated[str, Header(alias="X-Library-Id", min_length=1)],
        base: Annotated[
            str | None, Header(alias="X-Branch-Base", pattern=ID_PATTERN)
        ] = None,
        mode: Literal["tail", "before", "after", "locate", "activity"] = "tail",
        at: Annotated[str | None, Query(min_length=1)] = None,
    ):
        params = request.query_params
        require(
            params.keys() <= {"mode", "at"}
            and len(params.multi_items()) == len(params)
            and (at is not None) == (mode in ("before", "after", "locate"))
            and (mode != "activity" or base is None)
            and len(request.headers.getlist("x-branch-base")) <= 1
            and len(request.headers.getlist("x-library-id")) == 1,
            "VALIDATION_ERROR",
            422,
        )
        scope = Scope(
            library,
            id,
            request.headers["host"],
            request.headers.get("origin"),
            remote_request.get(),
        )
        generation = index.generation

        def read(d):
            old = index.get(base, scope) if base else None
            data = project(d, jobs, scope, old, mode, at)
            # Drafts may change without advancing the conversation token.
            hint = followups.meta(d, id)
            if isinstance(data, tuple):
                from timeline.routes import branch_data

                hint.update(branch_data(d, id, data[1], jobs, old))
            if mode in ("tail", "locate"):
                hint["drafts_empty"] = not d.value(
                    "select 1 from drafts where branch_id=? limit 1", id
                )
            return old, data, hint

        old, data, hint = await jobs.db.read(read)
        if mode == "activity":
            return {**data, **hint}
        target, page = data
        item, changes = await asyncio.to_thread(compare, scope, old, page)
        envelope = {
            **hint,
            "library_id": library,
            "branch_id": id,
            "base": base,
            "target": target,
        }
        for ref in hint.get("timelines", ()):
            item.timelines[ref["execution_id"]] = (ref["epoch"], ref["cursor"])
        if not changes and old and old.timelines == item.timelines:
            return dict(**envelope, kind="same", token=base)
        token = uid()
        if generation == index.generation:
            index.put(token, item)
        return dict(
            **envelope, kind="delta" if old else "reset", token=token, changes=changes
        )

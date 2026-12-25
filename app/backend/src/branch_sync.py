"""Read-only pages and immutable, short-lived comparisons of confirmed branch views."""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Header, Query, Request

import contracts as c
import records
from db import remote_request, require, uid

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
                versions=[path.attempt_index(r) for r in path.by_question.get(q, [])],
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


def register(router, jobs, index: Index):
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
            hint = {}
            if mode in ("tail", "locate"):
                hint["drafts_empty"] = not d.value(
                    "select 1 from drafts where branch_id=? limit 1", id
                )
            return old, data, hint

        old, data, hint = await jobs.db.read(read)
        if mode == "activity":
            return data
        target, page = data
        item, changes = await asyncio.to_thread(compare, scope, old, page)
        envelope = {
            **hint,
            "library_id": library,
            "branch_id": id,
            "base": base,
            "target": target,
        }
        if not changes:
            return dict(**envelope, kind="same", token=base)
        token = uid()
        if generation == index.generation:
            index.put(token, item)
        return dict(
            **envelope, kind="delta" if old else "reset", token=token, changes=changes
        )

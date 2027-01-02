"""Copy explicit, project-scoped selections. Native sessions are never resumed."""

import hashlib
import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import zstandard
from pydantic import Field

import catalog
import project_choices
import sidebar_activity
from chat_groups import require_project
from commands import defaults
from contracts import Contract, ProjectBinding
from db import Fault, file_io, require, uid
from harness_plugins.local_sessions import Session, Turn
from harness_plugins.registry import BUILTINS
from maintenance import preferences
from personal_credentials import VaultError
from selectable import selectable

from . import bindings, host, imports, session_links

Key = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
READ_ERRORS = (
    ValueError,
    OSError,
    TypeError,
    KeyError,
    RecursionError,
    RuntimeError,
    OverflowError,
    sqlite3.Error,
    zstandard.ZstdError,
)


class Selection(ProjectBinding):
    session_id: Key


class Pending(Contract):
    import_id: Key


class PendingSelection(Pending):
    session_id: Key


class Batch(ProjectBinding):
    session_ids: list[Key] = Field(min_length=1, max_length=12)


class Candidate(Contract):
    session_id: str
    harness_id: str
    title: str
    updated_at: str
    model: str | None
    count: int | None


class Index(Contract):
    sessions: list[Candidate]
    unavailable: list[str]


class Pair(Contract):
    question: str
    answer: str
    model: str | None
    created_at: str
    completed_at: str


class WorkerIndex(Index):
    turns: dict[str, list[Pair]]


class Preview(Contract):
    turns: list[Pair]


class Result(Contract):
    imported: list[str]
    skipped: list[str]
    failed: list[str]


def stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def scan(path: Path):
    found: dict[str, tuple[Candidate, Session]] = {}
    unavailable = []
    for plugin in BUILTINS.all():
        if not plugin.local_sessions:
            continue
        try:
            for item in plugin.local_sessions(path):
                if not item.native_id:
                    continue
                key = hashlib.sha256(
                    f"{plugin.id}:{item.native_id}".encode()
                ).hexdigest()
                title = " ".join(item.title.split())[:200] or "未命名会话"
                row = Candidate(
                    session_id=key,
                    harness_id=plugin.id,
                    title=title,
                    model=item.model,
                    updated_at=stamp(item.updated),
                    count=item.count,
                )
                if key not in found or item.updated > found[key][1].updated:
                    found[key] = row, item
        except READ_ERRORS:
            logging.getLogger(__name__).debug("读取 %s 会话索引失败", plugin.id)
            unavailable.append(plugin.id)
    return found, unavailable


def directory(d, body: ProjectBinding):
    bindings.admin()
    require_project(body.project_id)
    catalog.active(d, body.project_id)
    binding = bindings.check(d, body.project_id, body.development_id)
    require(binding, "DIRECTORY_CHANGED")
    assert binding
    return binding


async def resolve(runtime, body: ProjectBinding | Pending):
    if isinstance(body, Pending):
        return await imports.candidate_directory(runtime, body.import_id)
    return await runtime.handle.db.read(directory, body)


async def discover(binding: bindings.Binding, selection=()):
    bound = binding.model_dump()
    if host.backend().delegated_account() is not None:
        result = await host.delegated_import(directory=bound, session_ids=selection)
        rows = WorkerIndex.model_validate(result)
        return (
            {
                row.session_id: (row, rows.turns.get(row.session_id, []))
                for row in rows.sessions
            },
            rows.unavailable,
        )
    await host.call("check", directory=bound)
    found, unavailable = await file_io(scan, Path(bound["path"]))
    return found, unavailable


def verify(d, body, binding):
    if isinstance(body, Pending):
        imports.check(d, [(body.import_id, binding)])
    else:
        directory(d, body)


def seen(d, body, binding):
    verify(d, body, binding)
    return session_links.existing(d)


async def index(runtime, body: ProjectBinding | Pending):
    binding = await resolve(runtime, body)
    found, unavailable = await discover(binding)
    stored = await runtime.handle.db.read(seen, body, binding)
    rows = [r for k, (r, _) in found.items() if k not in stored]
    return Index(
        sessions=sorted(rows, key=lambda r: r.updated_at, reverse=True),
        unavailable=unavailable,
    )


def read(item: Session | list[Pair]):
    if isinstance(item, list):
        return item
    turns = []
    try:
        for t in item.read():
            if not t.question.strip() or not t.answer.strip():
                continue
            turns.append(pair(t, item.updated))
    except READ_ERRORS:
        return []
    return turns


def pair(turn: Turn, fallback: float):
    return Pair(
        question=turn.question,
        answer=turn.answer,
        model=turn.model,
        created_at=stamp(turn.created or turn.completed or fallback),
        completed_at=stamp(turn.completed or turn.created or fallback),
    )


async def preview(runtime, body: Selection | PendingSelection):
    binding = await resolve(runtime, body)
    found, _ = await discover(binding, [body.session_id])
    require(body.session_id in found, "NOT_FOUND", 404)
    turns = await file_io(read, found[body.session_id][1])
    await host.call("check", directory=binding.model_dump())
    await runtime.handle.db.read(verify, body, binding)
    return Preview(turns=turns)


def prepare(item: Session | list[Pair]):
    # Markdown normalization and log decompression must not hold the library lock.
    return [
        (turn, selectable(turn.question)[0], selectable(turn.answer)[0])
        for turn in read(item)
    ]


def next_choice(d, jobs, pid, harness, native):
    """Prefer the previous model only within the user's chosen connection."""
    provider = jobs.providers.get(harness)
    if not provider:
        return None, None
    prefs = preferences(d)
    saved = project_choices.read(d, pid).get("by_harness", {}).get(harness)
    try:
        choice = (
            (saved["model"], saved["effort"]) if saved else defaults(provider, prefs)
        )
        models = provider.models
        hidden = prefs["harness_preferences"].get(harness, {}).get("hidden_models", ())
        current = models.get(choice[0])
        if not current or choice[0] in hidden:
            return None, None
        if native and current.get("native_id") != native:
            for key, model in models.items():
                if (
                    key not in hidden
                    and model.get("available", True)
                    and current.get("connection_id")
                    and model.get("connection_id") == current["connection_id"]
                    and model.get("native_id") == native
                ):
                    return key, model.get("default_effort")
        return choice
    except (Fault, VaultError):
        # A disconnected plugin must not block an offline history import.
        return None, None


def insert_turn(d, branch, harness, tip, prepared):
    turn, question, answer = prepared
    prev = tip
    for role, body, normalized, time in (
        ("user", turn.question, question, turn.created_at),
        ("assistant", turn.answer, answer, turn.completed_at),
    ):
        message, version = uid(), uid()
        d.insert(
            "messages",
            id=message,
            branch_id=branch,
            role=role,
            predecessor_version_id=prev,
            created_at=time,
        )
        d.insert(
            "message_versions",
            id=version,
            message_id=message,
            ordinal=1,
            body=body,
            normalized_text=normalized,
            created_at=time,
        )
        if role == "assistant":
            d.insert(
                "runs",
                id=uid(),
                branch_id=branch,
                harness_id=harness,
                question_version_id=prev,
                message_id=message,
                planned_id=version,
                answer_version_id=version,
                previous_tip=tip,
                status="completed",
                model=turn.model,
                search_enabled=0,
                created_at=turn.created_at,
                updated_at=turn.completed_at,
            )
        prev = version
    return prev


def append(d, jobs, body, row, turns):
    pid = body.project_id
    directory(d, body)
    if row.session_id in session_links.existing(d):
        return False
    tree, branch = uid(), uid()
    last = turns[-1][0]
    model, effort = next_choice(d, jobs, pid, row.harness_id, last.model or row.model)
    fields = {
        "title": row.title,
        "created_at": turns[0][0].created_at,
        "updated_at": max(row.updated_at, last.completed_at),
    }
    # Insert at the historical position without promoting the project as recently sent.
    pos = d.value(
        """SELECT coalesce(min(position) FILTER (WHERE updated_at < ?), count(*))
           FROM trees WHERE project_id=?""",
        fields["updated_at"],
        pid,
    )
    d.execute(
        "UPDATE trees SET position=-position-1 WHERE project_id=? AND position>=?",
        pid,
        pos,
    )
    d.execute(
        "UPDATE trees SET position=-position WHERE project_id=? AND position<0", pid
    )
    d.insert("trees", id=tree, project_id=pid, position=pos, **fields)
    d.insert(
        "branches",
        id=branch,
        tree_id=tree,
        harness_id=row.harness_id,
        next_model=model,
        next_effort=effort,
        **fields,
    )
    tip = None
    for turn in turns:
        tip = insert_turn(d, branch, row.harness_id, tip, turn)
    d.update("branches", branch, active_tip_id=tip)
    session_links.save(d, tree, row.session_id, len(turns))
    sidebar_activity.touch(d, tree, branch, admitted_at=fields["updated_at"])
    d.catalog_changed([pid], [tree])
    return True


async def transfer(runtime, body: Batch):
    db = runtime.handle.db
    binding = await db.read(directory, body)
    existing = await db.read(session_links.existing)
    found, _ = await discover(binding, set(body.session_ids) - existing)
    result = Result(imported=[], skipped=[], failed=[])
    for key in dict.fromkeys(body.session_ids):
        if key in existing:
            result.skipped.append(key)
            continue
        entry = found.get(key)
        if not entry:
            result.failed.append(key)
            continue
        row, item = entry
        turns = await file_io(prepare, item)
        if not turns:
            result.failed.append(key)
            continue
        await host.call("check", directory=binding.model_dump())
        added = await db.call(append, runtime.jobs, body, row, turns)
        (result.imported if added else result.skipped).append(key)
    return result

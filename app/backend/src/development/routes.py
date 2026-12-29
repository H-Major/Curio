"""Administrator workspace routes. Command IDs never name a process outside this library."""

import asyncio
import json
from typing import Literal

from pydantic import Field

import catalog
from chat_groups import require_project
from contracts import Contract, TraceFileSummary, WorkingDirectory
from db import finish_io, require
from workspaces.authorization import request_check

from . import bindings, host
from .trace import expired_snapshot


class Browse(Contract):
    path: str = Field(default="", max_length=4096)
    offset: int = Field(default=0, ge=0)


class Folder(Browse):
    name: str = Field(min_length=1, max_length=255)


class Change(Contract):
    development_id: str | None
    path: str | None = Field(min_length=1, max_length=4096)


class Target(Contract):
    project_id: str
    development_id: str


class FileOperation(Target):
    view_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    action: Literal[
        "list",
        "read",
        "save",
        "status",
        "tree_status",
        "diff",
        "history",
        "switch",
        "worktree",
        "worktrees",
    ]
    panel: bool = False
    scope: Literal["staged", "unstaged", "untracked", "conflict"] | None = None
    original_path: str = Field(default="", max_length=4096)
    path: str = Field(default="", max_length=4096)
    offset: int = Field(default=0, ge=0)
    text: str = ""
    revision: str = ""
    branch: str = Field(default="", max_length=1024)


class Size(Contract):
    rows: int = Field(default=26, ge=1, le=2048)
    cols: int = Field(default=100, ge=1, le=2048)


class TerminalRequest(Size):
    view_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    action: Literal["start", "list"]
    project_id: str
    development_id: str | None = None
    command: str = Field(default="", max_length=65536)
    key: str = Field(default="", max_length=128)


class Cursor(Contract):
    cursor: int = Field(default=0, ge=0)
    wait: bool = False
    trace_version: int | None = Field(default=None, ge=0)


class Communication(Cursor, Size):
    action: Literal["read", "input", "resize", "stop"]
    text: str = Field(default="", max_length=262144)


class Reply(Contract):
    request_id: str
    value: str


class Entry(Contract):
    name: str
    folder: bool


class Listing(Contract):
    entries: list[Entry]
    next_offset: int | None


class DirectoryPage(Listing):
    drives: list[str] = Field(default_factory=list)
    path: str
    environment: str
    parent: str


class Changed(Contract):
    development: WorkingDirectory | None


class Revision(Contract):
    revision: str


class Source(Revision):
    text: str


class Repository(Contract):
    status: str
    branches: list[str]
    branch: str
    worktrees: list[str]


class GitChange(Contract):
    path: str
    original_path: str
    xy: str


class WorktreeView(Contract):
    path: str
    branch: str
    head: str
    locked: bool = False
    view_id: str | None
    included: bool = False


class WorktreeList(Contract):
    views: list[WorktreeView]


class GitUnchanged(Contract):
    unchanged: Literal[True]


class GitPanel(Revision):
    branch: str
    branches: list[str]
    head: str
    upstream: str
    ahead: int | None
    behind: int | None
    changes: list[GitChange]
    worktrees: list[WorktreeView]
    truncated: bool


class GitTreeStatus(Revision):
    repository: bool
    changes: list[GitChange]
    ignored: list[str]
    truncated: bool


class Commit(Contract):
    hash: str
    author: str
    date: str
    title: str


class History(Contract):
    commits: list[Commit]
    next_offset: int | None


class Difference(Contract):
    text: str
    truncated: bool


class GitError(Contract):
    error: str
    detail: str


class Program(Contract):
    id: str
    project_id: str
    path: str
    command: str
    created: str
    run_id: str | None
    exit_code: int | None


class Page(Contract):
    data: str
    cursor: int
    done: bool
    lost: bool = False


class TerminalPage(Page):
    exit_code: int | None


class Option(Contract):
    id: str
    label: str
    kind: str | None = None


class Interaction(Contract):
    id: str
    title: str
    options: list[Option]
    text: bool
    detail: str | None = None
    command: str | None = None
    warning: str | None = None


class TraceLocation(Contract):
    path: str
    line: int | None = None


class TraceDiff(Contract):
    path: str
    additions: int
    deletions: int
    created: bool = False
    truncated: bool = False
    old_text: str | None = None
    new_text: str | None = None
    patch: str | None = None


class TraceMeta(Contract):
    harness: str = ""
    path: str = ""
    directory: str = ""
    model: str | None = None
    duration_ms: int | None = None


class TraceSummary(Contract):
    harness: str | None = None
    directory: str | None = None
    model: str | None = None
    duration_ms: int | None = None
    total_steps: int = 0
    completed_steps: int = 0
    failed_steps: int = 0
    running_steps: int = 0
    read_count: int = 0
    edit_count: int = 0
    execute_count: int = 0
    other_count: int = 0
    additions: int = 0
    deletions: int = 0
    files: list[TraceFileSummary] = Field(default_factory=list)
    has_thought: bool = False
    plan_total: int = 0
    plan_completed: int = 0
    active_label: str | None = None


class TraceStep(Contract):
    id: str
    kind: str
    tool: str = ""
    title: str
    subtitle: str | None = None
    status: str
    locations: list[TraceLocation] = Field(default_factory=list)
    exit_code: int | None = None
    is_daemon: bool = False
    diffs: list[TraceDiff] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0
    output: str = ""
    output_truncated: bool = False
    command: str | None = None
    started_at_ms: int = 0
    duration_ms: int | None = None
    seq: int = 0


class TracePlanItem(Contract):
    content: str
    status: str
    priority: str | None = None


class TraceNotice(Contract):
    id: str
    level: str
    code: str | None = None
    text: str


class TraceSnapshot(Contract):
    meta: TraceMeta
    summary: TraceSummary
    steps: list[TraceStep] = Field(default_factory=list)
    plan: list[TracePlanItem] = Field(default_factory=list)
    thought: str = ""
    thought_truncated: bool = False
    notices: list[TraceNotice] = Field(default_factory=list)
    expired: bool = False


class Events(Page):
    questions: list[Interaction]
    version: int = 0
    snapshot: TraceSnapshot | None = None


def target(d, body):
    require_project(body.project_id)
    catalog.active(d, body.project_id)
    current = bindings.check(d, body.project_id, body.development_id)
    require(current, "DIRECTORY_CHANGED")
    assert current
    return dict(current.model_dump(), project_id=body.project_id)


def register(router, runtime):

    @router.post("/development/directories/list", response_model=DirectoryPage)
    async def browse(body: Browse):
        bindings.admin()
        result = await host.call("browse", **body.model_dump())
        result.pop("identity", None)
        return result

    @router.post("/development/directories", response_model=DirectoryPage)
    async def mkdir(body: Folder):
        bindings.admin()
        result = await host.call("mkdir", **body.model_dump())
        result.pop("identity", None)
        return result

    @router.put("/projects/{id}/working-directory", response_model=Changed)
    async def change(id: str, body: Change):
        bindings.admin()
        require_project(id)
        new = await bindings.resolve(body.path) if body.path else None

        def update(d):
            catalog.active(d, id)
            current = bindings.read(d, id)
            if (
                current
                and new
                and current.identity == new.identity
                and current.path == new.path
            ):
                return current.public()
            bindings.check(d, id, body.development_id)
            bindings.save(d, id, new)
            return new.public() if new else None

        return {"development": await runtime.handle.db.call(update)}

    @router.post(
        "/development/files",
        response_model=Listing
        | Source
        | Revision
        | Repository
        | GitPanel
        | WorktreeList
        | GitTreeStatus
        | GitUnchanged
        | History
        | Difference
        | GitError,
    )
    async def files(body: FileOperation):
        bindings.admin()
        directory = await runtime.handle.db.read(target, body)
        if body.action == "switch" and not body.view_id:
            require(
                not any(
                    trace.project_id == body.project_id and not trace.closed
                    for trace in runtime.development.traces.values()
                ),
                "BRANCH_BUSY",
            )
        if body.action in ("switch", "worktree"):
            require(
                body.branch and not body.branch.startswith("-"), "INVALID_PATH", 422
            )
        if body.action == "diff":
            require(
                bool(body.scope) == bool(body.path)
                and (not body.original_path or body.scope in ("staged", "unstaged")),
                "INVALID_PATH",
                422,
            )
        if body.action == "history":
            require(
                len(body.revision) in (40, 64)
                and all(c in "0123456789abcdef" for c in body.revision),
                "VALIDATION_ERROR",
                422,
            )
        return await host.call(directory=directory, **body.model_dump())

    @router.post("/development/terminals", response_model=Program | list[Program])
    async def terminals(body: TerminalRequest):
        bindings.admin()
        if body.action == "start":
            require(body.key, "VALIDATION_ERROR", 422)
            directory = await runtime.handle.db.read(target, body)
            view = None
            if body.view_id:
                view = await host.call(
                    "view", directory=directory, view_id=body.view_id
                )
                require("identity" in view, "DIRECTORY_CHANGED")
            else:
                await host.call("check", directory=directory)
            require(
                await runtime.handle.db.read(target, body) == directory,
                "DIRECTORY_CHANGED",
            )
            if view:
                directory.update(view)
            term = await finish_io(
                asyncio.create_task(
                    runtime.development.start(
                        directory,
                        body.command,
                        body.key,
                        body.cols,
                        body.rows,
                        authorize=request_check.get(),
                    )
                )
            )
            return term.summary()
        return [
            term.summary()
            for term in runtime.development.terminals.values()
            if term.project_id == body.project_id
        ]

    @router.post(
        "/development/terminals/{id}/io", response_model=TerminalPage | Program
    )
    async def io(id: str, body: Communication):
        bindings.admin()
        term = runtime.development.terminals.get(id)
        require(term, "NOT_FOUND", 404)
        if body.action == "stop":
            await term.stop()
        elif body.action == "read":
            return dict(
                await term.read(body.cursor, body.wait), exit_code=term.exit_code
            )
        else:
            await term.send(
                body.text if body.action == "input" else "",
                body.cols if body.action == "resize" else None,
                body.rows,
            )
        return term.summary()

    @router.post("/development/runs/{id}/events", response_model=Events)
    async def events(id: str, body: Cursor):
        bindings.admin()
        trace = runtime.development.traces.get(id)
        if not trace:
            if id in runtime.jobs.runs:
                return {
                    "data": "",
                    "cursor": 0,
                    "done": False,
                    "questions": [],
                    "version": 0,
                    "snapshot": None,
                }
            raw = await runtime.handle.db.read(
                lambda d: d.value(
                    "SELECT execution_json FROM requests WHERE result_id=?", id
                )
            )
            saved = json.loads(raw or "{}").get("development")
            if isinstance(saved, dict) and (
                saved.get("path") or saved.get("native_model") or saved.get("summary")
            ):
                text = " · ".join(
                    filter(None, [saved.get("path"), saved.get("native_model")])
                )
                return {
                    "data": text,
                    "cursor": len(text),
                    "done": True,
                    "questions": [],
                    "version": 1,
                    "snapshot": expired_snapshot(saved),
                }
            return {
                "data": "",
                "cursor": 0,
                "done": True,
                "questions": [],
                "version": 0,
                "snapshot": None,
            }
        return await trace.read_events(body.cursor, body.wait, body.trace_version)

    @router.post("/development/runs/{id}/reply", response_model=dict[str, bool])
    async def reply(id: str, body: Reply):
        bindings.admin()
        trace = runtime.development.traces.get(id)
        require(trace and runtime.jobs.live(id), "REQUEST_RESOLVED")
        trace.reply(body.request_id, body.value)
        return {"ok": True}

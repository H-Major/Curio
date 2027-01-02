"""Administrator workspace routes. Command IDs never name a process outside this library."""

import asyncio
from typing import Literal

from pydantic import Field

import catalog
from chat_groups import require_project
from contracts import Contract, ProjectBinding, WorkingDirectory
from db import finish_io, require
from workspaces.authorization import request_check

from . import bindings, host, imports, session_import
from .search import Search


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


class SearchItem(Contract):
    path: str
    kind: Literal["file", "directory"]


class SearchPage(Contract):
    items: list[SearchItem]
    complete: bool


class FileOperation(Target):
    query: str = Field(default="", max_length=4096)
    branch_id: str | None = None
    view_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    action: Literal[
        "search",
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


class Communication(Cursor, Size):
    action: Literal["read", "input", "resize", "stop"]
    text: str = Field(default="", max_length=262144)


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


def target(d, body, jobs=None):
    search = body.action == "search"
    if search and body.branch_id is not None:
        require(
            d.value(
                """SELECT 1 FROM branches b JOIN trees t ON t.id=b.tree_id
            WHERE b.id=? AND t.project_id=? AND t.state='active'""",
                body.branch_id,
                body.project_id,
            ),
            "DIRECTORY_CHANGED",
        )
    if jobs and body.development_id:
        from timeline.runtime import auto_path, device

        match = d.rows(
            """SELECT w.* FROM timeline_workspaces w JOIN branches b ON b.id=w.branch_id
            JOIN trees t ON t.id=b.tree_id JOIN projects p ON p.id=t.project_id
            WHERE w.id=? AND w.device_id=?
            AND t.project_id=? AND t.state='active' AND p.state='active'
            AND w.is_current=1 AND w.origin='auto'""",
            body.development_id,
            device(jobs),
            body.project_id,
        )
        if match:
            w = match[0]
            require(not search or body.branch_id == w["branch_id"], "DIRECTORY_CHANGED")
            require(
                not bindings.read(d, body.project_id) and w["directory_identity"],
                "DIRECTORY_CHANGED",
            )
            path = auto_path(jobs, jobs.network.library, w["id"], create=False)
            return {
                "project_id": body.project_id,
                "id": w["id"],
                "path": str(path),
                "identity": w["directory_identity"],
                "environment": "Curio",
            }
    require_project(body.project_id)
    catalog.active(d, body.project_id)
    current = bindings.check(d, body.project_id, body.development_id)
    require(current, "DIRECTORY_CHANGED")
    assert current
    return dict(current.model_dump(), project_id=body.project_id)


def register(router, runtime):
    search = Search()

    @router.post("/development/sessions/list", response_model=session_import.Index)
    async def session_candidates(body: ProjectBinding | session_import.Pending):
        return await session_import.index(runtime, body)

    @router.post("/development/sessions/preview", response_model=session_import.Preview)
    async def session_preview(
        body: session_import.Selection | session_import.PendingSelection,
    ):
        return await session_import.preview(runtime, body)

    @router.post("/development/sessions/import", response_model=session_import.Result)
    async def import_sessions(body: session_import.Batch):
        return await session_import.transfer(runtime, body)

    @router.post("/development/directories/imports", response_model=list[imports.Candidate])
    async def import_candidates():
        return await imports.discover(runtime)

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
        response_model=SearchPage | Listing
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
        if body.action == "search":
            require(not {"path", "view_id"} & body.model_fields_set, "INVALID_PATH", 422)
            directory = await runtime.handle.db.read(target, body, runtime.jobs)
            result = await search.find(directory, body.query)
            require(
                await runtime.handle.db.read(target, body, runtime.jobs) == directory,
                "DIRECTORY_CHANGED",
            )
            return result
        directory = await runtime.handle.db.read(target, body, runtime.jobs)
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
        result = await host.call(directory=directory, **body.model_dump())
        if body.action in ("save", "switch", "worktree"):
            search.invalidate((directory["id"], directory["identity"]))
        return result

    @router.post("/development/terminals", response_model=Program | list[Program])
    async def terminals(body: TerminalRequest):
        bindings.admin()
        if body.action == "start":
            require(body.key, "VALIDATION_ERROR", 422)
            directory = await runtime.handle.db.read(target, body, runtime.jobs)
            view = None
            if body.view_id:
                view = await host.call(
                    "view", directory=directory, view_id=body.view_id
                )
                require("identity" in view, "DIRECTORY_CHANGED")
            else:
                await host.call("check", directory=directory)
            require(
                await runtime.handle.db.read(target, body, runtime.jobs) == directory,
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
            and (
                not body.development_id
                or term.directory.get("id") == body.development_id
            )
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

"""Attach one native execution to each admitted owner invocation."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

from db import Fault, now, require
from development import worker
from workspaces import paths

from . import media, store
from .reducer import Execution, current


def device(jobs):
    return jobs.network.owner.config.machine_id


def auto_path(jobs, library, workspace, *, create=True):
    # A real checkout can contain sockets and links. Keep it outside the
    # verified private database/backup tree and never traverse it on startup.
    root = jobs.authority.auth.store.root
    for component in (
        "workdirs",
        paths.identity(jobs.owner_id),
        paths.identity(library),
        paths.identity(workspace),
    ):
        root = paths.directory(root / component, create=create)
    return root


def lookup(d, execution):
    req = d.get("requests", execution.ticket.request_id)
    info = json.loads(req["execution_json"] or "{}")
    directory = info.get("development")
    branch = execution.branch
    project = d.value(
        "SELECT t.project_id FROM branches b JOIN trees t ON t.id=b.tree_id WHERE b.id=?",
        branch,
    )
    row = d.get("timeline_workspaces", execution.work)
    require(row["branch_id"] == branch and row["is_current"], "DIRECTORY_CHANGED")
    if directory:
        require(
            project == directory["project_id"] and row["binding_id"] == directory["id"],
            "DIRECTORY_CHANGED",
        )
    return project, directory, row


async def directory(e):
    from development import host

    if e.directory:
        return e.directory
    jobs = e.ticket.jobs
    async with jobs.workspace_lock:
        project, bound, row = await jobs.db.read(lookup, e)
        if bound:
            await host.call("check", directory=bound)
            info = bound
        else:
            work = auto_path(jobs, e.ticket.grant.library_id, e.work)
            identity = worker.identity(work)
            require(
                not row["directory_identity"] or row["directory_identity"] == identity,
                "DIRECTORY_CHANGED",
            )
            e.restore_work = not await jobs.db.read(
                lambda d: d.value(
                    "SELECT 1 FROM timeline_executions WHERE workspace_id=? AND id<>? AND purpose='answer' LIMIT 1",
                    e.work,
                    e.id,
                )
            )
            info = {
                "id": e.work,
                "path": str(work),
                "identity": identity,
                "project_id": project,
                "environment": "Curio",
            }
        e.ticket.check()
        await jobs.db.call(
            lambda d: d.execute(
                "UPDATE timeline_workspaces SET directory_identity=? WHERE id=? AND is_current=1",
                info["identity"],
                e.work,
            )
        )
        e.directory = info
        return info


def admit(d, ticket, run):
    if ticket.grant.role == "admin" and run:
        r = d.get("runs", run)
        execution = Execution(ticket, r["branch_id"], r["harness_id"], run_id=run)
        store.save(d, execution, execution.freeze(r))
        ticket.timeline = execution


def attach(r, ticket):
    if ticket.grant.role == "admin":
        r["_timeline"] = getattr(ticket, "timeline", None) or Execution(
            ticket, r["branch_id"], r["harness_id"]
        )


async def flush(e):
    if getattr(e.ticket, "side_chat", False):
        return  # Side chats have their own progress and terminal records.
    jobs = e.ticket.jobs
    if e.purpose == "answer":
        await jobs.flush_ticket(e.ticket)
    elif e.changed:

        def save(d):
            if e.changed:
                store.save(d, e, e.freeze())

        await jobs.db.call(save)


async def before_prompt():
    if e := current.get():
        e.move("active")
        await flush(e)


def trace_for(e):
    if not e.trace:
        jobs = e.ticket.jobs
        trace = jobs.development.trace(e.id, e.directory["project_id"])
        trace.execution = e
        trace.approval_timeout = jobs.cfg.approval_timeout
        e.trace = trace
    assert e.trace is not None
    return e.trace


@asynccontextmanager
async def auxiliary(ticket, target):
    parent = current.get()
    jobs = ticket.jobs

    if getattr(ticket, "side_chat", None):
        from development.sessions import Trace

        assert parent is not None and parent.directory is not None
        e = Execution(ticket, parent.branch, target.harness_id, "compression")
        e.directory = parent.directory
        e.trace = Trace(parent.directory["project_id"])
        e.trace.execution = e
        token = current.set(e)
        try:
            yield e
        finally:
            e.trace.finish()
            current.reset(token)
        return

    def source(d):
        return d.one(
            """SELECT coalesce(r.branch_id,q.parent_id) branch_id,r.id run_id FROM requests q
            LEFT JOIN runs r ON r.id=q.result_id WHERE q.id=?""",
            ticket.request_id,
        )

    info = await jobs.db.read(source)
    e = Execution(
        ticket,
        info["branch_id"],
        target.harness_id,
        "compression" if target.purpose == "answer" else target.purpose,
        parent.id if parent else None,
    )
    e.task = asyncio.current_task()
    jobs.auxiliaries[e.id] = e
    token = current.set(e)
    try:
        e.move("starting")
        await flush(e)
        status = "completed"
        try:
            await directory(e)
            yield e
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception as exc:
            status = "failed"
            e.error = exc.code if isinstance(exc, Fault) else "HARNESS_UNAVAILABLE"
            raise
        finally:
            if e.trace:
                e.trace.finish()
            e.finish(status)
            await flush(e)
    finally:
        current.reset(token)
        jobs.auxiliaries.pop(e.id, None)


async def drain(e):
    if e:
        await media.drain(e)
        if e.trace:
            e.trace.finish()
        e.move("collecting")


async def watch_job(e, job):
    from contextvars import Context

    from .routes import job_result

    jobs = e.ticket.jobs
    e.job(job.id, "后台终端")
    await flush(e)

    async def done():
        await asyncio.shield(job.monitor)
        if not jobs.stopping:
            state = (
                "cancelled"
                if job.stopping
                else "completed"
                if job.exit_code == 0
                else "failed"
            )
            try:
                await jobs.db.call(job_result, e.id, job.id, state)
            except Fault:
                pass

    watch = asyncio.create_task(done(), context=Context())
    jobs.retiring.add(watch)
    watch.add_done_callback(jobs.retiring.discard)


def expire(d):
    from records import cleanup_orphans

    cutoff = store.future(-1)
    d.execute(
        """UPDATE timeline_executions SET replay_floor=max(replay_floor,(
        SELECT max(cursor) FROM timeline_batches WHERE execution_id=timeline_executions.id AND committed_at<?))
        WHERE id IN (SELECT execution_id FROM timeline_batches WHERE committed_at<?)""",
        cutoff,
        cutoff,
    )
    d.execute("DELETE FROM timeline_batches WHERE committed_at<?", cutoff)
    if d.value(
        "SELECT 1 FROM timeline_media WHERE state='available' AND expires_at<=? LIMIT 1",
        now(),
    ):
        media.expire(d)
        cleanup_orphans(d)
        return True
    return False

"""Inbox work is serialized by the same gate and transaction as user submissions."""

import asyncio
import json
import logging
import time

import commands
import records
from db import Fault, now, remote_request, task_check, uid
from development import bindings
from identity.common import is_remote
from identity.security import RateLimit
from question_queue import storage
from workspaces.tasks import Grant, Ticket, current_ticket

from . import store

log = logging.getLogger(__name__)


class Mailbox:
    def __init__(self, jobs):
        self.jobs = jobs
        self.signal = asyncio.Event()
        self.pending = False

    def capacity(self):
        jobs = self.jobs
        return jobs.broker.capacity.message(jobs.authority.workspaces[jobs])

    def wake(self):
        self.signal.set()

    async def worker(self):
        jobs = self.jobs
        if jobs.demo:
            return
        task_check.set(jobs.followups.check_scope)
        delay = 0
        while True:
            if delay is None:
                await self.signal.wait()
            elif delay:
                try:
                    await asyncio.wait_for(self.signal.wait(), delay)
                except TimeoutError:
                    pass
            self.signal.clear()
            if jobs.stopping:
                delay = 1
                continue
            delay = None
            try:
                rows = await jobs.db.read(
                    lambda d: d.rows(
                        """SELECT id,state FROM session_mail WHERE state IN ('inbox','notice','outbox')
                    AND task_epoch>=0 ORDER BY created_at,rowid"""
                    )
                )
                self.pending = bool(rows)
                for row in rows:
                    try:
                        if row["state"] == "outbox":
                            if jobs.network:
                                jobs.network.schedule(row["id"])
                            continue
                        async with self.capacity():
                            at = await self.take(row["id"])
                    except (Fault, RateLimit) as exc:
                        log.debug(
                            "Inbox admission deferred: %s", getattr(exc, "code", "busy")
                        )
                        at = time.time() + 15
                    if at:
                        remaining = max(0.01, at - time.time())
                        delay = remaining if delay is None else min(delay, remaining)
            except Exception as exc:  # noqa: BLE001 - pending mail remains durable
                log.warning("Inbox dispatch deferred (%s)", type(exc).__name__)
                delay = 5

    async def take(self, key):
        jobs = self.jobs
        queue = jobs.followups
        ticket = None

        def admit(d):
            nonlocal ticket
            row = d.get("session_mail", key)
            if row["state"] not in ("inbox", "notice"):
                return
            b = row["branch_id"]
            node = d.get("branches", b)
            tree = records.require_tree(d, node["tree_id"])
            msg = json.loads(row["envelope"])
            waiting = storage.pending(d, b)
            if any(r["state"] != "waiting" for r in waiting):
                return
            runs = records.active(d, b)
            if runs:
                r = runs[0]
                rid = r["id"]
                if row["attempt"]:
                    return
                if (
                    not queue.accepting(rid)
                    or jobs.tickets[rid].grant.task_epoch != row["task_epoch"]
                ):
                    d.update("session_mail", key, attempt=rid)
                    return
                jobs.tickets[rid].check()
                store.introduce(d, b, msg)
                choice = storage.SavedChoice(
                    harness_id=r["harness_id"],
                    model=r["model"],
                    effort=r["effort"],
                    search=bool(r["search_enabled"]),
                    approval=jobs.tickets[rid].approval_mode,
                    response_verbosity=r["response_verbosity"],
                    development_id=None,
                    title_config=None,
                    branch_summary=None,
                )
                d.insert(
                    "queue_items",
                    id=key,
                    branch_id=b,
                    position=(waiting[-1]["position"] if waiting else 0) + 1,
                    state="steering",
                    question=msg["content"],
                    choice_json=choice.model_dump_json(),
                    target_run_id=rid,
                    created_at=row["created_at"],
                    updated_at=now(),
                )
                d.update(
                    "session_mail",
                    key,
                    state="steering",
                    envelope=json.dumps(msg),
                    attempt=rid,
                )
                return b, rid
            if waiting and node["queue_paused_reason"] != "cancelled":
                return
            if row["state"] == "inbox" and (at := store.window(d, b, row["peer"])):
                d.update("session_mail", key, attempt="waiting")
                return at
            binding = bindings.read(d, tree["project_id"])
            store.introduce(d, b, msg)
            d.update("session_mail", key, envelope=json.dumps(msg))
            grant = Grant(
                d.owner_id,
                d.value("SELECT library_id FROM catalog_state"),
                "admin",
                row["entry"],
                row["task_epoch"],
                0,
            )
            data = {
                "question": msg["content"],
                "harness_id": node["harness_id"],
                "tip_version_id": node["active_tip_id"],
                "development_id": binding.id if binding else None,
                "_mail": key,
            }
            # No device cookie exists here. Scope catalog lookup to this owner
            # before resolving a model. Only claim() may reserve a runnable target.
            request = uid()
            lookup = Ticket(jobs.authority, jobs, grant, request, (), ephemeral=True)
            scope = current_ticket.set(lookup)
            token = remote_request.set(is_remote(grant.entry))
            try:
                lookup.check()
                result, run = commands.admit(d, jobs, "questions", b, data, request)
            finally:
                remote_request.reset(token)
                current_ticket.reset(scope)
                lookup.close()
            ticket = jobs.authority.claim(jobs, d, request, incoming=grant)
            if row["state"] == "inbox":
                d.update("session_mail", key, wake=time.time())
            return result, run

        async with jobs.gate, jobs.db.lock:
            try:
                work = await jobs.db.transact(admit)
            except BaseException:
                if ticket:
                    ticket.close()
                raise
            if not work or isinstance(work, float):
                return work
            if ticket:
                jobs.start_work("questions", *work, ticket)
            else:
                branch, rid = work
                queue.start_delivery(branch, key, key, rid)

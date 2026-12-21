"""Subscription-only quota reads, isolated to a single leased personal library."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import suppress
from contextvars import Context

from db import Fault, current_principal, require, uid
from harness_plugins.registry import BUILTINS
from identity.security import RateLimit
from personal_connections.policy import bind
from personal_credentials import VaultError
from personal_credentials.models import NativeConnection

from .authorization import request_check
from .meters import pool
from .realtime import MAX_BRANCHES
from .tasks import STORAGE_FAILURE

PERIOD = 60
SOURCES = BUILTINS.matching(lambda s: s.features.subscription)
UNAVAILABLE = (Fault, VaultError, RateLimit, *STORAGE_FAILURE)


def _visible(d, ids):
    if not ids or not SOURCES:
        return []
    sources = ",".join("?" for _ in SOURCES)
    marks = ",".join("?" for _ in ids)
    return d.rows(
        f"""SELECT b.id,b.harness_id,b.next_model FROM branches b
           JOIN trees t ON t.id=b.tree_id JOIN projects p ON p.id=t.project_id
           WHERE b.id IN ({marks}) AND b.harness_id IN ({sources})
             AND p.state='active' AND t.state='active' AND b.next_model IS NOT NULL""",
        *ids,
        *SOURCES,
    )


class UsageWatch:
    def __init__(self, runtime):
        self.jobs = runtime.jobs
        self.workspace = runtime.handle
        self.library = self.workspace.library_id
        self.gateway = runtime.gateway
        self.pending = OrderedDict()
        self.wake = asyncio.Event()
        self.closed = False
        self.worker: asyncio.Task | None = None

    def start(self):
        self.worker = asyncio.create_task(self.serve(), context=Context())

    async def close(self):
        self.closed = True
        self.pending.clear()
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None

    def check(self, who):
        require(
            not self.closed
            and not self.workspace.restoring
            and who.user_id == self.workspace.owner
            and self.workspace.library_id == self.library,
            "LIBRARY_CHANGED",
        )
        self.gateway.auth.check_live(who)

    def request(self, who, branches):
        # No heartbeat, refresh or write to the session. A hint has no authority.
        if (
            self.closed
            or self.workspace.restoring
            or not who
            or not branches
            or who.user_id != self.workspace.owner
        ):
            return
        if not any(self.gateway.programs.get(h) for h in SOURCES):
            return
        if who.session_id not in self.pending and len(self.pending) >= 16:
            return
        _, pending = self.pending.setdefault(who.session_id, (who, set()))
        for bid in branches:
            if len(pending) >= MAX_BRANCHES:
                break
            pending.add(bid)
        self.wake.set()

    def subscriptions(self, remote=None):
        for who, ids in self.gateway.realtime.subscriptions(self.jobs):
            if remote is None or remote == (who.site.entry == "public"):
                self.request(who, ids)

    async def serve(self):
        loop = asyncio.get_running_loop()
        due = loop.time() + PERIOD
        while not self.closed:
            if loop.time() >= due:
                self.subscriptions()
                due = loop.time() + PERIOD
            if not self.pending:
                self.wake.clear()
                with suppress(TimeoutError):
                    async with asyncio.timeout_at(due):
                        await self.wake.wait()
                continue
            _, (who, ids) = self.pending.popitem(last=False)
            with suppress(*UNAVAILABLE):
                await self.refresh(who, ids)

    async def refresh(self, who, ids):
        self.check(who)
        actor = current_principal.set(who)
        lease = request_check.set(lambda: self.check(who))
        try:
            changed = set()
            rows = await self.jobs.db.read(_visible, ids)
            for row in rows:
                self.check(who)
                with suppress(*UNAVAILABLE):
                    key = await self.sample(who, row["harness_id"], row["next_model"])
                    if key:
                        changed.add(key)
            if changed:
                # Re-read the branch after I/O. Never republish an old selection
                # or a subscription for a branch which has since been archived.
                def snapshots(d):
                    return [self.jobs.usage(d, r["id"]) for r in _visible(d, ids)]

                views = await self.jobs.db.read(snapshots)
                self.check(who)
                for point in views:
                    if point["quota"]["pool_id"] in changed:
                        self.jobs.emit(dict(point, type="usage.updated"))
        finally:
            request_check.reset(lease)
            current_principal.reset(actor)

    async def sample(self, who, h, model):
        tasks = self.gateway.tasks
        slots = tasks.pool(h)
        if slots.claims.total() >= slots.capacity or not tasks.enabled(self.jobs, h):
            return None
        provider = self.jobs.providers[h]
        binding = provider.bind(model)
        if not provider.meters.due(binding):
            return None
        frozen = tasks.target(self.jobs, h, model, "quota")
        service = self.gateway.connections
        native = isinstance(binding.item, NativeConnection)
        vault = tasks.execution_vault(self.jobs) if native else tasks.vault(self.jobs)
        grant = bind(
            service,
            vault,
            who,
            uid(),
            h,
            binding.item.revision,
            binding.id,
            execute=True,
        )
        grant.observing = True

        async def work():
            def publish(data):
                self.check(who)
                grant.check()
                if provider.meters.record(
                    binding, frozen, data, role=who.role, complete=True
                ):
                    return pool(h, binding)

            readings = []
            ctx = grant.operation()
            if native:
                ctx, secret = await service.native.execution(vault, ctx)
            else:
                secret = grant.reveal()
            await self.gateway.driver.report(ctx, secret, readings.append)
            return publish(readings[0]) if len(readings) == 1 else None

        return await service.run(grant, work)

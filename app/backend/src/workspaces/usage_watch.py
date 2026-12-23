"""Subscription-only quota reads, isolated to a single leased personal library."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from contextvars import Context

from db import Fault, current_principal, require, uid
from harness_plugins.registry import BUILTINS
from identity.security import RateLimit
from personal_connections.policy import bind
from personal_credentials import VaultError
from personal_credentials.models import NativeConnection

from .authorization import request_check
from .meters import pool, report_key, supported
from .tasks import STORAGE_FAILURE

SOURCES = BUILTINS.matching(lambda s: s.features.subscription)
UNAVAILABLE = (Fault, VaultError, RateLimit, *STORAGE_FAILURE)


class UsageWatch:
    def __init__(self, runtime):
        self.jobs = runtime.jobs
        self.workspace = runtime.handle
        self.library = self.workspace.library_id
        self.gateway = runtime.gateway
        self.pending: dict[str, asyncio.Task] = {}
        self.closed = False

    async def close(self):
        self.closed = True
        pending = list(self.pending.values())
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self.pending.clear()

    def check(self, who):
        require(
            not self.closed
            and not self.workspace.restoring
            and who is not None
            and who.user_id == self.workspace.owner
            and self.workspace.library_id == self.library,
            "LIBRARY_CHANGED",
        )
        self.gateway.auth.check_live(who)

    async def query(self, who, h, model):
        self.check(who)
        require(h in SOURCES, "HARNESS_UNAVAILABLE", 503)
        provider = self.jobs.providers[h]
        provider.selected()
        binding = provider.bind(model)
        if not supported(h, binding)["five_hour"]:
            return provider.meters.snapshot(binding)
        key = pool(h, binding)
        request = report_key(h, binding)
        task = self.pending.get(request)
        slots = self.gateway.tasks.pool(h)
        if (
            task is None
            and slots.claims.total() < slots.capacity
            and provider.meters.due(binding)
        ):
            task = asyncio.create_task(
                self.observe(who, h, model, key), context=Context()
            )
            self.pending[request] = task
            task.add_done_callback(lambda _: self.pending.pop(request, None))
        if task is not None:
            # A disconnected waiter must not cancel another tab's shared read.
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                self.check(who)
                raise
            self.check(who)
            provider.selected()
            binding = provider.bind(model)
            require(pool(h, binding) == key, "MODEL_UNAVAILABLE", 503)
        return provider.meters.snapshot(binding)

    async def observe(self, who, h, model, key):
        actor = current_principal.set(who)
        lease = request_check.set(lambda: self.check(who))
        try:
            with suppress(*UNAVAILABLE):
                self.check(who)
                provider = self.jobs.providers[h]
                provider.selected()
                binding = provider.bind(model)
                if pool(h, binding) == key:
                    changed = await self.sample(who, h, model, provider, binding)
                    if changed:
                        await self.notify(who, h, changed)
        finally:
            request_check.reset(lease)
            current_principal.reset(actor)

    async def notify(self, who, h, changed):
        # Subscription delivery is optional and independent of the model query.
        ids = self.gateway.realtime.subscribed_branches(self.jobs)
        if not ids:
            return

        def snapshots(d):
            marks = ",".join("?" for _ in ids)
            visible = d.rows(
                f"""SELECT b.id FROM branches b JOIN trees t ON t.id=b.tree_id
                    JOIN projects p ON p.id=t.project_id
                    WHERE b.id IN ({marks}) AND b.harness_id=?
                    AND p.state='active' AND t.state='active'""",
                *ids,
                h,
            )
            return [self.jobs.usage(d, row["id"]) for row in visible]

        views = await self.jobs.db.read(snapshots)
        self.check(who)
        for point in views:
            if point["quota"]["pool_id"] in changed:
                self.jobs.emit(dict(point, type="usage.updated"))

    async def sample(self, who, h, model, provider, binding):
        tasks = self.gateway.tasks
        initial = provider.meters.get(binding)
        seq = initial.seq if initial else None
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
                # A generation may have supplied newer telemetry during I/O.
                current = provider.meters.get(binding)
                if current is not initial or (current and current.seq != seq):
                    return
                return provider.meters.record(
                    binding, frozen, data, role=who.role, complete=True
                )

            readings = []
            ctx = grant.operation()
            if native:
                ctx, secret = await service.native.execution(vault, ctx)
            else:
                secret = grant.reveal()
            await self.gateway.driver.report(ctx, secret, readings.append)
            return publish(readings[0]) if len(readings) == 1 else None

        return await service.run(grant, work)

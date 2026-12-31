"""Live resources belonging to one account and one generation of its library."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from contextvars import Context
from typing import TYPE_CHECKING

import branch_sync
import drafts
import lifecycle
import owned_library
from acp_proxy.history import History
from attachments import ToolEnv
from commands import recover
from db import finish_io, require
from development.sessions import Development
from harness_plugins.registry import BUILTINS
from maintenance import Backups
from personal_credentials import ensure_fake
from providers import AgentProvider, FakeAgentProvider
from reader_broker import ReaderBroker
from scheduler import Scheduler

from .authorization import AccessBarrier, AccessLock, Publication
from .provider import Provider
from .usage_watch import UsageWatch

if TYPE_CHECKING:
    from .gateway import Gateway
    from .registry import Workspace


class Runtime:
    def __init__(self, gateway: Gateway, handle: Workspace, tools: ToolEnv):
        self.handle = handle
        self.demo = (
            gateway.demo
            if gateway.auth.db.execute(
                "SELECT is_demo FROM users WHERE id=?", (handle.owner,)
            ).fetchone()[0]
            else None
        )
        self.gateway = gateway
        self.index = branch_sync.Index()
        self.wake = asyncio.Event()
        self.requests = set()
        self.active_uploads = set()
        cfg = handle.cfg
        broker = ReaderBroker(
            handle.store, tools, timeout=cfg.reader_timeout, capacity=gateway.capacity
        )
        adapters: list[AgentProvider] = [
            spec.make_adapter(self, broker, tools) for spec in BUILTINS.all()
        ]
        if cfg.provider == "fake":
            from .demo import DemoFake

            adapters.insert(
                0, DemoFake(tools, self.demo) if self.demo else FakeAgentProvider(tools)
            )
        self.jobs = Scheduler(
            handle.db,
            adapters=adapters,
            store=handle.store,
            broker=broker,
            tool_env=tools,
        )
        from session_messaging.network import Network

        self.jobs.network = Network(self.jobs, handle.library_id, gateway.remote)
        self.jobs.history = History(gateway.auth.store, handle.owner, handle.library_id)
        self.development = Development()
        self.jobs.development = self.development
        self.jobs.demo = self.demo
        self.jobs.on_revoke = self.index.invalidate
        self.usage = UsageWatch(self)
        handle.db.publish = self.jobs.emit
        barrier = AccessBarrier(gateway.auth)
        self.jobs.gate = AccessLock(barrier)
        handle.db.lock = AccessLock(barrier)
        handle.in_use = self.busy

    def public_usage(self, event):
        h = event["quota"]["pool_id"].split(":", 1)[0]
        provider = self.jobs.providers.get(h)
        return provider.public_usage(event) if isinstance(provider, Provider) else event

    def busy(self):
        return bool(
            self.jobs.mail.pending
            or self.gateway.tasks.busy(self.jobs)
            or self.gateway.connections.in_use(self.handle.owner)
            or self.jobs.broker.active_reader_count()
            or self.development.busy()
            or self.requests
        )

    async def expire_uploads(self):
        from timeline.runtime import expire

        ticks = 0
        while True:
            await asyncio.sleep(30)
            if not self.jobs.stopping:
                with suppress(Exception):
                    await self.handle.db.call(
                        drafts.expire_stale_uploads,
                        self.handle.cfg.upload_timeout,
                        self.active_uploads,
                    )
                    ticks += 1
                    if ticks >= 120:
                        ticks = 0
                        if await self.handle.db.call(expire):
                            await self.jobs.store.gc_pending_blobs(self.handle.db)

    @asynccontextmanager
    async def open(self):
        gateway = self.gateway
        handle = self.handle
        if handle.cfg.provider == "fake":
            await asyncio.to_thread(
                ensure_fake, handle.cfg.data, handle.owner, gateway.auth.store.root
            )
        gateway.tasks.attach(self.jobs, handle)
        workers = []
        try:
            await gateway.connections.refresh.attach(handle)
            gateway.realtime.attach(
                self.jobs,
                handle,
                remote_usage=self.public_usage,
            )
            await self.jobs.broker.start()
            await lifecycle.sweep(self.jobs)
            workers = [
                asyncio.create_task(lifecycle.worker(self.jobs, self.wake)),
                asyncio.create_task(self.jobs.flush()),
                asyncio.create_task(self.expire_uploads()),
                asyncio.create_task(self.jobs.mail.worker(), context=Context()),
            ]
            yield
        finally:
            for task in workers:
                task.cancel()
            await self.usage.close()
            await asyncio.gather(*workers, return_exceptions=True)
            try:
                await self.jobs.network.close()
                await self.development.close()
                await self.jobs.stop()
                await gateway.tasks.drain(self.jobs)
                gateway.tasks.detach(self.jobs)
            finally:
                await self.jobs.broker.close()
                await gateway.connections.refresh.release(handle.owner, detach=True)

    async def protected_read(self, fn, *args, **kwargs):
        async with self.jobs.gate:
            await self.handle.db.read(lambda d: None)
        return await finish_io(
            asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
        )

    def backups(self, scope, event):
        return Backups(
            self.handle.cfg,
            self.handle.store,
            authorize=Publication(self.gateway.auth, self.handle, scope, event),
        )

    async def restore(self, scope, backup_id):
        handle, jobs = self.handle, self.jobs
        backups = self.backups(scope, "backup.restore")
        async with jobs.gate:
            require(not await handle.db.read(lifecycle.pending), "PENDING_DELETIONS")
            require(
                # Read-only quota observers are cancelled and drained below.
                sum(r.template != "/usage/quota" for r in self.requests) == 1
                and not handle.restoring
                and not self.development.busy()
                and not self.gateway.tasks.busy(jobs)
                and not jobs.broker.active_reader_count()
                and not handle.store.active_upload_count()
                and not handle.store.leases.active_total(),
                "BRANCH_BUSY",
            )
            require(
                not self.gateway.connections.in_use(
                    handle.owner, include_observers=False
                ),
                "CONNECTION_BUSY",
            )
            handle.restoring = jobs.stopping = True

        async def replace():
            try:
                await self.usage.close()
                result = await backups.restore(handle.db, backup_id, recover)
            finally:
                # The swap may already be durable even when the post-swap sweep
                # fails. A stale index must never be used with a new database.
                try:
                    stamp = await asyncio.to_thread(
                        owned_library.verify_owner, handle.cfg.path, handle.owner
                    )
                    if stamp != handle.library_id:
                        self.index.invalidate()
                        self.gateway.realtime.close_library(handle.owner)
                        self.gateway.remote_library_changed(handle.owner)
                        await self.jobs.network.close()
                        await self.development.close()
                        await jobs.stop()
                        self.gateway.connections.refresh.reset(handle.owner, stamp)
                        handle.library_id = stamp
                        jobs.network.library = stamp
                        jobs.mail.wake()
                        jobs.history = History(
                            self.gateway.auth.store, handle.owner, stamp
                        )
                        self.wake.set()
                    # Even a failed staging attempt drained the previous watcher.
                    self.usage = UsageWatch(self)
                except Exception:
                    self.gateway.registry.blocked.add(handle.owner)
                    raise
                finally:
                    handle.restoring = jobs.stopping = False
            return result

        # Hold only the private lock while staging and hashing. Publication
        # obtains a fresh, short policy guard in the worker just before swap.
        return await finish_io(asyncio.create_task(replace(), context=Context()))

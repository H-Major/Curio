"""Host component diagnostics and maintenance. No automatic runtime checks."""

import asyncio

from db import Fault, execution_context, file_io, require
from harness_versions.files import private_dir
from identity.common import audit, policy
from identity.policy import check_version
from sandbox import packages
from sandbox import policy as system
from sandbox.models import Installation

from . import maintenance
from .models import HARNESSES, SandboxState, SandboxSummary


class Security:
    def __init__(self, programs):
        self.programs = programs
        self.auth = programs.auth
        self.progress = Installation()
        self.task: asyncio.Task | None = None
        self.checking = False

    def prepare(self, root):
        private_dir(root)
        self.service = system.Sandbox(root)

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    def view(self, scope):
        row = policy(self.auth.db)
        component = self.service.component
        status = "checking" if self.checking else component.status
        if not maintenance.can_manage(scope):
            return SandboxSummary(mode=row["sandbox_mode"], status=status)
        return SandboxState(
            mode=row["sandbox_mode"],
            revision=row["revision"],
            download_source=row["download_source"],
            platform=self.service.platform,
            component=component,
            status=status,
            harnesses=[],
            reader_ready=False,
            installation=self.progress.model_copy(),
        )

    async def source(self, scope, match, source):
        async with self.auth.write(scope) as (db, now):
            require(not self.running, "VERSION_BUSY")
            check_version(self.auth, match)
            db.execute(
                "UPDATE system_policy SET download_source=?,revision=revision+1 WHERE id=1",
                (source,),
            )
            audit(db, scope, now, "sandbox.source")
        return self.view(scope)

    async def inspect(self):
        self.service.component = await file_io(
            system.inspect_host, self.service.platform, self.service.path.parent
        )

    async def check(self, scope):
        async with self.auth.write(scope) as (db, now):
            require(not self.running and not self.checking, "VERSION_BUSY")
            audit(db, scope, now, "sandbox.check")
        self.checking = True
        try:
            await self.inspect()
        finally:
            self.checking = False
        return self.view(scope)

    async def install(self, scope):
        async with self.auth.write(scope) as (db, now):
            if self.running:
                return self.view(scope)
            require(
                not self.checking
                and not self.programs.blocked
                and not any(self.programs.busy(h) for h in HARNESSES),
                "VERSION_BUSY",
            )
            require(self.service.component.installable, "INSTALL_UNSUPPORTED", 503)
            source = policy(db)["download_source"]
            audit(db, scope, now, "sandbox.install.start")
        self.progress = Installation(stage="checking")
        self.task = asyncio.create_task(
            self._install(maintenance.actor(scope), source), context=execution_context()
        )
        return self.view(scope)

    async def _install(self, scope, source):
        def guard():
            maintenance.check(self.auth, scope)
            require(
                not self.programs.closed
                and not any(self.programs.busy(h) for h in HARNESSES),
                "VERSION_BUSY",
            )

        try:
            await self.inspect()
            if self.service.component.installable:
                guard()
                await packages.install(self.service, source, self.progress, guard=guard)
                self.progress.cancellable = False
                self.progress.stage = "checking"
                await self.inspect()
            require(
                self.service.component.status == "ready", "INSTALL_CHECK_FAILED", 503
            )
            self.progress.stage = "completed"
            if self.programs.automatic:
                self.programs.automatic.rescan()
        except asyncio.CancelledError:
            self.progress.stage = "cancelled"
        except Exception as exc:  # noqa: BLE001 - no OS diagnostic or argument goes on the wire
            self.progress.stage = "failed"
            self.progress.error = (
                exc.code if isinstance(exc, Fault) else "INSTALL_FAILED"
            )
        finally:
            self.progress.cancellable = False
            await maintenance.record(
                self.auth,
                scope,
                "sandbox.install",
                self.progress.error or self.progress.stage,
            )

    async def cancel(self, scope):
        async with self.auth.write(scope) as (db, now):
            require(self.running and self.progress.cancellable, "VERSION_BUSY")
            audit(db, scope, now, "sandbox.cancel")
        self.progress.cancellable = False
        assert self.task
        self.task.cancel()
        return self.view(scope)

    async def close(self):
        if self.task:
            if self.progress.cancellable:
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

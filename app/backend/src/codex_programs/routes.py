"""Machine-local program management and one shared installation per server."""

import asyncio
from contextlib import AsyncExitStack, suppress
from uuid import uuid4

from fastapi import APIRouter, Depends, Request

from db import Fault, execution_context, require

from . import installer
from .manager import Programs
from .models import (
    Cancel,
    Install,
    Installation,
    Line,
    Paths,
    Select,
    Source,
    State,
    Target,
)


class Connection:
    def __init__(self, programs: Programs, jobs, login, reconcile):
        self.programs = programs
        self.jobs = jobs
        self.login = login
        self.reconcile = reconcile
        self.task: asyncio.Task | None = None

    def require_idle(self):
        require(
            not self.jobs.stopping
            and not self.jobs.busy("codex")
            and self.login.state != "pending",
            "BRANCH_BUSY",
        )

    async def change(self, body: Paths | Select):
        async with self.jobs.gate:
            self.require_idle()
            try:
                if isinstance(body, Paths):
                    await self.programs.set_paths(body)
                else:
                    await self.programs.select(body.candidate_id)
            except Fault:
                # Selecting a stale candidate can rediscover the original pin.
                if self.jobs.provider.selection != self.programs.selection:
                    await self.reconcile()
                raise
            if not self.running:
                self.programs.restore_progress()
            await self.reconcile()
            return self.programs.state()

    @property
    def running(self):
        return bool(self.task and not self.task.done())

    async def install(self, target: Target):
        if not self.running:
            self.require_idle()
            progress = self.programs.prepare(target, uuid4().hex)
            self.programs.progress = progress
            self.task = asyncio.create_task(
                self.run(progress, self.programs.prefs.download_source),
                context=execution_context(),
            )
        return self.programs.state()

    async def run(self, progress: Installation, source: Source):
        programs = self.programs
        try:
            async with self.jobs.gate:
                self.require_idle()
                await programs.check()
                packages = programs.needed(progress.target)
                if not packages:
                    await self.reconcile()
                    # Preflight found a program or requires confirmation. Nothing installed.
                    progress.stage = "idle"
                    progress.downloaded = 0
                    progress.total = None
                    return
                if self.jobs.provider.selection != programs.selection:
                    await self.reconcile()
                start = (programs.prefs.cli, programs.prefs.adapter, programs.revision)
            # No scheduler lock while waiting for network, disk or OS verification.
            async with AsyncExitStack() as staging:
                releases = await staging.enter_async_context(
                    installer.staged(programs.root, packages, source, progress)
                )
                async with self.jobs.gate:
                    self.require_idle()
                    await programs.check()
                    if start != (
                        programs.prefs.cli,
                        programs.prefs.adapter,
                        programs.revision,
                    ) or ("cli" in releases and not programs.needs_cli):
                        await self.reconcile()
                        raise Fault("PROGRAM_CHANGED")
                    await programs.publish(releases)
                    # Commit files before probing auth, while keeping the gate until
                    # old sessions and authorizations have been invalidated.
                    await staging.aclose()
                    await self.reconcile()
            progress.stage = "completed"
        except asyncio.CancelledError:
            progress.stage = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 - do not expose OS, archive or HTTP details
            progress.stage = "failed"
            progress.error = installer.failure_code(exc)
        finally:
            progress.detail = None
            progress.cancellable = False

    async def cancel(self, task_id: str | None):
        progress = self.programs.progress
        if (
            self.task
            and self.running
            and progress.cancellable
            and progress.task_id == task_id
        ):
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        return self.programs.state()

    async def close(self):
        await self.cancel(self.programs.progress.task_id)
        if self.task:
            with suppress(asyncio.CancelledError):
                await self.task

    async def watch(self):
        """Invalidate a removed/replaced program even when no settings page is open."""
        while True:
            await asyncio.sleep(4)
            previous = self.programs.selection
            if (previous.cli and not previous.cli.valid("cli")) or (
                previous.adapter and not previous.adapter.valid("adapter")
            ):
                with suppress(Fault, OSError):
                    async with self.jobs.gate:
                        self.require_idle()
                        if previous == self.programs.selection:
                            await self.programs.check()
                            await self.reconcile()


def register(router, programs, jobs, login, is_local, reconcile):
    page = Connection(programs, jobs, login, reconcile)

    def authorize(request: Request):
        require(
            is_local(request) and jobs.provider.harness_id == "codex",
            "PERMISSION_DENIED",
            403,
        )

    routes = APIRouter(prefix="/connection/codex", dependencies=[Depends(authorize)])

    @routes.get("", response_model=State)
    async def status():
        return programs.state()

    @routes.patch("/program", response_model=State)
    async def update(body: Paths):
        return await page.change(body)

    @routes.post("/select", response_model=State)
    async def select(body: Select):
        return await page.change(body)

    @routes.patch("/download-source", response_model=State)
    async def source(body: Line):
        async with jobs.gate:
            programs.source(body.download_source)
            return programs.state()

    @routes.post("/install", response_model=State)
    async def install(body: Install):
        return await page.install(body.target)

    @routes.post("/install/cancel", response_model=State)
    async def cancel(body: Cancel):
        return await page.cancel(body.task_id)

    router.include_router(routes)
    return page

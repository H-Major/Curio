"""Machine-local program management and one shared installation per server."""

import asyncio
from contextlib import suppress

from fastapi import APIRouter, Depends, Request

from db import Fault, require
from harness_versions import tasks
from harness_versions.models import History

from .manager import Programs
from .models import (
    Cancel,
    Install,
    Installation,
    Line,
    Paths,
    Select,
    State,
    Target,
)


class Connection(tasks.Tasks):
    def __init__(self, programs: Programs, jobs, login, reconcile):
        self.programs = programs
        super().__init__(jobs)
        self.login = login
        self._reconcile = reconcile
        self.checked = None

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
    def progress(self):
        return self.programs.progress

    @progress.setter
    def progress(self, value: Installation):
        self.programs.progress = value

    def plans(self):
        return self.programs.plans()

    def busy(self, *, locked=False):
        return self.jobs.busy("codex") or self.login.state == "pending"

    async def recheck(self, initial: bool):
        self.require_idle()
        await self.programs.check()
        if (
            self.jobs.provider.selection != self.programs.selection
            or self.programs.candidates
        ):
            await self.reconcile()
        if self.progress.target == "cli" and self.programs.candidates:
            raise Fault("PROGRAM_CHANGED")

    async def validate(self, history: History):
        self.checked = await self.programs.validate(history)

    async def commit(self, history: History):
        assert self.checked
        self.programs.publish(history, self.checked)
        self.checked = None

    async def reconcile(self):
        await self._reconcile()

    async def install(self, target: Target):
        require(not self.programs.load_error, "PROGRAM_SETTINGS", 503)
        self.start(target)
        return self.programs.state()

    async def cancel(self, task_id: str | None):
        await self.request_cancel(task_id)
        return self.programs.state()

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

    tasks.register(
        router,
        page,
        "codex",
        lambda request: is_local(request) and jobs.provider.harness_id == "codex",
    )
    router.include_router(routes)
    return page

"""One server-owned task per harness. Only the final switch needs an idle scheduler."""

import asyncio
from abc import ABC, abstractmethod
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from uuid import uuid4

from fastapi import APIRouter, Depends, Request

from db import Fault, execution_context, require
from harness_plugins.registry import BUILTINS

from . import metadata as md
from . import staging, storage
from .models import Attempt, Check, History, Installation, Operation, Snapshot, Switch
from .plans import Choice, Plans

RETRY = {"INSTALL_MISSING", "INSTALL_INCOMPATIBLE"}


class Tasks(ABC):
    def __init__(self, jobs):
        self.jobs = jobs
        self.task: asyncio.Task | None = None
        self.action_id: str | None = None

    @property
    @abstractmethod
    def progress(self) -> Installation: ...

    @progress.setter
    @abstractmethod
    def progress(self, value: Installation): ...

    @abstractmethod
    def plans(self) -> Plans: ...

    @abstractmethod
    def busy(self, *, locked=False) -> bool: ...

    @abstractmethod
    async def recheck(self, initial: bool): ...

    @abstractmethod
    async def validate(self, history: History): ...

    @abstractmethod
    async def commit(self, history: History): ...

    @abstractmethod
    async def reconcile(self): ...

    @asynccontextmanager
    async def gate(self):
        async with self.jobs.gate:
            yield

    @property
    def running(self):
        return bool(self.task and not self.task.done())

    def snapshot(self):
        return self.plans().snapshot(self.progress)

    def start(
        self, target: md.Component, operation: Operation = "install", action_id=None
    ):
        require(not self.jobs.stopping, "BRANCH_BUSY")
        if self.running:
            require(
                self.progress.target == target
                and self.progress.operation == operation
                and self.action_id == action_id,
                "VERSION_BUSY",
            )
            return
        plans = self.plans()
        chosen = None
        if operation != "install":
            update, _, rollback, _ = plans.switches()
            chosen = update if operation == "update" else rollback
            action = plans.describe(chosen)
            require(action and action.action_id == action_id, "VERSION_CHANGED")
        self.action_id = action_id
        self.progress = Installation(
            task_id=uuid4().hex, target=target, operation=operation, stage="preparing"
        )
        self.task = asyncio.create_task(
            self.run(plans, chosen, plans.catalog.revision), context=execution_context()
        )

    async def run(self, plans: Plans, chosen: Choice | None, revision: int):
        progress = self.progress
        try:
            if chosen:
                plans.catalog.ensure(revision)
                require(self.plans().identity() == plans.identity(), "VERSION_CHANGED")
                choices = [chosen]
            else:
                async with self.gate():
                    await self.recheck(True)
                    plans = self.plans()
                if progress.target in plans.active:
                    progress.stage = "idle"
                    return
                if plans.catalog.unavailable:
                    await plans.catalog.check("install")
                choices = plans.candidates(progress.target)
                require(
                    choices, plans.catalog.unavailable or "INSTALL_UNSUPPORTED", 503
                )
            await self.attempts(plans, choices, progress)
        except asyncio.CancelledError:
            progress.stage = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 - never return URLs, OS paths or diagnostics
            progress.stage = "failed"
            progress.error = staging.failure_code(exc)
            if progress.attempts:
                progress.attempts[-1].error = progress.error
        finally:
            progress.detail = None
            progress.cancellable = False

    async def attempts(
        self, plans: Plans, choices: list[Choice], progress: Installation
    ):
        revision = plans.catalog.revision
        for index, choice in enumerate(choices):
            plans.catalog.ensure(revision)
            total, cached = choice.sizes(plans.root, plans.source)
            progress.stage = "preparing"
            progress.attempt = index + 1
            progress.total = total
            progress.downloaded = cached
            progress.source = None
            progress.detail = None
            progress.restarted = False
            progress.attempts.append(
                Attempt(versions=choice.versions(), total=total - cached)
            )
            try:
                async with AsyncExitStack() as stack:
                    files = {}
                    if choice.release:
                        files = await stack.enter_async_context(
                            staging.staged(
                                plans.root,
                                plans.catalog,
                                choice.release,
                                choice.components,
                                plans.source,
                                progress,
                            )
                        )
                    history = plans.after(choice, files)
                    progress.cancellable = False
                    progress.stage = "checking"
                    await storage.verify_files(
                        plans.root, plans.catalog, history.current.files
                    )
                    await self.validate(history)
                    await self.switch(plans, revision, history, stack)
                progress.stage = "completed"
                return
            except Fault as exc:
                if (
                    progress.stage == "switching"
                    or exc.code not in RETRY
                    or choice.operation != "install"
                    or index + 1 >= len(choices)
                ):
                    raise
                progress.attempts[-1].error = exc.code
                progress.reason = exc.code

    async def switch(
        self, plans: Plans, revision: int, history: History, stack: AsyncExitStack
    ):
        progress = self.progress
        while True:
            require(not self.jobs.stopping, "BRANCH_BUSY")
            plans.catalog.ensure(revision)
            if self.plans().identity() != plans.identity():
                raise Fault("PROGRAM_CHANGED")
            if not self.busy():
                async with self.gate():
                    if self.busy(locked=True):
                        continue
                    progress.cancellable = False
                    progress.stage = "switching"
                    await self.recheck(False)
                    require(
                        self.plans().identity() == plans.identity(), "PROGRAM_CHANGED"
                    )
                    plans.catalog.ensure(revision)
                    await self.commit(history)
                    # The atomic selection is durable. Never delete published files
                    # on a later login/usage probe failure or during shutdown.
                    await stack.aclose()
                    try:
                        await self.reconcile()
                    except Exception:  # noqa: BLE001 - the checked versions are already committed
                        progress.error = "INSTALL_REFRESH"
                    break
            progress.stage = "waiting_idle"
            progress.cancellable = True
            await asyncio.sleep(0.25)
        with suppress(OSError):
            await asyncio.to_thread(
                storage.cleanup, plans.root, plans.history, history, plans.catalog
            )

    async def request_cancel(self, task_id: str | None):
        if (
            self.task
            and self.running
            and self.progress.cancellable
            and self.progress.task_id == task_id
        ):
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

    async def close(self):
        await self.request_cancel(self.progress.task_id)
        if self.task:
            with suppress(asyncio.CancelledError):
                await self.task


def register(router: APIRouter, page: Tasks, harness: md.Harness, can_manage):
    spec = BUILTINS.get(harness)
    if spec is None:
        return

    def authorize(request: Request):
        require(can_manage(request), "PERMISSION_DENIED", 403)

    routes = APIRouter(
        prefix=f"/connection/{harness}/versions", dependencies=[Depends(authorize)]
    )
    target = spec.program.entry

    @routes.get("", response_model=Snapshot)
    async def status():
        return page.snapshot()

    @routes.post("/check", response_model=Snapshot)
    async def check(body: Check):
        await page.plans().catalog.check(body.trigger)
        return page.snapshot()

    @routes.post("/update", response_model=Snapshot)
    async def update(body: Switch):
        page.start(target, "update", body.action_id)
        return page.snapshot()

    @routes.post("/rollback", response_model=Snapshot)
    async def rollback(body: Switch):
        page.start(target, "rollback", body.action_id)
        return page.snapshot()

    router.include_router(routes)

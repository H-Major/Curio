"""Local-only operations. No client-supplied paths, URLs or privileged commands."""

import asyncio
from contextlib import suppress

from fastapi import APIRouter, Depends, Request

from contracts import Contract
from db import Fault, execution_context, require
from reader_broker import ReaderBroker

from . import linux
from .models import Harness, Installation, Preferences, State
from .policy import Sandbox, identity


class Empty(Contract):
    pass


EMPTY = Empty()


class SecurityPage:
    def __init__(self, sandbox: Sandbox, broker: ReaderBroker, primary):
        self.sandbox = sandbox
        self.broker = broker
        self.primary = primary
        self.progress = Installation()
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()
        self.reader_signature = None

    def state(self) -> State:
        service = self.sandbox
        component = service.component
        if service.probing:
            component = component.model_copy(
                update={"status": "checking", "installable": False}
            )
        elif (
            component.installable
            and service.targets
            and all(t.incompatible for t in service.targets.values())
        ):
            component = component.model_copy(update={"installable": False})
        return State(
            **service.preferences.model_dump(),
            platform=service.platform,
            component=component,
            harnesses=[
                *(target.snapshot() for target in service.targets.values()),
                Harness(harness_id="codex", protection="native", next_run="native"),
            ],
            reader_ready=self.broker.ready,
            installation=self.progress.model_copy(),
        )

    async def watch(self):
        """Notice replacement or removal even without any local request."""
        self.reader_signature = self.sandbox.signature
        while True:
            await asyncio.sleep(3)
            if (
                self.sandbox.changed
                or self.reader_signature != self.sandbox.signature
                or any(
                    t.enabled() and t.program_id != identity(t.binary)
                    for t in self.sandbox.targets.values()
                )
            ):
                with suppress(OSError, Fault):
                    await self.check()

    async def check(self):
        async with self.lock:
            await self.sandbox.check()
            for target in self.sandbox.targets.values():
                if target.enabled() and target.recheck:
                    await target.recheck()
            # Never equate a successful Harness probe with a working reader.
            before = self.broker.ready
            await self.broker.recheck(
                linux.executable()
                if self.sandbox.platform in ("linux", "wsl2")
                else None
            )
            self.reader_signature = self.sandbox.signature
            if before != self.broker.ready:
                if self.primary.harness_id == "codex":
                    self.primary.update_reader(self.broker.ready)
                self.sandbox.on_change()
        return self.state()

    async def install(self):
        service = self.sandbox
        if self.task and not self.task.done():
            return self.state()
        if not self.state().component.installable:
            return self.state()
        self.progress = Installation(stage="checking")
        self.task = asyncio.create_task(
            self.run_install(service.preferences.download_source),
            context=execution_context(),
        )
        return self.state()

    async def run_install(self, source):
        from . import packages

        try:
            await self.sandbox.check()
            if self.state().component.installable:
                await packages.install(self.sandbox, source, self.progress)
            self.progress.stage = "checking"
            self.progress.cancellable = False
            await self.check()
            require(
                self.sandbox.component.status == "ready", "INSTALL_CHECK_FAILED", 503
            )
            self.progress.stage = "completed"
        except asyncio.CancelledError:
            self.progress.stage = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 - no installer stderr or third-party text
            self.progress.stage = "failed"
            self.progress.error = (
                exc.code if isinstance(exc, Fault) else "INSTALL_FAILED"
            )
        finally:
            self.progress.cancellable = False

    async def cancel(self):
        if self.progress.cancellable and self.task and not self.task.done():
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        return self.state()

    async def close(self):
        await self.cancel()
        if self.task:
            with suppress(asyncio.CancelledError):
                await self.task


def register(router, sandbox, broker, primary, is_local):
    page = SecurityPage(sandbox, broker, primary)

    def authorize(request: Request):
        require(is_local(request), "PERMISSION_DENIED", 403)

    routes = APIRouter(prefix="/security/sandbox", dependencies=[Depends(authorize)])

    @routes.get("", response_model=State)
    async def status():
        return page.state()

    @routes.patch("", response_model=State)
    async def patch(body: Preferences):
        blocked = [
            target
            for target in sandbox.targets.values()
            if target.plan.mode == "blocked"
        ]
        await sandbox.update(body.model_dump(exclude_unset=True))
        for target in blocked:
            if target.enabled() and target.recheck and target.plan.mode != "blocked":
                await target.recheck()
        return page.state()

    @routes.post("/check", response_model=State)
    async def check(body: Empty = EMPTY):
        return await page.check()

    @routes.post("/install", response_model=State)
    async def install(body: Empty = EMPTY):
        return await page.install()

    @routes.post("/install/cancel", response_model=State)
    async def cancel(body: Empty = EMPTY):
        return await page.cancel()

    router.include_router(routes)
    return page

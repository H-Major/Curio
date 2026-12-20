"""Short access barriers for workspace writes and atomic file publication."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from db import Fault, current_principal, reading, require, task_check
from identity.common import audit
from identity.core import REAUTH

if TYPE_CHECKING:
    from collections.abc import Callable

    from starlette.types import Scope

    from identity.core import Identity

    from .registry import Workspace

request_check: ContextVar[Callable[[], None] | None] = ContextVar(
    "request_check", default=None
)


class AccessLock(asyncio.Lock):
    """Order every operation as system -> scheduler -> database.

    Jobs and database calls on the same task share the outer system lock.
    A newly spawned task does not inherit ownership. Maintenance that runs
    with an empty context only takes the workspace's private lock.
    """

    def __init__(self, parent: AccessBarrier):
        super().__init__()
        self.parent = parent

    async def acquire(self):
        check = request_check.get() or task_check.get()
        if check is None:
            require(current_principal.get() is None, "PERMISSION_DENIED", 403)
        await self.parent.enter(guarded=check is not None and not reading.get())
        try:
            if check:
                check()
            await super().acquire()
            try:
                if check:
                    check()
            except BaseException:
                super().release()
                raise
        except BaseException:
            self.parent.leave()
            raise
        return True

    def release(self):
        super().release()
        self.parent.leave()


class AccessBarrier:
    def __init__(self, auth: Identity):
        # Wait for a local turn before competing for the global policy gate.
        # A long read/restore in A must not starve B or the administrator.
        self.turn = asyncio.Lock()
        self.gate = auth.store.gate
        self.guarded = False
        self.owner = None
        self.depth = 0

    async def enter(self, *, guarded: bool):
        task = asyncio.current_task()
        if task is not self.owner:
            await self.turn.acquire()
            if guarded:
                try:
                    await self.gate.acquire()
                except BaseException:
                    self.turn.release()
                    raise
            self.guarded = guarded
            self.owner = task
        elif guarded and not self.guarded:
            raise RuntimeError("Cannot promote an unguarded read")
        self.depth += 1

    def leave(self):
        if asyncio.current_task() is not self.owner:
            raise RuntimeError("Invalid access lock order")
        self.depth -= 1
        if not self.depth:
            self.owner = None
            if self.guarded:
                self.gate.release()
                self.guarded = False
            self.turn.release()


class Publication:
    """Worker-to-loop handshake for files that must be rolled back on audit failure.

    Copy, hashing and SQLite checks run in the worker before entering this
    context. The event loop remains available during the final rename and
    fsync. A policy or device change can win before the exchange or after the
    audit, never between its two checks.
    """

    def __init__(self, auth: Identity, workspace: Workspace, scope: Scope, event: str):
        self.auth = auth
        self.workspace = workspace
        self.scope = scope
        self.library = workspace.library_id
        self.event = event
        self.loop = asyncio.get_running_loop()

    def _check(self):
        who = self.scope["curio.principal"]
        self.auth.check_live(who)
        require(self.workspace.owner == who.user_id, "PERMISSION_DENIED", 403)
        require(self.workspace.library_id == self.library, "LIBRARY_CHANGED")
        if self.scope["curio.route"][1].recent:
            row = self.auth.by_id(who.session_id)
            if not row or self.auth.clock() >= row["reauth_at"] + REAUTH:
                raise Fault("REAUTH_REQUIRED", 403)

    async def _begin(self):
        await self.auth.store.gate.acquire()
        try:
            self._check()
        except BaseException:
            self.auth.store.gate.release()
            raise

    async def _finish(self, success: bool):
        try:
            if success:
                self._check()
                with self.auth.store.transaction() as db:
                    audit(
                        db,
                        self.scope,
                        self.auth.clock(),
                        self.event,
                        target=self.workspace.owner,
                    )
        except sqlite3.Error:
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        finally:
            self.auth.store.gate.release()

    @contextmanager
    def __call__(self):
        # OwnedBackups enters on a worker thread only, never on the loop.
        asyncio.run_coroutine_threadsafe(self._begin(), self.loop).result()
        success = False
        try:
            yield
            success = True
        finally:
            asyncio.run_coroutine_threadsafe(self._finish(success), self.loop).result()

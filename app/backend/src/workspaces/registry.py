"""Lease an authenticated user's runtime. Never select it from a URL or header."""

import asyncio
import os
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI

import lifecycle
import owned_library
from attachments import BlobStore
from commands import recover
from db import Database, Fault, Settings, require
from identity.common import Principal
from identity.core import Identity
from maintenance import Backups
from personal_credentials.setup import add_registered

from . import paths, upgrade


def settings(auth: Identity, owner: str):
    root = paths.home(auth.store.root, owner)
    return auth.cfg.model_copy(
        update={
            "data": root,
            "owner_id": owner,
        }
    )


def check_root(cfg: Settings):
    if cfg.owner_id is None:
        raise Fault("WORKSPACE_UNAVAILABLE", 503)
    paths.check_tree(cfg.data)
    paths.validate(not os.path.lexists(cfg.data / ".restore-journal.json"))
    paths.validate(not os.path.lexists(cfg.data / upgrade.STAGE))
    return owned_library.verify_owner(cfg.path, cfg.owner_id)


def cleanup_exports(root: Path):
    folder = paths.directory(root / "exports", create=True)
    for item in folder.glob(".project-*.json"):
        paths.file(item)
        item.unlink()


async def recover_registered(auth: Identity, owner: str, *, inbox=None):
    """Cold-start work is never allowed to initialize or probe an adapter."""
    cfg = settings(auth, owner)
    await asyncio.to_thread(paths.check_tree, cfg.data)
    store = BlobStore(cfg)
    await asyncio.to_thread(Backups(cfg, store).recover_interrupted_restore)
    await asyncio.to_thread(upgrade.upgrade_registered, cfg)
    stamp = await asyncio.to_thread(check_root, cfg)
    await asyncio.to_thread(add_registered, cfg.data, owner, auth.store.root)
    db = Database(cfg)
    try:
        await db.read(lifecycle.validate)
        await db.call(recover)
        from timeline.runtime import expire

        await db.call(expire)
        if inbox is not None and await db.read(
            lambda d: d.value(
                "SELECT 1 FROM session_mail WHERE task_epoch>=0 AND state IN ('inbox','notice','outbox') LIMIT 1"
            )
        ):
            inbox.add(owner)
        await lifecycle.sweep(SimpleNamespace(gate=asyncio.Lock(), db=db, store=store))
        await store.startup_sweep(db)
        await asyncio.to_thread(cleanup_exports, cfg.data)
    finally:
        await db.engine.dispose()
    return stamp


@dataclass(slots=True)
class Workspace:
    owner: str
    cfg: Settings
    db: Database
    store: BlobStore
    library_id: str
    location: os.stat_result
    resources: AsyncExitStack = field(default_factory=AsyncExitStack)
    app: FastAPI | None = None
    in_use: Callable[[], bool] = lambda: False
    restoring: bool = False

    def busy(self) -> bool:
        return bool(
            self.restoring
            or self.store.leases.active_total()
            or self.store.active_upload_count()
            or self.db.lock.locked()
            or self.in_use()
        )

    def check(self, root: Path):
        base = paths.home(root, self.owner)
        paths.validate(os.path.samestat(self.location, base.lstat()))
        owned_library.check_files(self.cfg.path)
        for sub in ("attachments", "backups", "exports", "connections", "vault"):
            if os.path.lexists(base / sub):
                paths.directory(base / sub)
        require(not self.restoring, "LIBRARY_CHANGED")
        paths.validate(not os.path.lexists(base / ".restore-journal.json"))

    async def close(self):
        try:
            await self.resources.aclose()
        finally:
            await self.db.engine.dispose()


@dataclass
class Slot:
    future: asyncio.Task[Workspace]
    leases: int = 0

    def idle(self):
        if self.leases or not self.future.done():
            return False
        if self.future.cancelled() or self.future.exception():
            return True
        return not self.future.result().busy()


class Registry:
    """Event-loop-owned LRU. Share one opening task without holding a global lock."""

    def __init__(self, auth: Identity):
        self.auth = auth
        self.capacity = auth.cfg.workspace_capacity
        self.slots: OrderedDict[str, Slot] = OrderedDict()
        self.closing: set[str] = set()
        self.blocked: set[str] = set()
        self.assemble: Callable[[Workspace], Awaitable[None]] | None = None
        self.stopping = False

    async def resume_mail(self, owner: str):
        # Only called for the active administrator discovered by the cold-start scan.
        if (
            owner not in self.slots
            and owner not in self.blocked
            and len(self.slots) < self.capacity
        ):
            slot = Slot(asyncio.create_task(self._open(owner)))
            self.slots[owner] = slot
            try:
                await slot.future
            except Exception:
                self.slots.pop(owner, None)
                raise

    async def _open(self, owner: str) -> Workspace:
        cfg = settings(self.auth, owner)
        stamp = await asyncio.to_thread(check_root, cfg)
        handle = Workspace(
            owner, cfg, Database(cfg), BlobStore(cfg), stamp, cfg.data.lstat()
        )
        try:
            await handle.db.read(lifecycle.validate)
            if self.assemble:
                await self.assemble(handle)
            return handle
        except BaseException:
            await handle.close()
            raise

    async def _close(self, owner: str, slot: Slot):
        try:
            if not slot.future.cancelled() and not slot.future.exception():
                await slot.future.result().close()
        finally:
            self.closing.discard(owner)

    async def retire(self, owner: str) -> bool:
        if owner in self.closing:
            return False
        slot = self.slots.get(owner)
        if not slot:
            return True
        if not slot.idle():
            return False
        self.slots.pop(owner)
        self.closing.add(owner)
        await asyncio.shield(self._close(owner, slot))
        return True

    async def _claim(self, who: Principal) -> Slot:
        owner = who.user_id
        while True:
            require(self.auth.live(who), "SESSION_INVALID", 401)
            paths.validate(
                not self.stopping
                and owner not in self.blocked
                and owner not in self.closing
            )
            if slot := self.slots.get(owner):
                self.slots.move_to_end(owner)
                slot.leases += 1
                return slot
            if len(self.slots) + len(self.closing) < self.capacity:
                slot = Slot(asyncio.create_task(self._open(owner)), 1)
                self.slots[owner] = slot
                return slot
            victim = next(
                (uid for uid, item in self.slots.items() if item.idle()), None
            )
            if victim is None or not await self.retire(victim):
                raise Fault("SERVICE_UNAVAILABLE", 503)

    @asynccontextmanager
    async def lease(self, who: Principal):
        slot = await self._claim(who)
        try:
            try:
                handle = await asyncio.shield(slot.future)
                handle.check(self.auth.store.root)
            except Fault as exc:
                if exc.code == "LIBRARY_CHANGED":
                    raise
                raise Fault("WORKSPACE_UNAVAILABLE", 503) from None
            except Exception:  # noqa: BLE001 - private paths and database errors must not escape.
                raise Fault("WORKSPACE_UNAVAILABLE", 503) from None
            require(
                self.auth.live(who) and handle.owner == who.user_id,
                "SESSION_INVALID",
                401,
            )
            yield handle
        finally:
            slot.leases -= 1
            if (
                not slot.leases
                and slot.future.done()
                and (slot.future.cancelled() or slot.future.exception())
            ):
                self.slots.pop(who.user_id, None)

    async def close(self):
        self.stopping = True
        pending = list(self.slots.items())
        self.slots.clear()
        await asyncio.gather(
            *(slot.future for _, slot in pending), return_exceptions=True
        )
        await asyncio.gather(*(self._close(owner, slot) for owner, slot in pending))

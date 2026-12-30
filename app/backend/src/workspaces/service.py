"""System-journal-driven administrator and demo enrollment."""

import asyncio
import errno
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import suppress

import owned_library
from db import Fault, uid
from harness_plugins.registry import BUILTINS
from identity.common import audit
from identity.core import Identity

from . import paths
from .provision import REPORT, Install, checked_json
from .registry import Registry, recover_registered


class Workspaces:
    def __init__(self, auth: Identity):
        self.auth = auth
        self.root = auth.store.root
        self.registry = Registry(auth)
        self.tasks: dict[str, asyncio.Task[bool]] = {}
        self.wake = asyncio.Event()
        self.stopping = False
        self.worker: asyncio.Task | None = None
        self.admin_ready: Callable[[dict[str, str]], Awaitable[None]] | None = None
        # Bound concurrent workspace creation and disk writes.
        self.builders = asyncio.Semaphore(2)
        auth.provision = self.provision

    def record(self, owner: str):
        return self.auth.db.execute(
            """SELECT j.*,u.role,u.state FROM maintenance_jobs j
            JOIN users u ON j.user_id=u.id
            WHERE j.user_id=? AND j.kind='provision'""",
            (owner,),
        ).fetchone()

    async def _advance(self, old: sqlite3.Row, stage: str, ref=None):
        owner, kind = old["user_id"], old["kind"]
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                updated = db.execute(
                    """UPDATE maintenance_jobs SET stage=?,manifest_ref=coalesce(?,manifest_ref),
                    next_retry_at=NULL,error_code=NULL,attempts=0
                    WHERE user_id=? AND kind=? AND stage=?""",
                    (stage, ref, owner, kind, old["stage"]),
                )
                paths.validate(updated.rowcount == 1)
                instant = self.auth.clock()
                if stage == "ready":
                    result = db.execute(
                        "UPDATE users SET state='active',revision=revision+1 WHERE id=? AND state='provisioning'",
                        (owner,),
                    )
                    paths.validate(result.rowcount == 1)
                    db.execute(
                        "DELETE FROM maintenance_jobs WHERE user_id=? AND kind=?",
                        (owner, kind),
                    )
                audit(
                    db,
                    {"curio.request_id": uid()},
                    instant,
                    f"{kind}.{stage}",
                    target=owner,
                )

    async def _install(self, row: sqlite3.Row):
        owner, stage, reference = row["user_id"], row["stage"], row["manifest_ref"]
        paths.validate(row["state"] == "provisioning" and row["kind"] == "provision")
        install = Install(self.root, owner, self.auth.cfg.disk_reserve_bytes)
        if stage == "snapshot":
            ref = await asyncio.to_thread(install.snapshot, reference)
            await self._advance(row, "stage", ref)
        elif stage == "stage":
            ref = await asyncio.to_thread(install.stage, reference)
            await self._advance(row, "verified", ref)
        elif stage == "verified":
            await asyncio.to_thread(install.publish, reference)
            await self._advance(row, "installed")
        elif stage == "installed":
            home = await asyncio.to_thread(install.finish, reference)
            report = await asyncio.to_thread(checked_json, home / REPORT, reference)
            needs_upgrade = report["database"][
                "schema_version"
            ] in owned_library.LEGACY or any(
                f"connections/{h}/connections.json" not in report["installed"]
                for h in BUILTINS.ids
            )
            if needs_upgrade:
                # Keep an old in-flight installation inaccessible until its
                # immutable installation receipt has been consumed and upgraded.
                self.registry.blocked.add(owner)
            await self._advance(row, "ready")
            if needs_upgrade:
                library = await recover_registered(self.auth, owner)
                self.registry.blocked.discard(owner)
            else:
                library = report["database"]["library_id"]
            if row["role"] == "admin" and self.admin_ready:
                await self.admin_ready({owner: library})
        else:
            raise Fault("WORKSPACE_UNAVAILABLE", 503)

    async def _failure(self, owner: str, problem: str):
        async with self.auth.store.gate:
            with self.auth.store.transaction() as db:
                row = self.record(owner)
                if not row:
                    return
                now = self.auth.clock()
                wait = min(60, 2 ** min(6, row["attempts"]))
                db.execute(
                    """UPDATE maintenance_jobs SET attempts=attempts+1,next_retry_at=?,error_code=?
                    WHERE user_id=? AND kind=? AND stage=?""",
                    (now + wait, problem, owner, row["kind"], row["stage"]),
                )
                if row["attempts"] == 0 or row["error_code"] != problem:
                    audit(
                        db,
                        {"curio.request_id": uid()},
                        now,
                        "maintenance.failed",
                        target=owner,
                        result=problem,
                    )
        self.wake.set()

    async def _run(self, owner: str):
        try:
            while row := self.record(owner):
                async with self.builders:
                    await self._install(row)
            return True
        except Exception as exc:  # noqa: BLE001 - never echo private paths, raw migration or key errors.
            problem = "WORKSPACE_UNAVAILABLE"
            if isinstance(exc, Fault) and exc.code in {
                "STORAGE_LIMIT",
                "WORKSPACE_BUSY",
                "INVALID_BACKUP",
            }:
                problem = exc.code
            elif (isinstance(exc, OSError) and exc.errno == errno.ENOSPC) or (
                isinstance(exc, Fault) and exc.status == 507
            ):
                problem = "STORAGE_LIMIT"
            with suppress(sqlite3.Error):
                await self._failure(owner, problem)
            return False
        finally:
            self.tasks.pop(owner, None)

    def _task(self, owner: str):
        if not (task := self.tasks.get(owner)):
            task = asyncio.create_task(self._run(owner))
            self.tasks[owner] = task
        return task

    async def provision(self, owner: str) -> bool:
        # Enrollment already committed. Keep the job alive across disconnects
        # and return 202 while provisioning is still running.
        if self.stopping or not self.record(owner):
            return False
        try:
            async with asyncio.timeout(5):
                return await asyncio.shield(self._task(owner))
        except TimeoutError:
            return False

    async def scan(self, *, startup=False):
        if self.stopping:
            return
        jobs = self.auth.db.execute(
            """SELECT user_id FROM maintenance_jobs WHERE kind='provision'
            AND (? OR next_retry_at IS NULL OR next_retry_at<=?) ORDER BY user_id""",
            (startup, self.auth.clock()),
        ).fetchall()
        for job in jobs:
            if self.stopping:
                return
            await asyncio.shield(self._task(job[0]))

    async def start(self):
        if self.auth.db.execute(
            "SELECT 1 FROM maintenance_jobs WHERE kind='upgrade'"
        ).fetchone():
            raise RuntimeError(
                "实例有未完成的单用户迁入，请使用完整账号实例或另选空目录。"
            )
        self.stopping = False
        self.registry.stopping = False
        self.registry.blocked.clear()
        await self.scan(startup=True)
        current = self.auth.db.execute(
            "SELECT id FROM users WHERE state='active' AND (role='admin' OR is_demo=1)"
        ).fetchall()
        registered = {}
        self.inbox = set()
        for item in current:
            owner = item[0]
            if not self.auth.db.execute(
                "SELECT 1 FROM users WHERE id=? AND state='active' AND (role='admin' OR is_demo=1)",
                (owner,),
            ).fetchone():
                continue
            try:
                registered[owner] = await recover_registered(
                    self.auth, owner, inbox=self.inbox
                )
            except Exception:  # noqa: BLE001 - quarantine only the damaged workspace.
                self.registry.blocked.add(owner)
                with self.auth.store.transaction() as db:
                    audit(
                        db,
                        {"curio.request_id": uid()},
                        self.auth.clock(),
                        "workspace.open",
                        target=owner,
                        result="unavailable",
                    )
        self.worker = asyncio.create_task(self._maintain())
        return registered

    async def _maintain(self):
        while not self.stopping:
            self.wake.clear()
            wait = 30.0
            with suppress(sqlite3.Error):
                deadline = self.auth.db.execute(
                    "SELECT min(next_retry_at) FROM maintenance_jobs WHERE kind='provision'"
                ).fetchone()[0]
                if deadline is not None:
                    wait = max(0.1, min(wait, deadline - self.auth.clock()))
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), timeout=wait)
            if not self.stopping:
                with suppress(sqlite3.Error):
                    await self.scan()

    async def close(self):
        self.stopping = True
        self.wake.set()
        if self.worker:
            await self.worker
        if self.tasks:
            await asyncio.gather(*list(self.tasks.values()))
        await self.registry.close()

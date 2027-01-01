"""Bounded background passes and interactive single-flight catalog discovery."""

import asyncio
from collections import OrderedDict
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass

from db import Fault, uid
from personal_credentials import Vault, VaultError
from personal_credentials.models import HARNESSES

from .cache import Cache, discard
from .native import Refresh
from .policy import CatalogOwner, bind, settings, target


@dataclass(slots=True)
class CatalogJob:
    service: object
    who: CatalogOwner
    vault: Vault
    h: str
    revision: int | None = None
    force: bool = False

    def grant(self, match, *, profile, execute):
        return bind(
            self.service,
            self.vault,
            self.who,
            uid(),
            self.h,
            int(match.strip('"')),
            profile=profile,
            execute=execute,
        )


class RefreshQueue:
    def __init__(self, service):
        self.service = service
        self.auth = service.auth
        self.libraries = {}
        self.attached = {}
        self.checked = {}
        self.registry = None
        self.boot = set()
        self.boot_queueing = set()
        self.updates = asyncio.Lock()
        self.loading = {}
        self.workers = set()
        self.timer = None
        self.draining = {}
        self.wake: dict[str, asyncio.Event] = {}
        self.queue = {}
        self.pending = {}
        self.failed = {}

    def valid(self, owner, library):
        handle = self.attached.get(owner)
        return (
            self.libraries.get(owner) == library
            and (not handle or not handle.restoring and handle.library_id == library)
            and (
                not self.registry
                or not self.registry.stopping
                and owner not in self.registry.blocked
            )
        )

    def start(self, registered, registry):
        self.registry = registry
        self.libraries.update(registered)
        self.boot.update(registered)
        self.boot_queueing.update(registered)
        self.timer = asyncio.create_task(self._periodic(), context=Context())
        self._schedule(registered)

    async def _periodic(self):
        while not self.service.closed:
            await asyncio.sleep(6 * 60 * 60)
            if not self.service.closed:
                self._schedule(tuple(self.libraries), periodic=True)

    def _schedule(self, registered, *, periodic=False):
        owners = iter(registered)
        # Each worker retains at most one offline directory. The driver also
        # charges every inspection to the existing per-Harness fair pool.
        for _ in range(min(len(registered), max(1, self.auth.cfg.concurrency), 4)):
            task = asyncio.create_task(self._worker(owners, periodic), context=Context())
            self.workers.add(task)
            task.add_done_callback(self.workers.discard)

    def after_rejection(self, ticket, owner, h, cid, native):
        # Inspection needs an idle connection. Ticket._done releases the
        # reservation first. Never retain the prompt or replay the turn.
        def refresh(_):
            if not ticket.revoked and self.valid(owner, ticket.grant.library_id):
                with suppress(Fault, VaultError):
                    self.offer(owner, h, native=native, retry=cid)

        ticket.handle.add_done_callback(refresh, context=Context())

    def after_switch(self, h, admin):
        # Do not load every offline workspace into memory at once. Active sessions
        # can join discovery immediately through the existing capabilities event.
        async def check():
            async with self.updates:
                for owner in tuple(self.libraries):
                    if owner == admin or self.service.closed:
                        continue
                    loaded = False
                    try:
                        library = self.libraries[owner]
                        actor = CatalogOwner.current(self.service, owner, library)
                        if not any(self.connections(owner, h)):
                            continue
                        loaded = True
                        await self.load(owner, library)
                        actor.check(self.service)
                        self.offer(owner, h, native=True)
                        if owner in self.draining:
                            await asyncio.shield(self.draining[owner])
                    except (Fault, VaultError):
                        continue
                    finally:
                        if loaded:
                            await self.release(owner)

        task = asyncio.create_task(check(), context=Context())
        self.workers.add(task)
        task.add_done_callback(self.workers.discard)

    async def _worker(self, owners, periodic):
        for owner in owners:
            if self.service.closed:
                return
            if periodic and (owner in self.boot or owner in self.draining):
                continue
            try:
                library = self.libraries[owner]
                actor = CatalogOwner.current(self.service, owner, library)
                await self.load(owner, library)
                actor.check(self.service)
                for h in HARNESSES:
                    with suppress(Fault, VaultError):
                        self.offer(owner, h, native=True, periodic=periodic)
                if not periodic:
                    self.boot_queueing.discard(owner)
                if owner in self.draining:
                    await asyncio.shield(self.draining[owner])
            except Fault:
                # Disabled accounts and revoked workspaces are ineligible.
                continue
            except Exception:  # noqa: BLE001 - no failed account may stop the pass
                self.service.failure(
                    owner, uid(), "catalog", "catalog.start", "unavailable"
                )
            finally:
                if not periodic:
                    self.boot_queueing.discard(owner)
                    self.boot.discard(owner)
                await self.release(owner)

    async def attach(self, handle):
        self.attached[handle.owner] = handle
        self.libraries[handle.owner] = handle.library_id
        await self.load(handle.owner, handle.library_id)

    async def release(self, owner, *, detach=False):
        if detach:
            self.attached.pop(owner, None)
        if owner not in self.attached and owner not in self.boot:
            # The one active host projection lives outside the workspace LRU.
            # Keep its readiness and refusal states with that same projection.
            native = self.service.native
            if not self.service.closed and (
                native.owner == owner
                and native.mode.enabled
                or self.auth.db.execute(
                    "SELECT 1 FROM demo_models WHERE owner_id=? AND enabled LIMIT 1",
                    (owner,),
                ).fetchone()
            ):
                return
            index = self.service.directories.pop(owner, None)
            if index:
                await index.close()

    def reset(self, owner, library):
        self._clear(owner, None, None)
        self.libraries[owner] = library
        self.checked.pop(owner, None)
        index = self.service.directory(owner)
        index.cache = Cache(self.auth.store, owner, library)
        index.checked = self.checked.setdefault(owner, {})

    async def load(self, owner, library):
        index = self.service.directory(owner)
        if owner in self.loading:
            await asyncio.shield(self.loading[owner])
        elif not index.cache:

            async def read():
                index.cache = Cache(self.auth.store, owner, library)
                index.checked = self.checked.setdefault(owner, {})
                for h in HARNESSES:
                    with suppress(Fault, VaultError):
                        for item, fp, endpoint in self.connections(owner, h):
                            if not self.valid(owner, library):
                                return
                            with suppress(Fault):
                                await index.restore(h, item, fp, endpoint)

            task = asyncio.create_task(read(), context=Context())
            self.loading[owner] = task
            task.add_done_callback(lambda _: self.loading.pop(owner, None))
            await asyncio.shield(task)

    def connections(self, owner, h):
        program = self.service.programs.get(h)
        if not program or not settings(self.auth, h)[1]:
            return
        manifest = Vault(self.auth.store.root, owner).list(h)
        if not manifest.enabled:
            return
        for item in manifest.connections:
            if (
                item.enabled
                and not item.needs_reauth
                and self.service.driver.supports(h, program, item)
            ):
                with suppress(Fault):
                    yield item, program.fingerprint, target(self.auth, h, item)

    def offer(self, owner, h, *, native=False, retry=None, periodic=False):
        if self.service.closed or owner not in self.libraries:
            return
        actor = CatalogOwner.current(self.service, owner, self.libraries[owner])
        index = self.service.directory(owner)
        vault = Vault(self.auth.store.root, owner)
        for item, fp, endpoint in self.connections(owner, h):
            cid = item.connection_id
            if retry and cid != retry:
                continue
            if periodic and self.service.connection_busy(owner, h, cid):
                continue
            prior = index.prior(h, item, fp, endpoint)
            if (
                not periodic
                and retry != cid
                and prior
                and not prior.stale
                and index.states.get((h, cid), "ready") == "ready"
            ):
                continue
            if (
                not prior
                and not retry
                and item.models
                and not getattr(self.service.driver, "requires_agent", False)
                and all(
                    not m.program_fingerprint or m.program_fingerprint == fp
                    for m in item.models
                )
                and not native
            ):
                continue
            self._add(
                owner,
                h,
                cid,
                CatalogJob(self.service, actor, vault, h, item.revision),
                (fp, item.execution_revision, endpoint),
                retry == cid or periodic,
            )
        if (
            native
            and actor.role == "admin"
            and self.service.native.active(owner)
            and settings(self.auth, h)[1]
            and vault.list(h).enabled
            and self.service.programs.get(h)
            and (
                periodic
                or (h, None) not in index.states
                or retry is not None
                or any(
                    index.status(h, cid) == "refreshing"
                    for cid in self.service.native.catalogs.get(h, {})
                )
            )
        ):
            self._add(
                owner,
                h,
                None,
                CatalogJob(self.service, actor, vault, h, force=retry is not None),
                (
                    self.service.native.mode.revision,
                    self.service.programs.get(h).fingerprint,
                ),
                retry is not None or periodic,
            )

    def _add(self, owner, h, cid, work, version, priority):
        key = owner, h, cid
        index = self.service.directory(owner)
        if key in self.pending:
            if priority and key in self.queue.get(owner, {}):
                self.queue[owner].move_to_end(key, last=False)
            return
        failure = self.failed.get(key)
        if failure and failure[0] == version and not priority:
            index.state(
                h, cid, "stale" if (h, cid) in index.entries else "failed", failure[1]
            )
            return
        self.failed.pop(key, None)
        index.state(h, cid, "refreshing" if (h, cid) in index.entries else "loading")
        self.pending[key] = asyncio.get_running_loop().create_future()
        queue = self.queue.setdefault(owner, OrderedDict())
        queue[key] = work, version
        if priority:
            queue.move_to_end(key, last=False)
        if owner in self.wake:
            self.wake[owner].set()
        if owner not in self.draining:
            self.draining[owner] = asyncio.create_task(
                self._drain(owner), context=Context()
            )

    async def _run_one(self, owner, key, work, version):
        _, h, cid = key
        index = self.service.directory(owner)
        grant = None
        try:
            work.who.check(self.service)
            if cid is None:
                await self.service.native.refresh(
                    work, Refresh(force=work.force), None, None
                )
                index.state(h, None, "ready")
            else:
                # Bind only at the head of the queue. Queued entries never
                # retain credentials, full manifests or a browser session.
                grant = bind(
                    self.service,
                    work.vault,
                    work.who,
                    uid(),
                    h,
                    work.revision,
                    cid,
                    execute=True,
                )
                await self.service.inspect(grant, background=True)
            self.failed.pop(key, None)
        except Exception as exc:  # noqa: BLE001 - isolate the failing connection
            if (not grant or not grant.revoked) and self.valid(owner, work.who.library):
                code = (
                    exc.code
                    if isinstance(exc, (VaultError, Fault))
                    else "CATALOG_UNAVAILABLE"
                )
                if code in {"REVISION_CONFLICT", "PERMISSION_DENIED"}:
                    if index.status(h, cid) in ("loading", "refreshing"):
                        index.state(h, cid, "failed", code)
                    return
                self.failed[key] = version, code
                self.service.failure(owner, uid(), h, "catalog.check", code)
                if code == "LOGIN_REQUIRED" and cid:
                    index.clear(h, cid)
                    discard(self.auth.store.root, owner, h, cid)
                state = "stale" if (h, cid) in index.entries else "failed"
                index.state(h, cid, state, code)
        finally:
            self.pending.pop(key).set_result(None)

    async def _drain_batch(self, owner, queue):
        """One worker per Harness, including jobs arriving during backoff."""
        wake = self.wake[owner] = asyncio.Event()
        active = set()

        async def run(key):
            try:
                # Leave the job queued until this task actually starts. Revocation
                # or shutdown can then settle even a cancelled, unstarted job.
                if key in queue and not self.service.closed:
                    await self._run_one(owner, key, *queue.pop(key))
            finally:
                active.discard(key[1])
                wake.set()

        async with asyncio.TaskGroup() as group:
            while (queue or active) and not self.service.closed:
                wake.clear()
                for key in tuple(queue):
                    h = key[1]
                    if h not in active:
                        active.add(h)
                        group.create_task(run(key))
                if active:
                    await wake.wait()

    async def _drain(self, owner):
        queue = self.queue[owner]
        try:
            while queue and not self.service.closed:
                await self._drain_batch(owner, queue)
        finally:
            for key in queue:
                self.pending.pop(key).set_result(None)
            self.queue.pop(owner, None)
            self.draining.pop(owner, None)
            self.wake.pop(owner, None)

    async def join(self, owner, h, cid):
        key = owner, h, cid
        pending = self.pending.get(key)
        if pending:
            if key in self.queue[owner]:
                self.queue[owner].move_to_end(key, last=False)
            await asyncio.shield(pending)
            return True
        return False

    def invalidate(self, event):
        if not event.cancel_work or event.reason == "shutdown":
            return
        owners = (event.user_id,) if event.user_id else tuple(self.libraries)
        for owner in owners:
            if event.endpoint_id:
                vault = Vault(self.auth.store.root, owner)
                for h in HARNESSES:
                    with suppress(VaultError):
                        for item in vault.list(h).connections:
                            if item.endpoint_id == event.endpoint_id:
                                self._clear(owner, h, item.connection_id)
            else:
                self._clear(owner, event.harness_id, event.connection_id)

    def _clear(self, owner, h, cid):
        native = self.service.native
        if not cid and native.owner == owner:
            if h:
                native.key_index.pop(h, None)
                native.catalogs.pop(h, None)
                native.inspected.pop(h, None)
                native.listings.discard(h)
            else:
                native.key_index.clear()
                native.catalogs.clear()
                native.inspected.clear()
                native.listings.discard()
        index = self.service.directories.get(owner)
        if index:
            index.clear(h, cid)

        def matches(key):
            return (not h or key[0] == h) and (not cid or key[1] == cid)

        checked = self.checked.get(owner, {})
        for key in tuple(checked):
            if matches(key):
                checked.pop(key)
        for key in tuple(self.failed):
            if key[0] == owner and matches(key[1:]):
                self.failed.pop(key)
        queue = self.queue.get(owner, {})
        for key in tuple(queue):
            if matches(key[1:]):
                queue.pop(key)
                self.pending.pop(key).set_result(None)
        discard(self.auth.store.root, owner, h, cid)

    async def close(self):
        tasks = (*self.workers, *self.draining.values(), *self.loading.values())
        if self.timer:
            tasks += (self.timer,)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

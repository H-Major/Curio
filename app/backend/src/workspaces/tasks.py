"""One task owner and one fair admission pool per Harness, independent of devices."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections import Counter, OrderedDict, deque
from contextlib import asynccontextmanager
from contextvars import Context, ContextVar
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError

import db
from acp_proxy.history import Attempt
from acp_proxy.history import scope as position_scope
from db import Fault, require
from harness_plugins.preferences import approval_mode
from identity.common import Revocation, is_remote
from identity.security import RateLimit
from personal_credentials import Vault, VaultError
from personal_credentials.safe import directory, protected, read
from providers import FakeAgentProvider

if TYPE_CHECKING:
    from personal_connections.native import Native

logger = logging.getLogger(__name__)
current_ticket: ContextVar[Ticket | None] = ContextVar("job_grant", default=None)
STORAGE_FAILURE = (OSError, sqlite3.Error, SQLAlchemyError)


async def _terminal(db, fn, *args):
    """Only idempotent terminal writes may retry after a transient disk failure."""
    for delay in (0.05, 0.2, 0.8):
        try:
            return await db.call(fn, *args)
        except STORAGE_FAILURE:
            await asyncio.sleep(delay)
    return await db.call(fn, *args)


class FairPool:
    def __init__(self, capacity: int, per_user: int, total: int):
        self.capacity = capacity
        self.per_user = per_user
        self.total = total
        self.claims = Counter()
        self.active = Counter()
        self.pending = OrderedDict()
        self.last = None

    def reserve(self, owner):
        # Reserve before the DB accepts the request, including work that has
        # not yet run its first async step. Waiting never consumes a live slot.
        waiting = self.claims[owner] - self.active[owner]
        if (
            self.claims.total() >= self.capacity + self.total
            or waiting >= self.per_user + max(0, self.capacity - self.claims.total())
        ):
            raise RateLimit()
        self.claims[owner] += 1

    @staticmethod
    def _drop(counter, owner):
        counter[owner] -= 1
        if not counter[owner]:
            del counter[owner]

    def release(self, owner):
        self._drop(self.claims, owner)

    def _dispatch(self):
        while self.pending and self.active.total() < self.capacity:
            if len(self.pending) > 1 and next(iter(self.pending)) == self.last:
                self.pending.move_to_end(self.last)
            user, lane = self.pending.popitem(last=False)
            waiter = lane.popleft()
            if lane:
                self.pending[user] = lane
            if not waiter.done():
                self.active[user] += 1
                self.last = user
                waiter.set_result(True)

    @asynccontextmanager
    async def slot(self, owner):
        waiter = asyncio.get_running_loop().create_future()
        lane = self.pending.setdefault(owner, deque())
        lane.append(waiter)
        self._dispatch()
        try:
            await waiter
            yield
        finally:
            if waiter.done() and not waiter.cancelled():
                self._drop(self.active, owner)
            elif waiter in lane:
                lane.remove(waiter)
                if not lane:
                    self.pending.pop(owner, None)
            self._dispatch()


class ExecutionVault(Vault):
    """Only immutable profile records, local to one leased workspace.

    Every call checks the path and reads the current bytes. The cache removes
    repeated JSON/model validation only. No metadata timestamp, credential,
    authorization decision or derived permission is cached.
    """

    def __init__(self, instance, owner_id):
        super().__init__(instance, owner_id)
        self.views = {}
        self.native = None

    @protected
    def list(self, harness_id):
        directory(self.instance, private=False)
        directory(self.instance / "users", private=False)
        raw = read(self._manifest(harness_id))
        prior = self.views.get(harness_id)
        if prior and prior[0] == raw:
            return self.native.project(prior[1]) if self.native else prior[1]
        self.views.pop(harness_id, None)
        manifest = self._decode(harness_id, raw)
        if len(raw) <= 512 * 1024:
            self.views[harness_id] = raw, manifest
        return self.native.project(manifest) if self.native else manifest


class TaskAuthority:
    native: Native

    def __init__(self, auth):
        self.auth = auth
        self.workspaces = {}
        self.readers = {}
        self.pools = {}
        self.retiring = {}
        self.active = {}

    def attach(self, jobs, workspace):
        require(
            workspace.owner == jobs.db.owner_id and jobs not in self.workspaces,
            "PERMISSION_DENIED",
            403,
        )
        self.workspaces[jobs] = workspace
        jobs.authority = self
        for h in jobs.providers:
            self.pool(h)

    def detach(self, jobs):
        require(not self.busy(jobs), "WORKSPACE_BUSY")
        self.workspaces.pop(jobs, None)
        self.readers.pop(jobs, None)

    def pool(self, h):
        if h not in self.pools:
            cfg = self.auth.cfg
            self.pools[h] = FairPool(
                cfg.harness_concurrency.get(h, cfg.concurrency),
                cfg.queue_user_waiting,
                cfg.queue_total_waiting,
            )
        return self.pools[h]

    def vault(self, jobs):
        return Vault(self.auth.store.root, self.workspaces[jobs].owner)

    def execution_vault(self, jobs):
        owner = self.workspaces[jobs].owner
        if jobs not in self.readers:
            self.readers[jobs] = ExecutionVault(self.auth.store.root, owner)
            self.readers[jobs].native = getattr(self, "native", None)
        require(self.readers[jobs].owner_id == owner, "PERMISSION_DENIED", 403)
        return self.readers[jobs]

    def enabled(self, jobs, h):
        return self._version(jobs, h) is not None

    def _version(self, jobs, h):
        adapter = jobs.providers.get(h)
        if h == "fake":
            if self.auth.cfg.provider != "fake" or not isinstance(
                adapter, FakeAgentProvider
            ):
                return None
        else:
            from .provider import Provider

            if not isinstance(adapter, Provider) or not adapter.enabled():
                return None
        policy = self.auth.db.execute(
            "SELECT revision FROM harness_policy WHERE harness_id=? AND enabled", (h,)
        ).fetchone()
        try:
            if policy and jobs in self.workspaces:
                demo = getattr(jobs, "demo", None)
                manifest = (
                    demo.manifest(h) if demo else self.execution_vault(jobs).list(h)
                )
                if manifest and manifest.enabled:
                    return policy[0], manifest
        except VaultError:
            pass
        return None

    def connection_busy(self, owner, harness_id, connection_id):
        target = Revocation(
            "connection", owner, harness_id=harness_id, connection_id=connection_id
        )
        return any(t.matches(target) for t in self.active.values())

    def busy(self, jobs):
        return bool(
            jobs.jobs
            or jobs.title_tasks
            or jobs.preparing
            or jobs.retiring
            or jobs.followups.busy
            or jobs in self.retiring.values()
            or any(t.jobs is jobs for t in self.active.values())
        )

    async def drain(self, jobs=None):
        while True:
            pending = [
                t for t, owner in self.retiring.items() if jobs is None or owner is jobs
            ]
            pending.extend(
                ticket.handle
                for ticket in self.active.values()
                if ticket.revoked
                and ticket.handle
                and (jobs is None or ticket.jobs is jobs)
            )
            if not pending:
                return
            await asyncio.gather(*pending, return_exceptions=True)
            await asyncio.sleep(0)

    def revoke(self, event: Revocation):
        if not event.cancel_work:
            return
        from .meters import Meters

        for ticket in list(self.active.values()):
            if ticket.matches(event):
                ticket.revoke()
        for jobs, workspace in self.workspaces.items():
            jobs.followups.revoke(event)
            if event.user_id and event.user_id != workspace.owner:
                continue
            if (
                event.user_id == workspace.owner
                and not event.harness_id
                and not event.endpoint_id
                and not event.connection_id
                and getattr(jobs, "development", None)
            ):
                jobs.development.revoke()
            if history := getattr(jobs, "history", None):
                history.volatile.clear()
            for pool in jobs.pools.values():
                meters = getattr(pool.provider, "meters", None)
                if isinstance(meters, Meters):
                    meters.clear(event)
                for branch, sid in list(pool.live.items()):
                    scope = pool.scopes.get(branch)
                    if scope:
                        _, target = scope
                        if not target.matches(event):
                            continue
                    self.drop_session(jobs, pool, branch, sid)

    def drop_session(self, jobs, pool, b, sid):
        # Detach synchronously. Delayed release must never close the next session.
        pool.live.pop(b, None)
        pool.scopes.pop(b, None)
        pool.auth_sigs.pop(b, None)
        pool.context.pop(b, None)
        pool.selected.pop(b, None)
        jobs.broker.revoke_session_token(pool.session_tokens.pop(b, None))
        workspace = self.workspaces[jobs]
        library = workspace.library_id

        def check():
            require(
                self.workspaces.get(jobs) is workspace
                and workspace.library_id == library
                and not workspace.restoring,
                "LIBRARY_CHANGED",
            )

        async def retire():
            try:
                await _terminal(
                    jobs.db,
                    lambda d: d.execute(
                        "update sessions set state='stale' where branch_id=? and provider_session_id=? and state='active'",
                        b,
                        sid,
                    ),
                )
            finally:
                async with asyncio.timeout(10):
                    await pool.provider.release(sid)

        self.retire(jobs, retire(), check)

    def target(
        self, jobs, h, model, role, *, search=False, frozen=None, development=None
    ):
        if development:
            from development.provider import is_native, native_target

            require(
                role == "answer" and not getattr(jobs, "demo", None),
                "PERMISSION_DENIED",
                403,
            )
            if is_native(model):
                return native_target(jobs.providers[h], model, development)
            regular = self.target(jobs, h, model, role, search=search, frozen=frozen)
            return replace(regular, development=development, read=True, vision=True)
        current = self._version(jobs, h)
        if not current:
            raise Fault("HARNESS_UNAVAILABLE", 503)
        revision, state = current
        version = revision, state.activation_revision
        if h == "fake":
            demo = getattr(jobs, "demo", None)
            return Target(
                role,
                h,
                model,
                *version,
                demo_versions=demo.versions(h, model) if demo else None,
            )
        return jobs.providers[h].freeze(
            role, model, version, search, state=state, frozen=frozen
        )

    def grant(self, jobs, d):
        workspace = self.workspaces[jobs]
        who = db.current_principal.get()
        if who is None or who.user_id != workspace.owner or not self.auth.live(who):
            raise Fault("SESSION_INVALID", 401)
        library = d.value("select library_id from catalog_state")
        require(
            library == workspace.library_id and not workspace.restoring,
            "LIBRARY_CHANGED",
        )
        return Grant(
            who.user_id,
            library,
            who.role,
            who.site.entry,
            who.task_epoch,
            who.access_epoch,
        )

    def claim(self, jobs, d, key, *, origin=None, permit=None, incoming=None):
        grant = incoming or (self.grant(jobs, d) if permit is None else permit.grant)
        who = db.current_principal.get()
        req = d.one("SELECT id,execution_json FROM requests WHERE key=?", key)
        data = json.loads(req["execution_json"])

        def freeze(h, model, purpose, *, search=False):
            dev = data.get("development") if purpose == "answer" else None
            require(not dev or grant.role == "admin", "PERMISSION_DENIED", 403)
            frozen = self.target(
                jobs,
                h,
                model,
                purpose,
                search=search,
                development=json.dumps(dev) if dev else None,
            )
            if permit and purpose != "answer":
                require(frozen in permit.auxiliary, "MODEL_UNAVAILABLE", 503)
            return frozen

        targets = [
            freeze(
                data["harness_id"],
                data["combo"][0],
                "answer",
                search=bool(data["combo"][2]),
            )
        ]
        summary_error = None
        if summary := data.get("summary"):
            try:
                targets.append(
                    freeze(summary["harness_id"], summary["model"], "summary")
                )
            except Fault as exc:
                # A verified native prefix may already include an early summary.
                # Never call the fallback service without a frozen target.
                unavailable = exc.code in {"HARNESS_UNAVAILABLE", "MODEL_UNAVAILABLE"}
                if not (
                    origin
                    and jobs.history
                    and jobs.history.lookup(
                        position_scope(grant, targets[0]),
                        *origin,
                        persistent=bool(targets[0].development),
                    )[0]
                ):
                    if unavailable:
                        raise Fault("SUMMARY_UNAVAILABLE", 503) from None
                    raise
                summary_error = "SUMMARY_UNAVAILABLE" if unavailable else exc.code
        if permit:
            require(targets[0] == permit.target, "PERMISSION_DENIED", 403)
        ticket = Ticket(self, jobs, grant, req["id"], tuple(targets))
        ticket.summary_error = summary_error
        try:
            if title := data.get("title"):
                try:
                    target = freeze(title["harness_id"], title["model"], "title")
                    ticket.title = Ticket(self, jobs, grant, req["id"], (target,))
                    targets.append(target)
                except Fault:
                    # Naming is optional; keep the durable fallback label.
                    data["title"] = None
            if permit:
                ticket.initiator = permit.initiator
                ticket.check()
            if grant.role == "demo":
                data.pop("connection_id", None)
                snapshots = [
                    {
                        "harness_id": x.harness_id,
                        "model": x.model,
                        "purpose": x.purpose,
                        "demo_versions": x.demo_versions,
                    }
                    for x in targets
                ]
            else:
                snapshots = [asdict(x) for x in targets]
            if incoming:
                require(incoming.role == "admin", "PERMISSION_DENIED", 403)
                ticket.check()
            ticket.approval_mode = (
                permit.approval if permit else approval_mode(d, incoming or who)
            )
            if grant.role == "admin" and targets[0].harness_id != "fake":
                ticket.approval_mode = "auto"
                if ticket.title:
                    ticket.title.approval_mode = "auto"
            data.update(
                asdict(grant), targets=snapshots, approval_mode=ticket.approval_mode
            )
            ticket.snapshot = json.dumps(data)
            d.update("requests", req["id"], execution_json=ticket.snapshot)
            from timeline.runtime import admit

            admit(d, ticket, d.get("requests", req["id"])["result_id"])
            return ticket
        except BaseException:
            ticket.close()
            raise

    def retire(self, jobs, cleanup, check):
        context = Context()
        context.run(db.task_check.set, check)
        task = asyncio.create_task(cleanup, context=context)
        self.retiring[task] = jobs

        def finished(done):
            self.retiring.pop(done, None)
            if not done.cancelled() and done.exception() is not None:
                # Never log provider text, database paths or a query traceback.
                logger.error("Restricted job cleanup failed")

        task.add_done_callback(finished, context=Context())


@dataclass(frozen=True, slots=True)
class Grant:
    user_id: str
    library_id: str
    role: str
    entry: str
    task_epoch: int
    access_epoch: int


@dataclass(frozen=True, slots=True)
class Target:
    purpose: str
    harness_id: str
    model: str
    program_revision: int
    personal_revision: int
    connection_id: str | None = None
    identity_version: int | None = None
    endpoint_id: str | None = None
    endpoint_revision: int | None = None
    connection_revision: int | None = None
    program_fingerprint: str | None = None
    search: bool = False
    read: bool = False
    vision: bool = False
    agent: str | None = None
    policy_version: int = 1
    execution: bool = False
    delegation: bool = False

    development: str | None = None
    demo_versions: tuple[int, int] | None = None

    def matches(self, event):
        return (
            (not event.demo_grant or self.model == event.demo_grant)
            and (not event.harness_id or self.harness_id == event.harness_id)
            and (not event.endpoint_id or self.endpoint_id == event.endpoint_id)
            and (not event.connection_id or self.connection_id == event.connection_id)
        )


class RunCheckpoint:
    """Share only a durable sequence number with per-device senders."""

    def __init__(self):
        self.seq = -1
        self.closed = False
        self.changed = asyncio.Event()

    def confirm(self, seq: int):
        if not self.closed and seq > self.seq:
            self.seq = seq
            self.changed.set()

    def close(self):
        self.closed = True
        self.changed.set()

    async def saved(self, seq: int) -> bool:
        # One event loop. A sender going away must not cancel the wait
        # for another device or trigger a write of its own.
        while self.seq < seq and not self.closed:
            self.changed.clear()
            await self.changed.wait()
        return self.seq >= seq


class Ticket:
    """An accepted job has no device cookie, session ID or request credentials."""

    def __init__(self, authority, jobs, grant, request_id, targets, *, ephemeral=False):
        # A one-shot configuration query has normal answer capabilities but
        # no conversation row, draft or output to persist on revocation.
        self.ephemeral = ephemeral
        self.side_chat: str | None = None
        self.approval_mode: str | None = None
        self.authority = authority
        self.jobs = jobs
        self.grant = grant
        self.request_id = request_id
        actor = db.current_principal.get()
        self.initiator = actor.session_id if actor and grant.role == "demo" else None
        self.targets = targets
        self.snapshot: str | None = None
        self.run = None
        self.checkpoint = RunCheckpoint()
        self.native = Attempt()
        self.summary_error: str | None = None
        self.handle = None
        self.title: Ticket | None = None
        self.output = (
            jobs.broker.capacity.output(jobs.cfg)
            if not ephemeral and targets[0].purpose == "answer"
            else None
        )
        self.revoked = False
        self.closed = False
        self.reserved = set()
        self.renewals: dict[tuple[str, str], asyncio.Future[None]] = {}
        try:
            for target in targets:
                if not target.connection_id:
                    continue
                h = target.harness_id
                owner = (
                    jobs.demo.vault.owner_id if grant.role == "demo" else grant.user_id
                )
                pending = jobs.providers[h].gateway.connections.admission(
                    (owner, h, target.connection_id)
                )
                if pending is not None:
                    self.renewals[h, target.model] = pending
            for h in dict.fromkeys(t.harness_id for t in targets):
                authority.pool(h).reserve(grant.user_id)
                self.reserved.add(h)
        except BaseException:
            self.close()
            raise
        authority.active[id(self)] = self

    def side_active(self):
        run = self.jobs.side_runs.get(self.side_chat) if self.side_chat else None
        return run is not None and run.ticket is self and not run.stopping

    def matches(self, event):
        return (
            not event.user_id
            or self.grant.user_id == event.user_id
            or (
                self.grant.role == "demo"
                and event.connection_id
                and self.jobs.demo.uses(event.user_id)
            )
        ) and any(t.matches(event) for t in self.targets)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.checkpoint.close()
        if self.output:
            self.output.close()
        self.authority.active.pop(id(self), None)
        if self.title and not self.title.handle:
            self.title.close()
        for h in self.reserved:
            self.authority.pool(h).release(self.grant.user_id)
        if self.reserved:
            self.reserved.clear()
            for jobs in self.authority.workspaces:
                jobs.followups.capacity_available()

    def scope(self):
        workspace = self.authority.workspaces.get(self.jobs)
        require(
            workspace is not None
            and workspace.owner == self.grant.user_id
            and workspace.library_id == self.grant.library_id
            and not workspace.restoring,
            "LIBRARY_CHANGED",
        )

    def check(self):
        try:
            self._check()
        except (Fault, VaultError, sqlite3.Error):
            self.revoke()
            raise

    def _check(self):
        require(not self.revoked and not self.closed, "PERMISSION_DENIED", 403)
        self.scope()
        who = self.grant
        row = self.authority.auth.db.execute(
            """SELECT state, CASE WHEN is_demo THEN 'demo' ELSE role END AS role, task_epoch,
                      demo_enabled, demo_epoch
               FROM users CROSS JOIN system_policy WHERE users.id=? AND system_policy.id=1""",
            (who.user_id,),
        ).fetchone()
        require(
            row
            and row["state"] == "active"
            and row["role"] == who.role
            and row["task_epoch"] == who.task_epoch
            and (
                who.role == "admin"
                or who.role == "demo"
                and row["demo_enabled"]
                and row["demo_epoch"] == who.access_epoch
            ),
            "PERMISSION_DENIED",
            403,
        )
        for target in self.targets:
            current = self.authority.target(
                self.jobs,
                target.harness_id,
                target.model,
                target.purpose,
                search=target.search,
                frozen=target,
                development=target.development,
            )
            require(current == target, "PERMISSION_DENIED", 403)

    def valid(self):
        try:
            self.check()
        except (Fault, VaultError, sqlite3.Error):
            return False
        return True

    def start(self, coro):
        context = Context()
        context.run(db.remote_request.set, is_remote(self.grant.entry))
        context.run(db.task_check.set, self.check)
        context.run(current_ticket.set, self)
        self.handle = asyncio.create_task(coro, context=context)
        self.handle.add_done_callback(self._done, context=Context())
        return self.handle

    def _done(self, task):
        # A child hands off its reservation to its answer before returning.
        if task is self.handle:
            # A cancelled open or a failed preparation rollback can leave an
            # accepted draft locked even though no answer has been scheduled.
            aborted = self.run is None and (task.cancelled() or task.exception())
            if (
                not self.revoked
                and not self.jobs.stopping
                and (aborted or self.run in self.jobs.runs)
            ):
                self.revoke()
            self.close()
        if not task.cancelled() and task.exception() is not None and not self.revoked:
            logger.error("Background job terminated without a clean result")

    def ready(self, r):
        self.run = r["id"]
        self.targets = self.targets[:1]
        for h in self.reserved - {r["harness_id"]}:
            self.authority.pool(h).release(self.grant.user_id)
            self.reserved.remove(h)

    @asynccontextmanager
    async def slot(self, h):
        require(h in self.reserved, "PERMISSION_DENIED", 403)
        # A startup check may be exchanging a single-use OAuth grant. Never
        # hold its execution slot while waiting or cancel the shared refresh.
        for target in self.targets:
            model = target.model
            if target.harness_id == h and (pending := self.renewals.get((h, model))):
                await asyncio.shield(pending)
                self.check()
                provider = self.jobs.providers[h]
                require(
                    provider.catalog_usable(provider.bind(model)),
                    "CATALOG_UNAVAILABLE",
                    409,
                )
                del self.renewals[h, model]
        async with self.authority.pool(h).slot(self.grant.user_id):
            self.check()
            yield

    def revoke(self):
        if self.revoked or self.closed:
            return
        self.revoked = True
        self.checkpoint.close()
        if self.handle and not self.handle.done():
            self.handle.cancel()
        if not self.handle:
            self.close()
            return
        for execution in tuple(getattr(self.jobs, "auxiliaries", {}).values()):
            if execution.ticket is self:
                from timeline.store import recover

                self.authority.retire(
                    self.jobs,
                    _terminal(self.jobs.db, recover, None, execution.id),
                    self.scope,
                )
        if self.ephemeral or self.side_chat or self.targets[0].purpose == "title":
            return
        if self.title and not self.title.handle:
            self.title.revoke()
        jobs = self.jobs
        seq = 0
        if self.run:
            jobs.broker.revoke_run(self.run)
            row = jobs.runs.pop(self.run, None)
            if row:
                seq = row["seq"]
                pool = jobs.pools[row["harness_id"]]
                branch = row["branch_id"]
                if sid := pool.live.get(branch):
                    self.authority.drop_session(jobs, pool, branch, sid)
            jobs.jobs.pop(self.run, None)
            pending = jobs.pending.pop(self.run, None)
            if pending and not pending[1].done():
                pending[1].set_result(False)
        else:
            jobs.preparing.pop(self.request_id, None)
            jobs.prepare_owners.pop(self.request_id, None)
            jobs.prepare_models.pop(self.request_id, None)
            jobs.progress.pop(self.request_id, None)
        self.authority.retire(jobs, self._cleanup(seq), self.scope)

    async def _cleanup(self, seq):
        import commands

        stopped = await _terminal(
            self.jobs.db,
            commands.revoke_job,
            self.request_id,
            self.snapshot,
            self.grant.library_id,
            seq,
        )
        # Only the scoped cleanup may report a committed cancellation. Do not
        # emit anything from the revoked job or when no subscription remains.
        if stopped and any(
            stopped["branch_id"] in ids for ids in self.jobs.listeners.values()
        ):
            self.scope()
            self.jobs.emit(
                {
                    "type": "run.status",
                    "run_id": stopped["id"],
                    "branch_id": stopped["branch_id"],
                    "seq": stopped["seq"],
                    "status": "cancelled",
                    "visible_status": "cancelled",
                }
            )

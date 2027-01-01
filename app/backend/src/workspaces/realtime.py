"""Authenticated, per-device WebSocket delivery on the single ASGI event loop."""

from __future__ import annotations

import asyncio
import hmac
import json
import sqlite3
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass
from typing import Any

from anyio import CancelScope
from starlette.websockets import WebSocket, WebSocketDisconnect

import contracts as c
from db import Fault, require, uid
from identity.common import Principal, Revocation, is_remote
from identity.core import Identity, authenticated
from identity.security import RateLimit

from .registry import Workspace
from .tasks import RunCheckpoint, Target, current_ticket

HANDSHAKE_SECONDS = 5
EXPIRY_CHECK = 30
MAX_CONNECTIONS = 8
MAX_BRANCHES = 64
FRAME_BYTES = 16 * 1024
QUEUE_ITEMS = 512
QUEUE_BYTES = 4 * 1024**2
_POLICY = {"access", "disable", "delete", "domain", "network"}
_CAPABILITIES = {"harness", "endpoint", "connection"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _visible(d, library, branches):
    require(
        d.value("select library_id from catalog_state") == library, "LIBRARY_CHANGED"
    )
    return {
        bid
        for bid in branches
        if d.value(
            """SELECT 1 FROM branches b JOIN trees t ON b.tree_id=t.id
            JOIN projects p ON t.project_id=p.id
            WHERE b.id=? AND p.state='active' AND t.state='active'""",
            bid,
        )
    }


@dataclass(frozen=True, slots=True)
class _Packet:
    text: str
    size: int
    branch: str | None
    generation: int
    acknowledgement: dict[str, int] | None
    targets: tuple[Target, ...]
    cancellation: bool
    fragment: tuple[RunCheckpoint, int] | None

    def keep(self, change: Revocation | None) -> bool:
        return bool(
            change
            and (
                not self.branch
                or self.cancellation
                or (self.targets and not any(t.matches(change) for t in self.targets))
            )
        )


class _Device:
    def __init__(
        self, auth: Identity, ws: WebSocket, who: Principal, runtime: _Runtime
    ):
        self.auth = auth
        self.ws = ws
        self.who = who
        self.runtime = runtime
        self.library = runtime.workspace.library_id
        self.done = asyncio.get_running_loop().create_future()
        self.ready = False
        self.question_queue = False
        self.activity = False
        self.queue: asyncio.Queue[_Packet | None] = asyncio.Queue(QUEUE_ITEMS)
        self.waiting: _Packet | None = None
        self.used = 0
        self.ids: set[str] = set()
        self.viewing: set[str] = set()
        self.generation: dict[str, int] = {}
        self.serial = 0
        self.connection_id = uid()

    def discard(self, change: Revocation | None = None):
        # A program change must not discard another program's stream, an
        # acknowledgement or a catalog invalidation. Fail closed on unknown
        # branch-event provenance. Never keep the task or its cookie alive.
        if self.waiting and not self.waiting.keep(change):
            self.used -= self.waiting.size
            self.waiting = None
        for _ in range(self.queue.qsize()):
            packet = self.queue.get_nowait()
            if not packet:
                continue
            if packet.keep(change):
                self.queue.put_nowait(packet)
            else:
                self.used -= packet.size

    def stop(self, code: int):
        if self.done.done():
            return
        self.done.set_result(code)
        self.discard()
        if self.ready:
            self.ready = False
            jobs = self.runtime.jobs
            jobs.listeners.pop(self.queue, None)
            if self.runtime.remote_sockets is not None:
                self.runtime.remote_sockets.pop(self.queue, None)
            self.ids.clear()
            self.viewing.clear()
            self.generation.clear()

    def check(self) -> float:
        """No await between this check and enqueue or entry into ASGI send."""
        if self.done.done():
            return 0
        who = self.who
        workspace = self.runtime.workspace
        if workspace.restoring or workspace.library_id != self.library:
            self.stop(4409)
            return 0
        try:
            if who.site.entry == "remote":
                until = self.auth.remote_until(who)
                if until <= self.auth.clock() or workspace.owner != who.user_id:
                    self.stop(4403)
                    return 0
                return until
            row = self.auth.by_id(who.session_id)
            if not self.auth.same_entry(self.ws.scope):
                self.stop(4403)
                return 0
            if (
                row is None
                or not self.auth.valid(row, who.site)
                or authenticated(row, who.site) != who
                or workspace.owner != who.user_id
            ):
                self.stop(4403 if row and row["revoke_reason"] in _POLICY else 4401)
                return 0
            return min(
                row["access_expires_at"],
                row["idle_expires_at"],
                row["absolute_expires_at"],
            )
        except (sqlite3.Error, KeyError, Fault):
            self.stop(4403)
            return 0

    async def expiration(self):
        # A refresh rotates digests but preserves the same device ID. Use the
        # newest expiry when waking without extending the idle timer ourselves.
        while until := self.check():
            await asyncio.sleep(min(EXPIRY_CHECK, max(0, until - self.auth.clock())))

    def enqueue(self, event: dict, *, acknowledgement=False):
        if not self.ready or not self.check():
            return
        if not self.question_queue:
            if event.get("type") == "queue.changed":
                return
            if event.get("type") == "run.guidance":
                active = self.runtime.jobs.runs.get(event["run_id"])
                if not active:
                    return
                event = {
                    "type": "run.status",
                    "branch_id": event["branch_id"],
                    "run_id": active["id"],
                    "seq": event["seq"],
                    "status": active["status"],
                    "visible_status": active["status"],
                }
        branch = (
            None if event.get("type") == "branch.unread" else event.get("branch_id")
        )
        timeline_event = event.get("type") in ("timeline.batch", "timeline.invalidate")
        if timeline_event:
            branch = event.get("head", {}).get("branch_id", branch)
            if not branch or self.who.role != "admin":
                return
        if branch is not None and branch not in self.ids:
            return
        if event.get("library_id", self.library) != self.library:
            return
        ticket = current_ticket.get() if branch else None
        fragment = None
        if self.who.role == "demo" and event.get("type") in (
            "run.status",
            "approval.requested",
        ):
            flag = "can_cancel" if event["type"] == "run.status" else "can_approve"
            event = {
                **event,
                flag: self.runtime.jobs.demo_control(self.who, event["run_id"]),
            }
        if event.get("type") in ("run.delta", "run.replace"):
            active = self.runtime.jobs.tickets.get(event.get("run_id"))
            if active is not None:
                if ticket is not None and ticket is not active:
                    return
                ticket = active
                if type(event.get("seq")) is not int:
                    self.stop(1012)
                    return
                fragment = (ticket.checkpoint, event["seq"])
        if ticket and (
            ticket.jobs is not self.runtime.jobs
            or ticket.grant.library_id != self.library
            or ticket.grant.user_id != self.who.user_id
            or ticket.revoked
        ):
            return
        try:
            if (
                is_remote(self.who.site.entry)
                and "quota" in event
                and self.runtime.remote_usage
            ):
                event = self.runtime.remote_usage(event)
            from timeline.contracts import frames

            body = (
                (frames if timeline_event else c.server_events)
                .validate_python(event)
                .model_dump_json(exclude_unset=True)
            )
        except (TypeError, ValueError):
            # Never send unvalidated task data or leak validation details.
            self.stop(1012)
            return
        size = len(body.encode())
        if (
            self.queue.qsize() + int(self.waiting is not None) >= self.queue.maxsize
            or size > FRAME_BYTES
            or self.used + size > QUEUE_BYTES
        ):
            self.stop(1013)
            return
        ack = (
            {bid: self.generation[bid] for bid in self.ids} if acknowledgement else None
        )
        self.queue.put_nowait(
            _Packet(
                body,
                size,
                branch,
                self.generation.get(branch, 0) if branch else 0,
                ack,
                tuple(ticket.targets) if ticket else (),
                # Repeated policy changes may discard queued generation data,
                # never a content-free terminal notice from committed cleanup.
                not ticket
                and event.get("type") == "run.status"
                and event.get("status") == event.get("visible_status") == "cancelled"
                and event.keys() - {"can_cancel"}
                == {"type", "branch_id", "run_id", "seq", "status", "visible_status"},
                fragment,
            )
        )
        self.used += size

    async def sender(self):
        while packet := await self.queue.get():
            if packet.fragment:
                # Wait on the existing batched writer, never inside a DB or
                # authorization lock. The packet still counts toward both
                # queue limits and can be discarded by a scope revocation.
                self.waiting = packet
                checkpoint, seq = packet.fragment
                saved = await checkpoint.saved(seq)
                if self.waiting is None:
                    continue
                self.waiting = None
                if not saved:
                    self.used -= packet.size
                    continue
            self.used -= packet.size
            if not self.check():
                return
            branch = packet.branch
            # Scheduler.isolate removes branches from this same set on
            # archive/deletion. A later resubscribe must not revive old frames.
            if branch is not None and (
                branch not in self.ids
                or self.generation.get(branch) != packet.generation
            ):
                continue
            text = packet.text
            if packet.acknowledgement is not None:
                visible = sorted(
                    bid
                    for bid, serial in packet.acknowledgement.items()
                    if bid in self.ids and self.generation.get(bid) == serial
                )
                text = c.WsSubscribedEvent(
                    type="subscribed", branch_ids=visible
                ).model_dump_json(exclude_none=True)
            await self.ws.send_text(text)
        self.stop(1012)

    async def receive(self):
        msg = await self.ws.receive()
        if msg["type"] == "websocket.disconnect":
            raise WebSocketDisconnect
        text = msg.get("text")
        if not isinstance(text, str):
            raise TypeError
        if len(text.encode()) > FRAME_BYTES:
            self.stop(1013)
            return None
        return json.loads(text, object_pairs_hook=_unique)

    async def authenticate(self):
        who = self.who
        if who.site.entry == "remote":
            # The authenticated private pipe transferred the grant and target library.
            library = self.ws.scope["curio.remote_library"]
            self.activity = True
        else:
            async with asyncio.timeout(HANDSHAKE_SECONDS):
                frame = c.WsAuthMessage.model_validate(await self.receive())
            if frame.session_id != who.session_id or not hmac.compare_digest(
                frame.csrf_token.encode(),
                self.auth.device_csrf(who.site, who.session_id).encode(),
            ):
                self.stop(4403)
                return
            library = frame.library_id
            self.activity = frame.machine_activity == 1
        if not self.check():
            return
        if library != self.library:
            self.stop(4409)
            return
        self.ready = True
        self.runtime.jobs.listeners[self.queue] = self.ids
        if is_remote(who.site.entry) and self.runtime.remote_sockets is not None:
            self.runtime.remote_sockets[self.queue] = who.site.host
        await self.ws.send_text(c.WsAuthOk(library_id=self.library).model_dump_json())
        if self.activity:
            self.enqueue(await activity_snapshot(self.runtime))
        if (
            self.auth.updater
            and self.auth.updater.enabled
            and who.role == "admin"
            and who.site.entry == "local"
        ):
            self.enqueue({"type": "client_update.capability_changed"})

    async def receiver(self):
        while True:
            raw = await self.receive()
            if not self.check():
                return
            self.auth.limits.request(self.connection_id, "ws")
            if isinstance(raw, dict) and raw.get("type") == "service.restart_ack":
                if self.auth.updater:
                    self.auth.updater.ack(self, raw)
                continue
            msg = c.client_events.validate_python(raw)
            if len(msg.branch_ids) > MAX_BRANCHES:
                self.stop(1013)
                return
            requested = set(msg.branch_ids)
            if msg.type == "branch.viewing":
                self.viewing = requested
                continue
            if msg.type == "unsubscribe":
                self.viewing.difference_update(requested)
                self.ids.difference_update(requested)
                for bid in requested:
                    self.generation.pop(bid, None)
                continue
            self.question_queue = self.question_queue or msg.question_queue == 1
            db = self.runtime.workspace.db
            async with db.lock:
                visible = await db.transact(
                    _visible, self.library, requested, write=False
                )
                if not self.check():
                    return
                if len(self.ids | visible) > MAX_BRANCHES:
                    self.stop(1013)
                    return
                self.serial += 1
                self.generation = {bid: self.generation[bid] for bid in self.ids}
                self.generation.update({bid: self.serial for bid in visible - self.ids})
                self.ids.update(visible)
                self.enqueue(
                    {"type": "subscribed", "branch_ids": sorted(self.ids)},
                    acknowledgement=True,
                )

    async def serve(self):
        tasks = [
            asyncio.create_task(self.authenticate()),
            asyncio.create_task(self.expiration()),
        ]
        try:
            await asyncio.wait([*tasks, self.done], return_when=asyncio.FIRST_COMPLETED)
            if not self.done.done():
                tasks[0].result()
                tasks.extend(
                    asyncio.create_task(fn()) for fn in (self.receiver, self.sender)
                )
                completed, _ = await asyncio.wait(
                    [*tasks[1:], self.done], return_when=asyncio.FIRST_COMPLETED
                )
                for result in completed:
                    result.result()
        except WebSocketDisconnect:
            self.stop(1000)
        except RateLimit:
            self.stop(1013)
        except Fault as exc:
            self.stop(4409 if exc.code == "LIBRARY_CHANGED" else 4403)
        except (ValueError, TypeError, TimeoutError, RecursionError):
            self.stop(4403)
        except (RuntimeError, OSError):
            self.stop(1012)
        finally:
            self.stop(1012)
            for task in tasks:
                task.cancel()
            # A transport disconnect can also cancel the enclosing ASGI
            # scope. Don't inject another cancellation into child finalizers
            # or propagate a child's cancellation as the transport's own.
            with CancelScope(shield=True):
                await asyncio.gather(*tasks, return_exceptions=True)
            with suppress(RuntimeError, OSError, WebSocketDisconnect):
                await self.ws.close(self.done.result())


@dataclass(slots=True)
class _Runtime:
    workspace: Workspace
    jobs: Any
    remote_usage: Any
    remote_sockets: dict | None
    activity: dict | None = None
    updating: asyncio.Task | None = None
    dirty: bool = False


def _running_projects(d, branches):
    return d.rows(
        """select b.id,t.project_id from branches b join trees t on t.id=b.tree_id
        where b.id in (select value from json_each(?))""",
        json.dumps(branches),
    )


def _unread(d):
    return d.one(
        """select max(b.unread_kind='danger') failed, max(b.unread_kind='completed') completed
        from branches b join trees t on t.id=b.tree_id join projects p on p.id=t.project_id
        where b.unread_kind is not null and t.state='active' and p.state='active'"""
    )


async def activity_snapshot(runtime: _Runtime):
    library = runtime.workspace.library_id
    unread = await runtime.workspace.db.read(_unread)
    active = {
        r["branch_id"]: rid in runtime.jobs.pending
        for rid, r in runtime.jobs.runs.items()
        if r["status"] in ("queued", "running", "cancelling")
    }
    running = {}
    if active:
        for row in await runtime.workspace.db.read(_running_projects, list(active)):
            bid = row["id"]
            running[bid] = {
                "project_id": row["project_id"],
                "pending_approval": active[bid],
            }
    require(library == runtime.workspace.library_id, "LIBRARY_CHANGED")
    flags = {
        "library_id": library,
        "running": running,
        "pending_approval": bool(runtime.jobs.pending),
        "generating": any(
            r["status"] in ("queued", "running", "cancelling")
            for r in runtime.jobs.runs.values()
        ),
        "unread_failed": bool(unread["failed"]),
        "unread_completed": bool(unread["completed"]),
    }
    old = runtime.activity
    if old and all(old[k] == v for k, v in flags.items()):
        return old
    runtime.activity = dict(
        type="machine.activity", revision=(old["revision"] if old else 0) + 1, **flags
    )
    return runtime.activity


class Realtime:
    def __init__(self, auth: Identity):
        self.auth = auth
        self.devices: dict[str, set[_Device]] = {}
        self.stopping = False

    def subscribed_branches(self, jobs):
        return {
            bid
            for peer in tuple(self.devices.get(jobs.cfg.owner_id, ()))
            if peer.ready and peer.runtime.jobs is jobs and peer.check()
            for bid in peer.ids
        }

    def attach(
        self,
        jobs,
        workspace: Workspace,
        *,
        remote_usage=None,
        remote_sockets=None,
    ):
        require(
            jobs.db is workspace.db and jobs.cfg.owner_id == workspace.owner,
            "PERMISSION_DENIED",
            403,
        )
        runtime = _Runtime(workspace, jobs, remote_usage, remote_sockets)

        async def update_activity():
            while runtime.dirty:
                runtime.dirty = False
                before = runtime.activity
                try:
                    summary = await activity_snapshot(runtime)
                except Exception:  # noqa: BLE001 - a failed summary cannot take down live events.
                    return
                if before is not summary:
                    for peer in tuple(self.devices.get(workspace.owner, ())):
                        if peer.runtime is runtime and peer.activity:
                            peer.enqueue(summary)

        def deliver(event: dict):
            if event.get("type") == "subscribed":
                return
            for peer in tuple(self.devices.get(workspace.owner, ())):
                if peer.runtime is runtime:
                    if event.get("type") == "sidebar.used" and not peer.activity:
                        continue
                    peer.enqueue(event)
                    if peer.activity and event.get("type") in {
                        "run.status",
                        "approval.requested",
                        "branch.unread",
                        "catalog.changed",
                        "tree.changed",
                    }:
                        runtime.dirty = True
                        if runtime.updating is None or runtime.updating.done():
                            runtime.updating = asyncio.create_task(
                                update_activity(), context=Context()
                            )

        def is_viewed(branch_id: str) -> bool:
            # Running branches can be subscribed in the background too.
            return any(
                peer.runtime is runtime
                and peer.ready
                and branch_id in peer.viewing
                and branch_id in peer.ids
                and peer.check()
                for peer in tuple(self.devices.get(workspace.owner, ()))
            )

        jobs.is_viewed = is_viewed
        jobs.realtime = runtime
        jobs.deliver = deliver

    async def handle(self, ws: WebSocket, who: Principal, workspace: Workspace, jobs):
        runtime = getattr(jobs, "realtime", None)
        if (
            self.stopping
            or runtime is None
            or runtime.workspace is not workspace
            or workspace.owner != who.user_id
            or ws.scope.get("curio.site") != who.site
            or ws.scope.get("query_string")
            or not self.auth.live(who)
        ):
            await ws.close(4403)
            return
        peers = self.devices.setdefault(who.user_id, set())
        if who.site.entry == "remote":
            for old in tuple(peers):
                if old.who.session_id == who.session_id:
                    old.stop(1012)
        elif sum(p.who.site.entry != "remote" for p in peers) >= MAX_CONNECTIONS:
            await ws.accept()
            await ws.close(1013)
            return
        peer = _Device(self.auth, ws, who, runtime)
        peers.add(peer)
        try:
            await ws.accept()
            await peer.serve()
        finally:
            peer.stop(1012)
            peers.discard(peer)
            if not peers:
                self.devices.pop(who.user_id, None)

    def revoke(self, event: Revocation):
        for owner, peers in tuple(self.devices.items()):
            if event.user_id and owner != event.user_id:
                continue
            for peer in tuple(peers):
                who = peer.who
                if (
                    (event.session_id and who.session_id != event.session_id)
                    or (event.sites and who.site.origin not in event.sites)
                    or (
                        event.reason in {"network", "domain"}
                        and who.site.entry != "public"
                    )
                ):
                    continue
                if event.reason in _CAPABILITIES:
                    if event.cancel_work:
                        peer.discard(event)
                    peer.enqueue({"type": "capabilities.changed"})
                else:
                    peer.stop(4403 if event.reason in _POLICY else 4401)

    def capabilities_changed(self, owner_id: str):
        for peer in tuple(self.devices.get(owner_id, ())):
            if self.auth.live(peer.who):
                peer.enqueue({"type": "capabilities.changed"})

    def close_library(self, owner_id: str):
        for peer in tuple(self.devices.get(owner_id, ())):
            peer.stop(4409)

    def shutdown(self):
        self.stopping = True
        for peers in tuple(self.devices.values()):
            for peer in tuple(peers):
                peer.stop(1012)

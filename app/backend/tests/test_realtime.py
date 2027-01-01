"""MU-03 through 05, 08 and 09. Exercise the ASGI WebSocket manager on real accounts."""

import asyncio
import json
from contextlib import AsyncExitStack, asynccontextmanager
from types import SimpleNamespace

import pytest
from account_client import application
from anyio import CancelScope
from starlette.websockets import WebSocket
from test_identity_races import devices, initialize, visitors

from attachments import BlobStore
from db import Database, uid
from entry import Site
from identity.common import Revocation
from identity.core import authenticated
from owned_library import verify_owner
from records import create
from workspaces import realtime
from workspaces.registry import Workspace, settings

LOCAL = Site("local", "localhost:8000")
CHANGED = {"type": "capabilities.changed"}


class Pipe:
    """In-memory ASGI duplex. An explicit barrier can block actual frame delivery."""

    def __init__(self, subject, *, query=b""):
        self.out = asyncio.Queue()
        self.inbound = asyncio.Queue()
        self.inbound.put_nowait({"type": "websocket.connect"})
        self.pause = asyncio.Event()
        self.blocked = asyncio.Event()
        self.pause.set()
        self.ws = WebSocket(
            {
                "type": "websocket",
                "curio.site": subject.site,
                "query_string": query,
                "headers": [],
            },
            self.inbound.get,
            self.send,
        )

    async def send(self, frame):
        if frame["type"] == "websocket.send":
            self.blocked.set()
            await self.pause.wait()
        self.out.put_nowait(frame)

    def put(self, frame):
        text = frame if isinstance(frame, str) else json.dumps(frame)
        self.inbound.put_nowait({"type": "websocket.receive", "text": text})

    async def frame(self):
        return await asyncio.wait_for(self.out.get(), 5)

    async def json(self):
        frame = await self.frame()
        assert frame["type"] == "websocket.send", frame
        return json.loads(frame["text"])

    async def close(self, code):
        frame = await self.frame()
        assert frame["type"] == "websocket.close" and frame["code"] == code

    async def subscribe(self, *ids):
        self.put({"type": "subscribe", "branch_ids": list(ids)})
        ack = await self.json()
        assert ack["type"] == "subscribed"
        return ack["branch_ids"]


class Runtime:
    def __init__(self, hub, device):
        self.hub = hub
        self.device = device
        self.who = authenticated(
            hub.auth.by_id(device.view["session"]["id"]), device.site
        )
        cfg = settings(hub.auth, self.who.user_id)
        self.db = Database(cfg)
        self.workspace = Workspace(
            self.who.user_id,
            cfg,
            self.db,
            BlobStore(cfg),
            verify_owner(cfg.path, self.who.user_id),
            cfg.data.lstat(),
        )
        self.jobs = SimpleNamespace(
            db=self.db, cfg=cfg, listeners={}, tickets={}, disconnect=lambda: None
        )
        hub.attach(self.jobs, self.workspace)

    async def branch(self):
        def insert(d):
            project = d.value("select id from projects")
            tree = create(d, project, uid(), "fake")
            return d.value("select id from branches where tree_id=?", tree)

        return await self.db.call(insert)

    def hello(self, who):
        return {
            "type": "auth",
            "session_id": who.session_id,
            "csrf_token": self.hub.auth.device_csrf(who.site, who.session_id),
            "library_id": self.workspace.library_id,
        }

    @asynccontextmanager
    async def socket(self, *, who=None, authenticate=True, query=b""):
        subject = who or self.who
        pipe = Pipe(subject, query=query)
        self.hub.auth.bind_entry(pipe.ws.scope)
        task = asyncio.create_task(
            self.hub.handle(pipe.ws, subject, self.workspace, self.jobs)
        )
        try:
            if not query:
                assert (await pipe.frame())["type"] == "websocket.accept"
            if authenticate:
                pipe.put(self.hello(subject))
                assert await pipe.json() == {
                    "type": "auth.ok",
                    "branch_viewing": 1,
                    "question_queue": 1,
                    "library_id": self.workspace.library_id,
                }
            yield pipe
        finally:
            pipe.pause.set()
            pipe.inbound.put_nowait({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(task, 5)

    def emit(self, packet):
        self.jobs.deliver(packet)


@pytest.fixture
async def pair(tmp_path):
    clock = [1_800_000_000.0]
    app = application(tmp_path, clock=lambda: clock[0])
    async with (
        app.router.lifespan_context(app),
        devices(app, 1) as (owner,),
        AsyncExitStack() as stack,
    ):
        await initialize(owner)
        user, phone = await stack.enter_async_context(visitors(app, owner, 2))
        auth = app.state.identity
        hub = realtime.Realtime(auth)
        previous = auth.on_revoke

        def revoke(change):
            previous(change)
            hub.revoke(change)

        auth.on_revoke = revoke
        a, b = Runtime(hub, owner), Runtime(hub, user)
        try:
            yield a, b, phone, clock
        finally:
            hub.shutdown()
            await a.db.engine.dispose()
            await b.db.engine.dispose()


async def test_machine_activity_includes_background_project_without_body_subscription(pair):
    actor, *_ = pair
    bid = await actor.branch()
    actor.jobs.runs = {"r": {"branch_id": bid, "status": "running"}}
    actor.jobs.pending = {"r": True}
    async with actor.socket(authenticate=False) as pipe:
        pipe.put({**actor.hello(actor.who), "machine_activity": 1})
        assert (await pipe.json())["type"] == "auth.ok"
        initial = await pipe.json()
        assert initial["type"] == "machine.activity"
        assert initial["running"][bid]["pending_approval"]
        assert initial["running"][bid]["project_id"]
        actor.jobs.pending.clear()
        actor.emit({"type": "run.status", "branch_id": bid})
        updated = await pipe.json()
        assert updated["revision"] > initial["revision"]
        assert not updated["running"][bid]["pending_approval"]
        assert updated["generating"]


async def test_disconnect_during_transport_cancel_drains_children(pair, monkeypatch):
    a, _, _, _ = pair
    pipe = Pipe(a.who)
    draining, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    scope = asyncio.get_running_loop().create_future()

    async def expiry(_):
        try:
            await asyncio.Event().wait()
        finally:
            draining.set()
            await release.wait()
            finished.set()

    async def transport():
        with CancelScope() as cancel:
            scope.set_result(cancel)
            await a.hub.handle(pipe.ws, a.who, a.workspace, a.jobs)

    monkeypatch.setattr(realtime._Device, "expiration", expiry)
    task = asyncio.create_task(transport())
    try:
        assert (await pipe.frame())["type"] == "websocket.accept"
        pipe.put(a.hello(a.who))
        assert (await pipe.json())["type"] == "auth.ok"
        pipe.inbound.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(draining.wait(), 4)
        # The ASGI connection can be cancelled while child tasks clean up.
        scope.result().cancel()
    finally:
        release.set()
        await asyncio.wait_for(task, 4)
    assert finished.is_set()
    assert not a.jobs.listeners and not a.hub.devices


async def test_no_delivery_before_cookie_bound_first_frame(pair, monkeypatch):
    a, b, _, _ = pair
    good = a.hello(a.who)
    for packet, code in (
        ({"type": "subscribe", "branch_ids": []}, 4403),
        (dict(good, csrf_token="wrong"), 4403),
        (dict(good, session_id=b.who.session_id), 4403),
        (dict(good, owner_id=b.who.user_id), 4403),
        (dict(good, library_id=b.workspace.library_id), 4409),
        ('{"type":"subscribe",' + json.dumps(good)[1:], 4403),
        ("broken", 4403),
        ("x" * (16 * 1024 + 1), 1013),
    ):
        async with a.socket(authenticate=False) as pipe:
            assert not a.jobs.listeners
            a.emit(CHANGED)
            pipe.put(packet)
            await pipe.close(code)
        assert not a.hub.devices
    async with a.socket(authenticate=False, query=b"token=unsupported") as pipe:
        await pipe.close(4403)
    async with a.socket() as pipe:
        pipe.put(good)
        await pipe.close(4403)
    assert realtime.HANDSHAKE_SECONDS == 5
    monkeypatch.setattr(realtime, "HANDSHAKE_SECONDS", 0.01)
    async with a.socket(authenticate=False) as pipe:
        await pipe.close(4403)


async def test_viewing_is_scoped_to_live_panes_across_devices(pair):
    _, actor, phone, _ = pair
    who = authenticated(actor.hub.auth.by_id(phone.view["session"]["id"]), phone.site)
    primary, secondary = await actor.branch(), await actor.branch()
    async with actor.socket() as desktop:
        await desktop.subscribe(primary, secondary)
        assert not actor.jobs.is_viewed(primary)
        async with actor.socket(who=who) as mobile:
            await mobile.subscribe(primary, secondary)
            mobile.put({"type": "branch.viewing", "branch_ids": [primary, secondary]})
            await mobile.subscribe()  # Process preceding messages before inspecting state.
            assert actor.jobs.is_viewed(primary) and actor.jobs.is_viewed(secondary)
            mobile.put({"type": "branch.viewing", "branch_ids": []})
            await mobile.subscribe()
            assert not actor.jobs.is_viewed(primary)
            mobile.put({"type": "branch.viewing", "branch_ids": [secondary]})
            await mobile.subscribe()
            assert actor.jobs.is_viewed(secondary)
        assert not actor.jobs.is_viewed(secondary)


async def test_account_filter_for_mixed_subscription_and_personal_events(pair):
    a, b, _, _ = pair
    left, right = await a.branch(), await b.branch()
    async with a.socket() as first, b.socket() as second:
        assert await first.subscribe(left, right, uid(), left) == [left]
        assert await second.subscribe(left, right) == [right]
        packets = [
            {
                "type": "run.delta",
                "branch_id": left,
                "run_id": uid(),
                "seq": 1,
                "delta": "private",
            },
            {
                "type": "run.replace",
                "branch_id": left,
                "run_id": uid(),
                "seq": 2,
                "text": "edited",
            },
            {
                "type": "approval.requested",
                "branch_id": left,
                "run_id": uid(),
                "seq": 3,
                "approval_id": uid(),
                "capability": "search",
                "expires_at": "2030-01-01",
            },
            {
                "type": "usage.updated",
                "branch_id": left,
                "generation": 2,
                "context": {"seq": 1, "remaining_percent": 42},
                "quota": {
                    "pool_id": "mine",
                    "seq": 2,
                    "five_hour_percent": None,
                    "week_percent": None,
                },
            },
            {
                "type": "catalog.changed",
                "library_id": a.workspace.library_id,
                "catalog_revision": 2,
                "project_ids": [],
                "tree_ids": [],
            },
            {"type": "tree.changed", "tree_id": uid(), "revision": 2},
            CHANGED,
        ]
        a.emit(dict(packets[4], library_id=b.workspace.library_id))
        a.emit(dict(packets[0], branch_id=right))
        for packet in packets:
            a.emit(packet)
        b.emit(CHANGED)
        assert await second.json() == CHANGED
        assert [await first.json() for _ in packets] == packets
        a.emit(packets[0])
        # Same set updated by Scheduler.isolate on archive, delete or removal.
        next(iter(a.jobs.listeners.values())).discard(left)
        a.emit(CHANGED)
        assert await first.json() == CHANGED
        first.put({"type": "unsubscribe", "branch_ids": [left]})
        assert await first.subscribe(right) == []
        assert not second.out.qsize()


async def test_revoke_one_device_then_demo_and_change_library(pair):
    a, b, phone, _ = pair
    who = authenticated(b.hub.auth.by_id(phone.view["session"]["id"]), phone.site)
    async with (
        a.socket() as admin,
        b.socket() as member_ws,
        b.socket(who=who) as other_device,
    ):
        assert (await phone.send("/auth/logout")).status_code == 204
        await other_device.close(4401)
        assert len(b.jobs.listeners) == 1
        b.hub.revoke(Revocation("harness", user_id=b.who.user_id, harness_id="codex"))
        assert await member_ws.json() == CHANGED
        await a.device.demo(False)
        assert not b.jobs.listeners
        await member_ws.close(4401)
        a.hub.close_library(a.who.user_id)
        await admin.close(4409)
    assert not a.hub.devices


async def test_stalled_delivery_rechecked_before_send_and_at_enqueue(pair):
    a, b, _, clock = pair
    async with a.socket() as admin, b.socket() as member_ws:
        branch = await a.branch()
        assert await admin.subscribe(branch) == [branch]
        admin.blocked.clear()
        admin.pause.clear()
        a.emit(CHANGED)
        await asyncio.wait_for(admin.blocked.wait(), 2)
        a.emit(
            {
                "type": "run.delta",
                "branch_id": branch,
                "run_id": uid(),
                "seq": 1,
                "delta": "private",
            }
        )
        clock[0] += 900
        admin.pause.set()
        assert await admin.json() == CHANGED
        await admin.close(4401)
        b.emit(CHANGED)
        await member_ws.close(4401)
    assert not a.jobs.listeners and not b.jobs.listeners


async def test_refresh_does_not_require_new_socket_or_extend_idle_by_ping(pair):
    a, _, _, clock = pair
    auth = a.hub.auth
    sid = a.who.session_id
    async with a.socket() as pipe:
        initial = auth.by_id(sid)
        clock[0] += 840
        assert (await a.device.send("/auth/refresh")).status_code == 200
        clock[0] += 60
        assert await pipe.subscribe() == []
        a.emit(CHANGED)
        assert await pipe.json() == CHANGED
        assert auth.by_id(sid)["idle_expires_at"] == initial["idle_expires_at"]
        a.hub.shutdown()
        await pipe.close(1012)


async def test_socket_control_budget_and_slow_consumer(pair):
    a, b, _, _ = pair
    async with AsyncExitStack() as stack:
        for _ in range(8):
            await stack.enter_async_context(a.socket())
        async with a.socket(authenticate=False) as refused:
            await refused.close(1013)
        assert len(a.jobs.listeners) == 8
        async with b.socket() as valid:
            assert await valid.subscribe() == []
    async with a.socket() as pipe:
        for _ in range(10):
            assert await pipe.subscribe() == []
        pipe.put({"type": "subscribe", "branch_ids": []})
        await pipe.close(1013)
    async with a.socket() as pipe:
        pipe.put({"type": "subscribe", "branch_ids": [uid() for _ in range(65)]})
        await pipe.close(1013)
    async with a.socket() as pipe:
        for _ in range(513):
            a.emit(CHANGED)
        assert not a.jobs.listeners
        await pipe.close(1013)
    async with a.socket() as pipe:
        branch = await a.branch()
        assert await pipe.subscribe(branch) == [branch]
        for seq in range(300):
            a.emit(
                {
                    "type": "run.delta",
                    "branch_id": branch,
                    "run_id": uid(),
                    "seq": seq,
                    "delta": "x" * 16000,
                }
            )
        await pipe.close(1013)


async def test_silent_expiration_after_refresh_uses_latest_deadline(pair, monkeypatch):
    a, _, _, clock = pair
    monkeypatch.setattr(realtime, "EXPIRY_CHECK", 0.01)
    async with a.socket() as pipe:
        clock[0] += 840
        assert (await a.device.send("/auth/refresh")).status_code == 200
        clock[0] += 60
        assert await pipe.subscribe() == []
        clock[0] += 840
        await pipe.close(4401)
    assert not a.jobs.listeners


async def test_revocation_drops_pending_matching_target_but_retains_other_grants(pair):
    from workspaces.tasks import Grant, Target, TaskAuthority, Ticket, current_ticket

    a, _, _, _ = pair
    authority = TaskAuthority(a.hub.auth)
    grant = Grant(
        a.who.user_id,
        a.workspace.library_id,
        a.who.role,
        a.who.site.entry,
        a.who.task_epoch,
        a.who.access_epoch,
    )
    async with a.socket() as pipe:
        left, right = await a.branch(), await a.branch()
        assert await pipe.subscribe(left, right) == sorted([left, right])
        for branch, harness in [(left, "codex"), (right, "fake")]:
            ticket = Ticket(
                authority=authority,
                jobs=a.jobs,
                grant=grant,
                request_id=uid(),
                targets=[Target("run", harness, "example", 1, 1)],
            )
            marker = current_ticket.set(ticket)
            try:
                a.emit(
                    {
                        "type": "run.delta",
                        "branch_id": branch,
                        "run_id": uid(),
                        "seq": 1,
                        "delta": "piece",
                    }
                )
            finally:
                current_ticket.reset(marker)
                ticket.close()
        a.hub.revoke(
            Revocation(
                "connection",
                user_id=a.who.user_id,
                harness_id="codex",
                cancel_work=True,
            )
        )
        assert (await pipe.json())["branch_id"] == right
        assert await pipe.json() == CHANGED
        a.hub.revoke(Revocation("network"))
        assert await pipe.subscribe() == sorted([left, right])


@pytest.mark.parametrize("matching", [True, False])
async def test_checkpoint_wait_counts_against_queue_and_obeys_target_revocation(
    pair, matching
):
    from workspaces.tasks import RunCheckpoint, Target

    a, _, _, _ = pair
    branch, run = await a.branch(), uid()
    checkpoint = RunCheckpoint()
    a.jobs.tickets[run] = SimpleNamespace(
        jobs=a.jobs,
        grant=SimpleNamespace(user_id=a.who.user_id, library_id=a.workspace.library_id),
        targets=[Target("answer", "fake", "example", 1, 1)],
        revoked=False,
        checkpoint=checkpoint,
    )
    async with a.socket() as first, a.socket() as second:
        for pipe in (first, second):
            assert await pipe.subscribe(branch) == [branch]
        packet = {
            "type": "run.delta",
            "branch_id": branch,
            "run_id": run,
            "seq": 5,
            "delta": "piece",
        }
        a.emit(packet)
        peers = a.hub.devices[a.who.user_id]
        async with asyncio.timeout(5):
            while not all(peer.waiting for peer in peers):
                await asyncio.sleep(0)
        assert len(peers) == 2
        assert all(peer.waiting and peer.used == peer.waiting.size for peer in peers)
        assert first.out.empty() and second.out.empty()
        checkpoint.confirm(4)
        a.hub.revoke(
            Revocation(
                "harness",
                harness_id="fake" if matching else "codex",
                cancel_work=True,
            )
        )
        checkpoint.confirm(5)
        for pipe in (first, second):
            if not matching:
                assert await pipe.json() == packet
            assert await pipe.json() == CHANGED
            assert pipe.out.empty()
        assert all(not peer.used and not peer.waiting for peer in peers)

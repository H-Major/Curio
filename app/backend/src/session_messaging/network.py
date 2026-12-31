"""Bounded duplex messaging over an existing authenticated Curio computer link."""

import asyncio
import json
import logging
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass

from contracts import SessionCandidate
from db import Fault, canonical_id, now, require, task_check, uid
from remote.projection import MAIL_PATH
from remote.wire import Kind, encode

from . import store

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChannelGrant:
    """A background route has no browser identity or ordinary HTTP dispatch rights."""

    network: "Network"
    login: str
    user_id: str
    task_epoch: int
    library: str

    def check(self, owner):
        from remote.host import active_owner, expiry

        require(
            owner.config.enabled
            and owner.config.owner_id == self.user_id
            and owner.account.get("login_id") == self.login
            and expiry(owner.account["expires_at"]) > owner.auth.clock()
            and active_owner(owner.auth, self.user_id)["task_epoch"] == self.task_epoch
            and self.network.library == self.library
            and not self.network.jobs.stopping,
            "ACCESS_REVOKED",
            403,
        )
        self.network.jobs.followups.check_scope()


class Peer:
    def __init__(self, network, actor, stream, check, *, expected=None):
        self.network = network
        self.actor = actor
        self.stream = stream
        self.check = check
        self.expected = expected
        self.remote = ""
        self.requests = {}
        self.writer = asyncio.Lock()
        self.catalog = None
        self.name = ""
        self.machine = ""
        self.model_metadata = False
        self.directory_names = False

    def candidate_for_peer(self, candidate):
        # Older peers validate candidate fields strictly, including forwarded refs.
        result = candidate.copy()
        if not self.model_metadata:
            result.pop("model", None)
        if not self.directory_names:
            result.pop("directory_name", None)
        return result

    async def write(self, data):
        async with self.writer:
            self.check()
            await self.stream.data(
                json.dumps(data, ensure_ascii=False).encode(), ws=True
            )

    async def request(self, **data):
        if data.get("operation") == "deliver":
            msg = data["message"]
            data["message"] = dict(
                msg,
                source=self.candidate_for_peer(msg["source"]),
                target=self.candidate_for_peer(msg["target"]),
                references=[self.candidate_for_peer(t) for t in msg["references"]],
            )
        key = uid()
        self.requests[key] = future = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(12):
                await self.write(dict(data, request=key))
                return await future
        finally:
            self.requests.pop(key, None)

    async def listen(self, name):
        net = self.network
        await self.write(
            {
                "library": net.library,
                "name": name,
                "machine": net.owner.config.machine_id,
                "model_metadata": True,
                "directory_names": True,
            }
        )
        async with asyncio.timeout(10):
            hello = json.loads(await self.stream.text())
        self.remote = hello["library"]
        self.machine = hello["machine"]
        self.model_metadata = hello.get("model_metadata") is True
        self.directory_names = hello.get("directory_names") is True
        require(canonical_id(self.machine), "INVALID_FRAME")
        self.name = str(hello["name"])[:64]
        require(
            canonical_id(self.remote)
            and self.remote != net.library
            and (not self.expected or self.remote == self.expected),
            "LIBRARY_CHANGED",
        )
        net.peers.add(self)
        net.jobs.mail.wake()
        try:
            while raw := await self.stream.text(limit=8 * 1024 * 1024):
                self.check()
                packet = json.loads(raw)
                if reply := packet.get("reply"):
                    waiter = self.requests.get(reply)
                    if waiter and not waiter.done():
                        waiter.set_result(packet["result"])
                    continue
                key = packet["request"]
                require(canonical_id(key), "INVALID_FRAME")
                if packet["operation"] == "in_use":
                    result = await self.in_use()
                elif packet["operation"] == "catalog":
                    result = await net.jobs.db.read(store.candidates, net.jobs.providers)
                    result = [self.candidate_for_peer(row) for row in result]
                else:
                    require(packet["operation"] == "deliver", "INVALID_FRAME")
                    async with net.jobs.mail.capacity():
                        result = await net.jobs.db.call(self.receive, packet)
                    net.jobs.mail.wake()
                await self.write({"reply": key, "result": result})
        finally:
            net.peers.discard(self)
            for future in self.requests.values():
                if not future.done():
                    future.set_exception(ConnectionError())

    async def in_use(self):
        prefix = self.remote + ":%"
        return bool(
            await self.network.jobs.db.read(
                lambda d: d.value(
                    """SELECT 1 FROM session_refs WHERE address LIKE ? UNION ALL
               SELECT 1 FROM session_mail WHERE peer LIKE ? AND state IN ('outbox','inbox','steering') LIMIT 1""",
                    prefix,
                    prefix,
                )
            )
        )

    async def needed(self):
        return await self.in_use() or await self.request(operation="in_use")

    def receive(self, d, packet):
        self.check()
        msg = packet["message"]
        require(
            packet["library"] == self.network.library
            and canonical_id(msg["id"])
            and isinstance(msg["content"], str)
            and 0 < len(msg["content"]) <= 12000
            and len(msg["references"]) <= 20,
            "INVALID_FRAME",
        )
        source = SessionCandidate.model_validate(msg["source"]).model_dump()
        target = SessionCandidate.model_validate(msg["target"]).model_dump()
        require(
            canonical_id(source["address"])
            and target["address"].startswith(self.network.library + ":"),
            "INVALID_FRAME",
        )
        target["address"] = target["address"].split(":")[1]
        require(canonical_id(target["address"]), "INVALID_FRAME")
        incoming = {
            "id": msg["id"],
            "source": self.qualify(source),
            "target": target,
            "content": msg["content"],
            "references": [self.qualify(t) for t in msg["references"]],
        }
        return store.receive(
            d, incoming, self.actor.task_epoch, "remote", cancel=packet["cancel"]
        )

    def qualify(self, raw):
        ref = SessionCandidate.model_validate(raw).model_dump()
        ref.pop("reference", None)
        address = ref["address"]
        if canonical_id(address):
            ref.update(
                address=self.remote + ":" + address,
                device=self.name,
                machine=self.machine,
            )
        else:
            lib, branch = address.split(":")
            require(canonical_id(lib) and canonical_id(branch), "INVALID_FRAME")
            if lib == self.network.library:
                ref.update(address=branch, device="本机")
                ref.pop("machine", None)
        return ref


class Network:
    def __init__(self, jobs, library, owner):
        self.owner = owner
        self.connecting = {}
        self.jobs = jobs
        self.library = library
        self.peers = set()
        self.active = {}

    async def join(self, devices):
        await asyncio.gather(*(self.ensure(t.library, t.machine) for t in devices))

    async def ensure(self, library, machine):
        if (
            library == self.library
            or self.peer(library)
            or not canonical_id(machine)
            or not canonical_id(library)
            or not self.owner.account
            or self.owner.config.owner_id != self.jobs.owner_id
        ):
            return
        if library not in self.connecting:
            task = asyncio.create_task(self.dial(library, machine), context=Context())
            self.connecting[library] = task
            task.add_done_callback(lambda _: self.connecting.pop(library, None))
        await asyncio.shield(self.connecting[library])

    async def dial(self, library, machine):
        from remote.agent import version
        from remote.host import active_owner
        from remote.supervisor import Outbound

        owner = self.owner
        view = uid()
        link = None
        agent = owner.agent
        if not agent or agent.closing or not owner.account:
            return
        try:
            actor = ChannelGrant(
                self,
                owner.account["login_id"],
                self.jobs.owner_id,
                active_owner(owner.auth, self.jobs.owner_id)["task_epoch"],
                self.library,
            )
            actor.check(owner)
            async with asyncio.timeout(10):
                owner.opening[view] = asyncio.Event()
                try:
                    status, data = await agent.request(
                        "POST",
                        "/links",
                        {"machine_id": machine, "view_id": view, "version": version()},
                        view_id=view,
                    )
                    require(
                        status in (200, 202)
                        and data["machine_id"] == machine
                        and data["view_id"] == view
                        and canonical_id(data["link_id"])
                        and data["link_id"] not in owner.outbound,
                        "ACCESS_REVOKED",
                    )
                    link = data["link_id"]
                    owner.outbound[link] = out = Outbound(actor, view, machine)
                finally:
                    owner.opening.pop(view).set()
                while data["state"] in ("connecting", "waiting", "reconnecting"):
                    await asyncio.sleep(0.15)
                    status, data = await agent.request(
                        "GET", "/links/" + link, view_id=view
                    )
                    require(status == 200, "LINK_GONE")
                require(data["state"] == "ready" and out.epoch, "LINK_GONE")
                status, info = await agent.request(
                    "GET", "/links/" + link + "/workspace", view_id=view
                )
                require(
                    status == 200
                    and info["library_id"] == library
                    and "session_channel_v1" in info.get("features", []),
                    "LIBRARY_CHANGED",
                )
                out.channel = agent.spawn(connect(owner, agent, link, out, library))
                while out.channel and not self.peer(library):
                    await asyncio.sleep(0.03)
                if self.peer(library):
                    link = None
        except (Fault, ConnectionError, KeyError, TimeoutError, ValueError):
            return
        finally:
            if link and link in owner.outbound:
                owner.end_link(link, owner.outbound[link].host, "LINK_GONE")

    def peer(self, address):
        lib = address.partition(":")[0]
        for peer in self.peers:
            if peer.remote == lib and not peer.stream.dead:
                try:
                    peer.check()
                    return peer
                except Fault:
                    continue
        return None

    def online(self, address):
        return bool(self.peer(address))

    def lookup(self, address):
        peer = self.peer(address)
        return peer and peer.catalog and peer.catalog.get(address)

    async def candidates(self, visible=None):
        async def fetch(peer):
            try:
                rows = await peer.request(operation="catalog")
                targets = [peer.qualify(row) for row in rows]
                peer.catalog = {t["address"]: t for t in targets}
                return peer.catalog
            except (Fault, ValueError, KeyError, ConnectionError, TimeoutError):
                return {}

        all_rows = {}
        for rows in await asyncio.gather(
            *(fetch(p) for p in self.peers if visible is None or p.remote in visible)
        ):
            all_rows.update(rows)
        return list(all_rows.values())

    def schedule(self, key):
        if key not in self.active:
            self.active[key] = asyncio.create_task(self.forward(key), context=Context())

    async def close(self):
        tasks = [*self.active.values(), *self.connecting.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def forward(self, key):
        jobs = self.jobs
        task_check.set(jobs.followups.check_scope)

        def prepare(d):
            row = d.get("session_mail", key)
            if row["state"] != "outbox" or row["task_epoch"] < 0:
                return
            peer = self.peer(row["peer"])
            if not peer:
                return
            msg = json.loads(row["envelope"])
            sender = row["branch_id"]
            valid = peer.actor.task_epoch == row["task_epoch"] and all(
                d.value(
                    "SELECT 1 FROM session_refs WHERE holder=? AND address=? AND id=?",
                    sender,
                    t["address"],
                    t["reference"],
                )
                for t in [msg["target"], *msg["references"]]
            )
            return peer, msg, not valid

        def finish(d, msg, result):
            row = d.get("session_mail", key)
            if row["state"] != "outbox":
                return
            if result == "accepted":
                d.update("session_mail", key, state="sent")
                return
            require(result == "rejected", "INVALID_FRAME")
            d.update("session_mail", key, state="failed")
            name = msg["target"]["name"]
            failure = {
                "source": msg["target"],
                "references": [],
                "failure": True,
                "content": f"【Curio 发送失败】发往 {name} 的消息 {key} 未被接收，目标或引用已失效。原文：{msg['content']}",
            }
            d.insert(
                "session_mail",
                id=uid(),
                branch_id=row["branch_id"],
                peer=row["peer"],
                state="notice",
                envelope=json.dumps(failure),
                created_at=now(),
                task_epoch=row["task_epoch"],
                entry=row["entry"],
            )

        try:
            delay = 1
            while not jobs.stopping:
                if not (work := await jobs.db.read(prepare)):
                    row = await jobs.db.read(lambda d: d.get("session_mail", key))
                    if row["state"] != "outbox" or row["task_epoch"] < 0:
                        return
                    target = json.loads(row["envelope"])["target"]
                    await self.ensure(
                        row["peer"].partition(":")[0], target.get("machine")
                    )
                    if not self.online(row["peer"]):
                        asyncio.get_running_loop().call_later(30, jobs.mail.wake)
                        return
                    continue
                peer, msg, cancel = work
                try:
                    # A revoked transfer may only query the old decision or seal a rejection.
                    wire = dict(msg, content="—", references=[]) if cancel else msg
                    result = await peer.request(
                        operation="deliver",
                        library=peer.remote,
                        message=wire,
                        cancel=cancel,
                    )
                    await jobs.db.call(finish, msg, result)
                    jobs.mail.wake()
                    return
                except (TimeoutError, ConnectionError, Fault):
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 30)
        except Exception as exc:  # noqa: BLE001 - never drop an unknown delivery
            log.warning("Delivery pending (%s)", type(exc).__name__)
            asyncio.get_running_loop().call_later(10, jobs.mail.wake)
        finally:
            self.active.pop(key, None)


async def serve(owner, actor, stream, expected=None, out=None):
    gateway = owner.host.gateway
    if isinstance(actor, ChannelGrant):
        assert out is not None

        def validate():
            actor.check(owner)
            owner.check_link(*stream.key[:2])

        task_check.set(validate)
        validate()
        out.messaging = Peer(actor.network, actor, stream, validate, expected=expected)
        return await out.messaging.listen(owner.config.name)
    async with gateway.registry.lease(actor) as handle:
        jobs = handle.app.state.jobs

        def check():
            owner.auth.check_live(actor)
            require(
                actor.role == "admin"
                and actor.user_id == owner.config.owner_id
                and handle.library_id == jobs.network.library
                and not handle.restoring
                and not owner.stopping
                and not jobs.stopping,
                "ACCESS_REVOKED",
                403,
            )
            owner.check_link(*stream.key[:2])

        task_check.set(check)
        check()
        peer = Peer(jobs.network, actor, stream, check, expected=expected)
        if out:
            out.messaging = peer
        await peer.listen(owner.config.name)


async def connect(owner, agent, link, out, library):
    """An explicit link close, account revocation or expiry always stops this stream."""
    stream = None
    try:
        owner.check_link(link, out.epoch)
        out.index += 2
        stream = agent.new_stream(link, out.epoch, out.index, out.mode)
        await stream.send(
            Kind.OPEN,
            encode(
                {
                    "kind": "ws",
                    "path": MAIL_PATH,
                    "method": "WS",
                    "query": [],
                    "headers": {"x-library-id": library},
                }
            ),
        )
        async with asyncio.timeout(8):
            frame = await stream.read()
        require(
            frame.type == Kind.HEADERS and frame.json()["status"] == 101,
            "INVALID_FRAME",
        )
        await serve(owner, out.actor, stream, library, out)
    except Exception as exc:  # noqa: BLE001 - this optional channel cannot terminate the shared agent
        if not isinstance(exc, (ConnectionError, Fault)):
            log.warning("Session connection ended (%s)", type(exc).__name__)
    finally:
        if stream:
            if not stream.dead and not stream.received_end:
                with suppress(Exception):
                    await agent.write_reset(stream)
            agent.drop_stream(stream)
        out.messaging = None
        out.channel = None
        if isinstance(out.actor, ChannelGrant) and link in owner.outbound:
            owner.end_link(link, out.host, "LINK_GONE")

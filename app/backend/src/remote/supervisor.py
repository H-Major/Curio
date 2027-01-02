"""Owner-scoped configuration, grant revocation and restart policy."""

from __future__ import annotations

import asyncio
import hashlib
import sys
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass
from uuid import UUID

from db import Fault, file_io, require, uid
from identity.common import Principal, Revocation, revision, stamp
from session_messaging.network import ChannelGrant, Peer

from .agent import Agent, version
from .host import Grant, Host, active_owner, bundle, expiry
from .projection import projection_id
from .storage import Config, Storage
from .wire import encode

_ACCOUNT = (
    "site_id",
    "relay_account_id",
    "login_id",
    "expires_at",
    "mode",
    "usage",
    "username",
)


def public_account(data):
    result = {key: data[key] for key in _ACCOUNT if key in data}
    for key in ("site_id", "relay_account_id", "login_id"):
        UUID(result[key])
    expiry(result["expires_at"])
    return result


@dataclass
class Outbound:
    actor: Principal | ChannelGrant
    view: str
    machine: str
    epoch: int = 0
    host: str = ""
    mode: str = ""
    index: int = 1
    peer: str = ""
    channel: asyncio.Task | None = None
    messaging: Peer | None = None


class Supervisor:
    def __init__(self, app, shutdown):
        self.auth = app.state.identity
        self.host = Host(app, self)
        self.shutdown = shutdown
        self.storage = Storage(self.auth.cfg.data)
        self.config = Config()
        self.private: dict = {}
        self.agent: Agent | None = None
        self.host_epoch = uid()
        self.inbound: dict[str, Grant] = {}
        self.outbound: dict[str, Outbound] = {}
        self.events: dict[str, tuple[Principal, asyncio.Queue]] = {}
        self.opening: dict[str, asyncio.Event] = {}
        self.management_actions: dict[str, tuple[int, str]] = {}
        self.auth.on_revoke = self.revoked_locally
        self.host.gateway.remote_library_changed = self.library_changed
        self.status = "disabled"
        self.serial = asyncio.Lock()
        self.saving = asyncio.Lock()
        self.recovery: asyncio.Task | None = None
        self.stopping = False
        self.denied = set()

    @property
    def account(self):
        return self.private.get("account") or {}

    def end_link(self, link, host_epoch, reason):
        self.disconnect(link)
        if self.agent and not self.agent.closing:
            agent = self.agent

            async def notify():
                with suppress(Fault, OSError):
                    await agent.call(
                        "ipc.revoke",
                        {"link_id": link, "host_epoch": host_epoch, "reason": reason},
                    )

            agent.spawn(notify())

    def check_outbound(self, out):
        if isinstance(out.actor, ChannelGrant):
            out.actor.check(self)
        else:
            self.auth.check_live(out.actor)

    def library_changed(self, owner):
        for link, out in list(self.outbound.items()):
            if out.actor.user_id == owner:
                self.end_link(link, out.host, "LIBRARY_CHANGED")
        for grant in tuple(self.inbound.values()):
            if grant.actor.user_id == owner:
                self.end_link(grant.link, grant.host, "LIBRARY_CHANGED")

    def revoked_locally(self, event):
        self.host.gateway.revoke(event)
        if event.session_id or event.user_id:
            for link, out in list(self.outbound.items()):
                try:
                    self.check_outbound(out)
                except Fault:
                    self.end_link(link, out.host, "SESSION_REVOKED")
            for grant in list(self.inbound.values()):
                if not self.auth.live(grant.actor):
                    self.end_link(grant.link, grant.host, "ACCESS_REVOKED")

    def machine(self):
        platform = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
        return {
            "machine_id": self.config.machine_id,
            "name": self.config.name,
            "platform": platform,
            "host_epoch": self.host_epoch,
            "version": version(),
            "policy": self.config.policy.model_dump(),
        }

    def state(self):
        state = self.config.model_dump(
            exclude={"pin", "owner_id", "secret_ref", "version"}
        )
        state.update(
            has_pin=bool(self.config.pin),
            status=self.status,
            inbound=[
                {
                    "link_id": g.link,
                    "name": g.name,
                    "mode": g.mode,
                    "last_active_at": stamp(g.last_active),
                }
                for g in self.inbound.values()
                if self.auth.live(g.actor)
            ],
        )
        if self.account:
            state["account"] = public_account(self.account)
        return state

    async def start(self):
        try:
            self.config, self.private = await asyncio.to_thread(self.storage.load)
            if self.config.owner_id:
                active_owner(self.auth, self.config.owner_id)
            # Anonymous relay sessions and incomplete redemptions cannot be upgraded.
            if "pending" in self.private or (
                self.account and not self.account.get("username")
            ):
                await self.logout()
            if self.private:
                if self.account:
                    public_account(self.account)
                require(
                    not self.config.allow_inbound or self.account, "ACCESS_REVOKED", 403
                )
            if self.config.enabled:
                self.status = "connecting"
                self.recovery = asyncio.create_task(self.restore(), context=Context())
        except Exception:  # noqa: BLE001 - no storage details or credential data in diagnostics.
            self.config, self.private = Config(), {}
            self.status = "storage_error"

    async def restore(self):
        delay = 1
        while self.config.enabled and not self.stopping:
            try:
                async with self.serial:
                    if self.config.enabled and not self.stopping:
                        await self.ensure()
                return
            except (Fault, OSError, ValueError, KeyError):
                self.status = "unavailable"
                await asyncio.sleep(delay)
                delay = min(30, delay * 2)

    async def configure(self, agent):
        data = self.config.model_dump(
            exclude={"version", "owner_id", "secret_ref"}, exclude_none=True
        )
        data.update(self.machine(), projection_id=projection_id())
        if self.private:
            data.update(
                {
                    k: v
                    for k, v in self.private.items()
                    if k in {"account", "material", "revocations"}
                }
            )
        with suppress(OSError, ValueError, KeyError, Fault):
            data["build_id"] = bundle()[1]["build_id"]
        status, _result = await agent.call("ipc.configure", data)
        require(status in (200, 204), "SIGNAL_UNAVAILABLE", 503)
        self.status = "online" if self.account else "enabled"

    async def ensure(self):
        require(self.config.enabled and not self.stopping, "INBOUND_DISABLED", 403)
        active_owner(self.auth, self.config.owner_id)
        if self.agent and not self.agent.closing:
            return self.agent
        self.agent = agent = Agent(self)
        try:
            await agent.start()
            await self.configure(agent)
            return agent
        except BaseException:
            self.lost(agent)
            await agent.close()
            raise

    def disconnect(self, link):
        grant = self.inbound.pop(link, None)
        if grant:
            if grant.expiration:
                grant.expiration.cancel()
            self.host.grants.pop(grant.actor.session_id, None)
            self.host.gateway.revoke(
                Revocation("remote", session_id=grant.actor.session_id)
            )
        self.outbound.pop(link, None)
        if self.agent:
            self.agent.drop_link(link)

    async def revoke_login(self):
        cfg, token = self.config, self.private.get("material", {}).get("token")
        await self.logout()
        await self.finish_logout(cfg, token)

    async def finish_logout(self, cfg, token):
        # Local access is already revoked. A paused account has no running
        # agent, so send only its original site and bearer to a short-lived
        # client. Never bring the control connection or LAN discovery back up.
        agent = self.agent
        try:
            if not token:
                return
            with suppress(Fault, OSError, TimeoutError):
                async with asyncio.timeout(2):
                    if agent and not agent.closing:
                        await agent.request("DELETE", "/session")
                    else:
                        agent = Agent(self)
                        await agent.start()
                        await agent.call(
                            "ipc.configure",
                            {
                                "enabled": False,
                                "origin": cfg.origin,
                                "pin": cfg.pin,
                                "material": {"token": token},
                                "projection_id": projection_id(),
                                "version": version(),
                            },
                        )
                        await agent.request("DELETE", "/session")
        finally:
            if agent and agent is not self.agent:
                await agent.close()
            await self.detach()

    def reset(self):
        self.host_epoch = uid()
        for link in list(self.inbound) + list(self.outbound):
            self.disconnect(link)
        self.host.grants.clear()
        for _, queue in self.events.values():
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(None)
        self.events.clear()
        self.denied.clear()
        self.management_actions.clear()

    def lost(self, agent):
        if self.agent is agent:
            self.reset()
            self.agent = None
            self.status = "unavailable"
            if (
                self.config.enabled
                and not self.stopping
                and (not self.recovery or self.recovery.done())
            ):
                self.recovery = asyncio.create_task(self.restore(), context=Context())
            asyncio.create_task(agent.close(), context=Context())

    async def detach(self):
        agent = self.agent
        self.reset()
        self.agent = None
        if agent:
            await agent.close()

    async def close(self):
        self.stopping = True
        if self.recovery:
            self.recovery.cancel()
            await asyncio.gather(self.recovery, return_exceptions=True)
        await self.detach()

    async def commit(self, cfg, private=None):
        self.config = await file_io(self.storage.commit, self.config, cfg, private)
        if private is not None:
            self.private = private

    async def patch(self, owner, changes, expected):
        require(self.status != "storage_error", "SERVICE_UNAVAILABLE", 503)
        require(
            changes.keys()
            <= {"name", "pin", "origin", "enabled", "allow_inbound", "policy"},
            "VALIDATION_ERROR",
            422,
        )
        async with self.saving:
            old = self.config
            require(expected == old.revision, "REVISION_CONFLICT")
            if "origin" in changes:
                changes.setdefault("pin", None)
            if isinstance(changes.get("policy"), dict):
                changes["policy"] = old.policy.model_dump() | changes["policy"]
            cfg = Config.model_validate(
                old.model_dump() | changes | {"owner_id": owner}
            )
            changed_site = (cfg.origin, cfg.pin) != (old.origin, old.pin)
            require(not old.owner_id or old.owner_id == owner, "ACCESS_REVOKED", 403)
            token = None
            if changed_site:
                token = self.private.get("material", {}).get("token")
                cfg.machine_id = uid()
            if changed_site or not cfg.enabled:
                cfg.allow_inbound = False
            if changes.get("allow_inbound"):
                require(
                    not changed_site
                    and cfg.enabled
                    and old.enabled
                    and self.account
                    and self.auth.clock() < expiry(self.account["expires_at"]),
                    "LOGIN_INVALID",
                    401,
                )
            if changed_site or old.allow_inbound != cfg.allow_inbound:
                self.host_epoch = uid()
                for link in list(self.inbound):
                    self.disconnect(link)
            await self.commit(cfg, {} if changed_site else None)
        if changed_site:
            await self.finish_logout(old, token)
        elif not cfg.enabled:
            await self.detach()
        if cfg.enabled:
            if self.agent:
                await self.configure(self.agent)
            else:
                await self.ensure()
        else:
            self.status = "disabled"
        return self.state()

    async def logout(self):
        async with self.saving:
            await self.commit(
                self.config.model_copy(
                    update={"allow_inbound": False, "machine_id": uid()}
                ),
                {},
            )
        self.reset()
        self.status = "enabled" if self.config.enabled else "disabled"

    def revoked(self, login):
        return login in self.denied or any(
            item["login_id"] == login and expiry(item["expires_at"]) > self.auth.clock()
            for item in self.private.get("revocations", {}).get("items", [])
        )

    def persist_receipt(self, operation, kind):
        receipt = {"operation_id": operation, "revision": self.config.revision}
        if kind == "login":
            receipt["allow_inbound"] = self.config.allow_inbound
        return receipt

    async def persist(self, agent, data):
        kind = data["kind"]
        operation = str(UUID(data["operation_id"]))
        changes = data["changes"]
        digest = hashlib.sha256(
            encode([kind, changes, data.get("account")])
        ).hexdigest()
        async with self.saving:
            require(agent is self.agent and self.config.enabled, "ACCESS_REVOKED", 403)
            if operation == self.private.get("operation_id"):
                require(digest == self.private["digest"], "REVISION_CONFLICT")
                return self.persist_receipt(operation, kind)
            require(data["revision"] == self.config.revision, "REVISION_CONFLICT")
            current = self.private | {"operation_id": operation, "digest": digest}
            cfg = self.config
            if kind == "logout":
                current = {}
                self.reset()
                cfg = cfg.model_copy(
                    update={"allow_inbound": False, "machine_id": uid()}
                )
            elif kind in {"login", "certificate", "renew"}:
                if kind == "login":
                    require(not self.account, "STATE_CONFLICT")
                    current["account"] = public_account(data["account"])
                    require(current["account"].get("username"), "LOGIN_INVALID", 401)
                    cfg = cfg.model_copy(update={"allow_inbound": True})
                else:
                    require(self.account, "LOGIN_INVALID", 401)
                    if data.get("account"):
                        account = public_account(data["account"])
                        require(
                            all(
                                account[k] == self.account[k]
                                for k in ("site_id", "relay_account_id", "login_id")
                            ),
                            "ACCESS_REVOKED",
                            403,
                        )
                        current["account"] = account
                current["material"] = current.get("material", {}) | changes
            elif kind == "revocations":
                self.denied.update(x["login_id"] for x in changes["items"])
                for g in list(self.inbound.values()):
                    if self.revoked(g.peer):
                        self.disconnect(g.link)
                for link, out in list(self.outbound.items()):
                    if self.revoked(out.peer):
                        self.disconnect(link)
                current["revocations"] = changes
            else:
                raise Fault("INVALID_FRAME", 422)
            await self.commit(cfg, current)
            self.status = "online" if self.account else "enabled"
            if kind == "logout":
                self.agent = None
                asyncio.get_running_loop().call_later(
                    0.1, lambda: asyncio.create_task(agent.close())
                )
            return self.persist_receipt(operation, kind)

    def check_link(self, link, epoch):
        if grant := self.inbound.get(link):
            require(epoch == grant.epoch, "LINK_GONE", 410)
            self.auth.check_live(grant.actor)
        else:
            out = self.outbound.get(link)
            if not out or out.epoch != epoch:
                raise Fault("LINK_GONE", 410)
            self.check_outbound(out)

    async def handle(self, agent, kind, data):
        require(
            agent is self.agent and self.config.enabled and not self.stopping,
            "ACCESS_REVOKED",
            403,
        )
        if kind == "ipc.persist":
            return 200, await self.persist(agent, data)
        if kind == "ipc.event":
            view = data.get("view_id")
            event = data["event"]
            if event["type"] == "inbound.changed":
                event["data"] = self.state()["inbound"]
            if event["type"] == "release.available":
                if self.auth.updater:
                    self.auth.updater.release_hint(event["data"].get("version"))
                return 204, None
            for v, (_, q) in self.events.items():
                if not view or view == v:
                    if q.full():
                        q.get_nowait()
                        q.put_nowait(None)
                    else:
                        q.put_nowait(event)
            if event["type"] == "usage.changed" and self.account:
                self.account["usage"] = event["data"]
            return 204, None
        link = str(UUID(data["link_id"]))
        if kind in ("ipc.register", "ipc.path"):
            require(
                self.account
                and not self.revoked(data["peer_login_id"])
                and data["mode"] in ("lan", "p2p", "relay")
                and (
                    kind == "ipc.path"
                    and data.get("phase") in ("abort", "status")
                    or getattr(self.config.policy, data["mode"])
                )
                and data.get("projection_id") == projection_id(),
                "ACCESS_REVOKED",
                403,
            )
        if kind == "ipc.path":
            current = self.inbound.get(link) or self.outbound.get(link)
            require(
                current
                and (current.host, current.peer)
                == (data["host_epoch"], data["peer_login_id"])
                and data["attempt_id"]
                and 1 < data["path_epoch"] <= 0xFFFFFFFF
                and data["from_epoch"] + 1 == data["path_epoch"],
                "ACCESS_REVOKED",
                403,
            )
            if isinstance(current, Grant):
                require(
                    self.config.allow_inbound
                    and current.actor.session_id == data["grant_id"]
                    and data["machine_id"] == self.config.machine_id
                    and data["direction"] == "inbound",
                    "ACCESS_REVOKED",
                    403,
                )
            else:
                require(
                    current.view == data["view_id"]
                    and current.machine == data["machine_id"]
                    and data["direction"] == "outbound",
                    "ACCESS_REVOKED",
                    403,
                )
            deadline = expiry(data["peer_expires_at"])
            if data["phase"] in ("prepare", "commit"):
                require(deadline > self.auth.clock(), "ACCESS_REVOKED", 403)
            result = await agent.path(current, data)
            if isinstance(current, Grant) and data["phase"] == "commit":
                current.deadline = min(deadline, current.deadline)
                self.host.schedule_expiry(current)
            return 200, result
        if kind == "ipc.register":
            require(data["path_epoch"] == 1, "REVISION_CONFLICT")
            if previous := agent.registrations.get(link):
                require(previous == data, "IDENTITY_IN_USE")
                self.check_link(link, 1)
                if grant := self.inbound.get(link):
                    return 200, self.host.info(grant)
                return 200, {"link_id": link}
            if data["direction"] == "inbound":
                require(
                    link not in self.outbound and link not in self.inbound,
                    "IDENTITY_IN_USE",
                )
                grant = await self.host.register(data)
                require(
                    agent is self.agent
                    and self.host.until(grant.actor) > self.auth.clock(),
                    "ACCESS_REVOKED",
                    403,
                )
                self.inbound[link] = grant
                agent.registrations[link] = data
                self.host.schedule_expiry(grant)
                return 200, self.host.info(grant)
            if waiter := self.opening.get(data.get("view_id")):
                await asyncio.wait_for(waiter.wait(), 5)
            out = self.outbound.get(link)
            if (
                not out
                or out.epoch
                or out.view != data["view_id"]
                or out.machine != data["machine_id"]
                or data["direction"] != "outbound"
            ):
                raise Fault("LINK_GONE", 410)
            self.check_outbound(out)
            require(
                self.agent is agent
                and self.config.enabled
                and getattr(self.config.policy, data["mode"])
                and not self.revoked(data["peer_login_id"])
                and expiry(data["peer_expires_at"]) > self.auth.clock(),
                "ACCESS_REVOKED",
                403,
            )
            out.host, out.epoch, out.mode, out.peer = (
                data["host_epoch"],
                data["path_epoch"],
                data["mode"],
                data["peer_login_id"],
            )
            agent.registrations[link] = data
            return 200, {"link_id": link}
        if kind == "ipc.renew":
            return 200, self.host.renew(data)
        if kind == "ipc.revoke":
            if waiter := self.opening.get(data.get("view_id")):
                await asyncio.wait_for(waiter.wait(), 5)
            current = self.inbound.get(link) or self.outbound.get(link)
            unopened = (
                isinstance(current, Outbound)
                and not current.epoch
                and current.view == data.get("view_id")
            )
            if current and (unopened or data["host_epoch"] == current.host):
                self.disconnect(link)
            return 204, None
        if kind in ("flow.wait", "flow.resume"):
            stream = agent.streams.get((link, data["path_epoch"], data["stream_id"]))
            if stream:
                stream.pause(kind == "flow.wait")
            return 204, None
        raise Fault("INVALID_FRAME", 422)

    async def manage(self, grant, stream, request, body):
        self.auth.check_live(grant.actor)
        route = request["method"], request["path"]
        headers = request["headers"]
        expected = revision(headers.get("if-match"))
        require(expected == self.config.revision, "REVISION_CONFLICT")
        if route == ("PATCH", "/host"):
            async with self.serial:
                await self.patch(grant.actor.user_id, {"name": body["name"]}, expected)
            return await stream.response(
                200,
                {
                    "machine": self.machine(),
                    "management_revision": self.config.revision,
                },
            )
        require(
            route == ("POST", "/host/actions")
            and body.get("confirmed") is True
            and headers.get("idempotency-key"),
            "PERMISSION_DENIED",
            403,
        )
        action = body["action"]
        require(
            action in {"disable_inbound", "logout"}
            or action == "shutdown"
            and self.auth.shutdown_enabled,
            "PERMISSION_DENIED",
            403,
        )

        key = headers["idempotency-key"]
        require(isinstance(key, str) and 0 < len(key) <= 256, "VALIDATION_ERROR", 422)
        if key in self.management_actions:
            require(
                self.management_actions[key] == (expected, action), "REVISION_CONFLICT"
            )
            return await stream.response(202, {})
        if len(self.management_actions) >= 256:
            self.management_actions.pop(next(iter(self.management_actions)))
        self.management_actions[key] = (expected, action)

        async def execute():
            async with self.serial:
                if self.config.revision != expected or not self.auth.live(grant.actor):
                    return
                if action == "shutdown":
                    self.shutdown()
                elif action == "disable_inbound":
                    await self.patch(
                        grant.actor.user_id, {"allow_inbound": False}, expected
                    )
                else:
                    await self.revoke_login()

        try:
            await stream.response(202, {})
        finally:
            asyncio.create_task(execute(), context=Context())

"""The private, authenticated ASGI entry. Never route via loopback or proxy cookies."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlencode

from fastapi.exceptions import RequestValidationError

import app_paths
from db import Fault, require, uid
from entry import Site, identity_body
from identity.common import Principal, stamp
from private_files import is_link
from records import error
from route_access import PROJECTED, SYSTEM, resolve
from workspaces.realtime import activity_snapshot

from .projection import (
    FEATURES,
    MAIL_PATH,
    REQUEST_HEADERS,
    RESPONSE_HEADERS,
    projection_id,
)
from .wire import Kind, Stream, encode


def expiry(value: str) -> float:
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("timestamp")
    return t.timestamp()


@dataclass(slots=True)
class Grant:
    actor: Principal
    link: str
    epoch: int
    host: str
    peer: str
    deadline: float
    mode: str
    name: str
    library: str = ""
    last_stream: int = 0
    opened: set[int] = field(default_factory=set)
    last_active: float = 0.0
    expiration: asyncio.TimerHandle | None = None


def active_owner(auth, owner: str):
    row = auth.db.execute(
        "SELECT * FROM users WHERE id=? AND role='admin' AND state='active' AND is_demo=0",
        (owner,),
    ).fetchone()
    require(row, "PERMISSION_DENIED", 403)
    return row


class Host:
    def __init__(self, app, supervisor):
        self.app = app
        self.agent = supervisor
        self.auth = app.state.identity
        self.gateway = app.state.gateway
        self.grants: dict[str, Grant] = {}
        self.auth.remote_until = self.until

    def until(self, actor):
        g = self.grants.get(actor.session_id)
        agent = self.agent
        if (
            not g
            or g.actor != actor
            or not agent.config.allow_inbound
            or g.host != agent.host_epoch
        ):
            return 0.0
        try:
            row = active_owner(self.auth, actor.user_id)
            if (row["auth_epoch"], row["task_epoch"]) != (
                actor.auth_epoch,
                actor.task_epoch,
            ):
                return 0.0
            if actor.user_id != agent.config.owner_id or agent.revoked(g.peer):
                return 0.0
            return min(g.deadline, expiry(agent.account["expires_at"]))
        except (KeyError, TypeError, ValueError, Fault):
            return 0.0

    async def register(self, data: dict):
        cfg = self.agent.config
        require(
            cfg.enabled
            and cfg.allow_inbound
            and data["host_epoch"] == self.agent.host_epoch
            and data.get("machine_id") == cfg.machine_id
            and data.get("projection_id") == projection_id()
            and data["mode"] in ("lan", "p2p", "relay")
            and getattr(cfg.policy, data["mode"])
            and self.agent.account,
            "ACCESS_REVOKED",
            403,
        )
        row = active_owner(self.auth, cfg.owner_id)
        actor = Principal(
            row["id"],
            uid(),
            "admin",
            row["auth_epoch"],
            row["task_epoch"],
            0,
            Site("remote", "peer.curio.invalid"),
        )
        grant = Grant(
            actor,
            data["link_id"],
            data["path_epoch"],
            data["host_epoch"],
            data["peer_login_id"],
            expiry(data["peer_expires_at"]),
            data["mode"],
            str(data.get("name") or "Curio")[:64],
            last_active=self.auth.clock(),
        )
        require(bool(grant.peer) and grant.epoch > 0, "VALIDATION_ERROR", 422)
        self.grants[actor.session_id] = grant
        try:
            async with self.gateway.registry.lease(actor) as handle:
                self.auth.check_live(actor)
                grant.library = handle.library_id
        except BaseException:
            self.grants.pop(actor.session_id, None)
            raise
        return grant

    def schedule_expiry(self, grant: Grant):
        # Never extend a proof with data-plane heartbeats. Re-evaluate at expiry
        # in case the other party renewed its proof in the meantime.
        if grant.expiration:
            grant.expiration.cancel()
        if self.grants.get(grant.actor.session_id) is not grant:
            return
        remaining = self.until(grant.actor) - self.auth.clock()
        if remaining <= 0:
            self.agent.end_link(grant.link, grant.host, "ACCESS_REVOKED")
            return
        grant.expiration = asyncio.get_running_loop().call_later(
            remaining, self.schedule_expiry, grant
        )

    def info(self, grant):
        self.auth.check_live(grant.actor)
        return {
            "grant_id": grant.actor.session_id,
            "library_id": grant.library,
            "expires_at": stamp(self.until(grant.actor)),
        }

    def renew(self, data):
        grant = self.grants.get(data["grant_id"])
        if not grant or (grant.link, grant.host, grant.peer) != (
            data["link_id"],
            data["host_epoch"],
            data["peer_login_id"],
        ):
            raise Fault("ACCESS_REVOKED", 403)
        self.auth.check_live(grant.actor)
        grant.deadline = expiry(data["peer_expires_at"])
        self.schedule_expiry(grant)
        return self.info(grant)

    async def workspace(self, grant, stream):
        actor = grant.actor
        active_owner(self.auth, actor.user_id)
        async with self.gateway.registry.lease(actor) as handle:
            require(handle.library_id == grant.library, "LIBRARY_CHANGED")
            activity = await activity_snapshot(handle.app.state.runtime.jobs.realtime)
        perms = [p for p in actor.permissions if p != "demo.manage"]
        perms += ["remote.rename", "remote.disable_inbound", "remote.logout"]
        if self.auth.shutdown_enabled:
            perms.append("remote.shutdown")
        self.auth.check_live(actor)
        await stream.response(
            200,
            {
                "machine": self.agent.machine(),
                "library_id": grant.library,
                "user": {
                    "id": actor.user_id,
                    "email": "",
                    "role": actor.role,
                },
                "permissions": perms,
                "activity": activity,
                "features": FEATURES,
                "management_revision": self.agent.config.revision,
            },
        )

    async def serve(self, grant: Grant, stream: Stream, request: dict):
        try:
            self.auth.check_live(grant.actor)
            updates = self.auth.updater
            if updates and (
                updates.restarting or updates.guard and request.get("method") != "GET"
            ):
                raise Fault("UPDATE_UNAVAILABLE", 503)
            kind = request["kind"]
            if kind == "ws" and request.get("path") == MAIL_PATH:
                from session_messaging.network import serve

                require(
                    request.get("method") == "WS"
                    and request.get("headers", {}).get("x-library-id") == grant.library,
                    "LIBRARY_CHANGED",
                )
                await stream.headers(101)
                return await serve(self.agent, grant.actor, stream)
            if kind == "workspace":
                require(not await stream.object(), "INVALID_FRAME", 422)
                return await self.workspace(grant, stream)
            if kind == "asset":
                require(
                    grant.mode == "relay" and request.get("method") == "GET",
                    "PERMISSION_DENIED",
                    403,
                )
                return await asset(stream, request["path"])
            if kind == "management":
                return await self.agent.manage(
                    grant, stream, request, await stream.object()
                )
            require(kind in ("http", "ws"), "VALIDATION_ERROR", 422)
            await self.dispatch(grant, stream, request)
            return
        except Fault as exc:
            status, code = exc.status, exc.code
        except (ValueError, TypeError, KeyError, RequestValidationError):
            status, code = 422, "VALIDATION_ERROR"
        except (ConnectionError, asyncio.CancelledError):
            return
        except Exception:  # noqa: BLE001 - an application error must remain local to the stream.
            status, code = 503, "SERVICE_UNAVAILABLE"
        if stream.dead or stream.sent_end:
            return
        if not stream.tx:
            await stream.response(status, error(code) or {"code": code})
        else:
            await stream.send(Kind.RESET, encode({"code": code}))

    async def dispatch(self, grant: Grant, stream: Stream, request: dict):
        ws = request["kind"] == "ws"
        method = request["method"]
        path = request["path"]
        require(
            isinstance(path, str)
            and re.fullmatch(r"/api/v1/[A-Za-z0-9_/-]+", path)
            and (method == "WS") == ws,
            "NOT_FOUND",
            404,
        )
        route = resolve(PROJECTED, method, path)
        if not route or resolve(SYSTEM, method, path) not in (None, route):
            raise Fault("NOT_FOUND", 404)
        headers = request.get("headers") or {}
        require(
            isinstance(headers, dict)
            and headers.keys() <= REQUEST_HEADERS
            and all(
                isinstance(v, str) and v.isascii() and v.isprintable()
                for v in headers.values()
            ),
            "VALIDATION_ERROR",
            422,
        )
        require(headers.get("x-library-id") == grant.library, "LIBRARY_CHANGED")
        require(headers.get("x-harness-contract", "2") == "2", "VALIDATION_ERROR", 422)
        query = request.get("query") or []
        require(
            isinstance(query, list)
            and all(
                isinstance(pair, list)
                and len(pair) == 2
                and all(isinstance(v, str) and len(v) <= 8192 for v in pair)
                for pair in query
            ),
            "VALIDATION_ERROR",
            422,
        )
        actor = grant.actor
        scope = {
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "type": "websocket" if ws else "http",
            "method": method,
            "path": path,
            "scheme": "wss" if ws else "https",
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": urlencode([tuple(x) for x in query]).encode(),
            "headers": [(b"host", actor.site.host.encode())]
            + [(k.encode(), v.encode()) for k, v in headers.items()],
            "curio.request_id": uid(),
            "curio.route": route,
            "curio.principal": actor,
            "curio.site": actor.site,
            "curio.remote_stream": stream,
            "curio.remote_library": grant.library,
            "app": self.app,
        }
        self.auth.require_device(scope, route[1], charge=True)
        first = True
        size = 0

        async def receive():
            nonlocal first, size
            if ws:
                if first:
                    first = False
                    return {"type": "websocket.connect"}
                text = await stream.text()
                if text is None:
                    return {"type": "websocket.disconnect", "code": 1000}
                return {"type": "websocket.receive", "text": text}
            incoming = await stream.read()
            if incoming.type == Kind.FIN:
                require(
                    "content-length" not in headers
                    or int(headers["content-length"]) == size,
                    "VALIDATION_ERROR",
                    400,
                )
                return {"type": "http.request", "body": b"", "more_body": False}
            require(
                incoming.type == Kind.DATA and not incoming.flags and incoming.payload,
                "VALIDATION_ERROR",
                422,
            )
            size += len(incoming.payload)
            return {"type": "http.request", "body": incoming.payload, "more_body": True}

        async def send(message):
            self.auth.check_live(actor)
            typ = message["type"]
            if typ == "http.response.start":
                resp = {
                    k.decode().lower(): v.decode("latin1")
                    for k, v in message.get("headers", [])
                    if k.decode().lower() in RESPONSE_HEADERS
                }
                if "x-harness-contract" in headers:
                    resp["x-harness-contract"] = "2"
                await stream.headers(message["status"], resp)
            elif typ == "http.response.body":
                await stream.data(message.get("body", b""))
                if not message.get("more_body"):
                    await stream.send(Kind.FIN)
            elif typ == "websocket.accept":
                await stream.headers(101)
            elif typ == "websocket.send":
                await stream.data(message["text"].encode(), ws=True)
            elif typ == "websocket.close":
                await stream.send(Kind.FIN, encode({"code": message.get("code", 1000)}))

        if (method, route[0]) in SYSTEM:
            limited = await identity_body(scope, receive)
            self.auth.check_live(actor)
            await self.app.router(scope, limited, send)
        else:
            await self.gateway(scope, receive, send)


def bundle():
    root = app_paths.app_root() / "app/frontend/portal-mount"
    path = root / "manifest.json"
    require(
        not is_link(root) and not is_link(path) and path.is_file(), "NOT_FOUND", 404
    )
    manifest = json.loads(path.read_bytes())
    require(
        manifest["mount"] == 1 and manifest["projection_id"] == projection_id(),
        "NOT_FOUND",
        404,
    )
    return root, manifest


async def asset(stream, path):
    root, manifest = bundle()
    if path == "/bundle":
        return await stream.response(200, manifest)
    require(path.startswith("/assets/"), "NOT_FOUND", 404)
    name = path.removeprefix("/assets/")
    item = next((item for item in manifest["assets"] if item["path"] == name), None)
    if not item:
        raise Fault("NOT_FOUND", 404)
    file = root / name
    require(
        re.fullmatch(r"[A-Za-z0-9_./$+-]+", name)
        and file.resolve().is_relative_to(root.resolve())
        and not any(is_link(p) for p in (file, *file.parents))
        and file.is_file()
        and not name.endswith((".map", ".html"))
        and file.stat().st_size == item["size"],
        "NOT_FOUND",
        404,
    )
    await stream.headers(
        200, {"content-type": item["mime"], "content-length": str(item["size"])}
    )
    with file.open("rb") as f:
        while part := await asyncio.to_thread(f.read, 16384):
            await stream.data(part)
    await stream.send(Kind.FIN)

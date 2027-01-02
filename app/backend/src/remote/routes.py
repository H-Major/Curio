"""Same-origin routes. The browser authenticates only to this machine."""

from __future__ import annotations

import asyncio
import hmac
import re
from contextlib import suppress
from uuid import UUID

from fastapi import Request, WebSocket
from starlette.datastructures import Headers, QueryParams
from starlette.responses import JSONResponse, Response
from starlette.websockets import WebSocketDisconnect

from db import Fault, require, uid
from identity.common import revision
from route_access import REMOTE_BUSINESS, REMOTE_CONTROL, REMOTE_PREFIX

from .agent import Agent
from .projection import REQUEST_HEADERS, RESPONSE_HEADERS
from .storage import Config
from .supervisor import Outbound, Supervisor
from .wire import Kind, Version, encode


def failure(status, code):
    return JSONResponse({"code": code, "request_id": uid()}, status)


def link_owner(owner, link, view, actor):
    out = owner.outbound.get(link)
    if not out or not view or out.actor != actor or view != out.view:
        raise Fault("LINK_GONE", 410)
    owner.auth.check_live(actor)
    return out


async def control(owner: Supervisor, req: Request):
    actor = req.scope["curio.principal"]
    path = req.scope["path"].removeprefix(REMOTE_PREFIX)
    management = path.endswith(("/host", "/host/actions"))
    body = (
        await req.json()
        if not management and req.method not in ("GET", "DELETE")
        else {}
    )
    require(
        all(
            len(req.headers.getlist(k)) <= 1
            for k in ("x-curio-view", "if-match", "idempotency-key")
        ),
        "VALIDATION_ERROR",
        422,
    )
    if path == "/state" and req.method == "GET":
        return JSONResponse(owner.state())
    if path == "/probe":
        require(
            body.keys() <= {"origin", "pin"} and body.get("origin"),
            "VALIDATION_ERROR",
            422,
        )
        probe = Config.model_validate(body).checked()
        agent = Agent(owner)
        try:
            await agent.start()
            status, info = await agent.request(
                "POST",
                "/probe",
                probe.model_dump(include={"origin", "pin"}, exclude_none=True),
            )
        finally:
            await agent.close()
        return JSONResponse(info, status)
    async with owner.serial:
        owner.auth.check_live(actor)
        if path == "/state":
            return JSONResponse(
                await owner.patch(
                    actor.user_id, body, revision(req.headers.get("if-match"))
                )
            )
        require(
            actor.user_id == owner.config.owner_id,
            "INBOUND_DISABLED",
            403,
        )
        if path == "/session" and req.method == "DELETE":
            require(owner.config.enabled or owner.account, "INBOUND_DISABLED", 403)
            await owner.revoke_login()
            return Response(status_code=204)
        if path == "/browser-code":
            require(
                owner.account
                and owner.config.allow_inbound
                and owner.config.policy.relay,
                "INBOUND_DISABLED",
                403,
            )
            require(
                body
                == {
                    "login_id": owner.account["login_id"],
                    "origin": owner.config.origin,
                },
                "REVISION_CONFLICT",
            )
        agent = await owner.ensure()
        link = req.path_params.get("link_id")
        view = req.headers.get("x-curio-view")
        if path.startswith("/sessions/"):
            UUID(req.path_params["id"])
        if path == "/links":
            Version.model_validate(body["version"])
            view = str(UUID(body["view_id"]))
            UUID(body["machine_id"])
            bound = owner.events.get(view)
            require(not bound or bound[0] == actor, "ACCESS_REVOKED", 403)
        if link:
            require(str(UUID(link)) == link, "INVALID_FRAME", 422)
            if path.startswith("/links/"):
                if link not in owner.outbound and req.method == "DELETE":
                    return Response(status_code=204)
                link_owner(owner, link, view, actor)
        if management:
            return Forward(owner, management=True)
        if path in ("/login", "/enroll"):
            require(not owner.account, "STATE_CONFLICT")
            # Don't forward a password to a different site after a concurrent settings change.
            require(
                revision(req.headers.get("if-match")) == owner.config.revision,
                "REVISION_CONFLICT",
            )
            fields = {"username", "password", "site_token"}
            if path == "/enroll":
                fields.update({"invite_code", "enrollment_id"})
            require(
                isinstance(body, dict)
                and body.keys() <= fields
                and all(isinstance(v, str) for v in body.values())
                and body.get("username")
                and body.get("password")
                and (path != "/enroll" or body.get("enrollment_id")),
                "VALIDATION_ERROR",
                422,
            )
        params = {
            k: v
            for k, v in {
                "view_id": view,
                "if_match": req.headers.get("if-match"),
                "idempotency_key": req.headers.get("idempotency-key"),
            }.items()
            if v
        }
        opening = path == "/links"
        if opening:
            assert view
            owner.opening[view] = asyncio.Event()
        try:
            status, info = await agent.request(req.method, path, body, **params)
        finally:
            if opening:
                assert view
                # Let a racing Go registration proceed on the next event-loop tick.
                owner.opening.pop(view).set()
        if 200 <= status < 300:
            if path == "/browser-code":
                owner.auth.check_live(actor)
                return JSONResponse(info, headers={"Cache-Control": "no-store"})
            if (
                link
                and path.endswith("/workspace")
                and "session_channel_v1" in info.get("features", [])
            ):
                from session_messaging.network import connect

                out = link_owner(owner, link, view, actor)
                if out.epoch and not out.channel:
                    out.channel = agent.spawn(
                        connect(owner, agent, link, out, info["library_id"])
                    )
            if path in ("/login", "/enroll"):
                return JSONResponse(owner.state())
            if path == "/links":
                owner.auth.check_live(actor)
                link = str(UUID(info["link_id"]))
                require(
                    view == info["view_id"]
                    and body["machine_id"] == info["machine_id"]
                    and link not in owner.inbound,
                    "IDENTITY_IN_USE",
                )
                if link in owner.outbound:
                    link_owner(owner, link, view, actor)
                else:
                    assert view
                    owner.outbound[link] = Outbound(actor, view, info["machine_id"])
            elif req.method == "DELETE" and link:
                owner.disconnect(link)
            elif req.method == "DELETE" and req.path_params.get(
                "id"
            ) == owner.account.get("login_id"):
                await owner.logout()
                await owner.detach()
            if status == 204:
                return Response(status_code=204)
        return JSONResponse(info, status)


def outbound_stream(owner, scope, view, library, *, management=False):
    link = scope["path_params"]["link_id"]
    out = link_owner(owner, link, view, scope["curio.principal"])
    agent = owner.agent
    if not agent or not out.epoch:
        raise Fault("HOST_UNAVAILABLE", 503)
    require(library or management, "LIBRARY_CHANGED")
    out.index += 2
    require(out.index < 2**32, "LINK_GONE", 410)
    return agent, agent.new_stream(link, out.epoch, out.index, out.mode)


def open_message(scope, ws=False, *, management=False):
    headers = Headers(scope=scope)
    require(not headers.get("content-encoding"), "VALIDATION_ERROR", 415)
    require(
        all(len(headers.getlist(k)) <= 1 for k in REQUEST_HEADERS | {"x-curio-view"}),
        "VALIDATION_ERROR",
        422,
    )
    path = scope["path"].removeprefix(
        REMOTE_PREFIX + "/links/" + scope["path_params"]["link_id"]
    )
    if management:
        require(path in ("/host", "/host/actions"), "NOT_FOUND", 404)
    else:
        require(re.fullmatch(r"/api/v1/[A-Za-z0-9_/-]+", path), "VALIDATION_ERROR", 422)
    return {
        "kind": "management" if management else "ws" if ws else "http",
        "method": scope.get("method", "WS"),
        "path": path,
        "query": QueryParams(scope["query_string"]).multi_items(),
        "headers": {k: v for k, v in headers.items() if k in REQUEST_HEADERS},
    }


class Forward(Response):
    """Pass along response chunks and cancellation without buffering in FastAPI."""

    def __init__(self, owner, *, management=False):
        self.management = management
        super().__init__()
        self.owner = owner

    async def __call__(self, scope, receive, send):
        headers = Headers(scope=scope)
        message = open_message(scope, management=self.management)
        agent, stream = outbound_stream(
            self.owner,
            scope,
            headers.get("x-curio-view"),
            headers.get("x-library-id"),
            management=self.management,
        )
        started = False

        async def upload():
            try:
                while True:
                    part = await receive()
                    if part["type"] == "http.disconnect":
                        stream.stop()
                        return
                    await stream.data(part.get("body", b""))
                    if not part.get("more_body"):
                        await stream.send(Kind.FIN)
                        if (await receive())["type"] == "http.disconnect":
                            stream.stop()
                        return
            except (OSError, RuntimeError, Fault):
                stream.stop()

        task = None
        try:
            await stream.send(Kind.OPEN, encode(message))
            task = asyncio.create_task(upload())
            response = await stream.read()
            if response.type != Kind.HEADERS:
                raise ValueError
            data = response.json()
            status = data["status"]
            require(
                type(status) == int and 200 <= status < 600 and not 300 <= status < 400,
                "VALIDATION_ERROR",
                502,
            )
            pairs = []
            for name, value in (data.get("headers") or {}).items():
                if name in RESPONSE_HEADERS and not re.search(r"[\r\n\0]", value):
                    pairs.append((name.encode(), value.encode("latin1")))
            await send(
                {"type": "http.response.start", "status": status, "headers": pairs}
            )
            started = True
            while True:
                frame = await stream.read()
                if frame.type == Kind.FIN:
                    await send({"type": "http.response.body", "body": b""})
                    break
                if frame.type != Kind.DATA or frame.flags:
                    raise ValueError
                await send(
                    {
                        "type": "http.response.body",
                        "body": frame.payload,
                        "more_body": True,
                    }
                )
        except (ValueError, KeyError, OSError, Fault):
            if started:
                raise ConnectionError from None
            await failure(503, "HOST_UNAVAILABLE")(scope, receive, send)
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if not stream.received_end:
                with suppress(Exception):
                    await agent.write_reset(stream)
            agent.drop_stream(stream)


async def events(owner, ws, view, actor):
    bound = owner.events.get(view)
    require(not bound or bound[0] == actor, "ACCESS_REVOKED", 403)
    if bound:
        require(not bound[1].full(), "BUSY", 503)
        bound[1].put_nowait(None)
    agent = owner.agent
    require(agent and owner.account, "LOGIN_INVALID", 401)
    queue = asyncio.Queue(256)
    owner.events[view] = actor, queue

    async def push():
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), 5)
            except TimeoutError:
                owner.auth.check_live(actor)
                continue
            if item is None:
                await ws.close(4401)
                return
            owner.auth.check_live(actor)
            await ws.send_json(item)

    async def watch():
        while (await ws.receive())["type"] != "websocket.disconnect":
            owner.auth.check_live(actor)

    try:
        status, data = await agent.request("GET", "/events", view_id=view)
        require(status == 200, "SIGNAL_UNAVAILABLE", 503)
        owner.auth.check_live(actor)
        await ws.send_json(
            data
            if data.get("type") == "snapshot"
            else {"type": "snapshot", "revision": data.get("revision", 1), "data": data}
        )
        await pair(push(), watch())
    finally:
        if owner.events.get(view) == (actor, queue):
            owner.events.pop(view, None)

            async def expire():
                if view not in owner.events and owner.agent is agent:
                    with suppress(Exception):
                        await agent.request("DELETE", "/events", view_id=view)
                    for link, out in list(owner.outbound.items()):
                        if out.view != view or out.actor != actor:
                            continue
                        try:
                            if out.messaging and await out.messaging.needed():
                                continue
                        except (Fault, TimeoutError, ConnectionError):
                            pass
                        if view not in owner.events and owner.outbound.get(link) is out:
                            owner.end_link(link, out.host, "LINK_GONE")

            asyncio.get_running_loop().call_later(
                30, lambda: asyncio.create_task(expire())
            )


async def pair(a, b):
    tasks = asyncio.create_task(a), asyncio.create_task(b)
    try:
        finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for item in finished:
            item.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def websocket(owner, ws):
    actor = ws.scope["curio.principal"]
    await ws.accept()
    try:
        hello = await asyncio.wait_for(ws.receive_json(), 5)
        require(
            hello["type"] == "auth"
            and hello["session_id"] == actor.session_id
            and hmac.compare_digest(
                hello["csrf_token"],
                owner.auth.device_csrf(actor.site, actor.session_id),
            ),
            "PERMISSION_DENIED",
            403,
        )
        owner.auth.check_live(actor)
        view = str(UUID(hello["view_id"]))
        if ws.url.path.endswith("/events"):
            await events(owner, ws, view, actor)
            return
        msg = open_message(ws.scope, True)
        library = hello["library_id"]
        msg["headers"]["x-library-id"] = library
        agent, stream = outbound_stream(owner, ws.scope, view, library)

        async def to_target():
            while True:
                data = await ws.receive_text()
                owner.auth.check_live(actor)
                require(len(data.encode()) <= 16384, "INVALID_FRAME", 413)
                await stream.data(data.encode(), ws=True)

        async def to_browser():
            message = bytearray()
            while True:
                try:
                    async with asyncio.timeout(5):
                        frame = await stream.read()
                except TimeoutError:
                    owner.auth.check_live(actor)
                    continue
                owner.auth.check_live(actor)
                if frame.type == Kind.FIN:
                    await ws.close(frame.json()["code"])
                    return
                require(
                    frame.type == Kind.DATA
                    and len(message) + len(frame.payload) <= 16384,
                    "INVALID_FRAME",
                    422,
                )
                message.extend(frame.payload)
                if frame.flags == 1:
                    await ws.send_text(message.decode())
                    message.clear()

        try:
            await stream.send(Kind.OPEN, encode(msg))
            reply = await stream.read()
            require(
                reply.type == Kind.HEADERS and reply.json()["status"] == 101,
                "ACCESS_REVOKED",
                403,
            )
            await pair(to_target(), to_browser())
        finally:
            if not stream.received_end:
                with suppress(Exception):
                    await agent.write_reset(stream)
            agent.drop_stream(stream)
    except (
        OSError,
        TimeoutError,
        TypeError,
        ValueError,
        KeyError,
        RuntimeError,
        WebSocketDisconnect,
        Fault,
    ):
        with suppress(RuntimeError, OSError, WebSocketDisconnect):
            await ws.close(4403 if not owner.auth.live(actor) else 1013)


def register(router, owner):
    async def http(req: Request):
        try:
            if (req.method, req.scope["curio.route"][0]) in REMOTE_BUSINESS:
                return Forward(owner)
            return await control(owner, req)
        except Fault as exc:
            return failure(exc.status, exc.code)
        except (TypeError, ValueError, KeyError):
            return failure(422, "VALIDATION_ERROR")
        except (OSError, TimeoutError):
            return failure(503, "SIGNAL_UNAVAILABLE")

    async def socket(ws: WebSocket):
        await websocket(owner, ws)

    for method, path in REMOTE_BUSINESS | REMOTE_CONTROL:
        if method == "WS":
            router.add_api_websocket_route(path, socket)
        else:
            router.add_api_route(path, http, methods=[method], response_model=None)

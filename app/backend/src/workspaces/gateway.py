"""Dispatch only after both the device and server-selected library are authorized."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from starlette.datastructures import Headers
from starlette.requests import HTTPConnection

import catalog
import workspace
from account_programs import Programs
from attachments import ToolEnv
from db import (
    Fault,
    access_check,
    current_principal,
    remote_request,
    require,
    resource_check,
)
from entry import json_body
from identity.common import is_remote
from isolation.driver import Driver
from isolation.probe import probe_program
from personal_connections import Connections
from personal_credentials.models import HARNESSES

from .authorization import request_check
from .capacity import JSON_LIMIT, Capacity, current_upload
from .demo import DemoAccess
from .realtime import Realtime
from .runtime import Runtime
from .tasks import TaskAuthority

if TYPE_CHECKING:
    from starlette.types import Message, Receive, Scope, Send

    from identity.common import Principal, Revocation
    from identity.core import Identity
    from remote.supervisor import Supervisor
    from speech.models import ModelStatus

    from .registry import Registry, Workspace

_QUERY = {
    "/side-chats/{id}/turns/{turn}": {"after", "offset"},
    "/executions/{id}/timeline": {"epoch", "after", "before"},
    "/executions/{id}/items/{item}/detail": {"revision", "offset"},
    "/executions/{id}/media/{media_id}": {"variant"},
    "/capabilities": {"first_use"},
    **{"/connection/" + h: {"login_id"} for h in HARNESSES},
    "/projects": {"state"},
    "/trees": {"project_id", "flat_limit", "flat_target"},
    "/branches/{id}/sync": {"at", "mode"},
    "/branches/{id}/switch-history": {"at", "before", "after"},
    "/branches/{id}/attachments": {
        "version_id",
        "fork_version_id",
        "draft_id",
        "run_id",
    },
    "/branches/{id}/attachments/{attachment_id}/content": {
        "version_id",
        "fork_version_id",
        "run_id",
        "queue_item_id",
        "download",
        "draft_id",
    },
    "/trees/{id}/impact": {"action"},
    "/projects/{id}/impact": {"action"},
}
_UPLOAD = {"/drafts/{draft_id}/uploads/{upload_id}/content", "/side-chats/{id}/uploads/{file}/content"}
_RESTORE = "/backups/{id}/restore"


class _DeliveryRejected(Exception):
    """Carry a pre-send failure past the inner app's response handlers."""

    def __init__(self, fault: Fault):
        self.fault = fault


class Transfer:
    """Wake slow HTTP clients on revocation. Never interrupt an admitted job."""

    def __init__(self, scope: Scope, runtime: Runtime):
        self.who: Principal = scope["curio.principal"]
        self.auth = runtime.gateway.auth
        self.runtime = runtime
        self.library = runtime.handle.library_id
        self.template = scope["curio.route"][0].removeprefix("/api/v1")
        self.recent = scope["curio.route"][1].recent
        self.generation = runtime.index.generation
        self.stream = scope.get("curio.remote_stream")
        self.waiting: set[asyncio.Timeout] = set()
        self.sending = False

    def check(self):
        self.auth.check_live(self.who, recent=self.recent and not self.sending)
        handle = self.runtime.handle
        require(handle.owner == self.who.user_id, "PERMISSION_DENIED", 403)
        if self.template != _RESTORE or not self.sending:
            require(
                not handle.restoring and self.library == handle.library_id,
                "LIBRARY_CHANGED",
            )

    def interrupt(self):
        for timer in tuple(self.waiting):
            if not timer.expired():
                timer.reschedule(asyncio.get_running_loop().time())

    async def io(self, fn, *args):
        self.check()
        timer = None
        try:
            async with asyncio.timeout(self.runtime.handle.cfg.upload_timeout) as timer:
                self.waiting.add(timer)
                if self.stream is not None:
                    self.stream.track(timer, self.runtime.handle.cfg.upload_timeout)
                return await fn(*args)
        except TimeoutError:
            self.check()
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        finally:
            if timer is not None:
                self.waiting.discard(timer)
                if self.stream is not None:
                    self.stream.deadlines.pop(timer, None)

    async def serve(self, scope: Scope, receive: Receive, send: Send):
        runtime = self.runtime
        handle = runtime.handle
        method = scope["method"]
        headers = Headers(scope=scope)
        library = headers.get("x-library-id")
        mode = headers.getlist("x-model-catalog")
        require(not mode or mode == ["paged"], "VALIDATION_ERROR", 422)
        scope["curio.paged"] = bool(mode)
        if scope["curio.route"][1].library or library is not None:
            require(library == self.library, "LIBRARY_CHANGED")
        if self.template in {"/settings", "/capabilities"} or self.template.startswith(
            "/admin/demo/"
        ):
            require(headers.get("x-harness-contract") == "2", "CLIENT_REFRESH_REQUIRED")
        params = HTTPConnection(scope).query_params
        allowed = _QUERY.get(self.template, set()) if method == "GET" else set()
        if method == "DELETE" and self.template in {
            f"/connection/{h}/login" for h in HARNESSES
        }:
            allowed = {"login_id"}
        require(
            params.keys() <= allowed and len(params.multi_items()) == len(params),
            "VALIDATION_ERROR",
            422,
        )
        guard = catalog.workspace_guard(scope["path"], method, library, owned=True)

        def validate(db):
            self.check()
            require(
                db.value("select library_id from catalog_state") == self.library,
                "LIBRARY_CHANGED",
            )

        async def read():
            message = await self.io(receive)
            self.check()
            return message

        async def reply(message: Message):
            starting = message["type"] == "http.response.start"
            if starting:
                self.sending = 200 <= message["status"] < 300
            if not self.sending:
                return await send(message)
            try:
                if method == "GET" and self.generation != runtime.index.generation:
                    await handle.db.read(lambda d: None)
                    self.generation = runtime.index.generation
                await self.io(send, message)
            except Fault as fault:
                # Starlette considers headers sent before invoking this callback.
                # Only the outer entry knows whether it can still send an error.
                if starting:
                    raise _DeliveryRejected(fault) from fault
                raise

        actor = current_principal.set(self.who)
        access = access_check.set(validate)
        resource = resource_check.set(guard)
        device = request_check.set(self.check)
        active = None
        runtime.requests.add(self)
        try:
            self.check()
            if method != "GET":
                await handle.db.read(lambda d: None)
            async with runtime.gateway.capacity.request(scope, handle):
                if self.template in _UPLOAD:
                    require(
                        headers.get("content-type", "").lower()
                        == "application/octet-stream"
                        and not headers.get("content-encoding"),
                        "VALIDATION_ERROR",
                        415,
                    )
                    if self.stream is not None:
                        active = current_upload.get()
                        assert active is not None
                        runtime.active_uploads.add(active)
                    body = read
                else:
                    connection = self.template.startswith("/connection/")
                    body = await json_body(
                        scope,
                        read,
                        16 * 1024
                        if connection
                        and not self.template.endswith(
                            (
                                "/models/query",
                                "/connections",
                                "/connections/{id}",
                                "/efforts",
                            )
                        )
                        else JSON_LIMIT,
                        allow_empty=not connection,
                    )
                self.check()
                # Scope is private to the nested router. Do not expose pathsend
                # or give it control over the outer delivery principal.
                assert handle.app is not None
                await handle.app(scope, body, reply)
        except _DeliveryRejected as rejected:
            raise rejected.fault from None
        finally:
            if active is not None:
                runtime.active_uploads.discard(active)
            runtime.requests.discard(self)
            request_check.reset(device)
            resource_check.reset(resource)
            access_check.reset(access)
            current_principal.reset(actor)


class Gateway:
    remote: Supervisor

    def __init__(
        self,
        auth: Identity,
        registry: Registry,
        speech_status: Callable[[], ModelStatus],
    ):
        self.speech_status = speech_status
        self.auth = auth
        self.remote_library_changed: Callable[[str], None] = lambda _: None
        self.registry = registry
        self.capacity = Capacity(auth)
        self.tasks = TaskAuthority(auth)
        self.programs = Programs(
            auth,
            self.program_busy,
            partial(probe_program, compatibility=auth.cfg.require_harness_acceptance),
            claims=lambda h: self.tasks.pool(h).claims.total(),
        )
        self.driver = Driver(self.tasks, self.programs)
        self.connections = Connections(
            auth,
            self.programs,
            self.driver,
            self.tasks.connection_busy,
            catalog_changed=self.catalog_changed,
        )
        self.tasks.native = self.connections.native
        self.programs.native = self.connections.native
        self.demo = DemoAccess(self)
        self.realtime = Realtime(auth)
        self.transfers: set[Transfer] = set()
        registry.assemble = self.assemble
        auth.on_revoke = self.revoke

    def program_busy(self, h):
        return bool(self.tasks.pool(h).claims or self.connections.busy(h))

    def start(self):
        # Check all operation declarations even on a fresh, unclaimed instance.
        workspace.build()
        self.realtime.stopping = False

    async def assemble(self, handle: Workspace):
        tools = await asyncio.to_thread(ToolEnv.detect, handle.cfg)
        runtime = Runtime(self, handle, tools)
        handle.app = workspace.build(runtime)
        await handle.resources.enter_async_context(runtime.open())

    def catalog_changed(self, owner):
        # A retained source directory can finish refreshing without an open admin workspace.
        self.realtime.capabilities_changed(owner)
        if self.demo.uses(owner):
            self.demo.changed(None, False)

    def revoke(self, event: Revocation):
        self.connections.revoke(event)
        if (
            event.user_id
            and self.demo.uses(event.user_id)
            and (event.harness_id or event.cancel_work)
        ):
            self.demo.changed(
                event.harness_id, event.cancel_work, connection_id=event.connection_id
            )
        self.realtime.revoke(event)
        self.tasks.revoke(event)
        for transfer in tuple(self.transfers):
            if not self.auth.live(transfer.who):
                transfer.interrupt()

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        who = scope["curio.principal"]
        async with self.registry.lease(who) as handle:
            if not handle.app:
                raise Fault("WORKSPACE_UNAVAILABLE", 503)
            runtime = handle.app.state.runtime
            extensions = dict(scope.get("extensions", {}))
            extensions.pop("http.response.pathsend", None)
            private = {**scope, "curio.lease": runtime, "extensions": extensions}
            token = remote_request.set(is_remote(who.site.entry))
            try:
                if scope["type"] == "websocket":
                    return await handle.app(private, receive, send)
                transfer = Transfer(scope, runtime)
                self.transfers.add(transfer)
                try:
                    return await transfer.serve(private, receive, send)
                finally:
                    self.transfers.discard(transfer)
            finally:
                remote_request.reset(token)

    def shutdown(self):
        self.realtime.shutdown()
        for transfer in tuple(self.transfers):
            transfer.interrupt()

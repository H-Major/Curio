"""Workspace administrative API. Public snapshots are explicitly projected."""

import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, SecretStr

from codex_programs.models import Cancel, Line
from contracts import Contract, ModelCapability
from db import Fault, remote_request, require
from harness_versions import tasks
from private_files import write_private

from . import imports, programs
from .client import classify
from .login import Login, identify
from .profiles import (
    BUSY,
    CHANGED,
    HARNESS,
    ID,
    STORE,
    Alias,
    Model,
    Profile,
    Route,
    secret_path,
)
from .provider import Connection, DshProvider
from .verification import Verify, verify
from .versions import Versions


class Choose(Contract):
    candidate_id: str | None = Field(default=None, max_length=64)
    path: str | None = Field(default=None, max_length=4096)


class Add(Contract):
    alias: Alias
    replace_id: ID | None = None


class Confirm(Add):
    candidate_id: ID


class Create(Route, Add):
    key: SecretStr | None = Field(default=None, min_length=1, max_length=2048)


class Change(Contract):
    alias: Alias | None = None
    enabled: bool | None = None
    models: list[Model] | None = None


class Finish(Contract):
    login_id: ID


def register(router, jobs, s: DshProvider, can_manage):
    login = Login(s)
    page = Versions(jobs, s, login)
    tasks.register(router, page, HARNESS, can_manage)
    previews = {}

    def authorize(request: Request, response: Response):
        require(can_manage(request), "PERMISSION_DENIED", 403)
        require(not request.query_params, "VALIDATION_ERROR", 422)
        response.headers["Cache-Control"] = "no-store"

    routes = APIRouter(prefix="/connection/dsh", dependencies=[Depends(authorize)])

    def info(c):
        p = c.profile
        return {
            **p.model_dump(
                include={
                    "id",
                    "alias",
                    "origin",
                    "kind",
                    "enabled",
                    "masked_identity",
                    "protocol",
                    "base_url",
                    "models",
                }
            ),
            "count": len(c.models),
            "auth_status": c.auth,
            "verified": c.verified,
            "error": c.error or c.last_error,
            "balance": c.balance,
        }

    def remote_paused():
        return remote_request.get() and not s.target.lan_allowed

    def state():
        program = s.program if s.program and s.program.current else None
        version = page.snapshot()
        return {
            "platform": s.target.owner.platform,
            # The remote picker excludes these models. Settings may still edit preferences.
            "paused_models": [
                ModelCapability.model_validate(m) for m in s.models.values()
            ]
            if remote_paused()
            else None,
            "program": program.public() if program else None,
            "candidates": [
                x.public()
                for x in s.candidates.values()
                if x != program
                and x.current
                and (HARNESS, x.version) not in s.catalog.denied
            ],
            "error": "VERSION_REVOKED"
            if s.revoked
            else "PROGRAM_CHANGED"
            if s.program and not program
            else s.error,
            "versions": version,
            "installation": version.installation,
            "reader_ready": bool(s.broker and s.broker.ready),
            "private_login": True,
            "login": login.state(),
            "connections": [info(c) for c in s.connections.values()],
            "lan_enabled": s.lan_allowed(),
            "lan_paused": s.lan_allowed() and not s.target.lan_allowed,
        }

    @asynccontextmanager
    async def operation(logging_in=False):
        require(
            not s.operation.locked()
            and (logging_in or not login.pending)
            and not jobs.stopping,
            BUSY,
        )
        require(s.error != STORE, STORE, 503)
        async with s.operation:
            try:
                yield
            except Fault:
                raise
            except ValueError:
                raise Fault("VALIDATION_ERROR", 422) from None
            except Exception as exc:  # noqa: BLE001 - sanitize management errors
                raise Fault(classify(exc), 503) from None

    def connection(id):
        c = s.connections.get(id)
        if not c:
            raise Fault("NOT_FOUND", 404)
        return c

    def idle(c):
        require(
            not jobs.stopping
            and not jobs.using_model(
                lambda key: key in {c.profile.selection_id(m) for m in c.models}
            )
            and not any(
                sid in s.inflight and b.connection is c for sid, b in s.bindings.items()
            ),
            BUSY,
        )

    async def store(item, body, host=False):
        program = s.selected()
        old = connection(body.replace_id) if body.replace_id else None
        if old:
            idle(old)
        key = item.credential
        require(
            not isinstance(key, str)
            or (key not in body.alias and key not in item.route.model_dump_json()),
            "VALIDATION_ERROR",
            422,
        )
        p = Profile(
            **item.route.model_dump(),
            alias=body.alias,
            masked_identity=item.masked,
            identity=item.identity,
            origin="host" if host else "app",
            source_id=item.source if host else None,
            stamp=s.settings.stamp(item.binding if host else key),
            secret=uuid4().hex if key and not host else None,
        )
        if old:
            previous = old.profile
            require(
                previous.kind == p.kind
                and previous.origin == p.origin
                and previous.source_id == p.source_id,
                CHANGED,
            )
            if p.kind == "account":
                require(previous.identity == p.identity, CHANGED)
            if p.origin == "app":
                require(
                    previous.base_url == p.base_url and previous.protocol == p.protocol,
                    CHANGED,
                )
            p.enabled = previous.enabled
            if (
                previous.kind == p.kind
                and previous.base_url == p.base_url
                and previous.protocol == p.protocol
                and (
                    (previous.identity and previous.identity == p.identity)
                    or previous.stamp == p.stamp
                )
            ):
                p.id = previous.id
                if p.stamp == previous.stamp and p.models == previous.models:
                    p.verified_tools = previous.verified_tools
        for other in s.connections.values():
            if other is old:
                continue
            q = other.profile
            if (
                (p.source_id and p.source_id == q.source_id)
                or (p.identity and p.identity == q.identity)
                or (
                    p.stamp == q.stamp
                    and p.kind == q.kind
                    and p.base_url == q.base_url
                    and p.protocol == q.protocol
                )
            ):
                raise Fault("DSH_DUPLICATE", 409)
        c = Connection(p, balance=item.balance)
        try:
            if p.secret:
                write_private(secret_path(s.root, p.secret), key)
            await s.inspect(c, identified=bool(item.identity))
            if c.error:
                raise Fault(c.error, 409)
            async with jobs.gate:
                require(program == s.selected(), "PROGRAM_CHANGED")
                updated = s.connections.copy()
                if old:
                    idle(old)
                    del updated[old.id]
                updated[c.id] = c
                s.save(connections=updated)
        except BaseException:
            if p.secret:
                secret_path(s.root, p.secret).unlink(missing_ok=True)
            raise
        s.changed()
        if old:
            await forget(old)

    async def forget(c):
        await s.drop_all(c)
        if c.profile.secret:
            secret_path(s.root, c.profile.secret).unlink(missing_ok=True)

    @routes.get("")
    async def status():
        if (
            not s.scanned
            and not remote_paused()
            and not s.program
            and not login.pending
            and not page.running
            and not s.operation.locked()
            and s.error != STORE
        ):
            async with operation():
                await s.scan()
        return state()

    @routes.post("/check")
    async def check():
        # A denied probe must not invalidate the host's current program.
        require(not remote_paused(), "PERMISSION_DENIED", 403)
        async with operation():
            require(not jobs.busy(HARNESS), BUSY)
            await s.scan()
            await s.reload()
        return state()

    @routes.patch("/program")
    async def choose(body: Choose):
        require(
            (body.candidate_id is None) != (body.path is None), "VALIDATION_ERROR", 422
        )
        async with operation():
            require(not page.running and not jobs.busy(HARNESS), BUSY)
            program = None
            if body.candidate_id:
                candidate = s.candidates.get(body.candidate_id)
                require(candidate and candidate.current, "PROGRAM_CHANGED")
                await s.scan()
                program = s.candidates.get(body.candidate_id)
                require(program and program == candidate, "PROGRAM_CHANGED")
            elif body.path:
                require(Path(body.path).is_absolute(), "VALIDATION_ERROR", 422)
                program = await programs.probe(
                    Path(body.path), s.target.owner, s.catalog
                )
            async with jobs.gate:
                require(not page.running and not page.busy(locked=True), BUSY)
                await s.choose(program)
                previews.clear()
            await s.drop_all()
            if not program:
                await s.scan()
            await s.reload()
        return state()

    @routes.post("/install")
    async def install(body: Contract | None = None):
        require(not login.pending and s.error != STORE, BUSY)
        page.start(HARNESS)
        return state()

    @routes.post("/install/cancel")
    async def cancel_install(body: Cancel):
        await page.request_cancel(body.task_id)
        return state()

    @routes.patch("/download-source")
    async def line(body: Line):
        async with operation():
            require(not page.running, BUSY)
            s.save(download_source=body.download_source)
        return state()

    @routes.post("/imports/preview")
    async def preview(body: Contract):
        async with operation():
            program = s.selected()
            previews.clear()
            result = []
            for item in await asyncio.to_thread(imports.collect):
                if item.route.kind == "account":
                    try:
                        item = await identify(s, item.credential)
                    except (Fault, TimeoutError):
                        item.reason = "无法确认这个登录状态，请重新登录"
                existing = next(
                    (
                        c.id
                        for c in s.connections.values()
                        if c.profile.source_id == item.source
                    ),
                    None,
                )
                token = None if item.reason else uuid4().hex
                expires = int(time.time()) + 300
                if token:
                    previews[token] = (
                        expires,
                        program.key,
                        item.source,
                        s.settings.stamp(item.binding),
                        item.identity,
                    )
                result.append(
                    {
                        **item.route.model_dump(),
                        "candidate_id": token,
                        "profile": item.profile + " · " + item.name,
                        "masked_identity": item.masked,
                        "expires_at": expires,
                        "existing_id": existing,
                        "unavailable_reason": item.reason,
                    }
                )
            return {"items": result}

    @routes.post("/imports/confirm")
    async def confirm(body: Confirm):
        async with operation():
            saved = previews.pop(body.candidate_id, None)
            code = "DSH_IMPORT_CHANGED"
            if not saved:
                raise Fault(code)
            expires, program, source, stamp, identity = saved
            require(expires > time.time() and program == s.selected().key, code)
            item = next(
                (
                    i
                    for i in await asyncio.to_thread(imports.collect)
                    if i.source == source and not i.reason
                ),
                None,
            )
            if item is None or stamp != s.settings.stamp(item.binding):
                raise Fault(code)
            if identity:
                item = await identify(s, item.credential)
                require(identity == item.identity, code)
            await store(item, body, True)
        return state()

    @routes.post("/login/start")
    async def start(body: Add):
        async with operation():
            require(body.alias.strip(), "VALIDATION_ERROR", 422)
            if body.replace_id:
                idle(connection(body.replace_id))
            await login.start(body)
        return state()

    @routes.post("/login/complete")
    async def complete(body: Finish):
        async with operation(True):
            require(
                login.state()["state"] == "ready"
                and body.login_id == login.id
                and login.program == s.selected(),
                CHANGED,
            )
            await store(login.item, login.add)
            await login.cancel()
        return state()

    @routes.delete("/login")
    async def cancel(body: Finish):
        async with operation(True):
            require(body.login_id == login.id, CHANGED)
            await login.cancel()
        return state()

    @routes.post("/connections")
    async def create(body: Create):
        async with operation():
            key = body.key.get_secret_value().strip() if body.key else None
            require(
                body.kind == "custom" or (body.kind == "api_key" and key),
                "VALIDATION_ERROR",
                422,
            )
            require(
                not body.key or (key and key.isprintable()), "VALIDATION_ERROR", 422
            )
            route = Route.model_validate(
                body.model_dump(include={"kind", "protocol", "base_url", "models"})
            )
            await store(
                imports.Item("app", "manual", route, key, masked=imports.mask(key)),
                body,
            )
        return state()

    @routes.patch("/connections/{id}")
    async def update(id: str, body: Change):
        async with operation():
            old = connection(id)
            p = old.profile
            updates = body.model_dump(exclude_none=True)
            require(updates, "VALIDATION_ERROR", 422)
            if body.models is not None:
                require(
                    p.kind == "custom" and p.origin == "app", "VALIDATION_ERROR", 422
                )
                idle(old)
                updates["verified_tools"] = {}
            profile = Profile.model_validate({**p.model_dump(), **updates})
            if (body.alias or body.models) and (p.secret or p.source_id):
                key = s.credential(p)
                require(
                    not isinstance(key, str)
                    or (
                        key not in profile.alias
                        and key not in profile.model_dump_json(include={"models"})
                    ),
                    "VALIDATION_ERROR",
                    422,
                )
            c = Connection(
                profile,
                old.models,
                old.error,
                old.last_error,
                old.verified,
                old.balance,
            )
            if profile.enabled and (not p.enabled or body.models is not None):
                await s.inspect(c)
                if c.error:
                    raise Fault(c.error)
            async with jobs.gate:
                if body.models is not None:
                    idle(old)
                if set(updates) == {"alias"}:
                    updated = s.connections.copy()
                    updated[id] = c
                    s.save(connections=updated)
                    old.profile = profile
                    s.connections[id] = old
                else:
                    s.save(connections={**s.connections, id: c})
            s.changed()
        return state()

    @routes.delete("/connections/{id}")
    async def delete(id: str):
        async with operation():
            c = connection(id)
            async with jobs.gate:
                idle(c)
                updated = s.connections.copy()
                del updated[id]
                s.save(connections=updated)
            s.changed()
            await forget(c)
        return state()

    @routes.post("/models/verify")
    async def verify_model(body: Verify):
        async with operation():
            c, _ = s.resolve(body.model)
            try:
                return await verify(s, jobs, body)
            except Exception as exc:
                code = classify(exc)
                if code not in (
                    "VALIDATION_ERROR",
                    "SEARCH_UNAVAILABLE",
                    "FILE_READER_UNAVAILABLE",
                    "DSH_TOOLS",
                ):
                    c.last_error = code
                    if code in ("DSH_AUTH", CHANGED):
                        c.error = code
                        c.verified = False
                    s.changed()
                raise

    router.include_router(routes)
    return page

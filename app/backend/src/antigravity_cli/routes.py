"""Workspace Antigravity management. No pass-through commands, endpoints or raw secrets."""

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field, SecretStr, ValidationError

from codex_programs.models import Cancel, Candidate, Line
from contracts import Contract, ModelCapability
from db import Fault, remote_request, require
from harness_versions import tasks
from harness_versions.models import Snapshot

from . import programs
from .client import classify
from .login import Login, remove_login
from .profiles import (
    AUTH,
    BUSY,
    CHANGED,
    HARNESS,
    MISSING,
    STORE,
    Alias,
    Connection,
    Digest,
    Id,
    Profile,
)
from .provider import AntigravityProvider
from .verification import Verify, verify
from .versions import Versions


class Choose(Contract):
    candidate_id: Digest | None = None
    path: str | None = Field(default=None, max_length=4096)


class Add(Contract):
    alias: Alias
    replace_id: Id | None = None


class Key(Add):
    key: SecretStr = Field(min_length=1, max_length=512)


class Reuse(Add):
    token: Digest


class Code(Contract):
    login_id: Id
    code: SecretStr = Field(min_length=1, max_length=4096)


class Change(Contract):
    alias: Alias | None = None
    enabled: bool | None = None


class Info(Contract):
    id: Id
    method: Literal["host", "private", "gemini_key"]
    alias: str
    enabled: bool
    error: str | None
    count: int
    verified: bool


class LoginState(Contract):
    state: Literal["pending", "idle", "expired"]
    url: str | None
    login_id: Id | None


class State(Contract):
    platform: str
    reader_ready: bool
    private_login: bool
    program: Candidate | None
    candidates: list[Candidate]
    error: str | None
    connections: list[Info]
    lan_enabled: bool
    lan_paused: bool
    paused_models: list[ModelCapability] | None
    login: LoginState
    versions: Snapshot


def register(router, jobs, service: AntigravityProvider, can_manage):
    s = service
    login = Login(s)
    page = Versions(jobs, s, login)
    tasks.register(router, page, HARNESS, can_manage)

    def authorize(request: Request):
        require(can_manage(request), "PERMISSION_DENIED", 403)
        require(not request.query_params, "VALIDATION_ERROR", 422)

    routes = APIRouter(
        prefix="/connection/antigravity", dependencies=[Depends(authorize)]
    )

    def remote_paused():
        return remote_request.get() and not s.target.lan_allowed

    def state():
        snapshot = page.snapshot()
        program = s.program if s.program and s.program.current else None
        issue = "VERSION_REVOKED" if s.revoked else s.error
        if not issue and s.program and not program:
            issue = "PROGRAM_CHANGED"
        current = snapshot.installation
        if current.stage == "idle" and (choices := page.plans().candidates(HARNESS)):
            current.total, current.downloaded = choices[0].sizes(
                s.root, s.settings.download_source
            )
            if 0 < current.downloaded < current.total:
                current.stage = "cancelled"
                current.source = "cache"
        return {
            "platform": s.target.owner.platform,
            # The remote picker excludes these models. Settings may still edit preferences.
            "paused_models": [
                ModelCapability.model_validate(m) for m in s.models.values()
            ]
            if remote_paused()
            else None,
            "reader_ready": bool(s.broker and s.broker.ready),
            "private_login": s.target.owner.platform in ("linux", "wsl2"),
            "program": program.public() if program else None,
            "candidates": [
                p.public()
                for p in s.candidates.values()
                if p.current
                and (HARNESS, p.version) not in s.catalog.denied
                and p != s.program
            ],
            "error": issue,
            "connections": [
                {
                    "id": c.id,
                    "method": c.profile.method,
                    "alias": c.profile.alias,
                    "enabled": c.profile.enabled,
                    "error": c.error or c.last_error,
                    "count": len(c.models),
                    "verified": c.verified,
                }
                for c in s.connections.values()
            ],
            "login": login.state(),
            "versions": snapshot,
            "lan_enabled": s.lan_allowed(),
            "lan_paused": not s.target.lan_allowed,
        }

    @asynccontextmanager
    async def operation(*, logging_in=False):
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
            except (ValidationError, ValueError):
                raise Fault("VALIDATION_ERROR", 422) from None
            except Exception as exc:  # noqa: BLE001 - sanitize provider failures at the boundary.
                raise Fault(classify(exc), 503) from None

    def connection(id: str):
        c = s.connections.get(id)
        if not c:
            raise Fault("NOT_FOUND", 404)
        return c

    def idle(c: Connection):
        prefix = f"agy:{c.id}:"
        require(
            not jobs.stopping
            and c.id not in s.refreshing
            and not jobs.using_model(lambda m: (m or "").startswith(prefix)),
            BUSY,
        )

    async def forget(c: Connection):
        await s.drop_all(c)
        remove_login(s.root, c.profile)

    async def add(profile: Profile, replace: str | None):
        old = connection(replace) if replace else None
        same = bool(
            old
            and old.profile.source == profile.source
            and (
                profile.identity == old.profile.identity
                if profile.identity
                else profile.key == old.profile.key
            )
        )
        if old:
            idle(old)
            profile = profile.model_copy(update={"enabled": old.profile.enabled})
            if same:
                profile = profile.model_copy(
                    update={"id": old.id, "verified_tools": old.profile.verified_tools}
                )
        for other in s.connections.values():
            if other is old:
                continue
            if profile.key:
                require(profile.key != other.profile.key, "ANTIGRAVITY_DUPLICATE", 409)
            else:
                require(
                    profile.identity != other.profile.identity,
                    "ANTIGRAVITY_DUPLICATE",
                    409,
                )
        c = Connection(profile)
        await s.inspect(c)
        if c.error and (old or c.error in (AUTH, CHANGED, "PERMISSION_DENIED")):
            raise Fault(c.error, 409)
        async with jobs.gate:
            s.selected()
            require(not jobs.stopping, BUSY)
            updated = s.connections.copy()
            if old:
                idle(old)
                updated.pop(old.id)
            updated[c.id] = c
            s.save(connections=updated)
        s.changed()
        if old:
            await forget(old)

    @routes.get("", response_model=State)
    async def status():
        if (
            not s.scanned
            and not remote_paused()
            and s.error == MISSING
            and not page.running
            and not s.operation.locked()
        ):
            async with operation():
                await s.scan()
        return state()

    @routes.post("/check", response_model=State)
    async def check():
        # A denied probe must not invalidate the host's current program.
        require(not remote_paused(), "PERMISSION_DENIED", 403)
        async with operation():
            await s.scan()
            await s.reload()
        return state()

    @routes.patch("/program", response_model=State)
    async def choose(body: Choose):
        require(
            (body.candidate_id is None) != (body.path is None), "VALIDATION_ERROR", 422
        )
        async with operation():
            require(not page.running and not jobs.busy(HARNESS), BUSY)
            if body.candidate_id:
                expected = s.candidates.get(body.candidate_id)
                require(expected and expected.current, "PROGRAM_CHANGED")
                candidates, _ = await programs.discover(
                    s.root, s.settings, s.target.owner, s.catalog
                )
                program = candidates.get(body.candidate_id)
                require(program and program == expected, "PROGRAM_CHANGED")
            elif body.path:
                candidates, _ = await programs.discover(
                    s.root, s.settings, s.target.owner, s.catalog, manual=body.path
                )
                program = next(iter(candidates.values()))
            else:
                program = None
            async with jobs.gate:
                require(not page.busy(locked=True) and not page.running, BUSY)
                await s.choose(program)
                login.preview = None
            await s.drop_all()
            if not program:
                await s.scan()
            await s.reload()
        return state()

    @routes.patch("/download-source", response_model=State)
    async def line(body: Line):
        async with operation():
            require(not page.running, BUSY)
            s.save(download_source=body.download_source)
        return state()

    @routes.post("/install", response_model=State)
    async def install(body: Contract | None = None):
        require(not login.pending and s.error != STORE, BUSY)
        page.start(HARNESS)
        return state()

    @routes.post("/install/cancel", response_model=State)
    async def cancel_install(body: Cancel):
        await page.request_cancel(body.task_id)
        return state()

    @routes.post("/login/preview")
    async def preview():
        async with operation():
            return await login.inspect()

    @routes.post("/login/reuse", response_model=State)
    async def reuse(body: Reuse):
        async with operation():
            await add(
                await login.reuse(body.token, body.alias.strip()), body.replace_id
            )
        return state()

    @routes.post("/login/start", response_model=State)
    async def start(body: Add):
        async with operation():
            if body.replace_id:
                idle(connection(body.replace_id))
            require(body.alias.strip(), "VALIDATION_ERROR", 422)
            await login.start(body.alias.strip(), body.replace_id)
        return state()

    @routes.post("/login/complete", response_model=State)
    async def complete(body: Code):
        async with operation(logging_in=True):
            require(body.login_id == login.identifier, CHANGED)
            success = False
            try:
                profile = await login.complete(
                    body.login_id, body.code.get_secret_value().strip()
                )
                await add(profile, login.replace_id)
                success = True
            finally:
                await login.cancel(keep=success)
        return state()

    @routes.delete("/login", response_model=State)
    async def cancel():
        async with operation(logging_in=True):
            await login.cancel()
        return state()

    @routes.post("/models/verify")
    async def check_tools(body: Verify):
        async with operation():
            return await verify(s, jobs, body)

    @routes.post("/connections", response_model=State)
    async def create(body: Key):
        async with operation():
            s.selected()
            await add(
                Profile(
                    method="gemini_key",
                    alias=body.alias.strip(),
                    key=body.key.get_secret_value().strip(),
                ),
                body.replace_id,
            )
        return state()

    @routes.patch("/connections/{id}", response_model=State)
    async def update(id: str, body: Change):
        async with operation():
            old = connection(id)
            require(
                body.alias is not None or body.enabled is not None,
                "VALIDATION_ERROR",
                422,
            )
            profile = Profile.model_validate(
                {**old.profile.model_dump(), **body.model_dump(exclude_none=True)}
            )
            if profile.enabled and not old.profile.enabled:
                s.selected()
                c = Connection(profile)
                await s.inspect(c)
                require(c.error != "PERMISSION_DENIED", "PERMISSION_DENIED", 403)
            else:
                c = old
            async with jobs.gate:
                before = c.profile
                c.profile = profile
                try:
                    s.save(connections={**s.connections, id: c})
                except BaseException:
                    c.profile = before
                    raise
            # Retire inactive sessions now. A turn already sent may finish,
            # while queued and subsequent turns still recheck the connection.
            s.changed()
        return state()

    @routes.delete("/connections/{id}", response_model=State)
    async def delete(id: str):
        async with operation():
            old = connection(id)
            async with jobs.gate:
                idle(old)
                updated = s.connections.copy()
                updated.pop(id)
                s.save(connections=updated)
            s.changed()
            await forget(old)
        return state()

    router.include_router(routes)
    return page

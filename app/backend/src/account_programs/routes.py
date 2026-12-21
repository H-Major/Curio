"""The explicit route table and system gateway classify every method."""

from fastapi import APIRouter, Request

from codex_programs.models import Cancel, Install, Line, Paths, Select
from db import require
from harness_plugins.registry import BUILTINS
from harness_versions.models import Check, Switch
from identity.admin import Match
from identity.contracts import Empty

from .models import (
    HARNESSES,
    HostState,
    PathSelection,
    SandboxSource,
    SandboxState,
    SandboxSummary,
    Versions,
)


def connection(api: APIRouter, programs, h):
    path = f"/connection/{h}"
    layout = BUILTINS.require(h).program
    if layout.paired:

        @api.patch(path + "/program", response_model=HostState)
        async def paths(request: Request, body: PathSelection | Paths):
            require(
                request.scope.get("curio.v2") or isinstance(body, Paths),
                "VALIDATION_ERROR",
                422,
            )
            return await programs.select(request.scope, h, body)

        @api.post(path + "/select", response_model=HostState)
        async def candidate(request: Request, body: Select):
            return await programs.select(request.scope, h, body)

        @api.post(path + "/install", response_model=Versions)
        async def install(request: Request, body: Empty | Install):
            require(
                request.scope.get("curio.v2") or isinstance(body, Install),
                "VALIDATION_ERROR",
                422,
            )
            target = (
                body.target
                if isinstance(body, Install)
                else programs.plans(h).install_target()
            )
            return await programs.run(request.scope, h, "install", target)
    else:

        @api.patch(path + "/program", response_model=HostState)
        async def program(request: Request, body: PathSelection):
            return await programs.select(request.scope, h, body)

        @api.post(path + "/install", response_model=Versions)
        async def install_program(request: Request, body: Empty):
            return await programs.run(request.scope, h, "install", layout.entry)

    @api.patch(path + "/download-source", response_model=HostState)
    async def source(request: Request, body: Line):
        return await programs.source(request.scope, h, body.download_source)

    @api.get(path + "/versions", response_model=Versions)
    async def versions(request: Request):
        return programs.versions(request.scope, h)

    @api.post(path + "/versions/check", response_model=Versions)
    async def refresh(request: Request, body: Check):
        return await programs.refresh(request.scope, h, body.trigger)

    @api.post(path + "/install/cancel", response_model=Versions)
    async def cancel(request: Request, body: Cancel):
        return await programs.cancel(request.scope, h, body.task_id)

    @api.post(path + "/versions/update", response_model=Versions)
    async def update(request: Request, body: Switch):
        return await programs.run(request.scope, h, "update", body.action_id)

    @api.post(path + "/versions/rollback", response_model=Versions)
    async def rollback(request: Request, body: Switch):
        return await programs.run(request.scope, h, "rollback", body.action_id)

    @api.post(path + "/uninstall", response_model=Versions)
    async def uninstall(request: Request, body: Switch):
        return await programs.run(request.scope, h, "uninstall", body.action_id)


def register(api: APIRouter, programs) -> None:
    for h in HARNESSES:
        connection(api, programs, h)

    @api.get("/admin/harnesses/{harness_id}/program", response_model=HostState)
    async def read(request: Request, harness_id: str):
        return programs.host(request.scope, harness_id)

    @api.post("/admin/harnesses/{harness_id}/program/check", response_model=HostState)
    async def check(request: Request, harness_id: str, body: Empty):
        return await programs.inspect(request.scope, harness_id)

    @api.get("/security/sandbox", response_model=SandboxState | SandboxSummary)
    async def sandbox_state(request: Request):
        return programs.security.view(request.scope)

    @api.patch("/security/sandbox", response_model=SandboxState)
    async def sandbox_source(
        request: Request, body: SandboxSource, match: Match = None
    ):
        return await programs.security.source(
            request.scope, match, body.download_source
        )

    @api.post("/security/sandbox/check", response_model=SandboxState)
    async def sandbox_check(request: Request, body: Empty):
        return await programs.security.check(request.scope)

    @api.post("/security/sandbox/install", response_model=SandboxState)
    async def sandbox_install(request: Request, body: Empty):
        return await programs.security.install(request.scope)

    @api.post("/security/sandbox/install/cancel", response_model=SandboxState)
    async def sandbox_cancel(request: Request, body: Empty):
        return await programs.security.cancel(request.scope)

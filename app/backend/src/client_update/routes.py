"""Only the host audience may manage an installed copy. No caller-supplied paths."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request, Response
from pydantic import Field

from contracts import Contract
from db import Fault, require

Key = Annotated[str, Field(pattern=r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$")]


class Check(Contract):
    automatic: bool = False


class DownloadPreference(Contract):
    auto_download: bool
    settings_revision: int = Field(ge=0)


class InstallPreference(Contract):
    auto_install: bool
    settings_revision: int = Field(ge=0)


class Target(Contract):
    candidate_id: Key


class Prepare(Target):
    automatic: bool = False


class Claim(Target):
    action: Literal["claim"]


class Receipt(Target):
    action: Literal["shown", "release"]
    lease_id: Key


class Cancel(Contract):
    confirmation_id: Key


class Install(Target, Cancel):
    pass


def register(router, auth):
    def updater(req):
        require(auth.updater and auth.updater.enabled, "NOT_FOUND", 404)
        return auth.updater

    @router.get("/client-update")
    async def snapshot(req: Request):
        return updater(req).snapshot()

    @router.patch("/client-update")
    async def preferences(req: Request, body: DownloadPreference | InstallPreference):
        service = updater(req)
        if isinstance(body, InstallPreference):
            return service.preference(
                body.settings_revision, "auto_install", body.auto_install
            )
        return service.preference(body.settings_revision, "auto", body.auto_download)

    @router.post("/client-update/check", status_code=202)
    async def check(req: Request, body: Check):
        service = updater(req)
        if body.automatic:
            service.check_automatically()
        else:
            service.trigger()
        return service.snapshot()

    @router.post("/client-update/download", status_code=202)
    async def download(req: Request, body: Target, response: Response):
        service = updater(req)
        service.match(body.candidate_id)
        if service.ready():
            response.status_code = 200
        else:
            service.download("manual")
        return service.snapshot()

    @router.post("/client-update/notice")
    async def notice(req: Request, body: Claim | Receipt):
        return updater(req).notice(body, req.scope["curio.principal"])

    @router.post("/client-update/prepare")
    async def prepare(req: Request, body: Prepare):
        return await updater(req).prepare(
            body.candidate_id, req.scope["curio.principal"], automatic=body.automatic
        )

    @router.post("/client-update/prepare/cancel")
    async def cancel(req: Request, body: Cancel):
        service = updater(req)
        service.cancel(body.confirmation_id, req.scope["curio.principal"])
        return service.snapshot()

    @router.post("/client-update/install", status_code=202)
    async def install(req: Request, body: Install, response: Response):
        service = updater(req)
        keys = req.headers.getlist("idempotency-key")
        require(keys, "PRECONDITION_REQUIRED", 428)
        try:
            require(
                len(keys) == 1 and str(UUID(keys[0])) == keys[0],
                "VALIDATION_ERROR",
                422,
            )
        except ValueError:
            raise Fault("VALIDATION_ERROR", 422) from None
        result = service.install(keys[0], body, req.scope["curio.principal"])
        if result["status"] not in service.active:
            response.status_code = 200
        return result

    @router.get("/client-update/operations/{operation_id}")
    async def operation(req: Request, operation_id: UUID):
        return updater(req).operation(str(operation_id))

"""Study routes. A network request reaches these only inside an account lease."""

import sqlite3
from types import SimpleNamespace

from fastapi import APIRouter, FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

import branch_sync
import catalog
import contracts as c
import project_export
from db import Fault, uid
from entry import failure
from http_compression import JsonEncoding, WorkspaceRoute
from identity.common import policy
from personal_credentials import VaultError
from personal_credentials.models import HARNESSES
from route_access import WORKSPACE, Audience, validate
from workspaces import personal, study


def validation_code(path: str, exc: RequestValidationError):
    if any(part in path for part in ("/drafts", "/uploads", "/attachments")):
        return "INVALID_ATTACHMENT_INPUT"
    if path.endswith(("/children", "/questions")):
        if any(
            "attachment" in str(error.get("loc", ""))
            or "draft" in str(error.get("loc", ""))
            or "draft_id" in str(error.get("msg", ""))
            for error in exc.errors()
        ):
            return "INVALID_ATTACHMENT_INPUT"
        if path.endswith("/children"):
            return "INVALID_ANCHOR"
    return "VALIDATION_ERROR"


def build(runtime=None):
    """Use the same route construction for startup checks, offline schema and users."""
    app = FastAPI(openapi_url=None, redirect_slashes=False)
    # Only the route declarations are read on the unbound schema instance.
    jobs = runtime.jobs if runtime else SimpleNamespace(db=None, store=None)
    app.state.json_encoding = JsonEncoding(True)
    app.state.jobs = jobs
    app.state.runtime = runtime
    app.state.ready = runtime is not None
    if runtime:
        app.state.identity = runtime.gateway.auth

    class RequireLease:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if not runtime or scope.get("curio.lease") is not runtime:
                raise Fault("PERMISSION_DENIED", 403)
            await self.app(scope, receive, send)

    app.add_middleware(RequireLease)

    @app.exception_handler(Fault)
    async def fault(req, exc):
        return failure(req.scope, exc)

    @app.exception_handler(VaultError)
    async def vault_error(req, exc):
        if exc.code in {"REVISION_CONFLICT", "NOT_FOUND"}:
            return failure(
                req.scope,
                Fault(exc.code, 409 if exc.code == "REVISION_CONFLICT" else 404),
            )
        return failure(req.scope, Fault("SERVICE_UNAVAILABLE", 503))

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return failure(req.scope, Fault(validation_code(req.url.path, exc), 422))

    @app.exception_handler(HTTPException)
    async def rejected(req, exc):
        return failure(
            req.scope,
            Fault(
                "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_ERROR",
                exc.status_code,
            ),
        )

    @app.exception_handler(Exception)
    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(SQLAlchemyError)
    async def internal(req, exc):
        return failure(req.scope, Fault("SERVICE_UNAVAILABLE", 503))

    router = APIRouter(
        prefix="/api/v1",
        route_class=WorkspaceRoute,
        responses={
            s: {"model": c.ApiErrorPayload}
            for s in (401, 403, 404, 409, 410, 413, 415, 422, 428, 429, 503, 507)
        },
    )
    register(router, jobs, runtime)
    app.include_router(router)
    validate(
        app,
        {k: v for k, v in WORKSPACE.items() if v.audience != Audience.DENY},
        exact=True,
    )
    return app


def register(router, jobs, runtime):
    catalog.register(router, jobs, runtime.wake if runtime else None)
    branch_sync.register(
        router, jobs, runtime.index if runtime else branch_sync.Index()
    )
    study.register(router, jobs)
    personal.register(router, runtime)

    @router.get("/branches/{id}/usage", response_model=c.UsageSnapshot)
    async def usage(id: str):
        def read(d):
            h = d.get("branches", id)["harness_id"]
            if runtime.gateway.tasks.enabled(jobs, h):
                return jobs.usage(d, id)
            return {
                "branch_id": id,
                "generation": 0,
                "context": {"seq": 0, "remaining_percent": None},
                "quota": {
                    "pool_id": h,
                    "seq": 0,
                    "five_hour_percent": None,
                    "week_percent": None,
                },
            }

        return await jobs.db.read(read)

    @router.get("/projects/{id}/export", response_class=FileResponse)
    async def download(id: str):
        handle = runtime.handle
        dest = handle.cfg.data / "exports" / f".project-{uid()}.json"
        try:
            await runtime.protected_read(
                project_export.export, handle.cfg.path, id, dest, owner_id=handle.owner
            )
            return study.ProjectDownload(
                dest,
                media_type="application/json",
                filename=f"curiotree-project-{id}.json",
            )
        except BaseException:
            dest.unlink(missing_ok=True)
            raise

    @router.get("/backups", response_model=list[c.BackupRecord])
    async def listing(req: Request):
        return await runtime.protected_read(
            runtime.backups(req.scope, "backup.list").list
        )

    @router.post("/backups", response_model=c.BackupRecord)
    async def backup(req: Request):
        return await runtime.protected_read(
            runtime.backups(req.scope, "backup.create").create
        )

    @router.post("/backups/{id}/restore", response_model=c.RestoreBackupResponse)
    async def restore(id: str, body: c.RestoreBackupRequest, req: Request):
        return await runtime.restore(req.scope, id)

    @router.websocket("/ws")
    async def socket(ws: WebSocket):
        await runtime.gateway.realtime.handle(
            ws, ws.scope["curio.principal"], runtime.handle, jobs
        )

    @router.get("/security/sandbox")
    async def read_sandbox():
        config = policy(runtime.gateway.auth.db)
        return {"mode": config["sandbox_mode"], "revision": config["revision"]}

    async def unavailable():
        raise Fault("HARNESS_UNAVAILABLE", 503)

    # M5 installs reviewed adapter handlers. No legacy host probe is reachable.
    for (method, template), rule in WORKSPACE.items():
        path = template.removeprefix("/api/v1")
        if (
            rule.audience != Audience.DENY
            and path.startswith(("/connection/", "/security/"))
            and (method, path) != ("GET", "/security/sandbox")
            and path != "/connection/{harness_id}/activation"
            and path not in {"/connection/" + h for h in (*HARNESSES, "fake")}
        ):
            router.add_api_route(path, unavailable, methods=[method], status_code=503)

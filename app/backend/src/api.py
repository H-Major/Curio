"""Network ASGI factory. Only the dedicated listeners provide an entry identity."""

import asyncio
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from db import ROOT, Fault, Settings
from entry import Boundary, Distribution, failure
from identity import accounts, admin, policy
from identity.core import Identity, console_setup
from route_access import SYSTEM, validate
from workspaces.gateway import Gateway
from workspaces.service import Workspaces


def build(
    *,
    settings: Settings | None = None,
    dist: Path | None = None,
    tunnel_configured: bool = False,
    clock: Callable[[], float] = time.time,
    display_setup: Callable[[str], None] = console_setup,
) -> FastAPI:
    cfg = settings or Settings()
    root = dist or ROOT.parent / "frontend/dist"
    auth = Identity(cfg, clock, tunnel_configured)
    workspaces = Workspaces(auth)
    gateway = Gateway(auth, workspaces.registry)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        validate(app, SYSTEM, exact=True)
        gateway.start()
        app.state.dist = await asyncio.to_thread(Distribution.load, root)
        if app.state.dist is None:
            yield
            return
        maintenance = None
        try:
            await asyncio.to_thread(auth.start)
            await workspaces.start()
            if auth.unclaimed:
                auth.issue_setup(display_setup)
            maintenance = asyncio.create_task(auth.maintain())
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            gateway.shutdown()
            if maintenance:
                maintenance.cancel()
                await asyncio.gather(maintenance, return_exceptions=True)
            try:
                await workspaces.close()
            finally:
                await asyncio.to_thread(auth.close)
            app.state.dist = None

    app = FastAPI(
        title="CurioTree", lifespan=lifespan, openapi_url=None, redirect_slashes=False
    )
    app.state.ready = False
    app.state.identity = auth
    app.state.workspaces = workspaces
    app.state.gateway = gateway
    app.state.public_allowed = auth.public_allowed
    app.add_middleware(Boundary, port=cfg.port, tunnel_configured=tunnel_configured)

    @app.exception_handler(Fault)
    async def rejected(req: Request, exc: Fault) -> JSONResponse:
        return failure(req.scope, exc)

    @app.exception_handler(RequestValidationError)
    async def invalid(req: Request, exc: RequestValidationError) -> JSONResponse:
        return failure(req.scope, Fault("VALIDATION_ERROR", 422))

    @app.get(
        "/api/v1/health/ready",
        status_code=204,
        responses={503: {"description": "Not ready"}},
    )
    async def ready():
        return Response(status_code=204 if app.state.ready else 503)

    app.include_router(accounts.routes(auth))
    app.include_router(admin.routes(auth))
    app.include_router(policy.routes(auth))
    return app

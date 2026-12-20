"""Network ASGI factory. Only the dedicated listeners provide an entry identity."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

from db import ROOT, Settings
from entry import Boundary, Distribution
from records import error
from route_access import SYSTEM, validate


def build(
    *,
    settings: Settings | None = None,
    dist: Path | None = None,
    tunnel_configured: bool = False,
) -> FastAPI:
    cfg = settings or Settings()
    root = dist or ROOT.parent / "frontend/dist"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        validate(app, SYSTEM, exact=True)
        app.state.dist = await asyncio.to_thread(Distribution.load, root)
        app.state.ready = app.state.dist is not None
        try:
            yield
        finally:
            app.state.ready = False
            app.state.dist = None

    app = FastAPI(
        title="CurioTree", lifespan=lifespan, openapi_url=None, redirect_slashes=False
    )
    app.state.ready = False
    app.state.public_allowed = lambda host: False
    app.add_middleware(Boundary, port=cfg.port, tunnel_configured=tunnel_configured)

    @app.get(
        "/api/v1/health/ready",
        status_code=204,
        responses={503: {"description": "Not ready"}},
    )
    async def ready():
        return Response(status_code=204 if app.state.ready else 503)

    @app.get("/api/v1/auth/session")
    async def session():
        return JSONResponse(error("SERVICE_UNAVAILABLE"), 503)

    return app

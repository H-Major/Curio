"""Network ASGI factory. Only the dedicated listeners provide an entry identity."""

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import account_programs
import app_paths
import client_update.routes
import speech.routes
from account_programs.automatic import Automatic
from contracts import error_responses
from db import Fault, Settings
from entry import Boundary, failure
from frontend import FrontendProvider, ProductionFrontend
from identity import accounts, admin, demo, policy
from identity import contracts as dto
from identity.common import audit
from identity.core import Identity
from remote import routes as remote_routes
from remote.supervisor import Supervisor
from route_access import SYSTEM, validate
from workspaces.gateway import Gateway
from workspaces.service import Workspaces


def build(
    *,
    settings: Settings | None = None,
    dist: Path | None = None,
    frontend: FrontendProvider | None = None,
    tunnel_configured: bool = False,
    tunnel_port: int | None = None,
    clock: Callable[[], float] = time.time,
    release_session=None,
    request_shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    if frontend is not None and dist is not None:
        raise ValueError("Choose one frontend source")
    ui = (
        frontend
        if frontend is not None
        else ProductionFrontend(dist or app_paths.frontend_dist())
    )
    auth = Identity(
        cfg,
        clock,
        tunnel_configured,
        tunnel_port=tunnel_port,
        shutdown_enabled=request_shutdown is not None and app_paths.packaged(),
    )
    shutdown_pending = False
    workspaces = Workspaces(auth)
    voice = speech.routes.Speech(cfg.data / "speech-models")
    gateway = Gateway(auth, workspaces.registry, voice.models.status)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        validate(app, SYSTEM, exact=True)
        async with AsyncExitStack() as stack:
            stack.push_async_callback(ui.close)
            stack.push_async_callback(voice.close)
            await ui.start()
            if ui.ready:
                await stack.enter_async_context(services(app))
            yield

    @asynccontextmanager
    async def services(app: FastAPI):
        gateway.start()
        automatic = Automatic(gateway)
        maintenance = None
        try:
            if release_session:
                auth.updater = client_update.create(release_session, auth, gateway, workspaces)
                if auth.updater:
                    await auth.updater.preflight()
            await asyncio.to_thread(auth.start)
            await gateway.programs.start()
            gateway.driver.start()
            registered = await workspaces.start()
            if auth.updater:
                auth.updater.started(registered)
            maintenance = asyncio.create_task(auth.maintain())
            app.state.ready = True
            gateway.connections.refresh.start(registered, workspaces.registry)
            workspaces.admin_ready = automatic.start
            await automatic.start(registered)
            await remote.start()
            for user in workspaces.inbox:
                if auth.db.execute(
                    "SELECT 1 FROM users WHERE id=? AND role='admin' AND is_demo=0 AND state='active'",
                    (user,),
                ).fetchone():
                    await workspaces.registry.resume_mail(user)
            yield
        finally:
            app.state.ready = False
            if auth.updater:
                await auth.updater.close()
            await remote.close()
            gateway.shutdown()
            workspaces.admin_ready = None
            await automatic.close()
            if maintenance:
                maintenance.cancel()
                await asyncio.gather(maintenance, return_exceptions=True)
            try:
                try:
                    await gateway.connections.close()
                finally:
                    await workspaces.close()
            finally:
                try:
                    await gateway.programs.close()
                finally:
                    await asyncio.to_thread(auth.close)

    app = FastAPI(
        title="Curio", lifespan=lifespan, openapi_url=None, redirect_slashes=False
    )
    app.state.ready = False
    app.state.frontend = ui
    app.state.identity = auth
    app.state.speech = voice
    app.state.workspaces = workspaces
    app.state.gateway = gateway
    app.state.public_allowed = auth.public_allowed
    app.add_middleware(
        Boundary, port=cfg.port, https=cfg.https, tunnel_configured=auth.tunnel
    )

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
        return Response(status_code=204 if app.state.ready and ui.ready else 503)

    # Register directly, as for workspaces. Nested routers otherwise rebuild
    # every request and error validator when enumerating the permission table.
    router = app.router
    prefix, responses = router.prefix, router.responses
    router.responses = error_responses()
    router.prefix = "/api/v1/auth"
    accounts.register(router, auth)
    router.prefix = "/api/v1/admin"
    admin.register(router, auth)
    client_update.routes.register(router, auth)

    def signal_shutdown(callback: Callable[[], None]):
        nonlocal shutdown_pending
        try:
            callback()
        except OSError:
            shutdown_pending = False
            logging.getLogger(__name__).error("无法写入本机停服指令。")

    @router.post("/shutdown", status_code=202, response_model=dto.Stopping)
    async def shutdown(req: Request, _body: dto.Empty):
        nonlocal shutdown_pending
        if (
            not auth.shutdown_enabled or not app_paths.packaged() or request_shutdown is None
        ):
            raise Fault("NOT_FOUND", 404)
        async with auth.write(req.scope) as (db, now):
            if not shutdown_pending:
                audit(db, req.scope, now, "host.shutdown")
        if not shutdown_pending:
            shutdown_pending = True
            # Let the response leave before notifying the listener, even if the
            # client disconnects as the request is being accepted.
            asyncio.get_running_loop().call_later(0.15, signal_shutdown, request_shutdown)
        return {"status": "stopping"}

    router.prefix = "/api/v1"
    speech.routes.register(router, voice)
    policy.register(router, auth)
    demo.register(router, gateway)
    account_programs.register(router, gateway.programs)
    router.prefix, router.responses = prefix, responses
    remote = Supervisor(app, request_shutdown)
    app.state.remote = remote
    gateway.remote = remote
    remote_routes.register(router, remote)
    return app

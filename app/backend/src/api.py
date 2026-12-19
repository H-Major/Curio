import asyncio
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

import branch_sync as sync_reads
import catalog
import contracts as c
import drafts
import lifecycle
import model_settings
import preview
import project_export
import records
from antigravity_cli import routes as antigravity_routes
from antigravity_cli.provider import AntigravityProvider
from attachments import (
    STREAM_CHUNK_BYTES,
    BlobStore,
    ToolEnv,
    sniff_and_validate,
)
from codex import CodexAcpProvider, auth_revision
from codex_programs import routes as program_routes
from codex_programs.manager import Programs
from commands import recover
from db import (
    ROOT,
    Database,
    Fault,
    Settings,
    access_check,
    migrate,
    remote_request,
    require,
    uid,
)
from dsh_cli import routes as dsh_routes
from dsh_cli.provider import DshProvider
from harness_versions.catalog import Catalog
from http_compression import ROUTES as ENCODED_READS
from http_compression import JsonEncoding, WorkspaceRoute
from login import (
    CodexLogin,
    has_valid_host_credentials,
    host_auth_file,
    initialize_credentials,
)
from maintenance import (
    PROGRAM_PATHS,
    Backups,
    codex_auth_mode,
    preferences,
    remove_program_paths,
)
from opencode import routes as opencode_routes
from opencode.provider import OpenCodeAcpProvider
from providers import FakeAgentProvider
from public_domains import PublicDomains, UpdatePublicDomains
from reader_broker import ReaderBroker
from sandbox import routes as sandbox_routes
from sandbox.policy import Sandbox
from scheduler import Scheduler

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Match = Annotated[int, Header(alias="If-Match")]

ATTACHMENT_CONTENT_CSP = "sandbox; default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"


class ProjectDownload(FileResponse):
    """Remove the private export even if a client disconnects during transmission."""

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)


def failure(code, status):
    return JSONResponse(records.error(code), status_code=status)


def _is_attachment_content_path(path: str) -> bool:
    return (
        path.startswith("/api/v1/branches/")
        and "/attachments/" in path
        and path.endswith("/content")
    )


def build(
    cfg=None,
    provider=None,
    *,
    adapters=(),
    session_cookie: str | None = None,
    compression: bool = True,
    branch_sync: bool = True,
):
    cfg = cfg or Settings()
    tool_env = ToolEnv.detect(cfg)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, tool_env, timeout=cfg.reader_timeout)
    db = Database(cfg)
    provider = provider or (
        FakeAgentProvider(tool_env)
        if cfg.provider == "fake"
        else CodexAcpProvider(tool_env)
    )
    versions = Catalog(cfg.data)
    oc = next((p for p in adapters if p.harness_id == "opencode"), None)
    if oc is None:
        oc = OpenCodeAcpProvider(cfg.data, broker, catalog=versions)
        adapters = (*adapters, oc)
    sandbox = (
        oc.target.owner if isinstance(oc, OpenCodeAcpProvider) else Sandbox(cfg.data)
    )
    agy = next((p for p in adapters if p.harness_id == "antigravity"), None)
    if agy is None:
        agy = AntigravityProvider(cfg.data, broker, sandbox=sandbox)
        adapters = (*adapters, agy)
    dsh = next((p for p in adapters if p.harness_id == "dsh"), None)
    if dsh is None:
        dsh = DshProvider(cfg.data, broker, sandbox=sandbox)
        adapters = (*adapters, dsh)
    jobs = Scheduler(
        db, provider, adapters=adapters, store=store, broker=broker, tool_env=tool_env
    )
    db.publish = jobs.emit
    wake = asyncio.Event()
    readers = set()
    exports = cfg.data / "exports"
    hosts = {
        f"{h}:{p}"
        for h in ("localhost", "127.0.0.1")
        for p in {cfg.port, cfg.frontend_port}
    }
    origins = {"http://" + host for host in hosts}
    local_origins = origins.copy()
    programs = Programs(cfg.data, versions)
    login = CodexLogin(cfg.codex_home)
    if isinstance(provider, CodexAcpProvider):
        provider.app_auth_file = login.home / "auth.json"
    lan_urls = [
        f"http://{address}:{cfg.frontend_port}" for address in cfg.lan_addresses
    ]
    origins.update(lan_urls)
    lan_access_enabled = True
    current_auth_mode = "app"
    host_probe_cache: tuple[tuple[int, int, int] | None, str, str, bool] | None = None
    domains_path = cfg.data / "public-domains.json"
    public = PublicDomains.load(domains_path)
    remote_sockets: dict[asyncio.Queue, str] = {}
    cookie = session_cookie or secrets.token_urlsafe(32)
    backups = Backups(cfg, store)

    refresh_requested = asyncio.Event()
    refresh_origins: set[bool] = set()

    def request_refresh(remote: bool):
        refresh_origins.add(remote)
        refresh_requested.set()

    def capabilities_changed():
        jobs.emit({"type": "capabilities.changed"})

    def sandbox_changed():
        if isinstance(oc, OpenCodeAcpProvider):
            oc.sync()
            oc.on_usage()
        if isinstance(agy, AntigravityProvider):
            agy.sync()
            agy.on_usage()
        if isinstance(dsh, DshProvider):
            dsh.sync()
            dsh.on_usage()
        capabilities_changed()

    sandbox.on_change = sandbox_changed

    def use_programs():
        if not isinstance(provider, CodexAcpProvider):
            return
        provider.selection = programs.selection
        provider.program_problem = None
        if programs.selection.blocked:
            provider.program_problem = "当前程序已停用，请在连接页选择可用版本。"
        elif programs.load_error:
            provider.program_problem = (
                "请检查本机 Codex 设置与独立登录目录，修复后重启服务。"
            )
        elif programs.candidates:
            provider.program_problem = "已选的 Codex 路径失效，请在连接页确认替代程序。"
        elif not programs.selection.cli:
            provider.program_problem = (
                "未找到可用的 Codex，请在连接页指定本机程序或按需安装。"
            )
        elif not programs.selection.adapter:
            provider.program_problem = "请在连接页准备 Codex 连接组件（codex-acp）。"

    def sync_provider_auth_file(mode: str) -> str:
        if isinstance(provider, CodexAcpProvider):
            if mode == "reuse" and (
                not programs.selection.valid() or has_valid_host_credentials(login.home)
            ):
                provider.auth_file = host_auth_file()
                return "reuse"
            provider.auth_file = login.home / "auth.json"
        return "app"

    def current_host_probe_key(
        prefs: dict,
    ) -> tuple[tuple[int, int, int] | None, str, str]:
        return (
            auth_revision(host_auth_file()),
            str(programs.revision),
            str(host_auth_file()),
        )

    async def refresh_host_probe(prefs: dict, *, force: bool = False) -> bool:
        nonlocal host_probe_cache
        if (
            not isinstance(provider, CodexAcpProvider)
            or not programs.selection.valid()
            or remote_request.get()
        ):
            return False
        if not has_valid_host_credentials(login.home):
            host_probe_cache = None
            return False
        key = current_host_probe_key(prefs)
        if not force and host_probe_cache is not None and host_probe_cache[:3] == key:
            return host_probe_cache[3]
        valid = await provider.probe_auth(prefs, host_auth_file())
        host_probe_cache = (*key, valid)
        return valid

    async def probe(target, prefs):
        try:
            await target.check(prefs)
        except Exception:  # noqa: BLE001 - isolate adapter startup failures
            target.caps.update(
                connection_status="error",
                auth_status="unknown",
                connection_message="连接检测失败",
            )
        jobs.pools[target.harness_id].quota["supported_usage_fields"] = target.caps[
            "supported_usage_fields"
        ]

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(backups.recover_interrupted_restore)
        await asyncio.to_thread(migrate, cfg.path)
        jobs.stopping = False
        await db.read(lifecycle.validate)
        if isinstance(provider, CodexAcpProvider):
            await db.call(remove_program_paths, programs)
        prefs = await db.call(recover)
        await lifecycle.sweep(jobs)
        exports.mkdir(mode=0o700, exist_ok=True)
        for stale in exports.glob(".project-*.json"):
            stale.unlink(missing_ok=True)
        nonlocal lan_access_enabled, current_auth_mode, host_probe_cache
        lan_access_enabled = bool(prefs.get("lan_access_enabled", True))
        await store.startup_sweep(db)
        if isinstance(provider, CodexAcpProvider):
            try:
                initialize_credentials(login.home)
            except (OSError, RuntimeError):
                # A conflicting or inaccessible login directory blocks only Codex.
                programs.block()
            await programs.check()
            use_programs()
            saved_mode = await db.read(codex_auth_mode)
            current_auth_mode = sync_provider_auth_file(saved_mode)
            if saved_mode == "reuse" and current_auth_mode != "reuse":
                await db.call(codex_auth_mode, "app")
        await asyncio.gather(broker.start(), sandbox.ensure())
        if isinstance(provider, CodexAcpProvider):
            provider.reader_ready = broker.ready
        await asyncio.gather(*(probe(p, prefs) for p in jobs.providers.values()))
        if isinstance(provider, CodexAcpProvider):
            if (
                current_auth_mode == "reuse"
                and programs.selection.valid()
                and provider.caps.get("auth_status") == "unauthenticated"
            ):
                host_probe_cache = (*current_host_probe_key(prefs), False)
                current_auth_mode = await db.call(codex_auth_mode, "app")
                provider.auth_file = login.home / "auth.json"
                provider.caps["connection_message"] = (
                    "本机已有 Codex 登录已失效，请新建独立凭据或重新登录。"
                )
            elif provider.caps.get("auth_status") != "authenticated":
                await refresh_host_probe(prefs)

        async def refresh_quota():
            while True:
                with suppress(TimeoutError):
                    await asyncio.wait_for(refresh_requested.wait(), 60)
                refresh_requested.clear()
                # Remote requests cannot borrow the authority of a local socket
                # that happens to be listening on the same instance.
                remote_only = (
                    False not in refresh_origins
                    if refresh_origins
                    else all(q in remote_sockets for q in jobs.listeners)
                )
                refresh_origins.clear()
                if jobs.listeners and not jobs.stopping:
                    if (
                        isinstance(provider, CodexAcpProvider)
                        and login.state != "pending"
                        and not remote_only
                    ):
                        await jobs.maintain_credentials()
                    token = remote_request.set(remote_only)
                    try:
                        await asyncio.gather(
                            *(p.refresh() for p in jobs.providers.values()),
                            return_exceptions=True,
                        )
                    finally:
                        remote_request.reset(token)

        async def expire_uploads():
            while True:
                await asyncio.sleep(30)
                if not jobs.stopping:
                    with suppress(Exception):
                        await db.call(drafts.expire_stale_uploads, cfg.upload_timeout)

        scanner = asyncio.create_task(lifecycle.worker(jobs, wake))
        flush = asyncio.create_task(jobs.flush())
        quota = asyncio.create_task(refresh_quota())
        reaper = asyncio.create_task(expire_uploads())
        sandbox_monitor = asyncio.create_task(security_page.watch())
        program_monitor = asyncio.create_task(connection_page.watch())
        try:
            yield
        finally:
            await login.cancel()
            scanner.cancel()
            flush.cancel()
            quota.cancel()
            reaper.cancel()
            sandbox_monitor.cancel()
            program_monitor.cancel()
            await asyncio.gather(
                scanner,
                flush,
                quota,
                reaper,
                sandbox_monitor,
                program_monitor,
                return_exceptions=True,
            )
            await connection_page.close()
            if oc_page:
                await oc_page.close()
            if agy_page:
                await agy_page.login.cancel()
                await agy_page.close()
            if dsh_page:
                await dsh_page.login.cancel()
                await dsh_page.close()
            await versions.close()
            await security_page.close()
            await jobs.stop()
            await broker.close()
            await db.engine.dispose()

    app = FastAPI(lifespan=lifespan, title="CurioTree")
    index = sync_reads.Index()
    jobs.on_revoke = index.invalidate
    app.state.branch_index = index
    app.state.json_encoding = JsonEncoding(compression)
    app.state.jobs = jobs
    app.state.store = store
    app.state.broker = broker
    app.state.sandbox = sandbox

    async def library_header(library: Annotated[str, Header(alias="X-Library-Id")]):
        require(library, "LIBRARY_CHANGED")

    class WorkspaceRouter(APIRouter):
        def add_api_route(self, path, endpoint, **kwargs):
            if not path.startswith(("/settings", "/connection", "/security/")) and set(
                kwargs.get("methods") or ()
            ) & {"POST", "PUT", "PATCH", "DELETE"}:
                kwargs["dependencies"] = [
                    *(kwargs.get("dependencies") or ()),
                    Depends(library_header),
                ]
            if self.prefix + path in ENCODED_READS and "GET" in (
                kwargs.get("methods") or ()
            ):
                kwargs["responses"] = {
                    **(kwargs.get("responses") or {}),
                    406: {"description": "No acceptable response encoding"},
                }
            return super().add_api_route(path, endpoint, **kwargs)

    router = WorkspaceRouter(
        route_class=WorkspaceRoute,
        prefix="/api/v1",
        responses={
            s: {"model": c.ApiErrorPayload}
            for s in (403, 404, 409, 410, 413, 415, 422, 503, 507)
        },
    )

    def is_remote_request(req) -> bool:
        return (
            req.headers.get("host") not in hosts
            or req.headers.get("x-curio-remote", "0") != "0"
            or req.headers.get("origin") not in (None, *local_origins)
            or not req.client
            or req.client.host
            not in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "testclient")
        )

    def close_remote_sockets(removed: set[str] | None = None) -> None:
        index.invalidate(remote=True, hosts=removed)
        for q, host in list(remote_sockets.items()):
            if removed is not None and host not in removed:
                continue
            while not q.empty():
                q.get_nowait()
            with suppress(asyncio.QueueFull):
                q.put_nowait(None)

    def is_local_origin_request(request: Request) -> bool:
        return request.headers.get("origin") in local_origins and not is_remote_request(
            request
        )

    def allowed_request(req):
        if not lan_access_enabled and is_remote_request(req):
            return False
        if req.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return False
        host = req.headers.get("host")
        origin = req.headers.get("origin")
        if host in hosts:
            return origin is None or origin in origins
        # A loopback tunnel must never grant local privileges, even on GETs
        # without Origin. Bind writes and socket upgrades to this exact host.
        return host in public.domains and (
            origin == f"https://{host}"
            or (origin is None and req.scope.get("method") in ("GET", "HEAD"))
        )

    def authenticated(req):
        return secrets.compare_digest(
            req.cookies.get("curio", "").encode(), cookie.encode()
        )

    @app.middleware("http")
    async def security(req, call_next):
        branch_page = req.method == "GET" and (
            req.url.path.startswith("/projects/")
            or req.url.path.startswith("/trees/")
            and "/branches/" in req.url.path
        )
        bootstrap = (
            branch_page
            or req.method == "GET"
            and req.url.path
            in (
                "/",
                "/api/v1/settings",
                "/api/v1/capabilities",
                "/api/v1/trees",
                "/api/v1/projects",
                "/docs",
                "/openapi.json",
            )
        )
        if not allowed_request(req) or not (bootstrap or authenticated(req)):
            return failure("PERMISSION_DENIED", 403)
        if jobs.stopping:
            return failure("BRANCH_BUSY", 409)
        check = (
            catalog.workspace_guard(
                req.url.path, req.method, req.headers.get("x-library-id")
            )
            if req.url.path.startswith("/api/v1/")
            else None
        )
        origin_token = remote_request.set(is_remote_request(req))
        token = access_check.set(check)
        generation = index.generation
        try:
            if check and req.method not in ("GET", "HEAD"):
                await db.read(lambda d: None)
            response = await call_next(req)
            # A read may still be hashing or encoding when its library or access changes.
            if (
                req.method == "GET"
                and response.status_code == 200
                and generation != index.generation
            ):
                require(allowed_request(req), "PERMISSION_DENIED", 403)
                if check:
                    await db.read(lambda d: None)
        except Fault as exc:
            return failure(exc.code, exc.status)
        except Exception:  # noqa: BLE001 - never expose or log provider/SQL payloads
            return failure("UNKNOWN_ERROR", 500)
        finally:
            access_check.reset(token)
            remote_request.reset(origin_token)
        if bootstrap:
            response.set_cookie(
                "curio",
                cookie,
                httponly=True,
                samesite="strict",
                secure=req.headers.get("host") in public.domains,
            )
        if _is_attachment_content_path(req.url.path) and response.status_code == 200:
            # Preserve attachment-specific sandbox CSP & private no-store headers;
            # do not set X-Frame-Options: DENY so same-origin sandboxed PDF iframe works.
            return response
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        if req.url.path == "/" or branch_page:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; frame-src 'self' blob:; object-src 'none'; frame-ancestors 'none'"
            )
        return response

    @app.exception_handler(Fault)
    async def fault(req, exc):
        return failure(exc.code, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        path = req.url.path
        if "/drafts" in path or "/uploads" in path or "/attachments" in path:
            return failure("INVALID_ATTACHMENT_INPUT", 422)
        if "children" in path:
            errs = exc.errors()
            if any(
                "attachment" in str(e.get("loc", ""))
                or "draft" in str(e.get("loc", ""))
                or "draft_id" in str(e.get("msg", ""))
                for e in errs
            ):
                return failure("INVALID_ATTACHMENT_INPUT", 422)
            return failure("INVALID_ANCHOR", 422)
        if "questions" in path:
            errs = exc.errors()
            if any(
                "attachment" in str(e.get("loc", ""))
                or "draft" in str(e.get("loc", ""))
                or "draft_id" in str(e.get("msg", ""))
                for e in errs
            ):
                return failure("INVALID_ATTACHMENT_INPUT", 422)
        return failure("VALIDATION_ERROR", 422)

    @app.exception_handler(HTTPException)
    async def http_error(req, exc):
        return failure(
            "NOT_FOUND" if exc.status_code == 404 else "UNKNOWN_ERROR", exc.status_code
        )

    catalog.register(router, jobs, wake, branch_sync=branch_sync)
    sync_reads.register(router, jobs, index)

    def local_management(request):
        return (
            not is_remote_request(request)
            if request.method == "GET"
            else is_local_origin_request(request)
        )

    def workspace_management(request: Request) -> bool:
        # Middleware already checked the session, access switch, Host and Origin.
        # Browsers may omit Origin on reads, but never accept an originless write.
        return request.method == "GET" or request.headers.get("origin") is not None

    security_page = sandbox_routes.register(
        router, sandbox, broker, provider, local_management
    )
    oc_page = None
    if isinstance(oc, OpenCodeAcpProvider):
        oc.catalog = versions
        oc.lan_allowed = lambda: lan_access_enabled
        oc.on_capabilities = capabilities_changed
        # Same-origin browser GETs may omit Origin. Mutations always require
        # an explicit local Origin in addition to the authenticated session.
        oc_page = opencode_routes.register(router, jobs, oc, local_management)
        app.state.opencode_versions = oc_page
    agy_page = None
    if isinstance(agy, AntigravityProvider):
        agy.lan_allowed = lambda: lan_access_enabled
        agy.on_capabilities = capabilities_changed
        agy_page = antigravity_routes.register(router, jobs, agy, workspace_management)
        app.state.antigravity_versions = agy_page

    dsh_page = None
    if isinstance(dsh, DshProvider):
        dsh.lan_allowed = lambda: lan_access_enabled
        dsh.on_capabilities = capabilities_changed
        dsh_page = dsh_routes.register(router, jobs, dsh, workspace_management)
        app.state.dsh_versions = dsh_page

    def remote_usage(snapshot):
        if isinstance(oc, OpenCodeAcpProvider):
            snapshot = oc.remote_usage(snapshot)
        if isinstance(agy, AntigravityProvider):
            snapshot = agy.remote_usage(snapshot)
        return snapshot

    def revocations_changed():
        # Retire eligibility, not in-flight work. No login, model call or reselection.
        if isinstance(provider, CodexAcpProvider) and programs.selection.blocked:
            provider.program_problem = "当前程序已停用，请在连接页选择可用版本。"
            provider.caps.update(
                connection_status="disconnected",
                connection_message=provider.program_problem,
            )
            for model in provider.caps["models"]:
                model["available"] = False
        if isinstance(oc, OpenCodeAcpProvider) and oc.revoked:
            oc.program_error = "VERSION_REVOKED"
            oc.sync()
        capabilities_changed()

    versions.notify = revocations_changed

    @router.patch("/branches/{id}/preferences", response_model=c.NodePreference)
    async def preference(id: str, body: c.NodePreference):
        def update(d):
            node = d.get("branches", id)
            harness = (
                body.harness_id if body.harness_id is not None else node["harness_id"]
            )
            if harness != node["harness_id"]:
                require(
                    node["parent_id"] is None
                    and not d.value("select 1 from messages where branch_id=?", id),
                    "HARNESS_MISMATCH",
                    422,
                )
            target = jobs.resolve(harness)
            require(
                body.preference_revision == node["preference_revision"],
                "PREFERENCE_CONFLICT",
            )
            jobs.check_visible(target, preferences(d), body.model)
            target.validate(body.model, body.effort)
            revision = body.preference_revision + 1
            d.update(
                "branches",
                id,
                harness_id=harness,
                next_model=body.model,
                next_effort=body.effort,
                preference_revision=revision,
            )
            return {
                "harness_id": harness,
                "model": body.model,
                "effort": body.effort,
                "preference_revision": revision,
            }

        result = await db.call(update)
        for harness, pool in jobs.pools.items():
            if harness != result["harness_id"]:
                # A blank root may still be subscribed to its previous quota pool.
                pool.context.pop(id, None)
                pool.selected.pop(id, None)
            elif id in pool.context:
                pool.select(id, body.model)
        return result

    @router.get("/trees/{id}", response_model=c.TreeDetail)
    async def tree(id: str):
        return await db.read(records.tree, id, jobs.pending)

    @router.patch("/branches/{id}", response_model=c.RenameBranchResponse)
    async def rename_branch(id: str, body: c.RenameRequest):
        data = await db.call(records.rename, "branches", id, body.title, body.revision)
        if id in jobs.title_tasks:
            jobs.title_tasks[id].cancel()
        if data["revision"] != body.revision:
            jobs.changed(data["tree_id"], data["revision"])
        return data

    @router.delete("/branches/{id}", status_code=204)
    async def delete_branch(id: str, revision: Match):
        await jobs.delete("branches", id, revision)

    @router.get("/branches/{id}", response_model=c.BranchDetail)
    async def branch(id: str):
        return await db.read(
            lambda d: records.PathView(d, id).branch(lambda r: jobs.snapshot(r, d))
        )

    @router.get("/branches/{branch_id}/preview", response_model=c.BranchPreview)
    async def branch_preview(branch_id: str):
        return await db.read(preview.read, branch_id, jobs.snapshot)

    @router.get("/versions/{id}", response_model=c.VersionLookupResponse)
    async def version(
        id: str,
        library: Annotated[
            str | None, Header(alias="X-Library-Id", min_length=1)
        ] = None,
    ):
        return await db.read(records.lookup, id, jobs.snapshot if library else None)

    @router.post(
        "/branches/{id}/children",
        status_code=202,
        response_model=c.CreateChildBranchAccepted,
    )
    async def child(id: str, body: c.CreateChildBranchRequest, key: Key):
        return await jobs.submit(
            "children", id, body.model_dump(exclude_none=True), key
        )

    @router.get("/requests/{id}", response_model=c.AsyncRequestStatus)
    async def request(id: str):
        return await db.read(jobs.request, id)

    @router.post("/requests/{id}/cancel", response_model=c.AsyncRequestStatus)
    async def cancel_prepare(id: str):
        return await jobs.cancel_request(id)

    @router.post(
        "/branches/{id}/questions",
        status_code=202,
        response_model=c.SubmitQuestionAccepted,
    )
    async def question(id: str, body: c.SubmitQuestionRequest, key: Key):
        return await jobs.submit(
            "questions", id, body.model_dump(exclude_unset=True), key
        )

    async def rerun(op, i, data, key):
        result = await jobs.submit(op, i, data, key)
        return {k: result[k] for k in ("run_id", "branch_id", "answer_version_id")}

    @router.post(
        "/messages/{id}/regenerate",
        status_code=202,
        response_model=c.RegenerateAccepted,
    )
    async def regenerate(id: str, body: c.RegenerateMessageRequest, key: Key):
        return await rerun("regenerate", id, body.model_dump(exclude_unset=True), key)

    @router.post("/runs/{id}/retry", status_code=202, response_model=c.RetryRunAccepted)
    async def retry(id: str, key: Key, body: c.HarnessOverride | None = None):
        return await rerun(
            "retry", id, body.model_dump(exclude_none=True) if body else {}, key
        )

    @router.post("/runs/{id}/cancel", response_model=c.RunSnapshot)
    async def cancel(id: str, body: c.CancelRunRequest):
        return await jobs.cancel(id, body.displayed_seq)

    @router.get("/runs/{id}", response_model=c.RunSnapshot)
    async def run(id: str):
        return await db.read(lambda d: jobs.snapshot(records.run_row(d, id), d))

    @router.post("/approvals/{id}/reply", response_model=c.ApprovalReplyResponse)
    async def reply(id: str, body: c.ApprovalReplyRequest):
        return jobs.reply(id, body.decision)

    # =========================================================================
    # File handling §6 routes: drafts, 3-phase uploads, materials & content
    # =========================================================================

    async def _allowed_extensions(draft_id) -> list[str]:
        def owner(d):
            draft = d.get("drafts", draft_id)
            return (
                draft["harness_id"]
                or d.get("branches", draft["branch_id"])["harness_id"]
            )

        files_cap = jobs.resolve(await db.read(owner)).caps.get("files") or {}
        if not files_cap.get("enabled"):
            raise Fault("UNSUPPORTED_FILE_TYPE", 415)
        return list(files_cap.get("extensions") or [])

    @router.get("/trees/{id}/child-drafts", response_model=list[c.ChildDraftSummary])
    async def list_child_drafts(id: str):
        return await db.read(drafts.list_child_drafts, id)

    @router.get("/branches/{id}/drafts", response_model=list[c.DraftRecord])
    async def list_drafts(id: str):
        return await db.read(drafts.list_branch_drafts, id)

    @router.post("/branches/{id}/drafts", response_model=c.DraftRecord)
    async def create_draft(id: str, body: c.CreateDraftRequest, response: Response):
        anchor_dict = body.anchor.model_dump() if body.anchor else None
        record, created = await db.call(
            drafts.create_or_get_draft, id, body.kind, anchor_dict
        )
        response.status_code = 201 if created else 200
        return record

    @router.get("/drafts/{draft_id}", response_model=c.DraftRecord)
    async def get_draft_route(draft_id: str):
        return await db.read(drafts.get_draft, draft_id)

    @router.patch("/drafts/{draft_id}", response_model=c.DraftRecord)
    async def patch_draft_route(
        draft_id: str, body: c.PatchDraftRequest, if_match: Match
    ):
        patch_data = body.model_dump(exclude_unset=True)
        return await db.call(drafts.patch_draft, draft_id, patch_data, if_match)

    @router.delete("/drafts/{draft_id}", status_code=204)
    async def delete_draft_route(draft_id: str, if_match: Match):
        upload_ids, _ = await db.call(drafts.delete_draft, draft_id, if_match)
        for uid_item in upload_ids:
            store.cancel_upload(uid_item)
        await store.gc_pending_blobs(db)

    @router.put("/drafts/{draft_id}/uploads/{upload_id}", response_model=c.UploadRecord)
    async def reserve_upload_route(
        draft_id: str,
        upload_id: str,
        body: c.ReserveUploadRequest,
        response: Response,
    ):
        allowed = await _allowed_extensions(draft_id)
        upload_dto, draft_rev, created = await db.call(
            drafts.reserve_upload,
            draft_id,
            upload_id,
            body.name,
            body.size_bytes,
            allowed,
        )
        response.status_code = 201 if created else 200
        response.headers["X-Draft-Revision"] = str(draft_rev)
        return upload_dto

    @router.put(
        "/drafts/{draft_id}/uploads/{upload_id}/content",
        response_model=c.UploadRecord,
    )
    async def upload_content_route(
        draft_id: str,
        upload_id: str,
        req: Request,
        response: Response,
    ):
        allowed = await _allowed_extensions(draft_id)
        declared_size, ext, clean_name = await db.call(
            drafts.begin_upload_content, draft_id, upload_id, allowed
        )
        cancel_ev = store.register_upload_cancel(upload_id)
        tmp_path = None
        try:
            tmp_path, sha256_hex, actual_size = await store.stream_to_temp(
                req.stream(), declared_size, cancel_ev
            )
            media_type, preview_kind = await asyncio.to_thread(
                sniff_and_validate, tmp_path, ext
            )

            async def commit_fn(blob_id: str):
                return await db.call(
                    lambda d: drafts.complete_upload_content(
                        d,
                        draft_id,
                        upload_id,
                        blob_id=blob_id,
                        sha256_hex=sha256_hex,
                        size_bytes=actual_size,
                        clean_name=clean_name,
                        ext=ext,
                        media_type=media_type,
                        preview_kind=preview_kind,
                    )
                )

            async def lookup_existing(sha: str):
                rows = await db.read(
                    lambda d: d.rows(
                        "SELECT id, state FROM attachment_blobs WHERE sha256=?", sha
                    )
                )
                return (rows[0]["id"], rows[0]["state"]) if rows else (None, None)

            commit_fn.lookup = lookup_existing  # type: ignore[attr-defined]
            upload_dto, draft_rev = await store.commit_content(
                tmp_path, sha256_hex, actual_size, commit_fn
            )
            tmp_path = None
            response.headers["X-Draft-Revision"] = str(draft_rev)
            return upload_dto
        except Fault as exc:
            if tmp_path is not None:
                store.release_temp(tmp_path)
            if not cancel_ev.is_set() and exc.code != "NOT_FOUND":
                await db.call(drafts.fail_upload_content, draft_id, upload_id, exc.code)
            raise
        except BaseException:
            if tmp_path is not None:
                store.release_temp(tmp_path)
            await db.call(
                drafts.fail_upload_content, draft_id, upload_id, "UPLOAD_INTERRUPTED"
            )
            raise
        finally:
            store.unregister_upload(upload_id)

    @router.delete("/drafts/{draft_id}/uploads/{upload_id}", status_code=204)
    async def delete_upload_route(draft_id: str, upload_id: str, response: Response):
        store.cancel_upload(upload_id)
        draft_rev, _ = await db.call(drafts.delete_upload, draft_id, upload_id)
        await store.gc_pending_blobs(db)
        response.headers["X-Draft-Revision"] = str(draft_rev)

    @router.get(
        "/branches/{id}/attachments", response_model=c.BranchAttachmentsResponse
    )
    async def list_attachments_route(
        id: str,
        version_id: str | None = Query(default=None),
        fork_version_id: str | None = Query(default=None),
        draft_id: str | None = Query(default=None),
    ):
        resp, _ = await db.read(
            lambda d: drafts.compute_materials(
                d,
                id,
                version_id=version_id,
                fork_version_id=fork_version_id,
                draft_id=draft_id,
            )
        )
        return resp

    @router.get("/branches/{id}/attachments/{attachment_id}/content")
    async def attachment_content_route(
        id: str,
        attachment_id: str,
        version_id: str | None = Query(default=None),
        fork_version_id: str | None = Query(default=None),
        draft_id: str | None = Query(default=None),
    ):
        meta = await db.read(
            lambda d: drafts.authorize_content(
                d,
                id,
                attachment_id,
                version_id=version_id,
                fork_version_id=fork_version_id,
                draft_id=draft_id,
            )
        )
        blob_id = meta["blob_id"]
        store.leases.acquire(blob_id)
        try:
            verified = await asyncio.to_thread(
                store.verify_or_quarantine, blob_id, meta["sha256"]
            )
            if verified is None:
                await db.call(
                    lambda d: d.update("attachment_blobs", blob_id, state="missing")
                )
                raise Fault("ATTACHMENT_MISSING", 410)
        except BaseException:
            store.leases.release(blob_id)
            raise

        content_type = (
            "text/plain; charset=utf-8"
            if meta["preview_kind"] == "text"
            else meta["media_type"]
        )

        async def body_stream():
            try:
                with verified.open("rb") as fh:
                    while True:
                        chunk = await asyncio.to_thread(fh.read, STREAM_CHUNK_BYTES)
                        if not chunk:
                            break
                        yield chunk
            finally:
                store.leases.release(blob_id)

        return StreamingResponse(
            body_stream(),
            status_code=200,
            media_type=content_type,
            headers={
                "Content-Disposition": "inline",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": ATTACHMENT_CONTENT_CSP,
            },
        )

    @router.get("/settings/public-domains")
    async def get_public_domains(request: Request) -> PublicDomains:
        require(local_management(request), "PERMISSION_DENIED", 403)
        return public

    @router.put("/settings/public-domains")
    async def set_public_domains(
        body: UpdatePublicDomains, request: Request
    ) -> PublicDomains:
        nonlocal public
        require(local_management(request), "PERMISSION_DENIED", 403)
        require(body.previous == public.domains, "PUBLIC_DOMAINS_CHANGED")
        updated = PublicDomains(domains=body.domains)
        updated.save(domains_path)
        removed = set(public.domains).difference(updated.domains)
        public = updated
        close_remote_sockets(removed)
        return public

    @router.get("/settings", response_model=c.GlobalSettings)
    async def settings():
        return await db.read(preferences)

    @router.patch("/settings", response_model=c.GlobalSettings)
    async def patch(body: c.Patch, request: Request):
        patch_data = body.model_dump(exclude_unset=True)
        require(
            not set(PROGRAM_PATHS).intersection(patch_data), "PERMISSION_DENIED", 403
        )
        harnesses = patch_data.get("harness_preferences", {})
        if "lan_access_enabled" in patch_data or "opencode" in harnesses:
            require(is_local_origin_request(request), "PERMISSION_DENIED", 403)
        if "antigravity" in harnesses or "dsh" in harnesses:
            require(workspace_management(request), "PERMISSION_DENIED", 403)

        def update(d):
            model_settings.update_models(jobs, preferences(d), patch_data)
            return preferences(d, patch_data)

        result = await db.call(update)
        nonlocal lan_access_enabled
        prev_lan = lan_access_enabled
        lan_access_enabled = bool(result.get("lan_access_enabled", True))
        if prev_lan and not lan_access_enabled:
            close_remote_sockets()
        if prev_lan != lan_access_enabled:
            if isinstance(dsh, DshProvider):
                dsh.sync()
            capabilities_changed()
        return result

    def capabilities_payload():
        host_available = False
        remote = remote_request.get()
        if (
            not remote
            and programs.selection.valid()
            and isinstance(provider, CodexAcpProvider)
            and provider.caps.get("auth_status") != "authenticated"
            and has_valid_host_credentials(login.home)
            and host_probe_cache is not None
            and host_probe_cache[0] == auth_revision(host_auth_file())
        ):
            host_available = host_probe_cache[3]
        harnesses = []
        for h, adapter in jobs.providers.items():
            caps: dict = dict(adapter.caps, harness_id=h)
            if h == "codex" and remote:
                caps.update(
                    auth_account=None,
                    supports_logout=False,
                    host_login_available=False,
                    auth_mode="app",
                )
            if h == "opencode" and remote:
                allowed = lan_access_enabled and (
                    not isinstance(oc, OpenCodeAcpProvider) or oc.target.lan_allowed
                )
                caps["models"] = [
                    dict(
                        m,
                        available=bool(
                            allowed and m["available"] and m.get("lan_enabled")
                        ),
                    )
                    for m in caps["models"]
                ]
            if h == "dsh" and remote and isinstance(dsh, DshProvider):
                caps["models"] = [
                    m
                    for m in dsh.models.values()
                    if m["available"]
                    and dsh.shared(dsh.connections[m["connection_id"]])
                ]
                if not caps["models"]:
                    caps.update(
                        connection_status="disconnected",
                        auth_status="unknown",
                        connection_message=None,
                        default_model=None,
                        default_effort=None,
                        search_available=False,
                        files=None,
                    )
            if h == "antigravity" and remote and isinstance(agy, AntigravityProvider):
                caps["models"] = [
                    m
                    for m in agy.models.values()
                    if m["available"]
                    and agy.shared(agy.connections[m["connection_id"]])
                ]
                if not caps["models"]:
                    caps.update(
                        connection_status="disconnected",
                        auth_status="unknown",
                        connection_message=None,
                        search_available=False,
                        files=None,
                    )
                else:
                    caps["search_available"] = any(
                        m["search_available"] for m in caps["models"]
                    )
            harnesses.append(caps)
        return {
            **next(
                caps for caps in harnesses if caps["harness_id"] == provider.harness_id
            ),
            "harness_id": provider.harness_id,
            "harnesses": harnesses,
            "lan_urls": lan_urls,
            "auth_mode": "app" if remote else current_auth_mode,
            "host_login_available": host_available,
        }

    @router.get("/capabilities", response_model=c.CapabilitiesResponse)
    async def capabilities():
        if (
            not remote_request.get()
            and programs.selection.valid()
            and isinstance(provider, CodexAcpProvider)
            and provider.caps.get("auth_status") != "authenticated"
        ):
            if not has_valid_host_credentials(login.home):
                nonlocal host_probe_cache
                host_probe_cache = None
            else:
                prefs = await settings()
                key = current_host_probe_key(prefs)
                if host_probe_cache is None or host_probe_cache[:3] != key:
                    async with jobs.gate:
                        if provider.caps.get("auth_status") != "authenticated":
                            await refresh_host_probe(await settings())
        return capabilities_payload()

    def require_local_codex(request: Request) -> CodexAcpProvider:
        if not isinstance(provider, CodexAcpProvider):
            raise Fault("PERMISSION_DENIED", 403)
        require(is_local_origin_request(request), "PERMISSION_DENIED", 403)
        return provider

    @router.post("/connection/login/{action}", response_model=c.LoginStatus)
    async def sign_in(action: str, request: Request, response: Response):
        codex = require_local_codex(request)
        response.headers["Cache-Control"] = "no-store"
        if action == "start":
            async with jobs.gate:
                require_idle()
                require(programs.selection.valid(), "CODEX_UNREACHABLE", 503)
                require(provider.caps["auth_status"] != "authenticated", "BRANCH_BUSY")
                nonlocal current_auth_mode
                current_auth_mode = await db.call(codex_auth_mode, "app")
                codex.auth_file = login.home / "auth.json"
                login.start(programs.selection)
        elif action == "cancel":
            await login.cancel()
        else:
            require(action == "status", "NOT_FOUND", 404)
        return {"state": login.state, "url": login.url, "code": login.code}

    def require_idle():
        require(
            not jobs.busy(provider.harness_id),
            "BRANCH_BUSY",
        )

    async def invalidate_sessions():
        await db.call(
            lambda d: d.execute(
                "update sessions set state='stale' where harness_id=?",
                provider.harness_id,
            )
        )
        for token in jobs.sessions.session_tokens.values():
            broker.revoke_session_token(token)
        jobs.sessions.quota.update(
            seq=jobs.sessions.quota["seq"] + 1,
            pool_id=provider.harness_id + ":pending",
            five_hour_percent=None,
            week_percent=None,
        )
        jobs.sessions.live.clear()
        jobs.sessions.auth_sigs.clear()
        jobs.sessions.session_tokens.clear()
        for b, ctx in jobs.sessions.context.items():
            ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
            jobs.sessions.push(b)

    @router.post("/connection/reuse", response_model=c.CapabilitiesResponse)
    async def reuse_host_login(request: Request):
        codex = require_local_codex(request)
        async with jobs.gate:
            require(login.state != "pending", "BRANCH_BUSY")
            require_idle()
            require(
                programs.selection.valid() and has_valid_host_credentials(login.home),
                "CODEX_UNREACHABLE",
                503,
            )
            nonlocal current_auth_mode, host_probe_cache
            codex.auth_file = host_auth_file()
            prefs = await settings()
            await codex.check(prefs)
            if codex.caps["auth_status"] == "authenticated":
                host_probe_cache = (*current_host_probe_key(prefs), True)
                current_auth_mode = await db.call(codex_auth_mode, "reuse")
                await invalidate_sessions()
            else:
                host_probe_cache = (*current_host_probe_key(prefs), False)
                codex.auth_file = login.home / "auth.json"
                current_auth_mode = await db.call(codex_auth_mode, "app")
                codex.caps["connection_message"] = (
                    "本机已有 Codex 登录已失效，请新建独立凭据或重新登录。"
                )
            return capabilities_payload()

    @router.post("/connection/logout", response_model=c.CapabilitiesResponse)
    async def sign_out(request: Request):
        codex = require_local_codex(request)
        async with jobs.gate:
            require(login.state != "pending", "BRANCH_BUSY")
            if provider.caps["auth_status"] == "unauthenticated":
                return capabilities_payload()
            require(
                provider.caps["auth_status"] == "authenticated",
                "CODEX_UNREACHABLE",
                503,
            )
            require_idle()
            login.logout()
            nonlocal current_auth_mode, host_probe_cache
            current_auth_mode = await db.call(codex_auth_mode, "app")
            codex.auth_file = login.home / "auth.json"
            host_probe_cache = None
            try:
                await invalidate_sessions()
            finally:
                await login.cancel()
                await codex.signed_out()
            await refresh_host_probe(await settings(), force=True)
            return capabilities_payload()

    async def reconcile_programs():
        """Called under the scheduler gate after validation, never during download."""
        nonlocal current_auth_mode, host_probe_cache
        if not isinstance(provider, CodexAcpProvider):
            return
        prefs = await settings()
        host_probe_cache = None
        use_programs()
        saved_mode = await db.read(codex_auth_mode)
        current_auth_mode = sync_provider_auth_file(saved_mode)
        if saved_mode == "reuse" and current_auth_mode != "reuse":
            await db.call(codex_auth_mode, "app")
        if provider.needs_restart(prefs):
            await invalidate_sessions()
        await probe(provider, prefs)
        if (
            programs.selection.valid()
            and provider.caps.get("auth_status") == "unauthenticated"
        ):
            if current_auth_mode == "reuse":
                host_probe_cache = (*current_host_probe_key(prefs), False)
                current_auth_mode = await db.call(codex_auth_mode, "app")
                provider.auth_file = login.home / "auth.json"
                provider.caps["connection_message"] = (
                    "本机已有 Codex 登录已失效，请新建独立凭据或重新登录。"
                )
            else:
                await refresh_host_probe(prefs, force=True)
        capabilities_changed()

    connection_page = program_routes.register(
        router, programs, jobs, login, local_management, reconcile_programs
    )
    app.state.codex_connection = connection_page

    @router.post("/connection/check", response_model=c.CapabilitiesResponse)
    async def check(request: Request):
        async with jobs.gate:
            if isinstance(provider, CodexAcpProvider):
                require_local_codex(request)
                connection_page.require_idle()
                await programs.check()
                await reconcile_programs()
            else:
                await probe(provider, await settings())
            prefs = await settings()
            await asyncio.gather(
                *(
                    probe(p, prefs)
                    for p in adapters
                    if p is not oc and p is not agy and not jobs.busy(p.harness_id)
                )
            )
            return capabilities_payload()

    @router.get("/branches/{id}/usage", response_model=c.UsageSnapshot)
    async def usage(id: str):
        if jobs.listeners:
            request_refresh(remote_request.get())
        else:
            h = await db.read(lambda d: d.get("branches", id)["harness_id"])
            if h in jobs.providers:
                await jobs.providers[h].refresh()
        snapshot = await db.read(jobs.usage, id)
        if remote_request.get():
            return remote_usage(snapshot)
        return snapshot

    async def protected_read(fn, *args, on_cancel=None):
        async with jobs.gate:
            await db.read(lambda d: None)
            task = asyncio.create_task(asyncio.to_thread(fn, *args))
            readers.add(task)
            task.add_done_callback(readers.discard)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # A cancelled HTTP request cannot stop an already running file writer.
            if on_cancel:
                task.add_done_callback(on_cancel)
            raise

    @router.get("/projects/{id}/export", response_class=FileResponse)
    async def download(id: str):
        dest = exports / f".project-{uid()}.json"
        await protected_read(
            project_export.export,
            cfg.path,
            id,
            dest,
            on_cancel=lambda _: dest.unlink(missing_ok=True),
        )
        return ProjectDownload(
            dest,
            media_type="application/json",
            filename=f"curiotree-project-{id}.json",
        )

    @router.get("/backups", response_model=list[c.BackupRecord])
    async def listing():
        return await asyncio.to_thread(backups.list)

    @router.post("/backups", response_model=c.BackupRecord)
    async def backup():
        return await protected_read(backups.create)

    @router.post("/backups/{id}/restore", response_model=c.RestoreBackupResponse)
    async def restore(id: str, body: c.RestoreBackupRequest):
        async with jobs.gate:
            require(not readers and not jobs.retiring, "BRANCH_BUSY")
            require(not await db.read(lifecycle.pending), "PENDING_DELETIONS")
            # Only this restore may replace the library while holding the gate.
            access_check.set(None)
            require(
                not jobs.jobs
                and not jobs.preparing
                and not jobs.title_tasks
                and store.active_upload_count() == 0
                and broker.active_reader_count() == 0
                and store.leases.active_total() == 0,
                "BRANCH_BUSY",
            )
            jobs.stopping = True
            try:
                result = await backups.restore(db, id, recover)
                index.invalidate()
                await jobs.stop()
                wake.set()
                for queue in jobs.listeners:
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(None)
                restored_prefs = await settings()
                nonlocal lan_access_enabled, current_auth_mode, host_probe_cache
                lan_access_enabled = bool(
                    restored_prefs.get("lan_access_enabled", True)
                )
                host_probe_cache = None
                if isinstance(provider, CodexAcpProvider):
                    await programs.check()
                    use_programs()
                    saved_mode = await db.read(codex_auth_mode)
                    current_auth_mode = sync_provider_auth_file(saved_mode)
                    if saved_mode == "reuse" and current_auth_mode != "reuse":
                        await db.call(codex_auth_mode, "app")
                await asyncio.gather(
                    *(probe(p, restored_prefs) for p in jobs.providers.values())
                )
                if (
                    isinstance(provider, CodexAcpProvider)
                    and provider.caps.get("auth_status") != "authenticated"
                ):
                    await refresh_host_probe(restored_prefs, force=True)
                return result
            finally:
                jobs.stopping = False

    @router.websocket("/ws")
    async def socket(ws: WebSocket):
        if (
            not allowed_request(ws)
            or not ws.headers.get("origin")
            or not authenticated(ws)
        ):
            await ws.close(code=1008)
            return
        is_remote_ws = is_remote_request(ws)
        await ws.accept()
        if not allowed_request(ws):
            await ws.close(code=1008)
            return
        q = asyncio.Queue(512)
        ids = set()
        jobs.listeners[q] = ids
        if is_remote_ws:
            remote_sockets[q] = ws.headers["host"]

        async def sender():
            while event := await q.get():
                if "branch_id" in event and event["branch_id"] not in ids:
                    continue
                if is_remote_ws and "quota" in event:
                    event = remote_usage(event)
                await ws.send_json(
                    c.server_events.validate_python(event).model_dump(
                        exclude_unset=True
                    )
                )
            await ws.close(code=1012)

        async def receiver():
            while True:
                msg = c.client_events.validate_json(await ws.receive_text())
                if msg.type == "subscribe":

                    def visible(d, msg=msg):
                        return {
                            bid
                            for bid in msg.branch_ids
                            if d.value(
                                """select 1 from branches b join trees t on b.tree_id=t.id
                            join projects p on t.project_id=p.id where b.id=? and p.state='active' and t.state='active'""",
                                bid,
                            )
                        }

                    async with db.lock:
                        ids.update(await db.transact(visible, write=False))
                    q.put_nowait({"type": "subscribed", "branch_ids": sorted(ids)})
                    request_refresh(is_remote_ws)
                else:
                    ids.difference_update(msg.branch_ids)
                    jobs.disconnect()

        tasks = [asyncio.create_task(fn()) for fn in (sender, receiver)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        except (ValueError, RuntimeError, asyncio.QueueFull):
            with suppress(RuntimeError):
                await ws.close(code=1008)
        finally:
            remote_sockets.pop(q, None)
            jobs.listeners.pop(q, None)
            jobs.disconnect()
            for task in tasks:
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(*tasks, return_exceptions=True)

    app.include_router(router)
    dist = ROOT.parent / "frontend/dist"
    if dist.is_dir():

        @app.get("/projects/{project_id}", include_in_schema=False)
        @app.get("/trees/{tree_id}/branches/{branch_id}", include_in_schema=False)
        async def branch_page():
            return FileResponse(dist / "index.html")

        app.mount("/", StaticFiles(directory=dist, html=True))
    return app

import asyncio
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    FastAPI,
    Header,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

import contracts as c
import drafts
import preview
import records
from attachments import (
    STREAM_CHUNK_BYTES,
    BlobStore,
    ToolEnv,
    sniff_and_validate,
)
from codex import CodexAcpProvider, auth_revision
from commands import recover, request_status
from db import ROOT, Database, Fault, Settings, migrate, require
from login import (
    CodexLogin,
    has_valid_host_credentials,
    host_auth_file,
    initialize_credentials,
)
from maintenance import Backups, codex_auth_mode, export, preferences
from providers import FakeAgentProvider
from reader_broker import ReaderBroker
from scheduler import Scheduler

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Match = Annotated[int, Header(alias="If-Match")]

ATTACHMENT_CONTENT_CSP = (
    "sandbox; default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
)


def failure(code, status):
    return JSONResponse(records.error(code), status_code=status)


def _is_attachment_content_path(path: str) -> bool:
    return (
        path.startswith("/api/v1/branches/")
        and "/attachments/" in path
        and path.endswith("/content")
    )


def build(cfg=None, provider=None, *, session_cookie: str | None = None):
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
    jobs = Scheduler(db, provider, store=store, broker=broker, tool_env=tool_env)
    hosts = {
        f"{h}:{p}"
        for h in ("localhost", "127.0.0.1")
        for p in {cfg.port, cfg.frontend_port}
    }
    origins = {"http://" + host for host in hosts}
    local_origins = origins.copy()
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
    remote_sockets: set[asyncio.Queue] = set()
    cookie = session_cookie or secrets.token_urlsafe(32)
    backups = Backups(cfg, store)

    refresh_requested = asyncio.Event()

    def sync_provider_auth_file(mode: str) -> str:
        if isinstance(provider, CodexAcpProvider):
            if mode == "reuse" and has_valid_host_credentials(login.home):
                provider.auth_file = host_auth_file()
                return "reuse"
            provider.auth_file = login.home / "auth.json"
        return "app"

    def current_host_probe_key(prefs: dict) -> tuple[tuple[int, int, int] | None, str, str]:
        return (
            auth_revision(host_auth_file()),
            str(prefs.get("codex_path", "")),
            str(prefs.get("acp_adapter_path", "")),
        )

    async def refresh_host_probe(prefs: dict, *, force: bool = False) -> bool:
        nonlocal host_probe_cache
        if not isinstance(provider, CodexAcpProvider):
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

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(backups.recover_interrupted_restore)
        await asyncio.to_thread(migrate, cfg.path)
        jobs.stopping = False
        prefs = await db.call(recover)
        nonlocal lan_access_enabled, current_auth_mode, host_probe_cache
        lan_access_enabled = bool(prefs.get("lan_access_enabled", True))
        await store.startup_sweep(db)
        if isinstance(provider, CodexAcpProvider):
            initialize_credentials(login.home)
            saved_mode = await db.read(codex_auth_mode)
            current_auth_mode = sync_provider_auth_file(saved_mode)
            if saved_mode == "reuse" and current_auth_mode != "reuse":
                await db.call(codex_auth_mode, "app")
        await broker.start()
        await provider.check(prefs)
        if isinstance(provider, CodexAcpProvider):
            if (
                current_auth_mode == "reuse"
                and provider.caps.get("auth_status") != "authenticated"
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
                if jobs.listeners and not jobs.stopping:
                    if isinstance(provider, CodexAcpProvider) and login.state != "pending":
                        await jobs.maintain_credentials()
                    await provider.refresh()

        async def expire_uploads():
            while True:
                await asyncio.sleep(30)
                if not jobs.stopping:
                    with suppress(Exception):
                        await db.call(drafts.expire_stale_uploads, cfg.upload_timeout)

        flush = asyncio.create_task(jobs.flush())
        quota = asyncio.create_task(refresh_quota())
        reaper = asyncio.create_task(expire_uploads())
        try:
            yield
        finally:
            await login.cancel()
            flush.cancel()
            quota.cancel()
            reaper.cancel()
            await asyncio.gather(flush, quota, reaper, return_exceptions=True)
            await jobs.stop()
            await broker.close()
            await db.engine.dispose()

    app = FastAPI(lifespan=lifespan, title="CurioTree")
    app.state.jobs = jobs
    app.state.store = store
    app.state.broker = broker
    router = APIRouter(
        prefix="/api/v1",
        responses={
            s: {"model": c.ApiErrorPayload}
            for s in (403, 404, 409, 410, 413, 415, 422, 503, 507)
        },
    )

    def is_remote_request(req) -> bool:
        return req.headers.get("x-curio-remote", "0") != "0"

    def allowed_origins() -> set[str]:
        return origins if lan_access_enabled else local_origins

    def close_remote_sockets() -> None:
        for q in list(remote_sockets):
            while not q.empty():
                q.get_nowait()
            with suppress(asyncio.QueueFull):
                q.put_nowait(None)

    def is_local_origin_request(request: Request) -> bool:
        return (
            request.headers.get("origin") in local_origins
            and not is_remote_request(request)
        )

    def local(req):
        if not lan_access_enabled and is_remote_request(req):
            return False
        return (
            req.headers.get("host") in hosts
            and req.headers.get("origin") in (None, *allowed_origins())
            and req.headers.get("sec-fetch-site") in (None, "same-origin", "none")
        )

    def authenticated(req):
        return secrets.compare_digest(
            req.cookies.get("curio", "").encode(), cookie.encode()
        )

    @app.middleware("http")
    async def security(req, call_next):
        bootstrap = req.method == "GET" and req.url.path in (
            "/",
            "/api/v1/settings",
            "/api/v1/capabilities",
            "/api/v1/trees",
            "/docs",
            "/openapi.json",
        )
        if not local(req) or not (bootstrap or authenticated(req)):
            return failure("PERMISSION_DENIED", 403)
        if jobs.stopping:
            return failure("BRANCH_BUSY", 409)
        try:
            response = await call_next(req)
        except Exception:  # noqa: BLE001 - never expose or log provider/SQL payloads
            return failure("UNKNOWN_ERROR", 500)
        if bootstrap:
            response.set_cookie("curio", cookie, httponly=True, samesite="strict")
        if _is_attachment_content_path(req.url.path) and response.status_code == 200:
            # Preserve attachment-specific sandbox CSP & private no-store headers;
            # do not set X-Frame-Options: DENY so same-origin sandboxed PDF iframe works.
            return response
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        if req.url.path == "/":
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
        return failure("UNKNOWN_ERROR", 422)

    @app.exception_handler(HTTPException)
    async def http_error(req, exc):
        return failure(
            "NOT_FOUND" if exc.status_code == 404 else "UNKNOWN_ERROR", exc.status_code
        )

    @router.get("/trees", response_model=list[c.TreeSummary])
    async def trees():
        return await db.read(records.summaries)

    def check_harness(harness_id: str | None):
        # 旧客户端省略该字段时仍使用启动时的唯一执行方。
        require(harness_id is None or harness_id == provider.harness_id, "HARNESS_UNAVAILABLE", 422)

    @router.post("/trees", status_code=201, response_model=c.CreateTreeResponse)
    async def create(body: c.CreateTreeRequest):
        check_harness(body.harness_id)
        result = await db.call(records.create, body.title)
        jobs.changed(result["tree"]["id"], 1)
        return result

    @router.get("/trees/{id}", response_model=c.TreeDetail)
    async def tree(id: str):
        return await db.read(records.tree, id, jobs.pending)

    async def rename(table, i, body):
        data = await db.call(records.rename, table, i, body.title, body.revision)
        if table == "branches" and i in jobs.title_tasks:
            jobs.title_tasks[i].cancel()
        jobs.changed(data["tree_id"], data["revision"])
        if table == "trees":
            data.pop("tree_id")
        return data

    @router.patch("/trees/{id}", response_model=c.RenameTreeResponse)
    async def rename_tree(id: str, body: c.RenameRequest):
        return await rename("trees", id, body)

    @router.patch("/branches/{id}", response_model=c.RenameBranchResponse)
    async def rename_branch(id: str, body: c.RenameRequest):
        return await rename("branches", id, body)

    @router.delete("/trees/{id}", status_code=204)
    async def delete_tree(id: str, revision: Match):
        await jobs.delete("trees", id, revision)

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
    async def version(id: str):
        return await db.read(records.lookup, id)

    @router.post(
        "/branches/{id}/children",
        status_code=202,
        response_model=c.CreateChildBranchAccepted,
    )
    async def child(id: str, body: c.CreateChildBranchRequest, key: Key):
        check_harness(body.harness_id)
        return await jobs.submit(
            "children", id, body.model_dump(exclude_none=True), key
        )

    @router.get("/requests/{id}", response_model=c.AsyncRequestStatus)
    async def request(id: str):
        return await db.read(request_status, id)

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
    async def retry(id: str, key: Key):
        return await rerun("retry", id, {}, key)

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

    def _allowed_extensions() -> list[str]:
        files_cap = provider.caps.get("files") or {}
        if not files_cap.get("enabled"):
            raise Fault("UNSUPPORTED_FILE_TYPE", 415)
        return list(files_cap.get("extensions") or [])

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

    @router.put(
        "/drafts/{draft_id}/uploads/{upload_id}", response_model=c.UploadRecord
    )
    async def reserve_upload_route(
        draft_id: str,
        upload_id: str,
        body: c.ReserveUploadRequest,
        response: Response,
    ):
        allowed = _allowed_extensions()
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
        allowed = _allowed_extensions()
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
    async def delete_upload_route(
        draft_id: str, upload_id: str, response: Response
    ):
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

    @router.get("/settings", response_model=c.GlobalSettings)
    async def settings():
        return await db.read(preferences)

    @router.patch("/settings", response_model=c.GlobalSettings)
    async def patch(body: c.Patch, request: Request):
        patch_data = body.model_dump(exclude_unset=True)
        if "lan_access_enabled" in patch_data:
            require(is_local_origin_request(request), "PERMISSION_DENIED", 403)

        def update(d):
            if "hidden_models" in patch_data:
                patch_data["hidden_models"] = list(dict.fromkeys(patch_data["hidden_models"]))
            merged = preferences(d) | patch_data
            if {"hidden_models", "model", "auxiliary_model"} & patch_data.keys():
                default = merged["model"] or provider.caps.get("default_model")
                require(
                    default not in merged["hidden_models"]
                    and merged["auxiliary_model"] not in merged["hidden_models"],
                    "MODEL_VISIBILITY_CONFLICT",
                    422,
                )
            if {"auxiliary_model", "auxiliary_effort"} & patch_data.keys():
                if merged["auxiliary_model"] is None:
                    require(
                        merged["auxiliary_effort"] is None, "UNSUPPORTED_EFFORT", 422
                    )
                else:
                    provider.validate(
                        merged["auxiliary_model"], merged["auxiliary_effort"]
                    )
            if {"model", "effort", "first_use_confirmed"} & patch_data.keys() and (
                merged["model"] or merged["effort"] or merged["first_use_confirmed"]
            ):
                provider.validate(merged["model"], merged["effort"])
            for key in ("codex_path", "acp_adapter_path"):
                if patch_data.get(key):
                    require(
                        Path(patch_data[key]).is_absolute()
                        and "\x00" not in patch_data[key],
                        "PERMISSION_DENIED",
                        403,
                    )
            return preferences(d, patch_data)

        result = await db.call(update)
        nonlocal lan_access_enabled
        prev_lan = lan_access_enabled
        lan_access_enabled = bool(result.get("lan_access_enabled", True))
        if prev_lan and not lan_access_enabled:
            close_remote_sockets()
        return result

    def capabilities_payload():
        host_available = False
        if (
            isinstance(provider, CodexAcpProvider)
            and provider.caps.get("auth_status") != "authenticated"
            and has_valid_host_credentials(login.home)
            and host_probe_cache is not None
            and host_probe_cache[0] == auth_revision(host_auth_file())
        ):
            host_available = host_probe_cache[3]
        return {
            **provider.caps,
            "harness_id": provider.harness_id,
            "lan_urls": lan_urls,
            "auth_mode": current_auth_mode,
            "host_login_available": host_available,
        }

    @router.get("/capabilities", response_model=c.CapabilitiesResponse)
    async def capabilities():
        if (
            isinstance(provider, CodexAcpProvider)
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
        require_local_codex(request)
        response.headers["Cache-Control"] = "no-store"
        if action == "start":
            require(provider.caps["auth_status"] != "authenticated", "BRANCH_BUSY")
            nonlocal current_auth_mode
            if isinstance(provider, CodexAcpProvider):
                current_auth_mode = await db.call(codex_auth_mode, "app")
                provider.auth_file = login.home / "auth.json"
            login.start()
        elif action == "cancel":
            await login.cancel()
        else:
            require(action == "status", "NOT_FOUND", 404)
        return {"state": login.state, "url": login.url, "code": login.code}

    def require_idle():
        require(
            not jobs.jobs and not jobs.preparing and not jobs.title_tasks,
            "BRANCH_BUSY",
        )

    async def invalidate_sessions():
        await db.call(lambda d: d.execute("update sessions set state='stale'"))
        jobs.sessions.live.clear()
        jobs.sessions.auth_sigs.clear()
        jobs.sessions.session_tokens.clear()
        broker.revoke_all()
        for b, ctx in jobs.sessions.context.items():
            ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
            jobs.sessions.push(b)

    @router.post("/connection/reuse", response_model=c.CapabilitiesResponse)
    async def reuse_host_login(request: Request):
        codex = require_local_codex(request)
        async with jobs.gate:
            require(login.state != "pending", "BRANCH_BUSY")
            require_idle()
            require(has_valid_host_credentials(login.home), "CODEX_UNREACHABLE", 503)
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
            require(provider.caps["auth_status"] == "authenticated", "CODEX_UNREACHABLE", 503)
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

    @router.post("/connection/check", response_model=c.CapabilitiesResponse)
    async def check():
        async with jobs.gate:
            prefs = await settings()
            nonlocal current_auth_mode, host_probe_cache
            host_probe_cache = None
            if isinstance(provider, CodexAcpProvider):
                saved_mode = await db.read(codex_auth_mode)
                current_auth_mode = sync_provider_auth_file(saved_mode)
                if saved_mode == "reuse" and current_auth_mode != "reuse":
                    await db.call(codex_auth_mode, "app")
                if provider.rotation_due():
                    require_idle()
                if provider.needs_restart(prefs):
                    require_idle()
                    await invalidate_sessions()
            await provider.check(prefs)
            if isinstance(provider, CodexAcpProvider):
                if (
                    current_auth_mode == "reuse"
                    and provider.caps.get("auth_status") != "authenticated"
                ):
                    host_probe_cache = (*current_host_probe_key(prefs), False)
                    current_auth_mode = await db.call(codex_auth_mode, "app")
                    provider.auth_file = login.home / "auth.json"
                    provider.caps["connection_message"] = (
                        "本机已有 Codex 登录已失效，请新建独立凭据或重新登录。"
                    )
                elif provider.caps.get("auth_status") != "authenticated":
                    await refresh_host_probe(prefs, force=True)
            return capabilities_payload()

    @router.get("/branches/{id}/usage", response_model=c.UsageSnapshot)
    async def usage(id: str):
        if jobs.listeners:
            refresh_requested.set()
        else:
            await provider.refresh()
        return await db.read(jobs.sessions.snapshot, id)

    @router.get("/trees/{id}/export", response_model=c.TreeExportPayload)
    async def download(id: str):
        return await db.read(export, id)

    @router.get("/backups", response_model=list[c.BackupRecord])
    async def listing():
        return await asyncio.to_thread(backups.list)

    @router.post("/backups", response_model=c.BackupRecord)
    async def backup():
        async with jobs.gate:
            return await asyncio.to_thread(backups.create)

    @router.post("/backups/{id}/restore", response_model=c.RestoreBackupResponse)
    async def restore(id: str, body: c.RestoreBackupRequest):
        async with jobs.gate:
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
                await jobs.stop()
                for queue in jobs.listeners:
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(None)
                restored_prefs = await settings()
                nonlocal lan_access_enabled, current_auth_mode, host_probe_cache
                lan_access_enabled = bool(restored_prefs.get("lan_access_enabled", True))
                host_probe_cache = None
                if isinstance(provider, CodexAcpProvider):
                    saved_mode = await db.read(codex_auth_mode)
                    current_auth_mode = sync_provider_auth_file(saved_mode)
                    if saved_mode == "reuse" and current_auth_mode != "reuse":
                        await db.call(codex_auth_mode, "app")
                await provider.check(restored_prefs)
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
            not local(ws)
            or ws.headers.get("origin") not in allowed_origins()
            or not authenticated(ws)
        ):
            await ws.close(code=1008)
            return
        is_remote_ws = (
            is_remote_request(ws) or ws.headers.get("origin") not in local_origins
        )
        await ws.accept()
        q = asyncio.Queue(512)
        ids = set()
        jobs.listeners[q] = ids
        if is_remote_ws:
            remote_sockets.add(q)

        async def sender():
            while event := await q.get():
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
                    ids.update(msg.branch_ids)
                    q.put_nowait({"type": "subscribed", "branch_ids": sorted(ids)})
                    refresh_requested.set()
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
            remote_sockets.discard(q)
            jobs.listeners.pop(q, None)
            jobs.disconnect()
            for task in tasks:
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(*tasks, return_exceptions=True)

    app.include_router(router)
    dist = ROOT.parent / "frontend/dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app

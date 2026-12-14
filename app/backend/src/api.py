import asyncio
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, FastAPI, Header, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

import contracts as c
import preview
import records
from codex import CodexAcpProvider
from commands import recover, request_status
from db import ROOT, Database, Fault, Settings, migrate, require
from maintenance import Backups, export, preferences
from providers import FakeAgentProvider
from scheduler import Scheduler

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Match = Annotated[int, Header(alias="If-Match")]


def failure(code, status):
    return JSONResponse(records.error(code), status_code=status)


def build(cfg=None, provider=None, *, session_cookie: str | None = None):
    cfg = cfg or Settings()
    db = Database(cfg)
    provider = provider or (
        FakeAgentProvider() if cfg.provider == "fake" else CodexAcpProvider()
    )
    jobs = Scheduler(db, provider)
    hosts = {f"{h}:{p}" for h in ("localhost", "127.0.0.1") for p in (cfg.port, 5173)}
    origins = {"http://" + host for host in hosts}
    cookie = session_cookie or secrets.token_urlsafe(32)
    backups = Backups(cfg)

    refresh_requested = asyncio.Event()

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(migrate, cfg.path)
        jobs.stopping = False
        prefs = await db.call(recover)
        await provider.check(prefs)

        async def refresh_quota():
            while True:
                with suppress(TimeoutError):
                    await asyncio.wait_for(refresh_requested.wait(), 60)
                refresh_requested.clear()
                if jobs.listeners and not jobs.stopping:
                    await provider.refresh()

        flush = asyncio.create_task(jobs.flush())
        quota = asyncio.create_task(refresh_quota())
        try:
            yield
        finally:
            flush.cancel()
            quota.cancel()
            await asyncio.gather(flush, quota, return_exceptions=True)
            await jobs.stop()
            await db.engine.dispose()

    app = FastAPI(lifespan=lifespan, title="CurioTree")
    app.state.jobs = jobs
    router = APIRouter(
        prefix="/api/v1",
        responses={s: {"model": c.ApiErrorPayload} for s in (403, 404, 409, 422, 503)},
    )

    def local(req):
        return (
            req.headers.get("host") in hosts
            and req.headers.get("origin") in (None, *origins)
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
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        if req.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; object-src 'none'; frame-ancestors 'none'"
            )
        return response

    @app.exception_handler(Fault)
    async def fault(req, exc):
        return failure(exc.code, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return failure(
            "INVALID_ANCHOR" if "children" in req.url.path else "UNKNOWN_ERROR", 422
        )

    @app.exception_handler(HTTPException)
    async def http_error(req, exc):
        return failure(
            "NOT_FOUND" if exc.status_code == 404 else "UNKNOWN_ERROR", exc.status_code
        )

    @router.get("/trees", response_model=list[c.TreeSummary])
    async def trees():
        return await db.read(records.summaries)

    @router.post("/trees", status_code=201, response_model=c.CreateTreeResponse)
    async def create(body: c.CreateTreeRequest):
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
        return await db.read(lambda d: records.PathView(d, id).branch(jobs.snapshot))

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
        return await jobs.submit("children", id, body.model_dump(), key)

    @router.get("/requests/{id}", response_model=c.AsyncRequestStatus)
    async def request(id: str):
        return await db.read(request_status, id)

    @router.post(
        "/branches/{id}/questions",
        status_code=202,
        response_model=c.SubmitQuestionAccepted,
    )
    async def question(id: str, body: c.SubmitQuestionRequest, key: Key):
        return await jobs.submit("questions", id, body.model_dump(), key)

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
        return await db.read(lambda d: jobs.snapshot(records.run_row(d, id)))

    @router.post("/approvals/{id}/reply", response_model=c.ApprovalReplyResponse)
    async def reply(id: str, body: c.ApprovalReplyRequest):
        return jobs.reply(id, body.decision)

    @router.get("/settings", response_model=c.GlobalSettings)
    async def settings():
        return await db.read(preferences)

    @router.patch("/settings", response_model=c.GlobalSettings)
    async def patch(body: c.Patch):
        patch = body.model_dump(exclude_unset=True)

        def update(d):
            merged = preferences(d) | patch
            if {"auxiliary_model", "auxiliary_effort"} & patch.keys():
                if merged["auxiliary_model"] is None:
                    require(
                        merged["auxiliary_effort"] is None, "UNSUPPORTED_EFFORT", 422
                    )
                else:
                    provider.validate(
                        merged["auxiliary_model"], merged["auxiliary_effort"]
                    )
            if {"model", "effort", "first_use_confirmed"} & patch.keys() and (
                merged["model"] or merged["effort"] or merged["first_use_confirmed"]
            ):
                provider.validate(merged["model"], merged["effort"])
            for key in ("codex_path", "acp_adapter_path"):
                if patch.get(key):
                    require(
                        Path(patch[key]).is_absolute() and "\x00" not in patch[key],
                        "PERMISSION_DENIED",
                        403,
                    )
            return preferences(d, patch)

        return await db.call(update)

    @router.get("/capabilities", response_model=c.CapabilitiesResponse)
    async def capabilities():
        return provider.caps

    @router.post("/connection/check", response_model=c.CapabilitiesResponse)
    async def check():
        async with jobs.gate:
            prefs = await settings()
            if isinstance(provider, CodexAcpProvider) and provider.needs_restart(prefs):
                require(
                    not jobs.jobs and not jobs.preparing and not jobs.title_tasks,
                    "BRANCH_BUSY",
                )
                await db.call(lambda d: d.execute("update sessions set state='stale'"))
                jobs.sessions.live.clear()
                for b, ctx in jobs.sessions.context.items():
                    ctx.update(seq=ctx["seq"] + 1, remaining_percent=None)
                    jobs.sessions.push(b)
            return await provider.check(prefs)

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
                not jobs.jobs and not jobs.preparing and not jobs.title_tasks,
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
                await provider.check(await settings())
                return result
            finally:
                jobs.stopping = False

    @router.websocket("/ws")
    async def socket(ws: WebSocket):
        if (
            not local(ws)
            or ws.headers.get("origin") not in origins
            or not authenticated(ws)
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        q = asyncio.Queue(512)
        ids = set()
        jobs.listeners[q] = ids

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

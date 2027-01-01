"""Shared study and file operations, resolved against one already leased runtime."""

import asyncio
from contextvars import Context
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import Header, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

import commands
import contracts as c
import drafts
import preview
import records
from attachments import STREAM_CHUNK_BYTES, sniff_and_validate
from db import Fault, file_io, finish_io, require
from development import bindings
from maintenance import preferences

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


class AttachmentStream(StreamingResponse):
    """Even a failed header hand-off must relinquish the blob lease."""

    def __init__(self, store, blob, source, **kwargs):
        self.store = store
        self.blob = blob
        self.source = source
        super().__init__(source, **kwargs)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                await self.source.aclose()
            finally:
                self.store.leases.release(self.blob)


async def fail_upload(db, draft_id, upload_id, code):
    # After a revocation, only the fixed cleanup path can finish a pending
    # upload. It has no authority to create attachments or store user content.
    task = asyncio.create_task(
        db.call(drafts.fail_upload_content, draft_id, upload_id, code),
        context=Context(),
    )
    await finish_io(task)


def register(router, jobs):
    db, store = jobs.db, jobs.store

    from session_messaging import store as links

    @router.post("/branches", response_model=list[c.SessionCandidate])
    async def connected_sessions(body: c.ConnectedDevices):
        await jobs.network.join(body.peers)
        rows = await db.read(links.candidates, jobs.providers)
        rows.extend(
            await jobs.network.candidates({peer.library for peer in body.peers})
        )
        return rows

    @router.get("/branches", response_model=list[c.SessionCandidate])
    async def candidates():
        rows = await db.read(links.candidates, jobs.providers)
        if jobs.network:
            rows.extend(await jobs.network.candidates())
        return rows

    @router.get("/branches/{id}/references", response_model=list[c.SessionCandidate])
    async def references(id: str):
        return await db.read(links.held, id, jobs.network)

    @router.delete("/branches/{id}/references/{reference}", status_code=204)
    async def revoke_reference(id: str, reference: str):
        def remove(d):
            d.execute("DELETE FROM session_refs WHERE holder=? AND id=?", id, reference)

        await db.call(remove)
        return Response(status_code=204)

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
            require(harness, "HARNESS_REQUIRED", 422)
            directory = bindings.check(
                d, d.get("trees", node["tree_id"])["project_id"], body.development_id
            )
            target = jobs.resolve(harness, development=bool(directory))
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

    @router.patch("/branches/{id}/todo", response_model=c.BranchTodoResponse)
    async def set_todo(id: str, body: c.BranchTodo):
        return await db.call(records.set_todo, id, body.todo)

    @router.post("/branches/{id}/read", response_model=c.MarkBranchReadResponse)
    async def mark_read(id: str, body: c.MarkBranchReadRequest):
        return await db.call(commands.mark_read, id, body.event_version)

    @router.get("/trees/{id}", response_model=c.TreeDetail)
    async def tree(id: str):
        data = await db.read(records.tree, id, jobs.pending)
        records.add_sidebar_models(data["branches"], jobs.providers)
        return data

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

    @router.post(
        "/branches/{id}/receipt",
        response_model=c.CommandReceipt | c.QueueCommandReceipt | c.UnacceptedCommand,
    )
    async def receipt(id: str, body: c.ReceiptQuery, key: Key):
        run = db.call if body.close_if_missing else db.read
        return await run(commands.resolve_receipt, id, key, body)

    queue_path = "/branches/{id}/question-queue"

    @router.get(queue_path, response_model=c.QueueSnapshot)
    async def question_queue(id: str):
        return await db.read(jobs.followups.snapshot, id)

    @router.post(queue_path, response_model=c.QueueReceipt, status_code=202)
    async def enqueue_question(id: str, body: c.QueueAdd, key: Key):
        return await jobs.followups.command(id, "queue_add", body, key)

    @router.post(queue_path + "/resume", response_model=c.QueueReceipt, status_code=202)
    async def resume_questions(id: str, body: c.QueueResume, key: Key):
        return await jobs.followups.command(id, "queue_resume", body, key)

    @router.post(
        queue_path + "/{item_id}/steer", response_model=c.QueueReceipt, status_code=202
    )
    async def steer_question(id: str, item_id: str, body: c.QueueSteer, key: Key):
        return await jobs.followups.command(id, "queue_steer", body, key, item_id)

    @router.post(queue_path + "/{item_id}/withdraw", response_model=c.QueueReceipt)
    async def withdraw_question(id: str, item_id: str, body: c.QueueWithdraw, key: Key):
        return await jobs.followups.command(id, "queue_withdraw", body, key, item_id)

    @router.post(queue_path + "/{item_id}/restore", response_model=c.QueueReceipt)
    async def restore_question(id: str, item_id: str, body: c.QueueChange, key: Key):
        return await jobs.followups.command(id, "queue_restore", body, key, item_id)

    @router.post(queue_path + "/{item_id}/resolve", response_model=c.QueueReceipt)
    async def resolve_question(id: str, item_id: str, body: c.QueueResolve, key: Key):
        return await jobs.followups.command(id, "queue_resolve", body, key, item_id)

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

    @router.post(
        "/messages/{id}/regenerate",
        status_code=202,
        response_model=c.RegenerateAccepted,
    )
    async def regenerate(id: str, body: c.RegenerateMessageRequest, key: Key):
        return await jobs.submit("regenerate", id, body.model_dump(exclude_unset=True), key)

    @router.post("/runs/{id}/retry", status_code=202, response_model=c.RetryRunAccepted)
    async def retry(id: str, key: Key, body: c.RetryRunRequest | None = None):
        return await jobs.submit(
            "retry", id, body.model_dump(exclude_none=True, exclude_unset=True) if body else {}, key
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
            h = d.get("branches", draft["branch_id"])["harness_id"]
            require(h, "HARNESS_REQUIRED", 422)
            return draft["harness_id"] or h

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
            media_type, preview_kind = await file_io(sniff_and_validate, tmp_path, ext)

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
            # Keep the file and the DB row together if the transport drops
            # between publishing a new blob and the transaction acknowledgement.
            upload_dto, draft_rev = await finish_io(
                asyncio.create_task(
                    store.commit_content(tmp_path, sha256_hex, actual_size, commit_fn)
                )
            )
            tmp_path = None
            response.headers["X-Draft-Revision"] = str(draft_rev)
            return upload_dto
        except Fault as exc:
            if tmp_path is not None:
                store.release_temp(tmp_path)
            if not cancel_ev.is_set() and exc.code != "NOT_FOUND":
                await fail_upload(db, draft_id, upload_id, exc.code)
            raise
        except BaseException:
            if tmp_path is not None:
                store.release_temp(tmp_path)
            await fail_upload(db, draft_id, upload_id, "UPLOAD_INTERRUPTED")
            raise
        finally:
            store.unregister_upload(upload_id)

    @router.delete("/drafts/{draft_id}/uploads/{upload_id}", status_code=204)
    async def delete_upload_route(draft_id: str, upload_id: str, response: Response):
        draft_rev, _ = await db.call(drafts.delete_upload, draft_id, upload_id)
        store.cancel_upload(upload_id)
        await store.gc_pending_blobs(db)
        response.headers["X-Draft-Revision"] = str(draft_rev)

    @router.get(
        "/branches/{id}/attachments", response_model=c.BranchAttachmentsResponse
    )
    async def list_attachments_route(
        id: str,
        version_id: str | None = Query(default=None),
        fork_version_id: str | None = Query(default=None),
        run_id: str | None = Query(default=None),
        draft_id: str | None = Query(default=None),
    ):
        resp, _ = await db.read(
            lambda d: drafts.compute_materials(
                d,
                id,
                version_id=version_id,
                run_id=run_id,
                fork_version_id=fork_version_id,
                draft_id=draft_id,
            )
        )
        return resp

    @router.get("/branches/{id}/attachments/{attachment_id}/content")
    async def attachment_content_route(
        id: str,
        attachment_id: str,
        queue_item_id: str | None = Query(default=None),
        download: bool = False,
        version_id: str | None = Query(default=None),
        fork_version_id: str | None = Query(default=None),
        run_id: str | None = Query(default=None),
        draft_id: str | None = Query(default=None),
    ):
        meta = await db.read(
            lambda d: drafts.authorize_content(
                d,
                id,
                attachment_id,
                queue_item_id=queue_item_id,
                download=download,
                version_id=version_id,
                run_id=run_id,
                fork_version_id=fork_version_id,
                draft_id=draft_id,
            )
        )
        blob_id = meta["blob_id"]
        store.leases.acquire(blob_id)
        try:
            verified = await file_io(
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
            with verified.open("rb") as fh:
                while True:
                    chunk = await file_io(fh.read, STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    yield chunk

        return AttachmentStream(
            store,
            blob_id,
            body_stream(),
            status_code=200,
            media_type="application/octet-stream" if download else content_type,
            headers={
                "Content-Length": str(meta["size_bytes"]),
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(meta["name"], safe="")
                if download
                else "inline",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": ATTACHMENT_CONTENT_CSP,
            },
        )

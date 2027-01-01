"""Side uploads share quota, file validation, blob deduplication and leases."""

import asyncio

from fastapi import Request

import attachments as files
from contracts import ReserveUploadRequest
from db import file_io, finish_io, now, require, uid
from records import cleanup_orphans
from workspaces.capacity import Upload, current_upload


def declared(d, chat, key):
    row = d.one(
        "SELECT * FROM side_files WHERE id=? AND chat_id=? AND attachment_id IS NULL",
        key,
        chat,
    )
    return Upload(d.owner_id, chat, key, row["size_bytes"], row["created_at"])


def reserve(d, chat, body):
    from records import require_tree

    branch = d.get("side_chats", chat)["branch_id"]
    require_tree(d, d.get("branches", branch)["tree_id"])
    name, _ = files.validate_filename(body.name, list(files.UPLOAD_EXTENSIONS))
    require(0 < body.size_bytes <= files.MAX_FILE_BYTES, "INVALID_FILE", 422)
    require(
        d.value(
            "SELECT count(*) FROM side_files WHERE chat_id=? AND turn_id IS NULL", chat
        )
        < files.MAX_NEW_FILES,
        "INVALID_ATTACHMENT_INPUT",
        422,
    )
    key = uid()
    d.insert(
        "side_files",
        id=key,
        chat_id=chat,
        name=name,
        size_bytes=body.size_bytes,
        created_at=now(),
    )
    return {"id": key, "name": name}


def register(router, jobs):
    db, store = jobs.db, jobs.store

    @router.post("/side-chats/{id}/uploads")
    async def reserve_side_file(id: str, body: ReserveUploadRequest):
        return await db.call(reserve, id, body)

    @router.delete("/side-chats/{id}/uploads/{file}", status_code=204)
    async def discard(id: str, file: str):
        def remove(d):
            d.execute(
                "DELETE FROM side_files WHERE id=? AND chat_id=? AND turn_id IS NULL",
                file,
                id,
            )
            cleanup_orphans(d)

        await db.call(remove)
        await store.gc_pending_blobs(db)

    @router.put("/side-chats/{id}/uploads/{file}/content")
    async def upload(id: str, file: str, req: Request):
        row = await db.read(
            lambda d: d.one(
                "SELECT * FROM side_files WHERE chat_id=? AND id=?", id, file
            )
        )
        name, ext = files.validate_filename(row["name"], list(files.UPLOAD_EXTENSIONS))
        event = store.register_upload_cancel(file)
        tmp = None
        try:
            tmp, sha, size = await store.stream_to_temp(
                req.stream(), row["size_bytes"], event
            )
            media, preview = await file_io(files.sniff_and_validate, tmp, ext)

            def save(d, blob):
                require(
                    declared(d, id, file) == current_upload.get(), "UPLOAD_CONFLICT"
                )
                if d.value("SELECT 1 FROM attachment_blobs WHERE id=?", blob):
                    d.update("attachment_blobs", blob, state="available")
                else:
                    d.insert(
                        "attachment_blobs",
                        id=blob,
                        sha256=sha,
                        size_bytes=size,
                        state="available",
                        created_at=now(),
                    )
                aid = uid()
                d.insert(
                    "attachments",
                    id=aid,
                    blob_id=blob,
                    name=name,
                    extension=ext,
                    media_type=media,
                    preview_kind=preview,
                    created_at=now(),
                )
                d.update("side_files", file, attachment_id=aid)
                return {"id": file, "name": name}

            async def commit(blob):
                return await db.call(save, blob)

            async def lookup(digest):
                result = await db.read(
                    lambda d: d.rows(
                        "SELECT id,state FROM attachment_blobs WHERE sha256=?", digest
                    )
                )
                return (result[0]["id"], result[0]["state"]) if result else (None, None)

            commit.lookup = lookup  # type: ignore[attr-defined]  # BlobStore lookup callback
            return await finish_io(
                asyncio.create_task(store.commit_content(tmp, sha, size, commit))
            )
        finally:
            if tmp is not None:
                store.release_temp(tmp)
            store.unregister_upload(file)

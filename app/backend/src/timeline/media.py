"""Capture only native image blocks and explicitly supplied, workspace-relative images."""

import asyncio
import base64
import hashlib
import io
import os
import stat
from contextlib import AsyncExitStack
from pathlib import Path

from PIL import Image

from attachments import gif_preview_allowed
from db import file_io, now, require, uid

from . import store

MAX = 8 * 1024**2
FORMATS = {"PNG": "png", "JPEG": "jpeg", "WEBP": "webp", "GIF": "gif"}


def decode(block, directory):
    if data := block.get("data"):
        require(
            isinstance(data, str) and len(data) <= 4 * ((MAX + 2) // 3), "INVALID_FILE"
        )
        raw = base64.b64decode(data, validate=True)
    else:
        from answer_files import _open_regular
        from development.worker import identity

        root = Path(directory["path"])
        require(identity(root) == directory["identity"], "DIRECTORY_CHANGED")
        path = Path(block["path"])
        if path.is_absolute():
            path = path.relative_to(root)
        with os.fdopen(_open_regular(root, path), "rb") as source:
            st = os.fstat(source.fileno())
            require(
                stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= MAX,
                "INVALID_FILE",
            )
            raw = source.read(MAX + 1)
            require(
                len(raw) == st.st_size
                and os.fstat(source.fileno()).st_ctime_ns == st.st_ctime_ns,
                "INVALID_FILE",
            )
    require(0 < len(raw) <= MAX, "INVALID_FILE")
    with Image.open(io.BytesIO(raw), formats=list(FORMATS)) as image:
        mime = "image/" + FORMATS[image.format or ""]
        require(not block.get("mimeType") or block["mimeType"] == mime, "INVALID_FILE")
        width, height = image.size
        if image.format == "GIF":
            require(gif_preview_allowed(image), "INVALID_FILE")
            # The inline player uses the original, never a static PNG thumbnail.
            return raw, mime, width, height, None
        require(
            0 < width * height <= 40_000_000
            and not getattr(image, "is_animated", False),
            "INVALID_FILE",
        )
        image.load()
        image.thumbnail((480, 480))
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.info.clear()
        thumb = io.BytesIO()
        image.save(thumb, "PNG")
        small = thumb.getvalue()
    return raw, mime, width, height, small if len(small) <= 256 * 1024 else None


def capture(e, update, parent=None):
    if getattr(e.ticket, "side_chat", False) or e.purpose != "answer" or e.clock.phase == "ended":
        return
    blocks = update.get("content") or []
    for slot, block in enumerate(blocks if isinstance(blocks, list) else [blocks]):
        if isinstance(block, dict) and block.get("type") == "content":
            block = block.get("content")
        if not isinstance(block, dict) or block.get("type") != "image":
            continue
        key = (parent or update.get("messageId") or uid(), slot)
        if key in e.media or len(e.media) >= 32:
            continue
        origin = (
            "generated"
            if update.get("name") in ("generate_image", "image_generation")
            else ("tool" if parent else "assistant")
        )
        body = {
            "media_id": uid(),
            "origin": origin,
            "slot": slot,
            "state": "pending",
            "mime": None,
            "width": None,
            "height": None,
            "bytes": None,
            "has_thumbnail": False,
        }
        e.put("image", key, body, parent=parent)
        e.media[key] = asyncio.create_task(prepare(e, key, block, body))


async def drain(e):
    if e.media:
        await asyncio.gather(*e.media.values(), return_exceptions=True)


async def prepare(e, key, block, body):
    from .runtime import flush

    ticket = e.ticket
    jobs = ticket.jobs
    blobs = jobs.store
    try:
        await flush(e)
        async with e.image_lock:
            ticket.check()
            directory = e.directory
            if path := block.get("path"):
                import answer_files
                from development.worker import identity

                workspace = answer_files.current.get()
                if workspace and workspace.base and Path(path).is_absolute():
                    for root in (workspace.out, workspace.inputs):
                        if Path(path).is_relative_to(root):
                            directory = {"path": str(root), "identity": identity(root)}
                            break
            raw, mime, width, height, thumb = await file_io(decode, block, directory)
            require(e.image_bytes + len(raw) <= 64 * 1024**2, "STORAGE_LIMIT")
            e.image_bytes += len(raw)
            if ticket.output:
                ticket.output.reserve_file(len(raw) + len(thumb or b"") + 4096)
            contents = [(raw, mime)]
            if thumb:
                contents.append((thumb, "image/png"))
            attachments = []
            objects = {}
            async with AsyncExitStack() as stack:
                for digest in sorted(
                    {hashlib.sha256(data).hexdigest() for data, _ in contents}
                ):
                    await stack.enter_async_context(blobs._sha_lock(digest))
                for data, kind in contents:
                    digest = hashlib.sha256(data).hexdigest()
                    if digest not in objects:
                        existing = await jobs.db.read(
                            lambda d, h=digest: d.value(
                                "SELECT id FROM attachment_blobs WHERE sha256=?", h
                            )
                        )
                        blob = existing or uid()
                        if not existing or not await file_io(
                            blobs.verify_or_quarantine, blob, digest
                        ):
                            tmp = blobs.tmp_dir / uid()
                            blobs._active_tmp_files.add(tmp)
                            stack.callback(blobs.release_temp, tmp)
                            await file_io(tmp.write_bytes, data)
                            blobs.publish(tmp, blob)
                        objects[digest] = (blob, len(data))
                    ext = kind.split("/")[-1]
                    attachments.append(
                        {
                            "id": uid(),
                            "name": "preview." + ext,
                            "extension": ext,
                            "media_type": kind,
                            "preview_kind": "image",
                            "blob_id": objects[digest][0],
                            "created_at": now(),
                            "upload_id": None,
                        }
                    )
                ready = dict(
                    body,
                    state="available",
                    mime=mime,
                    width=width,
                    height=height,
                    bytes=len(raw),
                    has_thumbnail=bool(thumb),
                )

                def publish(d):
                    ticket.check()
                    row = d.get("timeline_executions", e.id)
                    require(
                        row["epoch"] == e.epoch and row["phase"] != "ended",
                        "INTERRUPTED",
                    )
                    for digest, (blob, size) in objects.items():
                        d.execute(
                            """INSERT INTO attachment_blobs(id,sha256,size_bytes,state,created_at)
                        VALUES(?,?,?,'available',?) ON CONFLICT(id) DO UPDATE SET state='available'""",
                            blob,
                            digest,
                            size,
                            now(),
                        )
                    for item in attachments:
                        d.insert("attachments", **item)
                    changed = d.execute(
                        """UPDATE timeline_media SET original_id=?,thumb_id=?,width=?,height=?,state='available'
                      WHERE media_id=? AND execution_id=? AND state='pending'""",
                        attachments[0]["id"],
                        attachments[1]["id"] if thumb else None,
                        width,
                        height,
                        body["media_id"],
                        e.id,
                    )
                    require(changed.rowcount == 1, "INTERRUPTED")
                    item = dict(e.items["image", key], body=ready)
                    store.commit(
                        d,
                        row,
                        store.head_of(row),
                        [store.write_item(d, e.id, item, "", now())],
                    )
                    return item

                e.items["image", key] = await jobs.db.call(publish)
    except Exception:  # noqa: BLE001 - the preview is optional, never expose decoder errors
        # A missing, malformed or oversized preview cannot invalidate the answer.
        if e.clock.phase != "ended":
            e.put("image", key, dict(body, state="rejected"))


def expire(d):
    for media in d.rows(
        """SELECT m.* FROM timeline_media m JOIN timeline_executions e ON e.id=m.execution_id
        JOIN branches b ON b.id=e.branch_id JOIN trees t ON t.id=b.tree_id JOIN projects p ON p.id=t.project_id
        WHERE m.state='available' AND m.expires_at<=? AND e.phase='ended' AND t.state='active'
        AND p.state='active' LIMIT 100""",
        now(),
    ):
        key = media["execution_id"]
        row = d.get("timeline_executions", key)
        item = d.one(
            "SELECT * FROM timeline_items WHERE execution_id=? AND item_id=?",
            key,
            media["item_id"],
        )
        item = store.project_item(item, "")
        item["body"].update(state="expired", has_thumbnail=False)
        d.execute(
            "UPDATE timeline_media SET original_id=NULL,thumb_id=NULL,state='expired' WHERE media_id=?",
            media["media_id"],
        )
        store.commit(
            d, row, store.head_of(row), [store.write_item(d, key, item, "", now())]
        )

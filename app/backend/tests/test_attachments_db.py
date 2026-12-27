"""Database migration 0004, triggers, orphan cleanup, recovery, and lease-safe GC tests."""

from datetime import UTC, datetime, timedelta

import pytest

import commands as cmd
import drafts
import records
from attachments import BlobStore
from db import Database, now, uid


async def test_triggers_recovery_expiry_and_lease_gc(tmp_path, monkeypatch):
    from account_client import account_library
    cfg = account_library(tmp_path)
    db = Database(cfg)
    store = BlobStore(cfg)

    try:
        pid=await db.read(lambda d:d.value("select id from projects"))
        tid=await db.call(records.create,pid,"DB测试树","fake")
        branch_id=(await db.read(records.tree,tid))["root_branch_id"]

        # Create question + assistant version
        def setup_versions(d):
            qv = records.question(d, branch_id, "首问", None)
            ans_msg = d.value(
                "select id from messages where role='assistant' and predecessor_version_id=?",
                qv,
            )
            av = uid()
            records.version(d, ans_msg, av, "回答内容")
            d.update("branches", branch_id, active_tip_id=av)
            return qv, av

        qv, av = await db.call(setup_versions)

        # Prepare a blob + attachment on disk
        blob_id = uid()
        blob_bytes = b"hello blob gc test"
        import hashlib

        sha = hashlib.sha256(blob_bytes).hexdigest()
        obj_path = store.object_path(blob_id)
        obj_path.write_bytes(blob_bytes)

        def insert_att(d):
            d.insert(
                "attachment_blobs",
                id=blob_id,
                sha256=sha,
                size_bytes=len(blob_bytes),
                state="available",
                created_at=now(),
            )
            aid = uid()
            d.insert(
                "attachments",
                id=aid,
                blob_id=blob_id,
                name="a.txt",
                extension="txt",
                media_type="text/plain",
                preview_kind="text",
                created_at=now(),
                upload_id=None,
            )
            return aid

        att_id = await db.call(insert_att)

        # Trigger: question_attachments rejects assistant version
        with pytest.raises(Exception, match="user version"):
            await db.call(
                lambda d: d.insert(
                    "question_attachments",
                    question_version_id=av,
                    attachment_id=att_id,
                    position=0,
                )
            )

        # Valid bind to user version + immutability trigger on UPDATE
        await db.call(
            lambda d: d.insert(
                "question_attachments",
                question_version_id=qv,
                attachment_id=att_id,
                position=0,
            )
        )
        with pytest.raises(Exception, match="immutable"):
            await db.call(
                lambda d: d.execute(
                    "update question_attachments set position=1 where attachment_id=?",
                    att_id,
                )
            )

        # Delete binding -> orphan cleanup marks blob pending_delete
        pending = await db.call(
            lambda d: (
                d.execute("delete from question_attachments where attachment_id=?", att_id),
                records.cleanup_orphans(d),
            )[1]
        )
        assert blob_id in pending

        # Active read lease prevents physical deletion
        store.leases.acquire(blob_id)
        assert await store.gc_pending_blobs(db) == 0
        assert obj_path.exists()

        # A transient sharing error must leave enough state for GC to retry.
        store.leases.release(blob_id)
        with monkeypatch.context() as patch:
            unlink = type(obj_path).unlink

            def busy(path, *args, **kwargs):
                if path == obj_path:
                    raise PermissionError
                return unlink(path, *args, **kwargs)

            patch.setattr(type(obj_path), "unlink", busy)
            assert await store.gc_pending_blobs(db) == 0
        assert obj_path.read_bytes() == blob_bytes
        assert await store.gc_pending_blobs(db) == 1
        assert not obj_path.exists()
        assert await db.read(
            lambda d: d.rows("select id from attachment_blobs where id=?", blob_id)
        ) == []

        # Startup recovery unlocks preparing draft & fails reserved/uploading uploads
        def setup_stale_draft(d):
            dr, _ = drafts.create_or_get_draft(d, branch_id, "question", None)
            did = dr["draft_id"]
            up_id = uid()
            drafts.reserve_upload(d, did, up_id, "wait.txt", 10, ["txt"])
            # Make an older upload to test expire_stale_uploads too
            old_ts = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
            d.update("draft_uploads", up_id, updated_at=old_ts)
            return did, up_id

        did, _up_id = await db.call(setup_stale_draft)
        expired = await db.call(drafts.expire_stale_uploads, 300.0)
        assert expired == 1
        dr_after = await db.read(drafts.get_draft, did)
        assert dr_after["uploads"][0]["state"] == "failed"
        assert dr_after["uploads"][0]["error"]["code"] == "UPLOAD_INTERRUPTED"

        # Add another reserved upload and verify recover() marks it failed
        up2 = uid()
        await db.call(drafts.reserve_upload, did, up2, "wait2.txt", 10, ["txt"])
        await db.call(cmd.recover)
        dr_rec = await db.read(drafts.get_draft, did)
        u2 = next(u for u in dr_rec["uploads"] if u["upload_id"] == up2)
        assert u2["state"] == "failed"
        assert u2["error"]["code"] == "UPLOAD_INTERRUPTED"
    finally:
        await db.engine.dispose()


async def test_reupload_preserves_old_readonly_blob_until_replacement(
    tmp_path, monkeypatch
):
    import hashlib
    import os
    import stat

    from db import Settings

    store = BlobStore(Settings(data=tmp_path))
    blob = uid()
    old = store.object_path(blob)
    old.write_bytes(b"damaged")
    old.chmod(0o400)
    data = b"restored"
    digest = hashlib.sha256(data).hexdigest()

    async def commit(blob_id):
        return blob_id

    async def missing(sha):
        assert sha == digest
        return blob, "missing"

    commit.lookup = missing
    temp = store.tmp_dir / uid()
    temp.write_bytes(data)
    with monkeypatch.context() as patch:

        def fail(source, target):
            raise PermissionError

        patch.setattr(os, "replace", fail)
        with pytest.raises(PermissionError):
            await store.commit_content(temp, digest, len(data), commit)
    assert old.read_bytes() == b"damaged"
    assert not old.stat().st_mode & stat.S_IWUSR
    assert not temp.exists()
    temp.write_bytes(data)
    assert await store.commit_content(temp, digest, len(data), commit) == blob
    assert old.read_bytes() == data
    assert not old.stat().st_mode & stat.S_IWUSR

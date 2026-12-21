"""Account project export, attachment backup, restore and tamper rejection."""

import time

import catalog_client as catalog
from test_api import Browser

from db import uid

ORIGIN = "http://127.0.0.1:8000"
COMBO = {"harness_id":"fake","model": "gpt-6-luna", "effort": "low"}


def test_project_export_and_attachment_bundle(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        http = ui.http
        created = catalog.create(http,"备份测试树")
        tree_id = created["tree"]["id"]
        branch_id = created["root_branch"]["id"]

        # Upload & bind an attachment on turn 1
        d1 = http.post(f"branches/{branch_id}/drafts", json={"kind": "question", "anchor": None}).json()
        u1 = uid()
        payload_bytes = b"UNIQUE_BACKUP_CONTENT_12345"
        http.put(f"drafts/{d1['draft_id']}/uploads/{u1}", json={"name": "note.txt", "size_bytes": len(payload_bytes)})
        up1 = http.put(f"drafts/{d1['draft_id']}/uploads/{u1}/content", headers={"content-type":"application/octet-stream"}, content=payload_bytes)
        att_id = up1.raise_for_status().json()["attachment"]["attachment_id"]
        rev1 = int(up1.headers["X-Draft-Revision"])

        r1 = http.post(
            f"branches/{branch_id}/questions",
            json=dict(
                **COMBO,
                question="带附件首问",
                tip_version_id=None,
                draft_id=d1["draft_id"],
                draft_revision=rev1,
                attachment_ids=[att_id],
                focus_attachment_ids=[att_id],
            ),
            headers={"Idempotency-Key": uid()},
        ).json()
        for _ in range(300):
            if http.get(f"runs/{r1['run_id']}").json()["status"] == "completed":
                break
            time.sleep(0.005)

        # Also save a draft with a second attachment (must be included in bundle_v2 backup)
        d2 = http.post(f"branches/{branch_id}/drafts", json={"kind": "question", "anchor": None}).json()
        u2 = uid()
        draft_bytes = b"DRAFT_ONLY_BLOB_999"
        http.put(f"drafts/{d2['draft_id']}/uploads/{u2}", json={"name": "draft.md", "size_bytes": len(draft_bytes)})
        http.put(f"drafts/{d2['draft_id']}/uploads/{u2}/content", headers={"content-type":"application/octet-stream"}, content=draft_bytes)

        pid=catalog.workspace(http)
        assert http.get(f"trees/{tree_id}/export").status_code==404
        project=http.get(f"projects/{pid}/export").json()
        assert project["export_version"]==4 and project["kind"]=="project"
        exp=project["trees"][0]
        assert "turns" not in exp["branches"][0]
        user_vers = [v for v in exp["branches"][0]["versions"] if v["role"] == "user"]
        assert user_vers[0]["question_files"]["attachments"][0]["attachment_id"] == att_id
        assert "UNIQUE_BACKUP_CONTENT_12345" not in str(exp)
        assert "DRAFT_ONLY_BLOB_999" not in str(exp)

        # 2. Create bundle_v2 backup
        b_rec = http.post("backups").json()
        assert b_rec["format"] == "bundle_v2"
        assert b_rec["attachment_count"] == 2
        assert b_rec["missing_count"] == 0
        assert b_rec["compatible"] is True

        # Tamper check: extra file in objects/ rejected with 422
        extra_file = ui.cfg.data / "backups" / b_rec["id"] / "objects" / "rogue"
        extra_file.write_bytes(b"rogue")
        assert http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).status_code == 422
        extra_file.unlink()

        # Restore busy gate: active read lease rejects restore with 409 BRANCH_BUSY
        ui.handle.store.leases.acquire("dummy-lease")
        try:
            assert http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).status_code == 409
        finally:
            ui.handle.store.leases.release("dummy-lease")

        # Delete the tree, then restore bundle_v2 -> tree, draft, and physical blob are all restored!
        op=catalog.delete(http,tree_id)
        assert not http.get(f"trees?project_id={pid}").json()["trees"]
        assert http.post("backups").json()["code"]=="PENDING_DELETIONS"
        catalog.undo(http,op)
        old_library=http.headers["X-Library-Id"]
        res_v2 = http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).json()
        assert res_v2["attachment_count"] == 2
        assert res_v2["missing_count"] == 0
        assert http.post("backups").json()["code"]=="LIBRARY_CHANGED"
        http.headers.pop("X-Library-Id")
        assert catalog.workspace(http)==pid and old_library!=http.headers["X-Library-Id"]
        assert len(http.get(f"trees?project_id={pid}").json()["trees"])==1
        assert http.get(f"branches/{branch_id}/attachments/{att_id}/content").content == payload_bytes
        restored_drafts = http.get(f"branches/{branch_id}/drafts").json()
        assert len(restored_drafts) == 1 and restored_drafts[0]["uploads"][0]["name"] == "draft.md"

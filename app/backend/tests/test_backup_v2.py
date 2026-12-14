"""Export v2, bundle_v2 backup/restore, legacy sqlite_v1 migration restore, tamper rejection, and busy gates."""

import sqlite3
import time
from contextlib import closing

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from api import build
from db import ROOT, Settings, uid
from maintenance import copy_db
from providers import FakeAgentProvider

ORIGIN = "http://127.0.0.1:8000"
COMBO = {"model": "gpt-6-luna", "effort": "low"}


def test_export_v2_bundle_backup_restore_and_legacy_sqlite_v1(tmp_path):
    agent = FakeAgentProvider()
    agent.delay = 0.001
    cfg = Settings(data=tmp_path, provider="fake", flush_interval=0.03)
    app = build(cfg, agent)

    with TestClient(app, base_url=ORIGIN + "/api/v1", headers={"origin": ORIGIN}) as http:
        http.get("settings").raise_for_status()
        http.patch("settings", json=dict(**COMBO, first_use_confirmed=True)).raise_for_status()
        created = http.post("trees", json={"title": "备份测试树"}).json()
        tree_id = created["tree"]["id"]
        branch_id = created["root_branch"]["id"]

        # Upload & bind an attachment on turn 1
        d1 = http.post(f"branches/{branch_id}/drafts", json={"kind": "question", "anchor": None}).json()
        u1 = uid()
        payload_bytes = b"UNIQUE_BACKUP_CONTENT_12345"
        http.put(f"drafts/{d1['draft_id']}/uploads/{u1}", json={"name": "note.txt", "size_bytes": len(payload_bytes)})
        up1 = http.put(f"drafts/{d1['draft_id']}/uploads/{u1}/content", content=payload_bytes)
        att_id = up1.json()["attachment"]["attachment_id"]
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
        http.put(f"drafts/{d2['draft_id']}/uploads/{u2}/content", content=draft_bytes)

        # 1. Single-tree export v2: metadata only, no raw bytes, no drafts
        exp = http.get(f"trees/{tree_id}/export").json()
        assert exp["export_version"] == 2
        assert exp["branches"][0]["turns"][0]["question_files"]["attachments"][0]["attachment_id"] == att_id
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
        extra_file = tmp_path / "backups" / b_rec["id"] / "objects" / "rogue"
        extra_file.write_bytes(b"rogue")
        assert http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).status_code == 422
        extra_file.unlink()

        # Restore busy gate: active read lease rejects restore with 409 BRANCH_BUSY
        app.state.store.leases.acquire("dummy-lease")
        try:
            assert http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).status_code == 409
        finally:
            app.state.store.leases.release("dummy-lease")

        # Delete the tree, then restore bundle_v2 -> tree, draft, and physical blob are all restored!
        tree_rev = http.get(f"trees/{tree_id}").json()["revision"]
        assert http.delete(f"trees/{tree_id}", headers={"If-Match": str(tree_rev)}).status_code == 204
        assert http.get("trees").json() == []

        res_v2 = http.post(f"backups/{b_rec['id']}/restore", json={"confirm": True}).json()
        assert res_v2["attachment_count"] == 2
        assert res_v2["missing_count"] == 0
        assert len(http.get("trees").json()) == 1
        assert http.get(f"branches/{branch_id}/attachments/{att_id}/content").content == payload_bytes
        restored_drafts = http.get(f"branches/{branch_id}/drafts").json()
        assert len(restored_drafts) == 1 and restored_drafts[0]["uploads"][0]["name"] == "draft.md"

        # 3. Create a genuine legacy 0003 sqlite_v1 backup and restore it -> empty attachments set!
        legacy_id = uid()
        legacy_db = tmp_path / "backups" / f"{legacy_id}.sqlite3"
        acfg = Config(str(ROOT / "alembic.ini"))
        acfg.attributes["path"] = legacy_db
        command.upgrade(acfg, "0003")
        with closing(sqlite3.connect(legacy_db)) as con, con:
            t_id, b_id, ts = uid(), uid(), "2026-12-14T00:00:00+00:00"
            con.execute(
                "insert into trees(id,title,revision,created_at,updated_at) values(?,?,?,?,?)",
                (t_id, "旧版树", 1, ts, ts),
            )
            con.execute(
                "insert into branches(id,tree_id,title,created_at,updated_at) values(?,?,?,?,?)",
                (b_id, t_id, "旧版树", ts, ts),
            )
            copy_db(legacy_db, tmp_path / "backups" / f".tmp-{legacy_id}")
            (tmp_path / "backups" / f".tmp-{legacy_id}").replace(legacy_db)

        listing = http.get("backups").json()
        legacy_entry = next(x for x in listing if x["id"] == legacy_id)
        assert legacy_entry["format"] == "sqlite_v1"
        assert legacy_entry["attachment_count"] == 0
        assert legacy_entry["compatible"] is True

        res_legacy = http.post(f"backups/{legacy_id}/restore", json={"confirm": True}).json()
        assert res_legacy["attachment_count"] == 0
        assert res_legacy["missing_count"] == 0
        assert http.get("trees").json()[0]["title"] == "旧版树"
        # Old physical blobs MUST NOT remain after restoring sqlite_v1
        assert list(app.state.store.objects_dir.iterdir()) == []

"""End-to-end HTTP API tests for drafts, 3-phase uploads, S(Q) isolation, preview headers, and deletion."""

import io
import zipfile

import catalog_client as catalog
import pytest
from test_api import Browser

from attachments import MAX_FILE_BYTES
from db import uid

ORIGIN = "http://127.0.0.1:8000"
COMBO = {"harness_id":"fake","model": "gpt-6-luna", "effort": "low"}


def make_docx_bytes(text: str = "Hello DOCX") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        zf.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def make_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(200, 100, 60)).save(buf, format="PNG")
    return buf.getvalue()


def make_gif_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "red").save(
        buf, "GIF", save_all=True, append_images=[Image.new("RGB", (16, 16), "blue")],
        duration=100, loop=0,
    )
    return buf.getvalue()


def make_pdf_bytes(encrypted: bool = False) -> bytes:
    enc = b"/Encrypt 9 0 R " if encrypted else b""
    return (
        b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"trailer\n<< " + enc + b"/Root 1 0 R >>\n%%EOF\n"
    )


class ClientHelper(Browser):
    def __enter__(self):
        super().__enter__()
        self.confirm()
        return self

    def create_root(self, title="测试树") -> tuple[str, str]:
        res = catalog.create(self.http,title)
        return res["tree"]["id"], res["root_branch"]["id"]

    def upload_file(self, draft_id: str, name: str, data: bytes) -> tuple[dict, int]:
        up_id = uid()
        r1 = self.http.put(
            f"drafts/{draft_id}/uploads/{up_id}",
            json={"name": name, "size_bytes": len(data)},
        )
        assert r1.status_code == 201, r1.text
        r2 = self.http.put(
            f"drafts/{draft_id}/uploads/{up_id}/content",
            content=data,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r2.status_code == 200, r2.text
        return r2.json(), int(r2.headers["X-Draft-Revision"])

    def wait_run(self, run_id: str) -> dict:
        import time

        for _ in range(300):
            data = self.http.get(f"runs/{run_id}").json()
            if data["status"] not in ("queued", "running", "cancelling"):
                return data
            time.sleep(0.005)
        raise AssertionError("run timeout")

    def wait_req(self, req_id: str) -> dict:
        import time

        for _ in range(300):
            data = self.http.get(f"requests/{req_id}").json()
            if data["status"] != "preparing":
                return data
            time.sleep(0.005)
        raise AssertionError("req timeout")


def test_attachment_routes_and_valid_upload(tmp_path):
    with ClientHelper(tmp_path) as ui:
        caps = ui.http.get("capabilities").json()["harnesses"][0]
        assert caps["files"]["enabled"] is True
        assert caps["files"]["max_new_files"] == 10
        assert caps["files"]["max_file_bytes"] == MAX_FILE_BYTES
        assert caps["files"]["read_events"] is False
        assert "py" in caps["files"]["source_extensions"]

        _, b = ui.create_root()
        # Create question draft: 201 first, 200 on second call
        r_new = ui.http.post(f"branches/{b}/drafts", json={"kind": "question", "anchor": None})
        assert r_new.status_code == 201
        draft = r_new.json()
        did = draft["draft_id"]
        r_dup = ui.http.post(f"branches/{b}/drafts", json={"kind": "question", "anchor": None})
        assert r_dup.status_code == 200
        assert r_dup.json()["draft_id"] == did

        # Validation errors: empty, >100MiB, bad names
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "a.txt", "size_bytes": 0}).json()["code"] == "EMPTY_FILE"
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "a.txt", "size_bytes": MAX_FILE_BYTES + 1}).status_code == 413
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "..", "size_bytes": 10}).json()["code"] == "INVALID_FILE"
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "../a.txt", "size_bytes": 10}).json()["code"] == "INVALID_FILE"

        # Idempotent reserve & KEY_CONFLICT
        u1 = uid()
        assert ui.http.put(f"drafts/{did}/uploads/{u1}", json={"name": "a.txt", "size_bytes": 5}).status_code == 201
        assert ui.http.put(f"drafts/{did}/uploads/{u1}", json={"name": "a.txt", "size_bytes": 5}).status_code == 200
        assert ui.http.put(f"drafts/{did}/uploads/{u1}", json={"name": "b.txt", "size_bytes": 5}).json()["code"] == "KEY_CONFLICT"

        # The gateway rejects a mismatched length before consuming the reservation.
        assert ui.http.put(f"drafts/{did}/uploads/{u1}/content", headers={"Content-Type":"application/octet-stream"}, content=b"123").json()["code"] == "SIZE_MISMATCH"
        ui.http.delete(f"drafts/{did}/uploads/{u1}").raise_for_status()
        # Corrupt PNG & encrypted PDF rejected
        u_png = uid()
        ui.http.put(f"drafts/{did}/uploads/{u_png}", json={"name": "bad.png", "size_bytes": 10})
        assert ui.http.put(f"drafts/{did}/uploads/{u_png}/content", headers={"Content-Type":"application/octet-stream"}, content=b"not-a-png!").json()["code"] == "INVALID_FILE"
        u_pdf = uid()
        enc_pdf = make_pdf_bytes(encrypted=True)
        ui.http.put(f"drafts/{did}/uploads/{u_pdf}", json={"name": "sec.pdf", "size_bytes": len(enc_pdf)})
        assert ui.http.put(f"drafts/{did}/uploads/{u_pdf}/content", headers={"Content-Type":"application/octet-stream"}, content=enc_pdf).json()["code"] == "ENCRYPTED_FILE"

        # Upload 10 valid files -> 11th rejected with TOO_MANY_FILES
        uploaded_ids = []
        opaque = {"effort.HTML": "html", "a.exe": "exe", "README": "", ".gitignore": "", "a.svg": "svg"}
        names = [*opaque, *(f"f{i}.txt" for i in range(5))]
        for name in names:
            up, _ = ui.upload_file(did, name, b"<html>\x00" if name in opaque else b"hello")
            if name in opaque:
                att = up["attachment"]
                assert (att["name"], att["extension"]) == (name, opaque[name])
                assert (att["media_type"], att["preview_kind"]) == ("application/octet-stream", "none")
            assert up["state"] == "ready"
            uploaded_ids.append(up["upload_id"])
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "f10.txt", "size_bytes": 5}).json()["code"] == "TOO_MANY_FILES"

        # Delete 1 upload (204 + X-Draft-Revision) -> repeated lookup is absent, slot freed
        del_r = ui.http.delete(f"drafts/{did}/uploads/{uploaded_ids[0]}")
        assert del_r.status_code == 204
        assert "X-Draft-Revision" in del_r.headers
        assert ui.http.delete(f"drafts/{did}/uploads/{uploaded_ids[0]}").status_code == 404
        assert ui.http.put(f"drafts/{did}/uploads/{uid()}", json={"name": "f10.txt", "size_bytes": 5}).status_code == 201


def test_gif_preview_keeps_animation_and_bounds_decoding(tmp_path, monkeypatch):
    with ClientHelper(tmp_path) as ui:
        _, branch = ui.create_root()
        draft = ui.http.post(f"branches/{branch}/drafts", json={"kind": "question"}).json()
        did = draft["draft_id"]
        raw = make_gif_bytes()
        upload, _ = ui.upload_file(did, "loop.GIF", raw)
        att = upload["attachment"]
        assert (att["media_type"], att["preview_kind"]) == ("image/gif", "image")
        path = f"branches/{branch}/attachments/{att['attachment_id']}/content"
        response = ui.http.get(path, params={"draft_id": did})
        assert response.headers["content-type"] == "image/gif"
        assert response.content == raw

        monkeypatch.setattr("attachments.MAX_GIF_TOTAL_PIXELS", 16 * 16)
        large, _ = ui.upload_file(did, "large.gif", raw)
        assert large["attachment"]["preview_kind"] == "none"

        path = f"drafts/{did}/uploads/{uid()}"
        bad = b"GIF89a" + bytes(10)
        ui.http.put(path, json={"name": "bad.gif", "size_bytes": len(bad)}).raise_for_status()
        response = ui.http.put(
            path + "/content", content=bad, headers={"Content-Type": "application/octet-stream"}
        )
        assert response.json()["code"] == "INVALID_FILE"


@pytest.mark.parametrize(
    ("name", "header", "mime"),
    [
        ("clip.MP4", b"\x00\x00\x00\x14ftypisom\x00\x00\x02\x00isom", "video/mp4"),
        ("clip.mov", b"\x00\x00\x00\x08wide", "video/quicktime"),
    ],
)
def test_video_upload_uses_original_file_without_inline_preview(tmp_path, name, header, mime):
    with ClientHelper(tmp_path) as ui:
        caps = ui.http.get("capabilities").json()["harnesses"][0]["files"]
        ext = name.rsplit(".", 1)[1].lower()
        assert ext in caps["extensions"]
        _, branch = ui.create_root()
        draft = ui.http.post(f"branches/{branch}/drafts", json={"kind": "question"}).json()
        did = draft["draft_id"]

        data = header + b"\x00\x00\x00\x0cmdatdata"
        upload, _ = ui.upload_file(did, name, data)
        attachment = upload["attachment"]
        assert (attachment["name"], attachment["extension"]) == (name, ext)
        assert (attachment["media_type"], attachment["preview_kind"]) == (mime, "none")
        content = f"branches/{branch}/attachments/{attachment['attachment_id']}/content"
        response = ui.http.get(content, params={"draft_id": did})
        assert response.json()["code"] == "PREVIEW_UNAVAILABLE"

        path = f"drafts/{did}/uploads/{uid()}"
        ui.http.put(path, json={"name": name, "size_bytes": 12}).raise_for_status()
        response = ui.http.put(
            path + "/content",
            headers={"Content-Type": "application/octet-stream"},
            content=b"not a video!",
        )
        assert response.json()["code"] == "INVALID_FILE"


@pytest.mark.parametrize("kind", ["selection", "answer"])
def test_sq_recursive_isolation_regeneration_preview_headers_and_idempotency(tmp_path, kind):
    with ClientHelper(tmp_path) as ui:
        tree_id, branch_a = ui.create_root("隔离测试")

        # A1: plain text (no files)
        r_a1 = ui.http.post(
            f"branches/{branch_a}/questions",
            json=dict(**COMBO, question="A1 无附件" + "x" * 5000, tip_version_id=None),
            headers={"Idempotency-Key": uid()},
        ).json()
        ui.wait_run(r_a1["run_id"])
        a1_ans = r_a1["answer_version_id"]

        # A2: attach F (tco.py + doc.docx + img.png)
        dr = ui.http.post(f"branches/{branch_a}/drafts", json={"kind": "question", "anchor": None}).json()
        did = dr["draft_id"]
        up_py, _ = ui.upload_file(did, "tco.py", b"def f():\n    return 1\n")
        up_docx, _ = ui.upload_file(did, "notes.docx", make_docx_bytes("DOCX_SECRET"))
        up_png, rev = ui.upload_file(did, "pic.png", make_png_bytes())
        py_id = up_py["attachment"]["attachment_id"]
        docx_id = up_docx["attachment"]["attachment_id"]
        png_id = up_png["attachment"]["attachment_id"]

        # The shell's PDF and clickjacking policy is exercised on the real
        # entry in test_entry.py. This suite checks the attachment response.
        # Draft preview allowed in draft_id mode; .docx returns 415 PREVIEW_UNAVAILABLE
        py_prev = ui.http.get(f"branches/{branch_a}/attachments/{py_id}/content", params={"draft_id": did})
        assert py_prev.status_code == 200
        assert py_prev.headers["content-type"].startswith("text/plain")
        assert py_prev.headers["content-disposition"] == "inline"
        assert py_prev.headers["x-content-type-options"] == "nosniff"
        assert py_prev.headers["cross-origin-resource-policy"] == "same-origin"
        assert "sandbox;" in py_prev.headers["content-security-policy"]
        assert "x-frame-options" not in py_prev.headers
        assert ui.http.get(
            f"branches/{branch_a}/attachments/{docx_id}/content", params={"draft_id": did}
        ).json()["code"] == "PREVIEW_UNAVAILABLE"

        # PATCH draft text & focus; stale If-Match returns 409 DRAFT_CONFLICT
        assert ui.http.patch(
            f"drafts/{did}",
            json={"question": "A2 附 F", "focus_attachment_ids": [docx_id]},
            headers={"If-Match": str(rev - 1)},
        ).json()["code"] == "DRAFT_CONFLICT"
        patched = ui.http.patch(
            f"drafts/{did}",
            json={"question": "A2 附 F", "focus_attachment_ids": [docx_id]},
            headers={"If-Match": str(rev)},
        ).json()
        rev = patched["draft_revision"]

        # Submit A2 with 4-tuple and verify idempotent replay AFTER draft is consumed
        submit_key = uid()
        a2_payload = dict(
            **COMBO,
            question="A2 附 F",
            tip_version_id=a1_ans,
            draft_id=did,
            draft_revision=rev,
            attachment_ids=[py_id, docx_id, png_id],
            focus_attachment_ids=[docx_id],
        )
        r_a2 = ui.http.post(
            f"branches/{branch_a}/questions",
            json=a2_payload,
            headers={"Idempotency-Key": submit_key},
        ).json()
        r_a2_replay = ui.http.post(
            f"branches/{branch_a}/questions",
            json=a2_payload,
            headers={"Idempotency-Key": submit_key},
        ).json()
        assert r_a2_replay == r_a2
        ui.wait_run(r_a2["run_id"])
        a2_ans = r_a2["answer_version_id"]

        # Draft consumed
        assert ui.http.get(f"drafts/{did}").status_code == 404
        # Turn & RunSnapshot carry question_files
        b_detail = ui.http.get(f"branches/{branch_a}").json()
        page = ui.http.get(f"branches/{branch_a}/sync").raise_for_status().json()
        assert page["changes"]["turns"][1]["question_files"] == b_detail["turns"][1]["question_files"]
        assert [a["attachment_id"] for a in b_detail["turns"][1]["question_files"]["attachments"]] == [
            py_id,
            docx_id,
            png_id,
        ]
        assert ui.http.get(f"runs/{r_a2['run_id']}").json()["question_files"]["focus_attachment_ids"] == [docx_id]

        # A3: attach G
        dr3 = ui.http.post(f"branches/{branch_a}/drafts", json={"kind": "question", "anchor": None}).json()
        up_g, rev3 = ui.upload_file(dr3["draft_id"], "G.txt", b"TOKEN_G")
        g_id = up_g["attachment"]["attachment_id"]
        r_a3 = ui.http.post(
            f"branches/{branch_a}/questions",
            json=dict(
                **COMBO,
                question="A3 附 G",
                tip_version_id=a2_ans,
                draft_id=dr3["draft_id"],
                draft_revision=rev3,
                attachment_ids=[g_id],
                focus_attachment_ids=[g_id],
            ),
            headers={"Idempotency-Key": uid()},
        ).json()
        ui.wait_run(r_a3["run_id"])

        # Create B from A1 (even after A3): B must see NO files, and 404 on F & G
        anchor_a1 = {
            "message_version_id": a1_ans,
            "start_offset": 0,
            "end_offset": 2,
            "exact_text": "递归",
            "prefix": "",
            "suffix": " 🌱",
            "normalization_version": 1,
        }
        req_b = ui.http.post(
            f"branches/{branch_a}/children",
            json=dict(**COMBO, revision=1, title="B", anchor=anchor_a1, question="B 首问"),
            headers={"Idempotency-Key": uid()},
        ).json()
        res_b = ui.wait_req(req_b["request_id"])
        assert res_b["status"] == "ready"
        branch_b = res_b["branch_id"]
        ui.wait_run(res_b["run_id"])
        assert ui.http.get(f"branches/{branch_b}/attachments").json()["items"] == []
        assert ui.http.get(f"branches/{branch_b}/attachments/{py_id}/content").status_code == 404
        assert ui.http.get(f"branches/{branch_b}/attachments/{g_id}/content").status_code == 404

        # Create child draft for C from A2 with H, test summary failure unlocks draft without creating branch
        anchor_a2 = {
            "message_version_id": a2_ans,
            "start_offset": 0,
            "end_offset": 2,
            "exact_text": "递归",
            "prefix": "",
            "suffix": " 🌱",
            "normalization_version": 1,
        }
        if kind == "answer":
            anchor_a2 = {"kind": "answer", "message_version_id": a2_ans}
        dr_c = ui.http.post(f"branches/{branch_a}/drafts", json={"kind": "child", "anchor": anchor_a2}).json()
        cid = dr_c["draft_id"]
        up_h, rev_c = ui.upload_file(cid, "H.txt", b"TOKEN_H")
        h_id = up_h["attachment"]["attachment_id"]
        # Inherited fork materials for C exclude G
        fork_mats = ui.http.get(f"branches/{branch_a}/attachments", params={"fork_version_id": a2_ans}).json()
        assert {m["attachment_id"] for m in fork_mats["items"]} == {py_id, docx_id, png_id}

        # Trigger SUMMARY_FAILED -> draft preserved & unlocked
        ui.agent.summary_failure = True
        tree_rev = ui.http.get(f"trees/{tree_id}").json()["revision"]
        # B01: bare text fits, inherited files and image allowance do not.
        ui.agent.windows[COMBO["model"]] = 2000
        over = ui.http.post(
            f"branches/{branch_a}/children",
            json=dict(**COMBO,revision=tree_rev,anchor=anchor_a2,question="C 首问",
                draft_id=cid,draft_revision=rev_c,attachment_ids=[h_id],focus_attachment_ids=[py_id,h_id]),
            headers={"Idempotency-Key":uid()},
        )
        assert over.status_code == 422 and over.json()["code"]=="INPUT_TOO_LONG"
        assert ui.http.get(f"trees/{tree_id}").json()["revision"]==tree_rev
        assert ui.http.get(f"drafts/{cid}").json()["draft_revision"]==rev_c
        ui.agent.windows[COMBO["model"]] = 7000  # mandatory input fits, A1 does not
        req_fail = ui.http.post(
            f"branches/{branch_a}/children",
            json=dict(
                **COMBO,
                revision=tree_rev,
                title="C",
                anchor=anchor_a2,
                question="C 首问",
                draft_id=cid,
                draft_revision=rev_c,
                attachment_ids=[h_id],
                focus_attachment_ids=[py_id, h_id],
            ),
            headers={"Idempotency-Key": uid()},
        ).json()
        fail_res = ui.wait_req(req_fail["request_id"])
        assert fail_res["status"] == "failed"
        assert fail_res["error"]["code"] == "SUMMARY_FAILED"
        assert "A1 无附件" in ui.agent.summaries[-1] and "tco.py" not in ui.agent.summaries[-1]
        unlocked = ui.http.get(f"drafts/{cid}").json()
        assert unlocked["preparing_request_id"] is None
        assert unlocked["uploads"][0]["state"] == "ready"

        # Retry C creation with success
        ui.agent.summary_failure = False
        ui.agent.windows.clear()
        req_c = ui.http.post(
            f"branches/{branch_a}/children",
            json=dict(
                **COMBO,
                revision=tree_rev,
                title="C",
                anchor=anchor_a2,
                question="C 首问",
                draft_id=cid,
                draft_revision=unlocked["draft_revision"],
                attachment_ids=[h_id],
                focus_attachment_ids=[py_id, h_id],
            ),
            headers={"Idempotency-Key": uid()},
        ).json()
        res_c = ui.wait_req(req_c["request_id"])
        assert res_c["status"] == "ready"
        branch_c = res_c["branch_id"]
        ui.wait_run(res_c["run_id"])

        # C sees F + H, NOT G; A still sees F + G, NOT H
        c_mats = ui.http.get(f"branches/{branch_c}/attachments").json()
        assert {m["attachment_id"] for m in c_mats["items"]} == {py_id, docx_id, png_id, h_id}
        assert ui.http.get(f"branches/{branch_c}/attachments/{g_id}/content").status_code == 404
        a_mats = ui.http.get(f"branches/{branch_a}/attachments").json()
        assert {m["attachment_id"] for m in a_mats["items"]} == {py_id, docx_id, png_id, g_id}
        assert ui.http.get(f"branches/{branch_a}/attachments/{h_id}/content").status_code == 404

        # Delete C, verify H blob physically GC'd, regenerate A2 -> A now sees only F (not G)
        tree_rev2 = ui.http.get(f"trees/{tree_id}").json()["revision"]
        assert ui.http.delete(f"branches/{branch_c}", headers={"If-Match": str(tree_rev2)}).status_code == 204
        regen_a2 = ui.http.post(
            f"messages/{r_a2['question_message_id']}/regenerate",
            json={"answer_version_id": a2_ans},
            headers={"Idempotency-Key": uid()},
        ).json()
        ui.wait_run(regen_a2["run_id"])
        after_regen = ui.http.get(f"branches/{branch_a}/attachments").json()
        assert {m["attachment_id"] for m in after_regen["items"]} == {py_id, docx_id, png_id}

        # Historical version lookup for old A3 still shows G in its own question_files & version_id context
        hist_mats = ui.http.get(
            f"branches/{branch_a}/attachments", params={"version_id": r_a3["question_version_id"]}
        ).json()
        assert g_id in {m["attachment_id"] for m in hist_mats["items"]}
        assert ui.http.get(f"versions/{r_a3['question_version_id']}").json()["question_files"]["attachments"][0]["attachment_id"] == g_id

        # Only a branch with access can distinguish a missing blob (410).
        store = ui.handle.store
        for p in store.objects_dir.iterdir():
            p.chmod(0o600)
            p.unlink()
        assert ui.http.get(f"branches/{branch_a}/attachments/{py_id}/content").status_code == 410
        assert ui.http.get(f"branches/{branch_b}/attachments/{py_id}/content").status_code == 404


def test_cancelled_turn_follows_next_question_and_its_descendants(tmp_path):
    with ClientHelper(tmp_path) as ui:
        _, branch = ui.create_root()
        base = ui.ask(branch, "起点")
        url = f"branches/{branch}"
        draft = ui.post(f"{url}/drafts", {"kind": "question", "anchor": None}, 201)
        did = draft["draft_id"]
        upload, rev = ui.upload_file(did, "screen.png", make_png_bytes())
        aid = upload["attachment"]["attachment_id"]
        original = ui.agent.response
        ui.agent.response = "已生成的菜单字号建议"
        task = ui.post(
            f"{url}/questions",
            dict(**COMBO, question="放大菜单字号", tip_version_id=base["answer_version_id"],
                 draft_id=did, draft_revision=rev, attachment_ids=[aid], focus_attachment_ids=[]),
        )
        route = "runs/" + task["run_id"]
        done = ui.wait(route)
        ui.agent.response = original
        assert ui.post(route + "/cancel", {"displayed_seq": 0}, 200)["visible_status"] == "cancelled"
        assert ui.get(url + "/attachments")["items"][0]["attachment_id"] == aid
        assert ui.get(url + "/attachments?fork_version_id=" + base["answer_version_id"])["items"] == []
        resumed = ui.ask(branch, "请继续任务")
        prompt = ui.agent.calls[-1][-1]
        assert prompt.count("放大菜单字号") == 1 and aid in prompt
        assert prompt.count(done["text"]) == 1
        assert (
            prompt.index("放大菜单字号")
            < prompt.index(done["text"])
            < prompt.index("请继续任务")
        )
        ui.fork(resumed, "后续分支")
        prompt = ui.agent.calls[-1][-1]
        assert prompt.count("放大菜单字号") == 1 and aid in prompt
        assert prompt.count(done["text"]) == 1
        ui.fork(base, "较早分支")
        prompt = ui.agent.calls[-1][-1]
        assert all(text not in prompt for text in ("放大菜单字号", done["text"], aid))

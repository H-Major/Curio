"""ReaderBroker ACL, native multi-format worker parsing, session narrowing isolation, and native images."""

import asyncio
import hashlib
import io
from dataclasses import replace
from unittest.mock import AsyncMock

import catalog_client as catalog
import pytest
from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches
from test_api import Browser

from attachments import BlobStore, ToolEnv
from db import Fault, Settings, uid
from reader_broker import AuthorizedBlob, ReaderBroker
from reader_mcp import call_broker

ORIGIN = "http://127.0.0.1:8000"
COMBO = {"harness_id":"fake","model": "gpt-6-luna", "effort": "low"}


def _put_blob(store: BlobStore, ext: str, data: bytes) -> AuthorizedBlob:
    bid = uid()
    aid = uid()
    sha = hashlib.sha256(data).hexdigest()
    path = store.object_path(bid)
    path.write_bytes(data)
    path.chmod(0o400)
    return AuthorizedBlob(
        attachment_id=aid,
        blob_id=bid,
        sha256=sha,
        extension=ext,
        state="available",
    )


@pytest.mark.parametrize("binary", [None, "/bin/false", "/bin/true"])
async def test_reader_never_starts_an_unknown_interpreter(tmp_path, monkeypatch, binary):
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, replace(ToolEnv.detect(cfg), reader_launcher=binary))
    spawn = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    await broker.start()
    try:
        item = _put_blob(store, "txt", b"must not leave the store")
        token = broker.register_run("run", "branch", 1, [item])
        assert not broker.ready and broker.sock_path is None
        assert broker.mcp_server_config(token) is None
        res = await broker.invoke(token, {"attachment_id": item.attachment_id})
        assert res["error_code"] == "FILE_READER_UNAVAILABLE"
        spawn.assert_not_called()
    finally:
        await broker.close()


async def test_delegation_shrinks_grants_and_revokes_the_whole_tree(tmp_path):
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    files = [_put_blob(store, "txt", value) for value in (b"shared", b"parent only")]
    token = broker.register_run("root", "branch", 1, files)
    allowed, private = [item.attachment_id for item in files]
    with broker.subset(token, [allowed]) as child:
        with (
            pytest.raises(Fault, match="PERMISSION_DENIED"),
            broker.subset(child, [private]),
        ):
            pytest.fail("child requested an attachment outside its grant")
        with broker.subset(child, [allowed]) as nested:
            assert len({token, child, nested}) == 3
            broker.revoke_run("root")
            for stale in (token, child, nested):
                with (
                    pytest.raises(Fault, match="PERMISSION_DENIED"),
                    broker.subset(stale, [allowed]),
                ):
                    pytest.fail("revoked grant still usable")
    assert not broker._tokens_by_run and not broker._grants_by_token


async def test_worker_only_receives_readonly_input_and_runtime(tmp_path, monkeypatch):
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    await broker.start()
    try:
        if not broker.ready:
            pytest.skip("reader unavailable")
        # Use the real broker and native worker with a diagnostic in place
        # of the parser. Only synthetic data is visible to the test.
        (tmp_path / "outside.txt").write_text("not granted")
        monkeypatch.setenv("CURIO_PRIVATE_TEST", "hidden")
        worker = tmp_path / "probe.py"
        worker.write_text(
            """import json, os, socket, sys
from pathlib import Path
blob = Path(json.load(sys.stdin)["path"])
print(json.dumps({
    "text": blob.read_text(),
    "writable": os.access(blob, os.W_OK),
    "sibling": Path(__file__).with_name("outside.txt").exists(),
    "private_env": "CURIO_PRIVATE_TEST" in os.environ,
    "input": str(blob),
    "limited": os.name != "posix" or __import__("resource").getrlimit(0)[0] == 90,
}))
"""
        )
        monkeypatch.setattr("reader_broker.WORKER_PATH", worker)
        item = _put_blob(store, "txt", b"granted")
        token = broker.register_run("run", "branch", 1, [item])
        result = await broker.invoke(token, {"attachment_id": item.attachment_id})
        from pathlib import Path
        copy = Path(result.pop("input"))
        assert not copy.exists() and not copy.parent.exists()
        assert store.object_path(item.blob_id).read_bytes() == b"granted"
        assert result == {
            "text": "granted",
            "writable": False,
            "sibling": False,
            "private_env": False,
            "limited": True,
        }
    finally:
        await broker.close()


async def test_native_reader_route_is_bound_to_session_and_live_grant(tmp_path):
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    broker = ReaderBroker(store, ToolEnv.detect(cfg))
    await broker.start()
    try:
        if not broker.ready:
            pytest.skip("reader unavailable")
        item = _put_blob(store, "txt", b"allowed")
        token = broker.register_run("run", "branch", 1, [item])
        config = broker.mcp_server_config(token)
        assert config and broker.verified_token([config]) == token
        with pytest.raises(Fault, match="FILE_READER_UNAVAILABLE"):
            broker.verified_token([dict(config, command="other")])
        with pytest.raises(Fault, match="FILE_READER_UNAVAILABLE"):
            broker.verified_token([config, config])

        async def read(key):
            return await asyncio.to_thread(
                call_broker,
                str(broker.sock_path),
                key,
                {"attachment_id": item.attachment_id},
            )

        key = "channel:sid"
        assert (await read(key))["error_code"] == "PERMISSION_DENIED"
        with broker.native_session("channel", "sid", token):
            assert (await read("other:sid"))["error_code"] == "PERMISSION_DENIED"
            assert (await read("channel:other"))["error_code"] == "PERMISSION_DENIED"
            assert (await read(key))["text"] == "1: allowed"
        assert (await read(key))["error_code"] == "PERMISSION_DENIED"
        with broker.native_session("channel", "sid", token):
            broker.revoke_branch("branch")
            assert (await read(key))["error_code"] == "PERMISSION_DENIED"
        with (
            pytest.raises(Fault, match="PERMISSION_DENIED"),
            broker.native_session("channel", "sid", token),
        ):
            pytest.fail("revoked grant accepted")
    finally:
        await broker.close()


async def test_reader_broker_acl_and_multiformat_parsing(tmp_path):
    cfg = Settings(data=tmp_path)
    store = BlobStore(cfg)
    tool_env = ToolEnv.detect(cfg)
    broker = ReaderBroker(store, tool_env, timeout=20.0)
    await broker.start()
    try:
        if not broker.ready:
            pytest.skip("reader unavailable")
        # 1. Text / Python with line_start..line_end
        py_blob = _put_blob(store, "py", b"line1\nMARKER_PY_42\nline3\nline4\n")

        # 2. Real DOCX
        doc = Document()
        doc.add_paragraph("MARKER_DOCX_99")
        buf = io.BytesIO()
        doc.save(buf)
        docx_blob = _put_blob(store, "docx", buf.getvalue())

        # 3. Real XLSX with two sheets
        wb = Workbook()
        ws1 = wb.active
        assert ws1 is not None
        ws1.title = "Summary"
        ws1["A1"] = "FIRST_SHEET"
        ws2 = wb.create_sheet("Metrics")
        ws2["B2"] = "MARKER_XLSX_77"
        buf_x = io.BytesIO()
        wb.save(buf_x)
        xlsx_blob = _put_blob(store, "xlsx", buf_x.getvalue())

        # 4. Real PPTX
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        tb = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
        tb.text_frame.text = "MARKER_PPTX_88"
        buf_p = io.BytesIO()
        prs.save(buf_p)
        pptx_blob = _put_blob(store, "pptx", buf_p.getvalue())

        # 5. Unauthorized blob (NOT granted)
        secret_blob = _put_blob(store, "txt", b"FORBIDDEN_SECRET_TOKEN")

        token = broker.register_run(
            "run-1", "branch-1", 1, [py_blob, docx_blob, xlsx_blob, pptx_blob]
        )

        # Valid reads
        res_py = await broker.invoke(
            token, {"attachment_id": py_blob.attachment_id, "line_start": 2, "line_end": 2}
        )
        assert res_py["ok"] is True
        assert "MARKER_PY_42" in res_py["text"]
        assert "line1" not in res_py["text"]

        res_docx = await broker.invoke(token, {"attachment_id": docx_blob.attachment_id})
        assert res_docx["ok"] is True
        assert "MARKER_DOCX_99" in res_docx["text"]

        res_xlsx = await broker.invoke(
            token, {"attachment_id": xlsx_blob.attachment_id, "sheet": "Metrics"}
        )
        assert res_xlsx["ok"] is True
        assert "MARKER_XLSX_77" in res_xlsx["text"]

        res_pptx = await broker.invoke(token, {"attachment_id": pptx_blob.attachment_id, "page": 1})
        assert res_pptx["ok"] is True
        assert "MARKER_PPTX_88" in res_pptx["text"]

        # Optional OCR test if tesseract + tessdata detected locally
        if tool_env.ocr_ready:
            img = Image.new("RGB", (320, 80), color=(255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.text((20, 25), "CURIO987", fill=(0, 0, 0))
            ibuf = io.BytesIO()
            img.save(ibuf, format="PNG")
            img_blob = _put_blob(store, "png", ibuf.getvalue())
            token2 = broker.register_run("run-ocr", "branch-1", 1, [img_blob])
            res_ocr = await broker.invoke(
                token2, {"attachment_id": img_blob.attachment_id, "ocr": True}
            )
            assert res_ocr["ok"] is True
            assert res_ocr["meta"]["ocr_used"] is True
            broker.revoke_run("run-ocr")

        # Security rejections: unauthorized attachment, extra parameter, path traversal, reversed lines
        assert (
            await broker.invoke(token, {"attachment_id": secret_blob.attachment_id})
        )["error_code"] == "PERMISSION_DENIED"
        assert (
            await broker.invoke(token, {"attachment_id": py_blob.attachment_id, "path": "/etc/passwd"})
        )["error_code"] == "INVALID_ATTACHMENT_INPUT"
        assert (
            await broker.invoke(token, {"attachment_id": "/etc/passwd"})
        )["error_code"] == "INVALID_ATTACHMENT_INPUT"
        assert (
            await broker.invoke(
                token, {"attachment_id": py_blob.attachment_id, "line_start": 5, "line_end": 2}
            )
        )["error_code"] == "INVALID_ATTACHMENT_INPUT"

        # Revocation immediately blocks further reads
        broker.revoke_run("run-1")
        assert (
            await broker.invoke(token, {"attachment_id": py_blob.attachment_id})
        )["error_code"] == "PERMISSION_DENIED"
    finally:
        await broker.close()


def test_session_narrowing_rebuilds_session_and_isolates_search_and_images(tmp_path):
    def _png():
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), color=(10, 20, 30)).save(buf, format="PNG")
        return buf.getvalue()

    with Browser(tmp_path) as ui:
        http, agent = ui.http, ui.agent
        ui.confirm()
        ui.patch_settings({"search_enabled":True}).raise_for_status()
        b = catalog.create(http,"会话隔离")["root_branch"]["id"]

        def wait_run(rid):
            import time

            for _ in range(300):
                d = http.get(f"runs/{rid}").json()
                if d["status"] not in ("queued", "running", "cancelling"):
                    return d
                time.sleep(0.005)
            pytest.fail("timeout")

        # Turn 1: an authorized native image and search coexist in one session.
        d1 = http.post(f"branches/{b}/drafts", json={"kind": "question", "anchor": None}).json()
        u_img = uid()
        png_bytes = _png()
        http.put(f"drafts/{d1['draft_id']}/uploads/{u_img}", json={"name": "v.png", "size_bytes": len(png_bytes)})
        binary = {"Content-Type": "application/octet-stream"}
        up1 = http.put(
            f"drafts/{d1['draft_id']}/uploads/{u_img}/content",
            content=png_bytes,
            headers=binary,
        )
        img_id = up1.json()["attachment"]["attachment_id"]
        rev1 = int(up1.headers["X-Draft-Revision"])

        r1 = http.post(
            f"branches/{b}/questions",
            json=dict(
                **COMBO,
                question="看图",
                tip_version_id=None,
                draft_id=d1["draft_id"],
                draft_revision=rev1,
                attachment_ids=[img_id],
                focus_attachment_ids=[img_id],
            ),
            headers={"Idempotency-Key": uid()},
        ).json()
        wait_run(r1["run_id"])

        sid1 = agent.calls[-1][0]
        assert agent.sessions[sid1] is True
        assert len(agent.image_calls[-1]) == 1  # vision model gets native image
        assert agent.image_calls[-1][0]["attachment_id"] == img_id
        gen1 = http.get(f"branches/{b}").json()["session_generation"]

        # Turn 2: add G.txt -> auth set expands -> session rebuilt (new sid & generation incremented)
        d2 = http.post(f"branches/{b}/drafts", json={"kind": "question", "anchor": None}).json()
        u_g = uid()
        http.put(f"drafts/{d2['draft_id']}/uploads/{u_g}", json={"name": "G.txt", "size_bytes": 5})
        up2 = http.put(
            f"drafts/{d2['draft_id']}/uploads/{u_g}/content",
            content=b"hello",
            headers=binary,
        )
        g_id = up2.json()["attachment"]["attachment_id"]
        rev2 = int(up2.headers["X-Draft-Revision"])

        r2 = http.post(
            f"branches/{b}/questions",
            json={
                "harness_id": "fake",
                "model": "fixed",
                "effort": None,
                "question": "无视觉模型提问",
                "tip_version_id": r1["answer_version_id"],
                "draft_id": d2["draft_id"],
                "draft_revision": rev2,
                "attachment_ids": [g_id],
                "focus_attachment_ids": [],
            },
            headers={"Idempotency-Key": uid()},
        ).json()
        wait_run(r2["run_id"])
        sid2 = agent.calls[-1][0]
        assert sid2 != sid1
        assert agent.sessions[sid2] is True
        assert agent.image_calls[-1] == []  # non-vision model receives no native images
        gen2 = http.get(f"branches/{b}").json()["session_generation"]
        assert gen2 > gen1

        # Regenerate Turn 1 -> permission narrows (G excluded) -> fresh session & prompt excludes G
        reg = http.post(
            f"messages/{r1['question_message_id']}/regenerate",
            json={"answer_version_id": r1["answer_version_id"]},
            headers={"Idempotency-Key": uid()},
        ).json()
        wait_run(reg["run_id"])
        sid3, _, _, prompt3 = agent.calls[-1]
        assert sid3 != sid2
        assert g_id not in prompt3
        assert img_id in prompt3
        assert http.get(f"branches/{b}").json()["session_generation"] > gen2

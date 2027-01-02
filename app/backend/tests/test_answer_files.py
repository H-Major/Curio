import os

import pytest
from test_attachments_api import ClientHelper

import answer_files


async def test_rollback_private_inputs_and_uncommitted_files(tmp_path, monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from attachments import BlobStore
    from db import Settings, uid

    store = BlobStore(Settings(data=tmp_path))
    aid, blob = uid(), uid()
    src = store.object_path(blob)
    src.write_bytes(b"input")
    digest = hashlib.sha256(b"input").hexdigest()
    entry = {
        "name": "补充.txt", "blob_state": "available", "blob_id": blob, "sha256": digest
    }
    jobs = SimpleNamespace(
        store=store, db=SimpleNamespace(read=AsyncMock(return_value=None))
    )
    ticket = SimpleNamespace(check=lambda: None, output=None)
    publish = os.replace
    count = 0

    def fail_second(source, target):
        nonlocal count
        if target.parent == store.objects_dir:
            count += 1
            if count == 2:
                raise OSError("disk full")
        publish(source, target)

    async with answer_files.Workspace(jobs, ticket) as workspace:
        workspace.make()
        staged = {}
        await workspace.add_inputs({aid: entry}, created=staged)
        await workspace.stage_inputs()
        assert (workspace.inputs / aid / entry["name"]).read_bytes() == b"input"
        workspace.discard_inputs(staged)
        assert not (workspace.inputs / aid).exists()
        for i in range(2):
            (workspace.out / f"{i}.txt").write_bytes(str(i).encode())
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", fail_second)
            with pytest.raises(OSError, match="disk full"):
                await workspace.collect({"partial_text": ""})
    assert not store.active_temporaries() and not list(store.tmp_dir.iterdir())
    assert list(store.objects_dir.iterdir()) == [src] and src.read_bytes() == b"input"


def test_delivery_and_private_fork(tmp_path, monkeypatch):
    with ClientHelper(tmp_path) as ui:
        original = ui.agent.generate
        steps = []

        async def generate(*args, **kwargs):
            from timeline import runtime

            e = runtime.current.get()
            if e:
                await runtime.directory(e)
            ws = answer_files.current.get()
            assert ws
            if not ws.base:
                await ws.prepare(ws.jobs.runs[ws.ticket.run], {}, True)
            marker = ws.work / "script.py"
            steps.append(marker.read_text() if marker.exists() else "")
            marker.write_text(str(len(steps)))
            (ws.out / "示例.txt").write_text(str(len(steps)))
            (ws.out / "effort.html").write_bytes(b"<script>test()</script>")
            invalid = ws.out / "invalid.txt"
            if os.name == "nt":
                # Ordinary Windows accounts need no symbolic link privilege.
                other = ws.base / "outside.txt"
                other.write_bytes(b"outside")
                invalid.hardlink_to(other)
            else:
                invalid.symlink_to(marker)
            await original(*args, **kwargs)

        monkeypatch.setattr(ui.agent, "generate", generate)
        ui.agent.response = "递归 🌱 [下载](outputs/示例.txt)"
        b = ui.root()
        r = ui.ask(b, "generate")
        v = ui.branch(b)["turns"][0]["answer_versions"][0]
        files = v["answer_files"]
        assert [x["name"] for x in files] == ["示例.txt", "effort.html"]
        assert v["file_warnings"]
        html = f"branches/{b}/attachments/{files[1]['attachment_id']}/content"
        assert ui.http.get(html).json()["code"] == "PREVIEW_UNAVAILABLE"
        download = ui.http.get(html + "?download=true")
        assert download.content == b"<script>test()</script>"
        assert download.headers["content-type"] == "application/octet-stream"
        assert download.headers["content-disposition"].startswith("attachment;")
        assert download.headers["x-content-type-options"] == "nosniff"
        file = files[0]["attachment_id"]
        url = f"branches/{b}/attachments/{file}/content"
        assert ui.http.get(url + "?download=true").content == b"1"
        assert (
            ui.http.get(url.replace(b, ui.root()) + "?download=true").status_code == 404
        )
        ui.agent.response = ""
        ui.ask(b, "file only")
        assert len(ui.get(f"branches/{b}/attachments")["items"]) == 4
        assert ui.http.get(url, params={"version_id": v["id"]}).content == b"1"
        child = ui.child(r, "fork")
        assert ui.wait("runs/" + child["run_id"])["status"] == "completed"
        assert steps == ["", "1", "1"]
        backup = ui.http.post("backups").raise_for_status().json()
        ui.http.post(
            f"backups/{backup['id']}/restore", json={"confirm": True}
        ).raise_for_status()
        import catalog_client

        ui.http.headers.pop("X-Library-Id")
        catalog_client.workspace(ui.http)
        assert ui.http.get(url + "?download=true").content == b"1"


@pytest.mark.asyncio
async def test_private_workspace_tools(monkeypatch):
    from types import SimpleNamespace

    from harness_plugins import activity as clock
    from isolation import compute, resources

    if not resources.available():
        pytest.skip("Native tools unavailable")
    from db import Fault
    from identity.policy import resolve_public
    from isolation.platforms import public_web

    seen = []

    async def checked(host, port):
        seen.append(host)
        return await resolve_public(host, port)

    monkeypatch.setattr(public_web, "resolve_public", checked)
    with pytest.raises(Fault):
        await resolve_public("127.0.0.1", 443)
    async with clock.watch(60, "RUN_IDLE_TIMEOUT"), resources.group(True) as ready:
        if not ready:
            pytest.skip("No native process group")
        async with answer_files.Workspace(SimpleNamespace(store=None), None) as ws:
            ws.make()
            ws.private = True
            (ws.inputs / "sample.txt").write_text("example")
            result = await compute.execute(
                "python",
                """
from pathlib import Path
import openpyxl, docx, pptx, pip
import urllib.request
try:
    urllib.request.urlopen("https://127.0.0.1/",timeout=3)
except OSError:
    pass
else:
    raise AssertionError
import os, json
assert json.loads(Path(os.environ['CURIO_INPUTS']).read_text()) == {}
src=Path('../inputs/sample.txt')
Path('work.txt').write_text(src.read_text())
openpyxl.Workbook().save('outputs/files.xlsx')
""",
                {},
                lambda: None,
            )
            assert result["exit_code"] == 0, result
            assert (ws.work / "work.txt").read_text() == "example"
            assert (ws.out / "files.xlsx").is_file()
            assert seen == ["127.0.0.1"]

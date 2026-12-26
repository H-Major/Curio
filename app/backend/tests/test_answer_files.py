import os

import pytest
from test_attachments_api import ClientHelper

import answer_files


def test_delivery_and_private_fork(tmp_path, monkeypatch):
    with ClientHelper(tmp_path) as ui:
        original = ui.agent.generate
        steps = []

        async def generate(*args, **kwargs):
            ws = answer_files.current.get()
            assert ws
            if not ws.base:
                await ws.prepare(ws.jobs.runs[ws.ticket.run], {}, True)
            marker = ws.work / "script.py"
            steps.append(marker.read_text() if marker.exists() else "")
            marker.write_text(str(len(steps)))
            (ws.out / "示例.txt").write_text(str(len(steps)))
            (ws.out / "other.txt").write_text("extra")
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
        assert [x["name"] for x in files] == ["示例.txt", "other.txt"]
        assert v["file_warnings"]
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
        pytest.skip("Linux user scopes unavailable")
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
            pytest.skip("No delegated scope")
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
assert not Path('/run/parent').exists()
src=Path('/inputs/sample.txt')
try:
    src.write_text('bad')
except OSError:
    pass
else:
    raise AssertionError
Path('work.txt').write_text(src.read_text())
openpyxl.Workbook().save('/outputs/files.xlsx')
""",
                {},
                lambda: None,
            )
            assert result["exit_code"] == 0, result
            assert (ws.work / "work.txt").read_text() == "example"
            assert (ws.out / "files.xlsx").is_file()
            assert seen == ["127.0.0.1"]

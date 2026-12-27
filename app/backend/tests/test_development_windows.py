"""WIN-19/20. Exercise test-only native selection in a disposable account site."""

import asyncio
import json
import subprocess
import sys

import pytest
import test_development as common

from db import Fault
from development import host
from development.sessions import Development

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows 11 native required"
)


@pytest.fixture(autouse=True)
def windows_host(monkeypatch):
    monkeypatch.delenv("CURIO_DEVELOPMENT_USER", raising=False)
    monkeypatch.setattr(host, "WINDOWS_RELEASED", True)


def _descriptor(path):
    from importlib import import_module

    api = import_module("win32security")
    mask = (
        api.OWNER_SECURITY_INFORMATION
        | api.GROUP_SECURITY_INFORMATION
        | api.DACL_SECURITY_INFORMATION
    )
    return api.ConvertSecurityDescriptorToStringSecurityDescriptor(
        api.GetFileSecurity(str(path), mask), 1, mask
    )


def test_save_preserves_legacy_and_protected_dacl(tmp_path):
    from importlib import import_module

    from development import worker

    api = import_module("win32security")
    root = tmp_path / "权限"
    root.mkdir(mode=0o700)
    path = root / "文档.txt"
    path.write_bytes(b"first")
    stream = path.with_name(path.name + ":test")
    stream.write_bytes(b"metadata")
    for protected in (False, True):
        if protected:
            mask = api.DACL_SECURITY_INFORMATION
            descriptor = api.GetFileSecurity(str(path), mask)
            api.SetNamedSecurityInfo(
                str(path),
                api.SE_FILE_OBJECT,
                mask | api.PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                descriptor.GetSecurityDescriptorDacl(),
                None,
            )
        before = _descriptor(path)
        revision = worker.contents(path)[1]
        text = "third" if protected else "second"
        worker.edit(path, text, revision)
        assert path.read_bytes() == text.encode()
        assert _descriptor(path) == before
        assert stream.read_bytes() == b"metadata"


def test_save_refuses_changed_staged_file(tmp_path):
    from development import windows_worker, worker

    source = tmp_path / "existing"
    source.write_bytes(b"current")
    pending = tmp_path / "pending"
    pending.write_bytes(b"staged")
    expected = pending.stat()
    pending.rename(tmp_path / "moved")
    pending.write_bytes(b"changed")
    before = _descriptor(source)
    with pytest.raises(worker.Problem, match="SOURCE_CHANGED"):
        windows_worker.replace(pending, source, expected)
    assert source.read_bytes() == b"current" and _descriptor(source) == before


async def test_bound_editor_long_directory_and_original_case(tmp_path, monkeypatch):
    from windows_files import io_path

    monkeypatch.setenv("WSL_DISTRO_NAME", "unrelated")
    root = tmp_path / ("甲" * 125) / ("乙" * 116)
    folder = io_path(root)
    folder.mkdir(mode=0o700, parents=True)
    source = folder / "内容.md"
    source.write_text("第一版", encoding="utf-8")
    before = _descriptor(source)
    try:
        binding = await host.call("resolve", path=str(root))
        assert binding["path"] == str(root) and binding["environment"] == "Windows"
        original = await host.call("read", directory=binding, path="内容.MD")
        await host.call(
            "save",
            directory=binding,
            path="内容.MD",
            text="第二版",
            revision=original["revision"],
        )
        listing = await host.call("list", directory=binding, path="", offset=0)
        assert [row["name"] for row in listing["entries"]] == [source.name]
        assert source.read_text(encoding="utf-8") == "第二版"
        assert _descriptor(source) == before
    finally:
        source.unlink(missing_ok=True)
        folder.rmdir()


async def test_local_paths_and_identity(tmp_path, monkeypatch):
    root = tmp_path / "工作 目录"
    root.mkdir()
    directory = await host.call("resolve", path=str(root))
    page = await host.call("browse", path=str(root), offset=0)
    assert root.anchor in page["drives"]
    folder = await host.call("mkdir", path=str(root), name="新目录", offset=0)
    assert folder["parent"] == str(root)
    (root / "新目录").rmdir()
    for path in (
        r"\\invalid.test\share",
        r"\\?\C:\Windows",
        "Z:relative",
        str(root / ".."),
    ):
        with pytest.raises(Fault):
            await host.call("resolve", path=path)
    external = tmp_path / "external"
    external.mkdir()
    (external / "secret").write_text("private")
    await asyncio.to_thread(
        subprocess.run,
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(root / "link"), str(external)],
        check=True,
    )
    assert (await host.call("list", directory=directory, offset=0))["entries"] == []
    for name in [
        "link/secret",
        "secret:stream",
        "../external/secret",
        "C:secret",
        "NUL",
        "a.",
    ]:
        with pytest.raises(Fault):
            await host.call("read", directory=directory, path=name)
    root.rename(tmp_path / "old")
    root.mkdir()
    with pytest.raises(Fault) as failure:
        await host.call("check", directory=directory)
    assert failure.value.code == "DIRECTORY_CHANGED"
    monkeypatch.setenv("CURIO_DEVELOPMENT_USER", "unknown-curio-test-account")
    with pytest.raises(Fault) as failure:
        await host.call("resolve", path=str(root))
    assert failure.value.code == "DEVELOPMENT_ACCOUNT"


async def test_windows_files_git_and_binding(tmp_path):
    await common.test_files_git_and_binding(tmp_path)


async def test_windows_background_bridge(tmp_path):
    await common.test_background_tool_runs_in_bound_directory(tmp_path)


async def test_acp_pipes_and_shell(tmp_path):
    directory = await host.call("resolve", path=str(tmp_path))
    proc = await host.spawn(
        directory=directory,
        command=[
            sys.executable,
            "-I",
            "-c",
            "import json,os;print(json.dumps([os.getcwd(),input()]))",
        ],
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(b"ACP\n"), 15)
        assert json.loads(out) == [str(tmp_path), "ACP"]
    finally:
        await host.terminate(proc)
    hub = Development()
    directory["project_id"] = "test"
    try:
        terminal = await hub.start(directory, "", "first")
        assert terminal is not None
        assert terminal is await hub.start(directory, "", "first")
        await terminal.send("", 111, 32)
        await terminal.send(
            "Write-Output ('中文' + (40+2)); Write-Output $Host.UI.RawUI.WindowSize.Width; exit 7\r",
            None,
            None,
        )
        await asyncio.wait_for(terminal.monitor, 20)
        data = await terminal.read(0, False)
        assert "中文42" in data["data"] and "111" in data["data"] and data["done"]
        assert terminal.exit_code == 7
        assert not (await terminal.read(data["cursor"], False))["data"]
        second = await hub.start(directory, "Start-Sleep 60", "second")
        assert second is not None
        hub.revoke()
        await asyncio.wait_for(second.monitor, 5)
        assert second.closed and not hub.busy()
    finally:
        await hub.close()


async def test_development_attachment_grant(monkeypatch):
    from types import SimpleNamespace

    from db import uid
    from isolation import platforms
    from isolation.platforms.windows import PLATFORM
    from isolation.verification import sample_attachment

    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    aid = uid()
    turn = SimpleNamespace()
    async with (
        sample_attachment(turn, aid),
        host.backend().attachments(turn.broker, turn.token, lambda: None) as server,
    ):
        env = {i["name"]: i["value"] for i in server["env"]}
        assert turn.token not in env.values()

        async def read():
            packet = {
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "read_attachment",
                    "arguments": {"attachment_id": aid},
                },
            }
            result = await asyncio.to_thread(
                subprocess.run,
                [server["command"], *server["args"]],
                env=env,
                input=json.dumps(packet).encode() + b"\n",
                capture_output=True,
                check=True,
                timeout=45,
            )
            return json.loads(result.stdout)["result"]

        first = await read()
        assert not first["isError"] and "Python 3.12.0" in first["content"][0]["text"]
        turn.broker.revoke_session_token(turn.token)
        assert (await read())["isError"]


async def test_development_answer_and_approval(tmp_path, monkeypatch):
    from development import provider
    from harness_plugins.opencode import development

    # Launch a real interpreter with the existing ACP fixture instead of a
    # Unix shebang. The normal approval, file publication and cancellation paths apply.
    monkeypatch.setattr(provider, "binary", lambda *_: (None, sys.executable))
    configure = development.prepare

    def prepare(launch):
        configure(launch)
        launch.command = [
            sys.executable,
            "-I",
            "-X",
            "utf8",
            str(tmp_path / "opencode"),
        ]

    monkeypatch.setattr(development, "prepare", prepare)
    await common.test_native_question_and_approval(tmp_path, monkeypatch)

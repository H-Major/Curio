"""AC-47. No user logins, system services or external upstream."""

import asyncio
import json
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from isolation import platforms
from isolation.platforms import catalog
from isolation.platforms.windows import PLATFORM, host

native = pytest.mark.skipif(sys.platform != "win32", reason="native Windows required")


def test_windows_native_x64_is_independent_of_release(monkeypatch):
    monkeypatch.setattr(platforms, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(host, "machine", lambda: "windows")
    assert platforms.current() is PLATFORM
    monkeypatch.setattr(platforms, "WINDOWS_RELEASED", False)
    assert platforms.current() is None
    assert catalog.repository_hosts("windows", "x86_64") == ("windows",)
    assert catalog.runtime("linux") != catalog.runtime("windows")
    assert host.eligible(0x8664, 0)
    assert not host.eligible(0x8664, 0x014C)
    assert not host.eligible(0xAA64, 0x8664)
    assert not host.eligible(0xAA64, 0)


def test_codex_store_move_requires_same_registered_package(monkeypatch):
    from harness_plugins.codex import releases

    name = "OpenAI.Codex_1.0.0.0_x64__2p2nqsd0c76g0"
    old = PureWindowsPath("D:/WindowsApps") / name / "app/resources/codex.exe"
    new = PureWindowsPath("C:/Program Files/WindowsApps") / name
    roots = [
        new.with_name(name.replace("1.0", "2.0")),
        PureWindowsPath("C:/other") / name,
    ]
    monkeypatch.setattr(releases, "desktop_locations", lambda: roots)
    assert releases.relocated_cli(old) is None
    roots.append(new)
    assert releases.relocated_cli(old) == new / "app/resources/codex.exe"
    assert releases.relocated_cli(old.with_name("other.exe")) is None


def test_device_and_share_paths_rejected_before_io():
    from windows_files import local

    for source in (
        r"\\server\share\dir",
        r"\\?\C:\untrusted",
        r"C:relative",
        r"C:\docs\NUL.txt",
        r"C:\dir\file:stream",
        r"C:\a\..\b",
        r"C:\dir.\f",
    ):
        assert not local(PureWindowsPath(source))


@native
def test_private_files_and_account_recovery(tmp_path):
    import answer_files
    from account_programs.workers.binding import create, read
    from identity.storage import require_owned
    from windows_files import open_regular, pinned

    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    require_owned(private)
    assert create(private / "workers", "sample") == read(private / "workers", "sample")
    scratch = tmp_path / "work"
    scratch.mkdir()
    (scratch / ".ENV.local").write_bytes(b"private")
    (scratch / ".GIT").mkdir()
    (scratch / ".GIT" / "config").write_bytes(b"private")
    assert not answer_files.candidates(scratch, "", False)
    src = private / "中文 文件.txt"
    src.write_bytes(b"answer")
    target = private / "published"
    answer_files.copy_regular(private, Path(src.name), target)
    assert target.read_bytes() == b"answer"
    with pinned(src), pytest.raises(PermissionError):
        src.write_bytes(b"changed")
    from importlib import import_module

    shortcut = tmp_path / "junction"
    import_module("_winapi").CreateJunction(str(private), str(shortcut))
    try:
        with pytest.raises((OSError, ValueError)):
            open_regular(shortcut / src.name)
    finally:
        shortcut.rmdir()
    from account_programs import inventory

    program = private / "demo.exe"
    program.write_bytes(b"demo")
    digest = inventory.digest(program)
    program.write_bytes(b"Demo")
    assert inventory.digest(program) != digest
    other = private / "another"
    other.hardlink_to(src)
    with pytest.raises((OSError, ValueError)):
        open_regular(other)


@native
async def test_native_shutdown_after_disconnect_during_start_tls():
    import socket
    import ssl
    import struct

    from isolation.platforms.native.session import Session

    session = Session(PLATFORM.target, lambda: None, lambda: None)
    upgrading = asyncio.Event()
    disconnected = asyncio.Event()
    writers = []

    async def upgrade(reader, writer):
        # A CLI can drop its CONNECT stream before sending a TLS ClientHello.
        writers.append(writer)
        upgrading.set()
        try:
            await writer.start_tls(ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER))
        except OSError:
            disconnected.set()
        finally:
            writer.close()

    port = await session.listen(upgrade)
    peer = socket.socket()
    peer.setblocking(False)
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH", 1, 0))
    try:
        await asyncio.get_running_loop().sock_connect(peer, ("127.0.0.1", port))
        await asyncio.wait_for(upgrading.wait(), 3)
        peer.close()
        await asyncio.wait_for(disconnected.wait(), 3)
        await asyncio.wait_for(session.close(), 3)
        assert writers[0].is_closing()
        assert not any(server.is_serving() for server in session.servers)
    finally:
        peer.close()
        session.kill()


@native
async def test_native_shutdown_releases_idle_loopback_clients():
    from isolation.platforms.native.session import Session

    session = Session(PLATFORM.target, lambda: None, lambda: None)
    accepted = asyncio.Event()
    port = await session.listen(lambda reader, writer: accepted.set())
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        await asyncio.wait_for(accepted.wait(), 3)
        await asyncio.wait_for(session.close(), 3)
        assert not any(server.is_serving() for server in session.servers)
        assert all(stream.is_closing() for stream in session.writers)
        try:
            assert await asyncio.wait_for(reader.read(1), 3) == b""
        except ConnectionResetError:
            pass
    finally:
        writer.close()
        session.kill()


@native
def test_windows_runtime_cleanup_includes_deep_outputs(tmp_path, monkeypatch):
    from isolation.platforms.native import scratch
    from windows_files import extended

    monkeypatch.setattr(scratch, "parent", lambda: tmp_path)
    root = scratch.path("run")
    scratch.initialize(root)
    nested = root / ("目录-" * 40) / ("module-" * 23) / "part.node"
    assert len(str(nested)) > 344
    file = extended(nested)
    try:
        file.parent.mkdir(parents=True)
        file.write_bytes(b"temporary")
        file.chmod(0o400)
        scratch.remove(root)
        assert not root.exists()
    finally:
        if file.exists():
            file.chmod(0o600)
            file.unlink()
            file.parent.rmdir()
            file.parent.parent.rmdir()
            scratch.remove(root)


@native
@pytest.mark.parametrize("replace", [False, True])
def test_runtime_cleanup_after_windows_file_release(tmp_path, monkeypatch, replace):
    from contextlib import ExitStack

    from isolation.platforms.native import scratch
    from windows_files import pinned

    monkeypatch.setattr(scratch, "parent", lambda: tmp_path)
    root = scratch.path("run")
    scratch.initialize(root)
    locked = root / "busy"
    locked.write_bytes(b"temporary")
    waits = []

    with ExitStack() as held:
        held.enter_context(pinned(locked))

        def release(delay):
            waits.append(delay)
            held.close()
            if replace:
                root.rename(tmp_path / "old")
                root.mkdir()
                locked.write_bytes(b"keep")

        monkeypatch.setattr(scratch, "time", SimpleNamespace(sleep=release))
        scratch.remove(root)
    assert len(waits) == 1
    if replace:
        assert locked.read_bytes() == b"keep"
    else:
        assert not root.exists()


@native
async def test_windows_reader_and_work_files(tmp_path):
    import answer_files
    from isolation.platforms.native import reader

    work = Path(answer_files.__file__).with_name("reader_worker.py")
    from openpyxl import Workbook

    src = tmp_path / "工作 表.xlsx"
    book = Workbook()
    assert book.active
    book.active.append(["已授权"])
    book.save(src)
    book.close()
    proc, name = await reader.spawn(reader.launcher(), work, None, None, src, "xlsx")
    try:
        data, _ = await asyncio.wait_for(
            proc.communicate(json.dumps({"path": name, "extension": "xlsx"}).encode()),
            30,
        )
        assert proc.returncode == 0 and "已授权" in json.loads(data)["text"]
    finally:
        await reader.close(proc)
    assert not Path(name).exists()
    async with answer_files.Workspace(SimpleNamespace(store=None), None) as space:
        space.make()
        (space.inputs / "original").write_bytes(b"protected")
        # A writable package directory is importable, never a startup hook.
        (space.packages / "unexpected.pth").write_text(
            "import os; os.environ['UNEXPECTED_PTH'] = 'loaded'\n"
        )
        assert PLATFORM.target.paths.command_work == "."
        assert not PLATFORM.target.paths.attachments.is_absolute()
        async with (
            PLATFORM.group() as group,
            PLATFORM.compute("python", b"[42]", group, lambda: None) as child,
        ):
            out, _ = await asyncio.wait_for(
                child.communicate(
                    b"import json,os,sys,tempfile\n"
                    b"assert 'UNEXPECTED_PTH' not in os.environ\n"
                    b"with tempfile.TemporaryDirectory() as tmp:\n"
                    b"    assert os.path.samefile(os.path.dirname(tmp),os.environ['TMPDIR'])\n"
                    b"assert open('../inputs/original','rb').read()==b'protected'\n"
                    b"print(json.load(open(os.environ['CURIO_INPUTS'])))\n"
                    b"open('outputs/report.txt','w').write('saved')"
                ),
                20,
            )
            assert child.returncode == 0 and out.strip() == b"[42]"
        assert (space.out / "report.txt").read_bytes() == b"saved"
        async with (
            PLATFORM.group() as group,
            PLATFORM.compute("shell", b"[]", group, lambda: None) as child,
        ):
            # No trailing newline. Verify UTF-8 stdin/stdout and the workspace.
            script = "Set-Content -Encoding utf8 'outputs/中文.txt' '已保存'; Write-Output '完成'"
            data, _ = await asyncio.wait_for(child.communicate(script.encode()), 20)
            assert child.returncode == 0 and data.decode().strip() == "完成"
        assert (space.out / "中文.txt").read_text("utf-8-sig").strip() == "已保存"


@native
async def test_windows_job_forwards_gui_standard_streams(tmp_path):
    from isolation.platforms.native import processes

    # pythonw.exe is a GUI-subsystem executable like the signed Electron host.
    gui = Path(getattr(sys, "_base_executable", sys.executable)).with_name("pythonw.exe")
    script = (
        "import sys\n"
        "if sys.stdin and sys.stdout and sys.stderr:\n"
        "    sys.stdout.buffer.write(sys.stdin.buffer.readline())\n"
        "    sys.stdout.flush()\n"
        "    sys.stderr.buffer.write(b'err')\n"
    )
    child = await processes.spawn(
        [str(gui), "-I", "-S", "-c", script],
        env=processes.environment(tmp_path),
        cwd=tmp_path,
        merge=True,
    )
    try:
        out, _ = await asyncio.wait_for(child.communicate(b"gui\n"), 15)
        assert child.returncode == 0 and out == b"gui\nerr"
    finally:
        await processes.reap(child)


@native
def test_windows_private_runtime_repair(tmp_path, monkeypatch):
    from account_programs import dependency
    from windows_files import pinned

    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    instance = tmp_path / "实例"
    root = instance / "programs" / "codex"
    for path in (instance, root.parent, root):
        path.mkdir(mode=0o700)
    assert dependency.prepare(root, instance)
    runtime = dependency.verify(root)
    runtime.chmod(0o600)
    runtime.write_bytes(b"broken")
    runtime.chmod(0o400)
    with pinned(runtime):
        assert not dependency.prepare(root, instance)
        assert runtime.read_bytes() == b"broken"
        assert list(runtime.parent.iterdir()) == [runtime]
    assert dependency.prepare(root, instance)
    assert dependency.verify(root) == runtime
    assert list(runtime.parent.iterdir()) == [runtime]


@native
async def test_native_routing_and_concurrent_jobs(monkeypatch, tmp_path):
    from test_isolated_process import (
        test_concurrent_private_state_and_termination,
        test_native_environment_and_profile,
        test_tls_proxy_and_exact_egress,
    )

    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    await test_native_environment_and_profile(monkeypatch, tmp_path)
    await test_tls_proxy_and_exact_egress(monkeypatch)
    await test_concurrent_private_state_and_termination()


@native
async def test_worker_channel_is_parent_bound(tmp_path, monkeypatch):
    import time
    from uuid import uuid4

    from account_programs.helpers import Workers
    from isolation.platforms.windows import supervisor

    # Inject the candidate only into this disposable test's own interpreter.
    # The children run the real roles and journal against a fresh instance.
    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    entry = tmp_path / "worker.py"
    entry.write_text(
        "import runpy,sys\n"
        f"sys.path.insert(0,{str(Path(host.__file__).parents[3])!r})\n"
        "from isolation import platforms\n"
        "from isolation.platforms.windows import PLATFORM\n"
        "platforms.current=lambda:PLATFORM\n"
        "sys.argv.pop(0)\n"
        "runpy.run_path(sys.argv[0],run_name='__main__')\n",
        encoding="utf-8",
    )
    spawn = supervisor.spawn

    async def worker(real_entry, args, *rest, **kwargs):
        return await spawn(entry, (str(real_entry), *args), *rest, **kwargs)

    monkeypatch.setattr(supervisor, "spawn", worker)
    workers = Workers(tmp_path)
    try:
        await workers.initialize(str(uuid4()))
        with pytest.raises(OSError):
            await supervisor.connect("unknown")
        status = await asyncio.gather(
            *(workers.call(role, "status") for role in workers.children)
        )
        assert all(item["machine"] == "windows" and item["ready"] for item in status)
        operation = str(uuid4())
        await workers.call(
            "signer",
            "prepare",
            operation=operation,
            decision="disable",
            changes=[{"execution_id": "f" * 64, "reason": "security"}],
            issued=int(time.time()),
            base=0,
        )
        child = workers.children["signer"].child
        assert child
        child.kill()
        await asyncio.wait_for(child.wait(), 10)
        first, second = await asyncio.gather(
            *(workers.call("signer", "status") for _ in range(2))
        )
        assert first == second and first["pending"] == operation
        await workers.call("signer", "abort", operation=operation)
        assert (await workers.call("signer", "status"))["pending"] is None
    finally:
        await workers.aclose()


@native
def test_windows_job_enforces_process_budget_and_terminates_on_close():
    """Exercise exhaustion with two idle helpers, never 192 real processes."""
    import subprocess
    from contextlib import closing
    from importlib import import_module

    jobs = import_module("win32job")
    errors = import_module("pywintypes")
    cmd = [
        getattr(sys, "_base_executable", sys.executable),
        "-IB",
        "-c",
        "import sys; sys.stdin.buffer.read(1)",
    ]
    with (
        subprocess.Popen(cmd, stdin=subprocess.PIPE) as active,
        subprocess.Popen(cmd, stdin=subprocess.PIPE) as excess,
    ):
        with closing(host.Job()) as group:
            kind = jobs.JobObjectExtendedLimitInformation
            info = jobs.QueryInformationJobObject(group.handle, kind)
            # Keep the launcher's limit flags. Only shrink the test budget.
            info["BasicLimitInformation"]["ActiveProcessLimit"] = 1
            jobs.SetInformationJobObject(group.handle, kind, info)
            group.attach(active.pid)
            with pytest.raises(errors.error):
                group.attach(excess.pid)
            assert active.poll() is None
        active.wait(timeout=5)


@native
def test_installed_agy_is_visible_before_terminal_path_refresh(tmp_path, monkeypatch):
    from account_programs import inventory
    from codex_programs import paths

    primary = tmp_path / "bin"
    monkeypatch.setattr(paths, "search_dirs", lambda: [primary])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    entries = list(inventory.locations("antigravity"))
    assert entries[0] == ("antigravity", primary / "agy.exe")
    assert ("antigravity", tmp_path / "agy/bin/agy.exe") in entries


@native
def test_deep_program_snapshot_rechecked_and_removed(tmp_path):
    from account_programs import host_files, inventory
    from windows_files import io_path

    source = tmp_path / "source"
    source.write_bytes(b"private")
    folder = tmp_path / "disposable"
    target = folder / ("native-" * 20) / ("module-" * 13) / "part.node"
    assert len(str(target)) > 260
    host_files.copied(source, target, False)
    try:
        assert inventory.digest(target, snapshot=True) == inventory.digest(source)
        assert io_path(target).exists()
    finally:
        inventory.discard_import(folder)
    assert not folder.exists()


@native
def test_windows_codex_profile_does_not_relax_the_vault(tmp_path, monkeypatch):
    from importlib import import_module

    from identity.storage import StorageError, require_owned
    from personal_connections import windows_codex
    from personal_credentials.safe import VaultError

    security = import_module("win32security")
    profile = tmp_path / ".codex"
    profile.mkdir(mode=0o700)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("CODEX_HOME", raising=False)
    auth = profile / "auth.json"
    auth.write_bytes(b"{}")
    assert windows_codex.read_profile(auth, 2) == b"{}"
    with pytest.raises(VaultError):
        windows_codex.read_profile(auth, 1)
    # A synthetic principal in an isolated directory. No system accounts
    # or actual login grants are created or modified by this test.
    sid = security.ConvertStringSidToSid("S-1-5-21-10000-20000-30000-40000")
    monkeypatch.setattr(windows_codex, "sandbox_sid", lambda: sid)
    info = security.DACL_SECURITY_INFORMATION
    auth.unlink()
    descriptor = security.GetNamedSecurityInfo(
        str(profile), security.SE_FILE_OBJECT, info
    )
    acl = descriptor.GetSecurityDescriptorDacl()
    acl.AddAccessAllowedAceEx(security.ACL_REVISION, 0x09, 0x1200A9, sid)
    security.SetNamedSecurityInfo(
        str(profile), security.SE_FILE_OBJECT, info, None, None, acl, None
    )
    auth.write_bytes(b"{}")
    with pytest.raises(StorageError):
        require_owned(auth)
    assert windows_codex.read_profile(auth, 2) == b"{}"
    with pytest.raises(VaultError):
        windows_codex.read_profile(profile / "other.json", 2)
    alias = profile / "duplicate"
    alias.hardlink_to(auth)
    with pytest.raises(VaultError):
        windows_codex.read_profile(auth, 2)
    alias.unlink()
    acl = security.GetNamedSecurityInfo(
        str(auth), security.SE_FILE_OBJECT, info
    ).GetSecurityDescriptorDacl()
    acl.AddAccessAllowedAceEx(security.ACL_REVISION, 0, 2, sid)
    security.SetNamedSecurityInfo(
        str(auth), security.SE_FILE_OBJECT, info, None, None, acl, None
    )
    with pytest.raises(VaultError):
        windows_codex.read_profile(auth, 2)

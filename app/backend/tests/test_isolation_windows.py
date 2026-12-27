"""AC-47. No release override, user logins, system services or external upstream."""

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


def test_windows_release_requires_both_editions_and_four_drivers(monkeypatch):
    monkeypatch.setattr(platforms, "sys", SimpleNamespace(platform="win32"))
    assert platforms.current() is None
    assert catalog.repository_hosts("windows", "x86_64") == ("windows",)
    assert catalog.runtime("linux") != catalog.runtime("windows")
    for edition in ("Core", "Professional"):
        assert host.eligible(26100, edition, 0x8664, 0)
        assert not host.eligible(19045, edition, 0x8664, 0)
        assert not host.eligible(26100, edition, 0xAA64, 0x8664)
    assert not host.eligible(26100, "ServerStandard", 0x8664, 0)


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
async def test_windows_reader_and_work_files(tmp_path):
    import answer_files
    from isolation.platforms.windows import reader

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
                    b"assert sys.flags.isolated and 'UNEXPECTED_PTH' not in os.environ\n"
                    b"with tempfile.TemporaryDirectory() as tmp:\n"
                    b"    assert os.path.samefile(os.path.dirname(tmp),os.environ['TMPDIR'])\n"
                    b"assert open('../inputs/original','rb').read()==b'protected'\n"
                    b"try: open('../inputs/original','wb').close()\n"
                    b"except PermissionError: pass\n"
                    b"else: raise AssertionError\n"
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
            # No trailing newline. PowerShell must use the answer workspace even
            # when the root of its volume is inaccessible to the container.
            script = "Set-Content -Encoding utf8 'outputs/中文.txt' '已保存'; Write-Output '完成'"
            data, _ = await asyncio.wait_for(child.communicate(script.encode()), 20)
            assert child.returncode == 0 and data.decode().strip() == "完成"
        assert (space.out / "中文.txt").read_text("utf-8-sig").strip() == "已保存"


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
async def test_windows_paired_node_streams(monkeypatch):
    """The adapter must receive all three streams inside the same container."""
    from isolation.process import Image, Process

    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    node = PLATFORM.target.paths.binary("node")
    code = r"""
const {spawn} = require('node:child_process');
const child = spawn(process.execPath, ['-e', `
    process.stdin.pipe(process.stdout);
    process.stderr.write("diagnostic");
`]);
let stdout = "", stderr = "";
child.stdout.on("data", data => stdout += data);
child.stderr.on("data", data => stderr += data);
child.stdin.end("message".repeat(16384));
Promise.all([child.stdout, child.stderr].map(s =>
    require("node:stream/promises").finished(s)
)).then(() => {
    if (stdout === "message".repeat(16384) && stderr === "diagnostic")
        process.stdout.write("ok");
});
"""
    plan = Image([node, "-e", code], {node: host.node()}, cli=node)
    assert await Process(lambda: None).output(plan, timeout=30) == b"ok"


@native
async def test_windows_node_store_is_scoped_to_its_profile(tmp_path, monkeypatch):
    from db import Fault
    from isolation.process import Image, Process

    parent = tmp_path / "独立 会话"
    monkeypatch.setattr(host, "_exercise", parent)
    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    canary = tmp_path / "outside"
    canary.write_text("protected")
    with platforms.separate_layout():
        paths = PLATFORM.target.paths
        node = paths.binary("node")
        module = paths.private("bridge.mjs")
        store = paths.private("profile/sessions")
        code = r"""
const fs = require('node:fs'), path = require('node:path');
const [store, plugin, outside] = process.argv.slice(1);
const prefix = path.dirname(store) + path.sep;
const nested = path.join(store, '中文');
if (path.parse(nested).root !== prefix) process.exit(2);
for (const other of [store + '-other', store + '\\..\\sibling', outside]) {
    if (path.parse(other).root !== path.parse(process.cwd()).root) process.exit(3);
}
if (fs.realpathSync(plugin) !== plugin || fs.existsSync(outside)) process.exit(4);
fs.mkdirSync(nested, {recursive: true});
fs.writeFileSync(path.join(nested, 'answer'), 'ok');
process.stdout.write(fs.readFileSync(path.join(nested, 'answer')));
"""
        plan = Image(
            [node, "-e", code, store, module, str(canary)],
            {node: host.node()},
            files={module: b"export {}", paths.private("profile/config"): b"{}"},
            node_store=store,
        )
        assert await Process(lambda: None).output(plan, timeout=30) == b"ok"
        plan.node_store = str(canary.parent / "sessions")
        with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
            await Process(lambda: None).output(plan, timeout=30)
    assert canary.read_text() == "protected"
    assert not (tmp_path / "sessions").exists()
    assert host.clean()


@native
async def test_windows_tls_and_sandbox(monkeypatch, tmp_path):
    from isolation import egress
    from isolation.process import Image, Process

    # A private upstream is supplied in memory; no real DNS or model request.
    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    canary = tmp_path / "private"
    canary.write_text("private")
    accepted = []

    def approve(request):
        egress.allow(request.method == "GET" and request.path == "/model")
        accepted.append(request.path)
        return egress.Local(200, b"accepted")

    ctx = SimpleNamespace(
        authorize=lambda: None,
        denied_hosts=frozenset,
        profile=SimpleNamespace(endpoint_id=None),
    )
    origin = "https://api.example.org"
    network = egress.Network(ctx, {origin: egress.Service(origin, approve)})
    node = PLATFORM.target.paths.binary("node")
    code = """
const net=require('node:net'),tls=require('node:tls'),fs=require('node:fs');
if (fs.existsSync(process.argv[1])) process.exit(21)
const proxy=new URL(process.env.HTTPS_PROXY)
async function run(path){
  return new Promise((resolve,reject)=>{
    const s=net.connect(+proxy.port,'127.0.0.1',()=>s.write('CONNECT api.example.org:443 HTTP/1.1\\r\\nHost: api.example.org\\r\\n\\r\\n'))
    s.on('error',reject)
    s.once('data',()=>{
      const c=tls.connect({socket:s,servername:'api.example.org',ca:fs.readFileSync(process.env.SSL_CERT_FILE)},()=>{
        c.write('GET /'+path+' HTTP/1.1\\r\\nHost: api.example.org\\r\\nConnection: close\\r\\n\\r\\n')
      })
      c.on('error',reject)
      let reply=''
      c.on('data',chunk=>reply+=chunk)
      c.on('end',()=>resolve(reply.split(' ')[1]))
    })
  })
}
(async()=>{console.log(await run('denied'),await run('model'))})().catch(e=>console.log(e.code))
"""
    plan = Image([node, "-e", code, str(canary)], {node: host.node()})
    output = await Process(ctx.authorize, network).output(plan, timeout=45)
    assert output.strip() == b"403 200" and accepted == ["/model"]


@native
async def test_windows_revoke_concurrent_jobs(monkeypatch):
    """Check two live containers, an inaccessible host listener and tree exit."""
    from importlib import import_module

    from db import Fault
    from isolation.process import Image, Process

    monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
    jobs = import_module("win32job")
    leaked = asyncio.Event()

    def host_only(_, writer):
        leaked.set()
        writer.close()

    @platforms.isolated_call
    async def session(port, marker, live):
        revoked = False

        def check():
            if revoked:
                raise Fault("PERMISSION_DENIED", 403)

        runtime = Process(check)
        node = PLATFORM.target.paths.binary("node")
        script = """
const fs=require('node:fs'), net=require('node:net')
const file=process.env.HOME+'/marker'
fs.writeFileSync(file, process.argv[2])
const conn=net.connect(+process.argv[1],'127.0.0.1')
conn.on('connect',()=>process.exit(9))
conn.on('error',()=>console.log(fs.readFileSync(file,'utf8')))
setInterval(()=>{},1000)
"""
        async with PLATFORM.group() as group:
            from isolation.platforms.windows.session import Session

            runner = Session(check, runtime.kill, lambda: None)
            runtime.session = runner
            try:
                proc = await runner.start(
                    Image([node, "-e", script, str(port), marker], {node: host.node()}),
                    [],
                    group,
                )
                assert proc.stdout
                assert (
                    await asyncio.wait_for(proc.stdout.readline(), 10)
                ).strip() == marker.encode()
                await live.wait()
                revoked = True
                with pytest.raises(Fault, match="PERMISSION_DENIED"):
                    await runtime.read_files()
            finally:
                await runtime.close()
            assert not runner.root.exists()
            status = jobs.QueryInformationJobObject(
                group.handle, jobs.JobObjectBasicAccountingInformation
            )
            assert status["ActiveProcesses"] == 0

    async with await asyncio.start_server(host_only, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        barrier = asyncio.Barrier(2)
        async with asyncio.timeout(65), asyncio.TaskGroup() as tasks:
            for name in ("alpha", "bravo"):
                tasks.create_task(session(port, name, barrier))
        assert not leaked.is_set()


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
def test_sweep_respects_live_and_replaced_directories(tmp_path, monkeypatch):
    import os
    import secrets
    import subprocess

    parent = tmp_path / "staging"
    parent.mkdir(mode=0o700)
    monkeypatch.setattr(host, "_exercise", parent)
    with subprocess.Popen([sys.executable, "-IB", "-c", "pass"]) as process:
        process.wait(timeout=10)
    dead = parent / f"curio-win-{process.pid}-{secrets.token_hex(16)}"
    live = parent / f"curio-win-{os.getpid()}-{secrets.token_hex(16)}"
    other = parent / f"curio-win-{process.pid}-{secrets.token_hex(16)}"
    host.create(dead)
    # Some CLIs embed the full working directory in their session store.
    deep = Path("\\\\?\\" + str(dead)) / ("a" * 128) / ("b" * 128)
    deep.mkdir(parents=True)
    (deep / "result").write_bytes(b"test")
    host.create(live)
    other.mkdir()
    (other / ".curio-session").write_bytes(host.marker(dead))
    host.sweep()
    assert not dead.exists()
    assert live.is_dir() and other.is_dir()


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

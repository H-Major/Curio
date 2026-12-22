"""Run on every candidate Linux/WSL2 host as the ordinary service user.

This module makes no external connection. Use the real scope, launcher and
kernel filters. Windows and macOS have an explicit negative case.
"""

import asyncio
import contextlib
import errno
import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from db import Fault
from isolation import egress
from isolation.platforms.linux import ipc, session
from isolation.platforms.linux.host import HOME, PYTHON
from isolation.process import Image, Process, installed


def linux_session(proc) -> session.Session:
    assert isinstance(proc.session, session.Session)
    return proc.session


def operation(check=lambda: None):
    return SimpleNamespace(
        authorize=check,
        denied_hosts=frozenset,
        profile=SimpleNamespace(endpoint_id=None),
    )


def python(code, *args):
    return Image([PYTHON, "-ISB", "-c", code, *args])


async def unavailable():
    if installed():
        return False
    proc = Process(lambda: None)
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await proc.output(python("raise AssertionError"))
    assert proc.process is None and proc.session is None and proc.done
    assert not os.environ.get("CURIO_MU_REQUIRE_NATIVE"), "native host required"
    return True


async def empty_scope(scope):
    while True:
        try:
            if not (scope / "cgroup.procs").read_text().strip():
                return
        except OSError as exc:
            # Kernfs may remove a scope between opening and reading cgroup.procs.
            if exc.errno not in (errno.ENODEV, errno.ENOENT):
                raise
            try:
                scope.stat()
            except FileNotFoundError:
                return
        await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    "key",
    [
        "PATH",
        "HOME",
        "LD_PRELOAD",
        "HTTPS_PROXY",
        "http_proxy",
        "ALL_PROXY",
        "no_proxy",
        "PYTHONPATH",
        "NODE_OPTIONS",
        "AWS_PROFILE",
    ],
)
def test_unspecified_environment_is_rejected(key):
    plan = python("print('blocked')")
    plan.env[key] = "external"
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        plan.validate()


async def test_platform_rejection(monkeypatch):
    from isolation import process

    monkeypatch.setattr(process, "machine", lambda: None)
    assert not installed()
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await Process(lambda: None).output(python("print(123)"))


async def test_host_file_process_environment_memory_and_namespaces(
    monkeypatch, tmp_path
):
    if await unavailable():
        return
    marker = tmp_path / "private"
    marker.write_text("unrelated")
    monkeypatch.setenv("CURIO_DO_NOT_PASS", "host-only")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:12345")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:12345")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:12345")
    monkeypatch.setenv("no_proxy", "private.example.org")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        port = str(listener.getsockname()[1])
        plan = python(
            """
import ctypes, json, os, pathlib, resource, socket, sys
from pathlib import Path
assert not Path(sys.argv[1]).exists()
assert not (Path('/proc')/sys.argv[2]/'environ').exists()
assert 'CURIO_DO_NOT_PASS' not in os.environ and 'HTTPS_PROXY' not in os.environ
assert not {'http_proxy', 'https_proxy', 'HTTP_PROXY', 'ALL_PROXY', 'all_proxy'} & os.environ.keys()
assert os.environ['no_proxy'] == os.environ['NO_PROXY'] == '*'
assert Path.cwd() == Path('/work') and not list(Path.cwd().iterdir())
assert not Path('/mnt/c').exists() and not Path('/run/user').exists()
assert not Path('/etc/resolv.conf').exists() and not Path('/bin/sh').exists()
assert Path.home() == Path('/home/ct')
assert Path.home().joinpath('grant').stat().st_mode & 0o077 == 0
assert not os.access('/opt/inside.py', os.W_OK)
assert not os.access(sys.executable, os.W_OK)
assert resource.getrlimit(resource.RLIMIT_CORE) == (0,0)
assert resource.getrlimit(resource.RLIMIT_FSIZE)[1] <= 128*1024**2
assert resource.getrlimit(resource.RLIMIT_CPU)[1] <= 180
assert len(os.sched_getaffinity(0)) <= 2
assert ctypes.CDLL(None).unshare(0x10000000) == -1
try: os.sched_setaffinity(0,{0})
except PermissionError: pass
else: raise AssertionError()
for family in (3,9,16,17,38,40,44):
    try: socket.socket(family, socket.SOCK_DGRAM)
    except PermissionError: pass
    else: raise AssertionError()
s = socket.socket()
assert s.connect_ex(('127.0.0.1',int(sys.argv[3]))) != 0
assert s.connect_ex(('192.0.2.100',443)) != 0
assert [x.split(':')[0].strip() for x in open('/proc/net/dev') if ':' in x] == ['lo']
for line in open('/proc/self/status'):
    label,_,v=line.partition(':')
    if label in ('CapInh','CapPrm','CapEff','CapAmb'): assert int(v,16) == 0
    if label == 'NoNewPrivs': assert int(v) == 1
    if label == 'Seccomp': assert int(v) == 2
print(json.dumps({k:os.readlink('/proc/self/ns/'+k) for k in ('mnt','user','ipc','uts','net','pid')}))
""",
            str(marker),
            str(os.getpid()),
            port,
        )
        plan.files[HOME + "/grant"] = b"only-this-operation"
        values = json.loads(await Process(lambda: None).output(plan, timeout=40))
        for key, ns in values.items():
            assert ns != os.readlink("/proc/self/ns/" + key)
        assert marker.read_text() == "unrelated"
    finally:
        listener.close()


async def test_concurrent_private_state_and_termination():
    if await unavailable():
        return
    processes = []
    try:
        for name in ("first", "second"):
            proc = Process(lambda: None)
            processes.append(proc)
            code = """
import os, signal, sys, time
from pathlib import Path
where = Path.home()/'state'
assert not where.exists()
where.write_bytes(sys.argv[1].encode())
if os.fork() == 0:
    os.setsid()
    signal.signal(signal.SIGTERM,signal.SIG_IGN)
    time.sleep(150)
    sys.exit(0)
print('ready',flush=True)
time.sleep(150)
"""
            plan = python(code, name)
            plan.outputs = (HOME + "/state",)
            child = await proc.start(plan, timeout=90)
            assert child.stdout
            assert await asyncio.wait_for(child.stdout.readline(), 20) == b"ready\n"
            assert child.pid
            path = Path(f"/proc/{child.pid}/cgroup").read_text().strip().split("::")[-1]
            scope = Path("/sys/fs/cgroup") / path.lstrip("/")
            assert scope.name == linux_session(proc).unit
            assert int((scope / "memory.max").read_text()) <= 2048 * 1024**2
            assert int((scope / "memory.swap.max").read_text()) == 0
            assert int((scope / "pids.max").read_text()) <= 192
        for proc, name in zip(processes, ("first", "second"), strict=True):
            for _ in range(2):
                value = await proc.read_files()
                assert value[HOME + "/state"] == name.encode()
                assert linux_session(proc).future is None
    finally:
        scopes = []
        for proc in processes:
            if proc.process and proc.process.returncode is None:
                path = (
                    Path(f"/proc/{proc.process.pid}/cgroup")
                    .read_text()
                    .strip()
                    .split("::")[-1]
                )
                scopes.append(Path("/sys/fs/cgroup") / path.lstrip("/"))
        async with asyncio.timeout(30):
            await asyncio.gather(*(p.close() for p in processes))
            assert all(
                p.process and p.process.returncode is not None for p in processes
            )
            assert all(
                not linux_session(p).outputs and linux_session(p).future is None
                for p in processes
            )
            for scope in scopes:
                await empty_scope(scope)
    assert len(scopes) == 2 and scopes[0] != scopes[1]


async def test_tls_proxy_and_exact_egress(monkeypatch):
    if await unavailable():
        return
    forwarded = []
    site = "https://api.example.org"
    check = operation()

    def approve(req):
        egress.allow(req.method == "POST" and req.path == "/model" and not req.query)
        return egress.Forward(
            "/chat/completions", {"content-type": "application/json"}, req.body
        )

    @contextlib.asynccontextmanager
    async def fake(ctx, service, method, msg):
        assert ctx is check and service.upstream == site + "/v1"
        assert msg.headers == {"content-type": "application/json"}
        forwarded.append((method, msg.path, msg.body))
        yield httpx.Response(200, content=b"streamed")

    monkeypatch.setattr(egress, "exchange", fake)
    plan = python("""
import http.client, ssl, socket, os
from pathlib import Path
assert os.environ['SSL_CERT_FILE'] == '/home/ct/.ca.pem'
assert b'PRIVATE KEY' not in Path(os.environ['SSL_CERT_FILE']).read_bytes()
for line in open('/proc/self/status'):
    k,_,v=line.partition(':')
    if k in ('CapPrm','CapEff','CapAmb'): assert int(v,16) == 0
for uri,host,valid in [
    ('/other','api.example.org',False),
    ('/model?url=localhost','api.example.org',False),
    ('/model','localhost',False),
    ('/model','api.example.org',True),
]:
    client = http.client.HTTPSConnection('api.example.org',context=ssl.create_default_context(),timeout=12)
    client.request('POST',uri,b'{}',headers={'Host':host,'X-Forwarded-Host':'other.example.org'})
    res=client.getresponse()
    if valid: assert res.status==200 and res.read()==b'streamed'
    else: assert res.status == 403
    client.close()
print('ok')
""")
    routes = {site: egress.Service(site + "/v1", approve)}
    net = egress.Network(check, routes)
    assert await Process(check.authorize, net).output(plan, timeout=55) == b"ok\n"
    assert forwarded == [("POST", "/chat/completions", b"{}")]
    assert not net.calls and net.closed
    assert not net.routes and routes[site].check is approve


@pytest.mark.parametrize("cancel", [True, False])
async def test_late_control_message_after_cancel_or_close(monkeypatch, cancel):
    if await unavailable():
        return
    proc = Process(lambda: None)
    plan = python("import time;time.sleep(60)")
    plan.files[HOME + "/grant"] = b"private-ephemeral"
    plan.outputs = (HOME + "/grant",)
    original = session.packet
    received, release = asyncio.Event(), asyncio.Event()

    async def delayed(reader):
        value = await original(reader)
        if "result" in value:
            assert value["result"][HOME + "/grant"]
            received.set()
            await release.wait()
        return value

    monkeypatch.setattr(session, "packet", delayed)
    closing = None
    async with asyncio.timeout(35):
        try:
            await proc.start(plan)
            pending = asyncio.create_task(proc.read_files())
            await received.wait()
            if cancel:
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
            else:
                closing = asyncio.create_task(proc.close())
                with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
                    await pending
            assert linux_session(proc).future is None
            with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
                await proc.read_files()
        finally:
            release.set()
            await proc.close()
            if closing:
                await closing
    assert linux_session(proc).future is None and not linux_session(proc).outputs
    assert linux_session(proc).control is None and linux_session(proc).writer is None
    assert proc.process and proc.process.returncode is not None


async def test_start_revoke_limits_and_cleanup():
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await Process(lambda: egress.allow(False)).start(python("raise AssertionError"))
    if await unavailable():
        return
    proc = Process(lambda: None)
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await proc.output(python("print('x'*10000)"), limit=100, timeout=35)
    assert proc.process and proc.process.returncode is not None
    assert proc.done


def test_sweep_preserves_active_and_unknown_entries(tmp_path, monkeypatch):

    monkeypatch.setattr(ipc, "ROOT", tmp_path)
    if not hasattr(os, "getuid") or not hasattr(os, "O_NOFOLLOW"):
        ipc.sweep()
        assert not list(tmp_path.iterdir())
        return
    if sys.platform != "linux":
        ipc.sweep()
        assert not list(tmp_path.iterdir())
        return
    marker = tmp_path / "unrelated"
    marker.write_bytes(b"unrelated")

    def folder(suffix):
        child = tmp_path / (ipc.prefix() + "99999999-" + suffix)
        child.mkdir(mode=0o700)
        (child / ipc.MARKER).touch(mode=0o600)
        return child

    stale, unknown, link, other = [folder(f"{i:08}") for i in range(4)]
    (stale / "nsswitch").write_bytes(b"")
    (stale / "hosts").write_bytes(b"")
    (stale / "parent").touch()
    for i in range(1, 13):
        (stale / f"service{i}").touch()
    unexpected = [folder("00000004") / "service0", folder("00000005") / "service13"]
    for item in unexpected:
        item.touch()
    (unknown / "unrelated").touch()
    (link / "hosts").symlink_to(marker)
    (other / ipc.MARKER).unlink()
    with ipc.handshake() as live:
        ipc.sweep()
        assert (live / ipc.MARKER).exists()
        assert not stale.exists()
        assert all(item.exists() for item in unexpected)
        assert (unknown / "unrelated").exists()
        assert (link / "hosts").is_symlink() and marker.read_bytes() == b"unrelated"
        assert other.is_dir()
    assert not live.exists()


async def test_crashed_parent_does_not_leave_descendants():
    if await unavailable():
        return
    sandbox = Path(__file__).resolve().parents[1] / "src"
    code = """
import asyncio, sys, os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from isolation.process import Image, Process
from isolation.platforms.linux.host import PYTHON
async def main():
    runner=Process(lambda:None)
    child=await runner.start(Image([PYTHON, '-ISB','-c',
        'import os, time; pid=os.fork(); os.setsid() if not pid else None; print(1,flush=True); time.sleep(120)']))
    await child.stdout.readline()
    cgroup=Path(f"/proc/{child.pid}/cgroup").read_text().strip().split('::')[-1]
    assert cgroup.endswith('/'+runner.session.unit)
    print(cgroup,flush=True)
    os._exit(17)
asyncio.run(main())
"""
    async with asyncio.timeout(35):
        parent = await asyncio.create_subprocess_exec(
            sys.executable,
            "-IB",
            "-c",
            code,
            str(sandbox),
            stdout=asyncio.subprocess.PIPE,
        )
        assert parent.stdout
        scope = (await parent.stdout.readline()).decode().strip()
        assert (
            await parent.wait() == 17
            and scope.startswith("/")
            and scope.endswith(".scope")
        )
        await empty_scope(Path("/sys/fs/cgroup") / scope.lstrip("/"))


async def test_repeated_cancellation_waits_for_reaping(monkeypatch):
    if await unavailable():
        return
    process = Process(lambda: None)
    original = asyncio.create_subprocess_exec
    spawned = asyncio.Event()
    allow = asyncio.Event()

    async def hold(*args, **kwargs):
        child = await original(*args, **kwargs)
        spawned.set()
        await allow.wait()
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hold)
    task = asyncio.create_task(process.start(python("import time; time.sleep(60)")))
    async with asyncio.timeout(30):
        await spawned.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        allow.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (
            process.done and process.process and process.process.returncode is not None
        )


async def test_external_close_waits_for_late_spawn_handle(monkeypatch):
    if await unavailable():
        return
    process = Process(lambda: None)
    original = asyncio.create_subprocess_exec
    spawned, release = asyncio.Event(), asyncio.Event()

    async def hold(*args, **kwargs):
        child = await original(*args, **kwargs)
        spawned.set()
        await release.wait()
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hold)
    async with asyncio.timeout(35):
        starting = asyncio.create_task(
            process.start(python("import time;time.sleep(60)"))
        )
        try:
            await spawned.wait()
            with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
                await process.start(python("raise AssertionError"))
            closing = asyncio.create_task(process.close())
            while not process.done:
                await asyncio.sleep(0)
            assert not closing.done() and process.process is None
        finally:
            release.set()
        with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
            await starting
        await closing
    assert process.process and process.process.returncode is not None
    assert process.watch is None and linux_session(process).control is None
    assert (
        linux_session(process).listener is None
        and linux_session(process).future is None
    )


async def test_close_waits_for_stdin_even_if_child_already_exited(monkeypatch):
    if await unavailable():
        return
    runner = Process(lambda: None)
    async with asyncio.timeout(35):
        child = await runner.start(python("pass"))
        assert child.stdin and child.stdout
        await child.stdout.read()
        assert await child.wait() == 0
        original = child.stdin.wait_closed
        reaped = False

        async def wait_for_pipe():
            nonlocal reaped
            await original()
            reaped = True

        monkeypatch.setattr(child.stdin, "wait_closed", wait_for_pipe)
        await asyncio.gather(runner.close(), runner.close())
        assert reaped and child.stdin.is_closing()


@pytest.mark.parametrize("cancel", [False, True])
async def test_opencode_releases_acp_reader_before_draining(monkeypatch, cancel):
    if await unavailable():
        return
    from isolation.opencode import runtime

    closing, release = asyncio.Event(), asyncio.Event()
    events = []

    class ReadingClient:
        def __init__(self, adapter):
            self.run = adapter.run
            self.conn = self

        async def start(self):
            self.child = await self.run.start(python("import time;time.sleep(60)"))
            stream = self.child.stdout
            self.reading = asyncio.create_task(stream.readline())
            await asyncio.sleep(0)
            assert not self.reading.done()
            original = stream.read

            async def drain(size):
                if not events or events[-1] != "drain":
                    events.append("drain")
                return await original(size)

            monkeypatch.setattr(stream, "read", drain)

        async def open(self):
            return "local"

        async def close(self):
            events.append("stop" if self.run.done else "still running")
            closing.set()
            await release.wait()
            await self.reading
            events.append("released")

    async def invoke():
        ctx = operation()
        ctx.program = SimpleNamespace(fingerprint="sample")
        async with runtime.client(
            ctx,
            SimpleNamespace(network=None),
            SimpleNamespace(
                search=False, reader=None, model=SimpleNamespace(agent=None)
            ),
        ) as (client, _):
            return client

    monkeypatch.setattr(runtime, "ActiveClient", ReadingClient)
    async with asyncio.timeout(35):
        task = asyncio.create_task(invoke())
        try:
            await closing.wait()
            if cancel:
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
        finally:
            release.set()
        if cancel:
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            owner = await task
            assert isinstance(owner, ReadingClient)
            assert owner.child.stdout.at_eof() and owner.child.returncode is not None
    assert events == ["stop", "released", "drain"]


async def test_compute_is_credential_free_and_shares_limits(monkeypatch):
    from harness_plugins import activity as clock
    from isolation import compute, resources

    if await unavailable():
        return
    monkeypatch.setenv("CURIO_TEST_SECRET", "host-only")
    async with clock.watch(60, "RUN_IDLE_TIMEOUT"), resources.group(True) as ready:
        assert ready
        code = """
import json, os, pathlib, socket
assert 'CURIO_TEST_SECRET' not in os.environ
assert not os.path.exists('/run/parent') and not os.path.exists('/run/reader')
assert not os.path.exists('/opt/harness')
assert json.load(open('/inputs.json')) == ['approved']
try:
    open('/inputs.json', 'w')
except OSError:
    pass
else:
    raise AssertionError('write')
try:
    socket.socket()
except PermissionError:
    pass
else:
    raise AssertionError('socket')
print('safe')
"""
        assert await compute.execute("python", code, ["approved"], lambda: None) == {
            "exit_code": 0,
            "output": "safe\n",
            "truncated": False,
        }
        if "shell" in compute.languages():
            reply = await compute.execute(
                "shell", "printf 'safe'; exit 7", [], lambda: None
            )
            assert reply["exit_code"] == 7 and reply["output"] == "safe"
        reply = await compute.execute("python", "print('x' * 300000)", [], lambda: None)
        assert reply["truncated"] and len(reply["output"]) == compute.LIMIT


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker scopes")
async def test_acceptance_cleanup_leaves_conversations_and_other_runs_alone(
    tmp_path, monkeypatch
):
    from fnmatch import fnmatch
    from uuid import uuid4

    from account_programs.workers import runner

    monkeypatch.setattr(ipc, "ROOT", tmp_path)

    def exercise():
        folder = tmp_path / ("run-" + uuid4().hex)
        folder.mkdir()
        return folder

    def resources(namespace=""):
        with monkeypatch.context() as patch:
            patch.setattr(ipc, "NAMESPACE", namespace)
            directory = tmp_path / (ipc.prefix() + "99999999-abcdefgh")
            directory.mkdir(mode=0o700)
            (directory / ipc.MARKER).touch(mode=0o600)
            return ipc.scope_name(), directory

    first, second = exercise(), exercise()
    current, stale = resources(ipc.acceptance_namespace(first))
    other, waiting = resources(ipc.acceptance_namespace(second))
    chat, active = resources()
    units = {current, chat, other}

    async def manager(action, *args):
        if action == "list-units":
            return "\n".join(u for u in units if fnmatch(u, args[-1])).encode()
        assert action == "stop"
        units.remove(args[0])
        return b""

    monkeypatch.setattr(ipc, "systemctl", manager)
    await runner.ensure_clean(first)
    assert units == {chat, other}
    assert not first.exists() and not stale.exists()
    assert active.is_dir() and waiting.is_dir() and second.exists()

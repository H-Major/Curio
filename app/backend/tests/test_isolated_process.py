"""Native process, invocation-specific configuration, egress and cleanup."""

import asyncio
import contextlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from db import Fault
from isolation import egress, platforms
from isolation.platforms.linux import ipc
from isolation.process import Process, helper, installed, target


def operation(check=lambda: None):
    return SimpleNamespace(
        authorize=check,
        denied_hosts=frozenset,
        profile=SimpleNamespace(endpoint_id=None),
    )


def python(code, *args):
    return helper([sys.executable, "-ISB", "-c", code, *args])


async def unavailable():
    if installed():
        return False
    proc = Process(lambda: None)
    with pytest.raises(Fault, match="SANDBOX_CHECK_FAILED"):
        await proc.output(python("raise AssertionError"))
    assert proc.process is None and proc.session is None and proc.done
    assert not os.environ.get("CURIO_MU_REQUIRE_NATIVE"), "native host required"
    return True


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


async def test_native_environment_and_profile(monkeypatch, tmp_path):
    if await unavailable():
        return
    monkeypatch.setenv("CURIO_DO_NOT_PASS", "host-only")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:12345")
    with platforms.separate_layout():
        home = Path(target().paths.home)
        marker = tmp_path / "host.txt"
        marker.write_text("native")
        plan = python(
            """
import os,sys
from pathlib import Path
assert "CURIO_DO_NOT_PASS" not in os.environ and "HTTPS_PROXY" not in os.environ
assert Path.cwd().name == "work"
assert (Path.home() / "input").read_text()=="approved"
assert Path(sys.argv[1]).read_text()=="native"
print("ok")
""",
            str(marker),
        )
        plan.files[str(home / "input")] = b"approved"
        assert (await Process(lambda: None).output(plan)).strip() == b"ok"
        assert not home.parent.exists()
        bad = python("print('invalid')")
        bad.files[str(marker)] = b"wrong owner"
        with pytest.raises(Fault):
            await Process(lambda: None).output(bad)
        assert marker.read_text() == "native"


async def test_concurrent_private_state_and_termination():
    if await unavailable():
        return
    barrier = asyncio.Barrier(2)

    async def run(label):
        with platforms.separate_layout():
            path = str(target().paths.home / "data")
            plan = python("import time; print('ready',flush=True);time.sleep(60)")
            plan.files[path] = label
            plan.outputs = (path,)
            owner = Process(lambda: None)
            try:
                child = await owner.start(plan)
                assert (
                    child.stdout and (await child.stdout.readline()).strip() == b"ready"
                )
                await barrier.wait()
                assert await owner.read_files() == {path: label}
            finally:
                await owner.close()
            assert child.returncode is not None and not Path(path).exists()
            return path

    async with asyncio.timeout(12):
        a, b = await asyncio.gather(run(b"alpha"), run(b"bravo"))
        assert a != b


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
import base64, urllib.parse
proxy = urllib.parse.urlsplit(os.environ['https_proxy'])
auth=base64.b64encode((proxy.username+':'+proxy.password).encode()).decode()
assert Path(os.environ['SSL_CERT_FILE']).parent == Path.home()
assert b'PRIVATE KEY' not in Path(os.environ['SSL_CERT_FILE']).read_bytes()
for uri,host,valid in [
    ('/other','api.example.org',False),
    ('/model?url=localhost','api.example.org',False),
    ('/model','localhost',False),
    ('/model','api.example.org',True),
]:
    client = http.client.HTTPSConnection(proxy.hostname, proxy.port,context=ssl.create_default_context(),timeout=12)
    client.set_tunnel('api.example.org',443,headers={'Proxy-Authorization':'Basic '+auth})
    client.request('POST',uri,b'{}',headers={'Host':host,'X-Forwarded-Host':'other.example.org'})
    res=client.getresponse()
    if valid: assert res.status==200 and res.read()==b'streamed'
    else: assert res.status == 403
    client.close()
print('ok')
""")
    routes = {site: egress.Service(site + "/v1", approve)}
    net = egress.Network(check, routes)
    assert (
        await Process(check.authorize, net).output(plan, timeout=55)
    ).strip() == b"ok"
    assert forwarded == [("POST", "/chat/completions", b"{}")]
    assert not net.calls and net.closed
    assert not net.routes and routes[site].check is approve


@pytest.mark.parametrize("cancel", [True, False])
async def test_late_control_message_after_cancel_or_close(monkeypatch, cancel):
    if await unavailable():
        return
    proc = Process(lambda: None)
    plan = python("import time;time.sleep(60)")
    from isolation.platforms.native import session

    path = str(target().paths.home / "grant")
    plan.files[path] = b"controlled"
    plan.outputs = (path,)
    entered, release = asyncio.Event(), asyncio.Event()
    original = session.Session.read_files

    async def delayed(self):
        values = await original(self)
        entered.set()
        await release.wait()
        return values

    monkeypatch.setattr(session.Session, "read_files", delayed)
    async with asyncio.timeout(10):
        try:
            await proc.start(plan)
            pending = asyncio.create_task(proc.read_files())
            await entered.wait()
            if cancel:
                pending.cancel()
            else:
                await proc.close()
            release.set()
            with pytest.raises(asyncio.CancelledError if cancel else Fault):
                await pending
            with pytest.raises(Fault):
                await proc.read_files()
        finally:
            release.set()
            await proc.close()
    assert proc.process and proc.process.returncode is not None
    assert not Path(path).exists()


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


@pytest.mark.skipif(sys.platform != "linux", reason="POSIX supervisor")
async def test_crashed_parent_does_not_leave_descendants():
    code = """
import asyncio,sys,os
sys.path.insert(0,sys.argv[1])
from isolation.process import Process, helper
async def main():
    runner = Process(lambda: None)
    child = await runner.start(helper([sys.executable,"-ISB","-c","import os,time; os.fork(); print(os.getpid(),flush=True);time.sleep(45)"]))
    for _ in range(2): print(int(await child.stdout.readline()),flush=True)
    os._exit(17)
asyncio.run(main())
"""
    async with asyncio.timeout(15):
        parent = await asyncio.create_subprocess_exec(
            sys.executable,
            "-IB",
            "-c",
            code,
            str(Path(__file__).resolve().parents[1] / "src"),
            stdout=-1,
        )
        assert parent.stdout
        ids = [int(await parent.stdout.readline()) for _ in range(2)]
        assert await parent.wait() == 17
        for pid in ids:
            path = Path("/proc") / str(pid) / "stat"
            while True:
                try:
                    if path.read_text().split()[2] == "Z":
                        break
                except FileNotFoundError:
                    break
                await asyncio.sleep(0.05)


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
    assert process.watch is None and not Path(target().paths.home).exists()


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
src=pathlib.Path(os.environ["CURIO_INPUTS"])
assert json.loads(src.read_text())==['approved']
assert not os.access(src,os.W_OK)
if os.name == "posix":
    import resource
    assert resource.getrlimit(resource.RLIMIT_CPU)[0] <= 90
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
    await runner.ensure_clean(first)
    assert not first.exists() and not stale.exists()
    assert active.is_dir() and waiting.is_dir() and second.exists()


def test_native_cleanup_only_retires_marked_dead_runtime_dirs(tmp_path, monkeypatch):
    from isolation.platforms.native import scratch

    monkeypatch.setattr(scratch, "parent", lambda: tmp_path)
    active, orphan, unrelated = (scratch.path("run") for _ in range(3))
    scratch.initialize(active)
    scratch.initialize(orphan)
    unrelated.mkdir(mode=0o700)
    (unrelated / "file").write_bytes(b"keep")
    (orphan / "private").write_bytes(b"temporary")
    if os.name != "nt":
        (orphan / "link").symlink_to(unrelated)
    monkeypatch.setattr(scratch, "dead", lambda pid: False)
    scratch.sweep()
    assert active.exists() and orphan.exists()
    (active / scratch.MARK).write_text("different")
    monkeypatch.setattr(scratch, "dead", lambda pid: True)
    scratch.sweep()
    assert not orphan.exists() and active.exists()
    assert (unrelated / "file").read_bytes() == b"keep"

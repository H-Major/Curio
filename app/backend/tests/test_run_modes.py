"""RM-01/06/10/11/12. Exercise the launcher without starting any subprocess."""

import asyncio
import contextlib
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

import development_supervisor as development
import development_worker as worker
import main
from api import build
from db import ROOT, Settings
from listeners import LaunchError
from private_files import write_private


@pytest.fixture(autouse=True)
def instance(tmp_path, monkeypatch):
    data = tmp_path / "instance"
    for key in list(os.environ):
        if key.startswith("CURIO_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("CURIO_DATA", str(data))
    monkeypatch.setenv("CURIO_NO_OPEN", "1")
    monkeypatch.setattr(main, "manual", lambda mode: True)
    monkeypatch.setattr("node_runtime.ensure", lambda: ROOT / "test-node" / "node")
    monkeypatch.setattr(main, "ManagedHTTPS", Mock(side_effect=AssertionError))
    monkeypatch.setattr(main, "LocalTLS", Mock())
    monkeypatch.setattr(main, "build_frontend", Mock(side_effect=AssertionError))
    monkeypatch.setattr(development, "supervise", Mock(side_effect=AssertionError))
    mask = os.umask(0o077)
    try:
        yield data
    finally:
        os.umask(mask)


@pytest.mark.parametrize(
    "args",
    [
        "--mode mock",
        "--mode production --mode development",
        "--mode development --mode development",
        "--mode development --build",
        "--stop --build",
        "--stop --silent",
        "--mode unknown",
        "--mod development",
        "--child invalid",
        "--open unknown",
        "--open none --open desktop",
        "--stop --open browser",
    ],
)
def test_invalid_arguments_fail_before_instance_access(monkeypatch, instance, args):
    monkeypatch.setattr(sys, "argv", ["main.py", *args.split()])
    with pytest.raises(SystemExit) as error:
        main.main()
    assert error.value.code == 2 and not instance.exists()


def test_launcher_defaults_and_platform_forwarding(monkeypatch):
    def parse(*args):
        monkeypatch.setattr(sys, "argv", ["main.py", *args])
        return main.arguments()

    monkeypatch.setenv("CURIO_MODE", "development")
    assert parse().mode == "production" and not parse().build
    assert parse("--launcher").build and parse("--launcher", "--silent").build
    assert parse("--launcher", "--open", "none").opening == "none"
    assert parse("--mode", "development", "--open", "desktop").opening == "desktop"
    assert parse("--launcher", "--mode", "production").build
    assert not parse("--launcher", "--stop").build
    dev = parse("--launcher", "--mode", "development", "-s", "--provider", "fake")
    assert dev.mode == "development" and dev.silent and not dev.build
    assert dev.provider == "fake"

    scripts = ROOT.parents[1] / "scripts"
    for platform in ("linux", "macos"):
        folder = scripts / platform
        suffix = ".sh" if platform == "linux" else ".command"
        assert 'src/main.py --launcher "$@"' in (folder / "dev.sh").read_text()
        assert '--stop "$@"' in (folder / "stop.sh").read_text()
        assert "--silent" in (folder / ("open-curio" + suffix)).read_text()
    windows = scripts / "windows"
    start = (windows / "dev.ps1").read_text()
    assert (
        "$Mode = 'production'" in start
        and "'--mode', $Mode.ToLowerInvariant()" in start
    )
    assert "'--launcher'" in start and "'--stop'" in start
    assert "-Stop -Mode $Mode" in (windows / "stop.ps1").read_text()
    assert "-Silent" in (windows / "open-curio.ps1").read_text()


def test_busy_build_retries_only_for_the_original_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(main.tempfile, "tempdir", str(tmp_path))
    output = main.BuildOutput()
    with monkeypatch.context() as blocked:
        blocked.setattr(main.shutil, "rmtree", Mock(side_effect=PermissionError))
        output.release()
    assert output.path.is_dir()
    output.release()
    assert not output.path.exists()

    replaced = main.BuildOutput()
    replaced.path.rename(tmp_path / "retired")
    replaced.path.mkdir()
    marker = replaced.path / "other"
    marker.write_bytes(b"preserve")
    replaced.release()
    assert marker.read_bytes() == b"preserve"


@pytest.mark.parametrize("temporary", [True, False])
def test_production_snapshot_releases_only_its_build(instance, monkeypatch, temporary):
    from shutil import copytree

    from account_client import bundle

    frontend = instance.parent / "frontend"
    persistent = bundle(frontend)
    monkeypatch.setattr(main.app_paths, "frontend_dist", lambda: persistent)
    monkeypatch.setattr(
        main,
        "build_frontend",
        lambda out: copytree(persistent, out, dirs_exist_ok=True),
    )
    local = Mock()
    local.getsockname.return_value = ("127.0.0.1", 8000)
    monkeypatch.setattr(main, "bind", lambda *_a, **_k: contextlib.nullcontext(local))
    monkeypatch.setenv("CURIO_TUNNEL_PORT", "off")
    run = main.control_directory(instance)

    async def serve(app, local, tunnel, tls, ready, stopping, **kwargs):
        ui = app.state.frontend
        await ui.start()
        try:
            assert ui.ready and ui.root.is_dir()
            ready()
            assert main.read_state(run)["ready"]
            assert ui.root.exists() is not temporary
            for path in ("/app", "/assets/ui.js"):
                response = await ui.get(path, b"")
                assert response and response.status_code == 200 and response.body
            assert (persistent / "index.html").is_file()
            raise LaunchError("post-ready failure")
        finally:
            await ui.close()

    monkeypatch.setattr(main, "serve", serve)
    with pytest.raises(LaunchError, match="post-ready failure"):
        main.run_service(
            Settings(data=instance, provider="fake"),
            run,
            Mock(),
            build=temporary,
            child=None,
        )


@pytest.mark.parametrize(
    "configured,tunnel_port", [(None, None), ("8201", 8201), ("off", None)]
)
def test_development_keeps_both_configured_loopback_ports(
    monkeypatch, instance, capsys, configured, tunnel_port
):
    monkeypatch.setattr(sys, "argv", ["main.py", "--launcher", "--mode", "development"])
    monkeypatch.setenv("CURIO_PORT", "8190")
    monkeypatch.setenv("CURIO_HTTPS", "on")
    monkeypatch.setenv("CURIO_DEV_PORT", "8191")
    if configured is not None:
        monkeypatch.setenv("CURIO_TUNNEL_PORT", configured)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(instance / "secret"))
    monkeypatch.setenv("VITE_SECRET", "private")
    local = Mock()
    local.getsockname.return_value = ("127.0.0.1", 8191)
    tunnel = Mock()
    tunnel.getsockname.return_value = ("127.0.0.1", tunnel_port)
    bind = Mock(
        side_effect=lambda port, **_: contextlib.nullcontext(
            tunnel if port == tunnel_port else local
        )
    )
    monkeypatch.setattr(main, "bind", bind)
    run = instance / ".launcher"

    def supervise(session, settings, sock, public, env):
        assert sock is local and settings.data == instance
        assert public is (tunnel if tunnel_port else None)
        assert not any(k.startswith(("CURIO_", "VITE_")) for k in env)
        with main.control_lock(run) as acquired:
            assert not acquired
        state = main.check_state(run, "development")
        assert not state["ready"] and state["tunnel_port"] == tunnel_port
        for ready in (True, False, True):
            session.publish(ready)
            assert main.read_state(run) == {**state, "ready": ready}
        raise LaunchError("mock exit")

    monkeypatch.setattr(development, "supervise", supervise)
    with pytest.raises(LaunchError, match="mock exit"):
        main.main()
    expected = [call(tunnel_port)] if tunnel_port else []
    assert bind.call_args_list == [*expected, call(8191, strict=True)]
    output = capsys.readouterr().out
    assert output.count("https://curio-dev.localhost:8191/") == 1
    if tunnel_port:
        assert f"127.0.0.1:{tunnel_port}" in output
    assert not main.read_state(run) and not (run / "stop.json").exists()
    with main.control_lock(run) as acquired:
        assert acquired


@pytest.mark.parametrize("value", ["8100", "-5", "65536", "abc", "0"])
def test_development_rejects_invalid_or_overlapping_tunnel(
    instance, monkeypatch, value
):
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "development"])
    monkeypatch.setenv("CURIO_HTTPS", "on")
    monkeypatch.setenv("CURIO_TUNNEL_PORT", value)
    monkeypatch.setattr(main, "bind", Mock(side_effect=AssertionError))
    with pytest.raises(LaunchError):
        main.main()
    assert not main.read_state(instance / ".launcher")


@pytest.mark.parametrize("mode", ["production", "development"])
def test_background_start_forwards_mode_and_waits_for_its_own_launch(
    instance, monkeypatch, mode
):
    run = main.control_directory(instance)
    process = Mock()
    process.poll.return_value = None
    tls, announce = Mock(https=False), Mock()
    launches = []

    def spawn(command, **kw):
        assert command[command.index("--mode") + 1] == mode
        assert ("--build" in command) == (mode == "production")
        child = command[command.index("--child") + 1]
        launches.append(main.Session(run, mode, 8100, child))
        main.Session(run, mode, 8181, "a" * 32).publish(True)
        return process

    def wait(_seconds):
        assert len(launches) == 1
        launches.pop().publish(True)

    monkeypatch.setattr(main.subprocess, "Popen", spawn)
    monkeypatch.setattr(main, "time", SimpleNamespace(sleep=wait))
    monkeypatch.setattr(main, "announce", announce)
    monkeypatch.delenv("CURIO_NO_OPEN", raising=False)
    opening = Mock(side_effect=OSError("failed to open window"))
    monkeypatch.setattr(main.desktop_launcher, "dispatch", opening)
    main.background(run, tls, mode == "production", mode)
    opening.assert_called_once()
    tls.ready.assert_called_once_with(8100)
    announce.assert_called_once_with(8100, mode, None, https=False)
    process.terminate.assert_not_called()


@pytest.mark.parametrize(
    "active,other", [("development", "production"), ("production", "development")]
)
def test_conflicting_start_and_stop_never_target_the_running_site(
    instance, monkeypatch, active, other
):
    run = main.control_directory(instance)
    session = main.Session(run, active, 8191, None)
    announce = Mock()
    monkeypatch.setattr(main, "announce", announce)
    monkeypatch.setattr(main, "bind", Mock(side_effect=AssertionError))
    with main.control_lock(run) as acquired:
        assert acquired
        session.publish(True)
        original = main.read_state(run)
        for flags in ([], ["--stop"]):
            monkeypatch.setattr(sys, "argv", ["main.py", "--mode", other, *flags])
            with pytest.raises(LaunchError, match=active):
                main.main()
        assert main.read_state(run) == original and not session.command.exists()
        monkeypatch.setattr(sys, "argv", ["main.py", "--mode", active])
        session.publish(False)
        with pytest.raises(LaunchError):
            main.main()
        session.publish(True)
        announce.reset_mock()
        monkeypatch.setenv("CURIO_HTTPS", "on")
        with pytest.raises(LaunchError, match="CURIO_HTTPS"):
            main.main()
        monkeypatch.setattr(main.LocalSite, "ready", lambda *_: True)
        with monkeypatch.context() as reuse:
            reuse.setattr(sys, "argv", ["main.py", "--reuse-running", "--silent"])
            main.main()
            announce.assert_called_once_with(8191, active, None, https=False)
            announce.reset_mock()
        monkeypatch.setenv("CURIO_HTTPS", "off")
        main.main()
        announce.assert_called_once_with(8191, active, None, https=False)


def test_stop_checks_legacy_record_and_launch_id(instance, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "--stop", "--mode", "development"])
    main.main()
    assert not instance.exists()
    run = main.control_directory(instance)
    session = main.Session(run, "production", 8000, None)
    legacy = {"id": session.id, "port": session.port, "tunnel_port": 8001}
    write_private(session.status, legacy)
    assert main.check_state(run, "production") == legacy
    with main.control_lock(run) as acquired:
        assert acquired
        with pytest.raises(LaunchError, match="production"):
            main.stop(run, "development")
        assert not session.command.exists()
        session.command.write_bytes(b"{")
        assert not session.stopping()
        write_private(session.command, "old-launch")
        assert not session.stopping()
        new = main.Session(run, "production", 8000, None)

        def replace(_seconds):
            assert session.stopping() and not new.stopping()
            new.publish(False)

        monkeypatch.setattr(main, "time", SimpleNamespace(sleep=replace))
        with pytest.raises(LaunchError, match="换代"):
            main.stop(run)
        assert not new.stopping()


def test_invalid_state_does_not_write_a_stop_command(instance):
    run = main.control_directory(instance)
    session = main.Session(run, "development", 8100, None)
    with main.control_lock(run) as acquired:
        assert acquired
        session.publish(False)
        state = main.read_state(run)
        session.status.write_bytes(b"{")
        assert not main.read_state(run)
        for record in (
            [],
            {},
            {k: v for k, v in state.items() if k != "mode"},
            {**state, "id": "short"},
            {**state, "ready": 1},
            {**state, "port": True},
            {**state, "port": 65536},
            {**state, "mode": "mock"},
            {**state, "tunnel_port": 8100},
            {**state, "tunnel_port": False},
            {**state, "tunnel_port": 65536},
        ):
            write_private(session.status, record)
            with pytest.raises(LaunchError):
                main.stop(run, "development")
            assert not session.command.exists()


@pytest.fixture
def sources(tmp_path, monkeypatch):
    monkeypatch.setattr(development, "ROOT", tmp_path)
    for name in ("src", "src/__pycache__", "tests", "migrations", "system_migrations"):
        (tmp_path / name).mkdir()
    (tmp_path / "src/service.py").write_text("value = 1")
    return development.Sources()


def test_sources_use_content_and_preflight_without_executing(sources, tmp_path, capsys):
    for name in ("tests/a.py", "src/a.log", "src/__pycache__/a.py"):
        (tmp_path / name).write_text("bad syntax")
    path = tmp_path / "src/service.py"
    path.write_text("value = 1")
    assert not sources.inspect()
    path.write_text("value = 2\nprivate =")
    assert not sources.inspect()
    output = capsys.readouterr().out
    assert "service.py" in output and "2" in output and "private" not in output
    path.write_text("raise AssertionError")
    assert sources.inspect() and not sources.inspect()
    sources.running = sources.seen
    path = path.rename(path.with_name("new.py"))
    assert sources.inspect()
    sources.running = sources.seen
    path.unlink()
    assert sources.inspect()


@pytest.fixture
def link_source(tmp_path, monkeypatch):
    backend = tmp_path / "backend"
    (backend / "src").mkdir(parents=True)
    monkeypatch.setattr(development, "ROOT", backend)
    front = tmp_path / "frontend"
    front.mkdir()
    (front / "package.json").write_text('{"version":"1.0.0"}')
    remote = tmp_path / "remote"
    (remote / "protocol").mkdir(parents=True)
    (remote / "internal/direct").mkdir(parents=True)
    shutil.copy(ROOT.parent / "remote/build_remote.py", remote)
    for name in ("go.mod", "go.sum", "protocol/projection.json"):
        (remote / name).touch()
    return remote / "internal/direct/ice.go"


async def test_link_reload_stages_only_current_build(link_source, monkeypatch):
    sources = development.Sources()
    session = Mock(stopping=lambda: False)
    stop = asyncio.Event()
    binary = link_source.parents[2] / "bin" / (
        "curio-link.exe" if os.name == "nt" else "curio-link"
    )
    binary.parent.mkdir()
    binary.write_bytes(b"active")
    link_source.with_name("ice_test.go").touch()
    assert not sources.inspect()
    link_source.write_text("broken")
    assert sources.inspect()
    build = AsyncMock(return_value=False)
    monkeypatch.setattr(development, "prepare_link", build)
    assert not await sources.prepare(session, stop)
    assert binary.read_bytes() == b"active" and not sources.inspect()

    async def compile_link(builder, stage, session, stop):
        (Path(stage) / binary.name).write_bytes(link_source.read_bytes())
        (Path(stage) / (binary.name + ".stamp")).touch()
        if link_source.read_text() == "intermediate":
            link_source.write_text("final")
        return True

    build.side_effect = compile_link
    link_source.write_text("intermediate")
    assert sources.inspect() and not await sources.prepare(session, stop)
    assert sources.inspect() and await sources.prepare(session, stop)
    assert binary.read_bytes() == b"active"
    assert await sources.prepare(session, stop) and build.await_count == 3
    sources.install()
    assert binary.read_bytes() == b"final"


@pytest.mark.parametrize("setting", ["CURIO_LINK_PATH", "CURIO_BUILD_REMOTE"])
def test_unmanaged_link_keeps_python_reloads(link_source, monkeypatch, setting):
    monkeypatch.setenv(setting, "0" if setting == "CURIO_BUILD_REMOTE" else "/custom")
    sources = development.Sources()
    link_source.touch()
    assert not sources.inspect()
    (sources.source / "service.py").touch()
    assert sources.inspect()


@pytest.mark.parametrize("folder", ["migrations", "system_migrations"])
def test_changed_migration_blocks_even_forced_reloads(sources, tmp_path, folder):
    migration = tmp_path / folder / "change.py"
    migration.write_text("pass")
    (tmp_path / "src/service.py").write_text("value = 2")
    assert not sources.inspect() and sources.blocked
    migration.unlink()
    assert not sources.inspect(force=True)


@pytest.mark.parametrize("repeat", ["same", "revert", "syntax", "migration"])
async def test_recheck_while_draining(sources, tmp_path, repeat):
    session = main.Session(tmp_path, "development", 8100, None)
    (tmp_path / "src/service.py").write_text("value = 2")
    changed = asyncio.Event()
    changed.set()
    stream = asyncio.StreamReader()
    stream.feed_data(b"ready\n")
    commands = []

    def write(command):
        commands.append(command)
        if len(commands) == 1:
            if repeat == "migration":
                # A schema change doesn't raise a Python source notification.
                (tmp_path / "migrations/change.py").write_text("pass")
            else:
                if repeat == "revert":
                    (tmp_path / "src/service.py").write_text("value = 1")
                elif repeat == "syntax":
                    (tmp_path / "src/service.py").write_text("value =")
                # Include duplicate watcher notifications for exactly the same bytes.
                changed.set()
            stream.feed_data(b"busy\nidle\n")
            stream.feed_eof()

    child = Mock(stdout=stream, stdin=Mock(write=write, drain=AsyncMock()))
    restart = await asyncio.wait_for(
        development.generation(
            session, child, Mock(returncode=None), sources, changed, asyncio.Event()
        ),
        timeout=5,
    )
    assert commands[0] == b"P"
    if repeat == "same":
        assert restart and commands.count(b"R") == 1 and b"C" not in commands
    else:
        assert not restart and b"R" not in commands and commands[-1] == b"C"
    assert not main.read_state(tmp_path)["ready"]


@pytest.mark.parametrize(
    "edit", ["replace", "migration", "stop", "fixed"]
)
async def test_preload_stays_offline_until_handoff(
    sources, tmp_path, monkeypatch, edit
):
    path = tmp_path / "src/service.py"
    path.write_text("value = 2")
    current = asyncio.StreamReader()
    current.feed_data(b"ready\n")
    changed = asyncio.Event()
    changed.set()
    stop = asyncio.Event()
    published, commands, workers = [], [], []
    session = Mock(opened=True, stopping=lambda: False, publish=published.append)

    @contextlib.asynccontextmanager
    async def prepare(listeners):
        assert not listeners
        stream = asyncio.StreamReader()
        proc = Mock(stdin=Mock(drain=AsyncMock()), stdout=stream, returncode=None)
        workers.append(proc)
        assert published == [True] and commands[-1] == b"P"
        if edit == "stop":
            stop.set()
        elif edit == "fixed" and len(workers) == 1:
            stream.feed_eof()
        else:
            if edit == "migration":
                (tmp_path / "migrations/changed.py").write_text("pass")
            elif edit == "replace":
                stamp = path.stat().st_mtime_ns
                path.write_text("value = 3")
                os.utime(path, ns=(stamp, stamp))
            stream.feed_data(b"imported\n")
        try:
            yield proc
        finally:
            if edit == "fixed" and len(workers) == 1:
                assert published == [True]
                path.write_text("value = 4")
                changed.set()

    def write(command):
        commands.append(command)
        if command == b"P":
            current.feed_data(b"idle\n")
        else:
            current.feed_eof()

    monkeypatch.setattr(development, "worker", prepare)
    child = Mock(stdout=current, stdin=Mock(write=write, drain=AsyncMock()))
    staged = development.Preload()
    try:
        restart = await asyncio.wait_for(
            development.generation(
                session, child, Mock(returncode=None), sources, changed, stop, staged
            ),
            timeout=5,
        )
        assert restart == (edit in {"replace", "fixed"})
        for proc in workers:
            proc.stdin.write.assert_not_called()
        if restart:
            sock = Mock()
            sock.share.return_value = b"test"
            sock.fileno.return_value = 7
            async with development.backend(
                Settings(), sock, None, {}, staged
            ) as active:
                assert active is workers[-1]
                workers[-1].stdin.write.assert_called_once()
        else:
            assert b"R" not in commands
    finally:
        await staged.discard()
    if edit == "stop":
        workers[0].terminate.assert_called_once()


@pytest.fixture
def app(instance):
    app = build(settings=Settings(data=instance, provider="fake"))
    app.state.ready = True
    app.state.frontend = Mock()
    return app


async def test_busy_covers_global_operations_and_only_active_workspaces(app):
    state, gateway = app.state, app.state.gateway
    registry = state.workspaces.registry
    assert not worker.busy(app)
    for collection in (
        state.workspaces.tasks,
        gateway.tasks.active,
        gateway.tasks.retiring,
    ):
        collection["operation"] = object()
        assert worker.busy(app)
        collection.clear()
    for collection in (
        registry.closing,
        registry.blocked,
        gateway.transfers,
        gateway.connections.active,
        gateway.programs.blocked,
        gateway.programs.discovering,
    ):
        collection.add("operation")
        assert worker.busy(app)
        collection.clear()
    for gate in (state.identity.change_gate, state.identity.store.gate):
        async with gate:
            assert worker.busy(app)
    flow = SimpleNamespace(pending=True)
    gateway.connections.flows["login"] = flow
    assert worker.busy(app)
    flow.pending = False
    loop = asyncio.get_running_loop()
    pending = loop.create_future()
    gateway.programs.tasks["install"] = pending
    assert worker.busy(app)
    pending.set_result(None)
    # Keep automatic requalification alive until the new evidence is saved.
    gateway.programs.automatic = SimpleNamespace(work={})
    for checks in (gateway.programs.acceptance.work, gateway.programs.automatic.work):
        verification = loop.create_future()
        checks["candidate"] = verification
        assert worker.busy(app)
        verification.set_result(None)
        assert not worker.busy(app)
    opening = loop.create_future()
    registry.slots["owner"] = SimpleNamespace(future=opening, leases=1)
    assert worker.busy(app)
    workspace = Mock()
    workspace.busy.return_value = False
    opening.set_result(workspace)
    assert not worker.busy(app)  # An idle WS holds a lease.
    workspace.busy.return_value = True
    assert worker.busy(app)


@pytest.fixture
def control(app, monkeypatch):
    read = Mock(side_effect=BlockingIOError)
    monkeypatch.setattr(worker, "os", SimpleNamespace(read=read))
    events = []
    return worker.Control(app, events.append), read, events


def test_drain_allows_cancellation_then_rechecks_before_closing(app, control):
    gate, read, events = control
    peer = Mock()
    app.state.gateway.realtime.devices["user"] = {peer}
    read.side_effect = [b"P", BlockingIOError, b"C", b"P", b"R", BlockingIOError, b"R"]
    gate.requests = 1
    assert not gate.stopping() and not gate.stopping() and events == ["busy"]
    gate.requests = 0
    assert not gate.stopping() and events == ["busy"]
    assert not gate.stopping() and events[-1] == "idle"
    # An approval or upload was admitted between the idle notice and confirmation.
    gate.requests = 1
    assert not gate.stopping() and app.state.ready
    peer.stop.assert_not_called()
    assert events[-2:] == ["resumed", "busy"]
    gate.requests = 0
    assert not gate.stopping() and events[-1] == "idle"
    assert gate.stopping() and not app.state.ready
    peer.stop.assert_called_once_with(1012)
    app.state.frontend.invalidate.assert_called_once()


def test_vite_loss_invalidates_resources_before_work_drains(app, control):
    gate, read, _ = control
    read.side_effect = [b"V", BlockingIOError]
    gate.requests = 1
    assert not gate.stopping() and app.state.ready
    app.state.frontend.invalidate.assert_called_once()
    gate.requests = 0
    assert gate.stopping() and not app.state.ready


@pytest.mark.parametrize("command", [b"", b"PSR"])
def test_control_pipe_loss_or_explicit_stop_preempts_reload(control, command):
    gate, read, _ = control
    read.side_effect = [command]
    assert gate.stopping()


async def test_only_business_http_counts_and_exception_releases_lease(control):
    gate, _, _ = control
    counts = []

    async def cancelled(scope, receive, send):
        counts.append(gate.requests)
        raise asyncio.CancelledError

    track = worker.TrackRequests(cancelled, control=gate)
    for kind, path in (
        ("http", "/api/v1/auth/session"),
        ("http", "/__dev/main.js"),
        ("websocket", "/api/v1/ws"),
    ):
        with pytest.raises(asyncio.CancelledError):
            await track({"type": kind, "path": path}, AsyncMock(), AsyncMock())
        assert gate.requests == 0
    assert counts == [1, 0, 0]


async def test_missing_source_event_is_reconciled_by_content(sources, monkeypatch):
    file = sources.source / "service.py"
    edited = file.stat().st_mtime_ns
    changed = asyncio.Event()

    async def timeouts(*_args, **kwargs):
        assert kwargs["yield_on_timeout"]
        yield set()
        assert not changed.is_set()
        # Same size and date can occur with coalesced notifications on a mounted filesystem.
        file.write_text("value = 2")
        os.utime(file, ns=(edited, edited))
        yield set()
        assert changed.is_set() and sources.inspect()
        changed.clear()
        yield set()

    monkeypatch.setattr(development, "awatch", timeouts)
    await sources.watch(changed)
    assert not changed.is_set()

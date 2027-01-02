"""PK-01 through PK-09. Exercise the runtime without any checkout services."""

import io
import json
import os
import secrets
import shutil
import site
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from account_client import (
    API,
    application,
    bootstrap,
    browser,
    bundle,
    call,
    initialize,
    login,
)
from app.desktop.start import bundled_site
from test_demo import configured, enter, link, prepare
from test_identity_api import denied, ok

import app_paths
import desktop_launcher
import main
import node_runtime
from account_programs import dependency, inventory, version_git
from app_paths import LaunchError
from db import ROOT
from entry import Distribution
from harness_versions import metadata
from isolation import process
from launch_env import load_launch_env
from local_https import launch_settings, tunnel_port


@pytest.fixture
def package(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "Curio 安装 % 路径"
    root.mkdir()
    meta = {
        "schema_version": 1,
        "version": "1.2.3",
        "target": "linux-x64",
        "format": "archive",
        "built_at": "2026-12-27T00:00:00Z",
        "python_version": "3.12.16",
        "node_sha256": node_runtime.LINUX_X64,
    }
    (root / app_paths.PACKAGE_MARKER).write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setenv("CURIO_APP_ROOT", str(root))
    return root


def package_dist(root: Path):
    frontend = root / "app/frontend"
    dist = bundle(frontend)
    receipt = dist / "curio-build.json"
    info = json.loads(receipt.read_bytes())
    receipt.write_text(json.dumps(info | {"version": "1.2.3"}), encoding="utf-8")
    return dist


@pytest.mark.skipif(os.name != "posix", reason="POSIX read-only installation exercise")
def test_relocated_read_only_installation_starts_and_shuts_down(
    package, tmp_path, monkeypatch, unused_tcp_port
):
    dist = package_dist(package)
    for part in ("src", "migrations", "system_migrations"):
        shutil.copytree(
            ROOT / part,
            package / "app/backend" / part,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    paths = set(package.rglob("*"))
    assert not (package / ".git").exists()
    assert not (dist.parent / "package.json").exists()
    assert app_paths.packaged() and app_paths.frontend_dist() == dist
    assert app_paths.app_version() == metadata.application() == "1.2.3"
    assert Distribution.load(dist)
    monkeypatch.delenv("CURIO_APP_ROOT")
    env = {
        key: val
        for key, val in os.environ.items()
        if not key.startswith(("CURIO_", "PYTHON"))
    }
    env.update(
        CURIO_PACKAGED="1",
        CURIO_PROVIDER="fake",
        CURIO_PORT=str(unused_tcp_port),
        CURIO_STRICT_PORT="1",
        CURIO_VAULT_KEY_FILE=str(tmp_path / "vault" / "key"),
        PATH=os.defpath,
    )
    data = tmp_path.resolve() / "instance"
    data.mkdir(mode=0o700)
    (data / "launch.env").write_text(
        "CURIO_NO_OPEN=1\nCURIO_PORT=1\n", encoding="utf-8"
    )
    base = f"http://localhost:{unused_tcp_port}"
    run = data / ".launcher"
    for path in paths | {package}:
        path.chmod(0o555 if path.is_dir() else 0o444)
    try:
        with (
            subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(package / "app/backend/src/main.py"),
                    "--launcher",
                    "--data",
                    str(data),
                ],
                cwd=tmp_path,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ) as child,
            httpx.Client(base_url=base, trust_env=False, timeout=1) as client,
        ):
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and child.poll() is None:
                    if main.read_state(run).get("ready") is True:
                        break
                    time.sleep(0.05)
                else:
                    child.terminate()
                    pytest.fail(child.communicate(timeout=5)[0])
                assert client.get(API + "/health/ready").status_code == 204
                assert client.get("/").status_code == 200
                assert client.get("/assets/ui.js").text == "void 0"
                view = ok(call(client, bootstrap(client), "POST", "/auth/local"))
                assert "host.shutdown" in view["permissions"]
                result = call(client, view, "POST", "/admin/shutdown")
                assert ok(result, 202) == {"status": "stopping"}
                assert child.wait(timeout=10) == 0, child.communicate()[0]
            finally:
                if child.poll() is None:
                    child.kill()
            assert not main.read_state(run) and not (run / "stop.json").exists()
            with main.control_lock(run) as acquired:
                assert acquired
            assert set(package.rglob("*")) == paths
    finally:
        for path in paths | {package}:
            path.chmod(0o700 if path.is_dir() else 0o600)


def test_go_launcher_manages_real_service(package, tmp_path, unused_tcp_port):
    source = os.getenv("CURIO_TEST_GO_LAUNCHER")
    if not source:
        pytest.skip("set CURIO_TEST_GO_LAUNCHER to a native launcher build")
    package_dist(package)
    for part in ("src", "migrations", "system_migrations"):
        shutil.copytree(ROOT / part, package / "app/backend" / part,
                        ignore=shutil.ignore_patterns("__pycache__"))
    windows = os.name == "nt"
    launcher = package / ("Curio.exe" if windows else "Curio")
    shutil.copy2(source, launcher)
    python = package / ("python/python.exe" if windows else "python/bin/python3")
    python.parent.mkdir(parents=True)
    shutil.copy2(Path(sys._base_executable), python)
    if windows:
        for dll in Path(sys.base_prefix).glob("*.dll"):
            shutil.copy2(dll, python.parent / dll.name)

    # Use the existing test environment for stdlib and wheels; a standalone
    # runtime with its own dependencies is part of M3 package acceptance.
    sites = site.getsitepackages()
    env = {key: val for key, val in os.environ.items()
           if not key.startswith(("CURIO_", "PYTHON"))}
    env.update(
        CURIO_PROVIDER="fake",
        CURIO_PORT=str(unused_tcp_port),
        CURIO_STRICT_PORT="1",
        CURIO_SILENT="1",  # A managed child must remain in the foreground.
        CURIO_NO_DIALOG="1",
        CURIO_VAULT_KEY_FILE=str(tmp_path / "vault" / "key"),
        PYTHONHOME=sys.base_prefix,
        PYTHONPATH=os.pathsep.join(sites),
    )
    if windows:
        # PYTHONPATH alone doesn't process venv .pth files for pywin32.
        site_dirs = [Path(folder) for folder in sites]
        win32 = next(folder for folder in site_dirs if (folder / "win32").is_dir())
        support = (win32 / "win32", win32 / "win32/lib", win32 / "pywin32_system32")
        env["PYTHONPATH"] += os.pathsep + os.pathsep.join(map(str, support))
        for dll in support[-1].glob("*.dll"):
            shutil.copy2(dll, python.parent / dll.name)
    else:
        for key in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY"):
            env.pop(key, None)
        tools = tmp_path / "desktop-tools"
        tools.mkdir()
        opener = tools / "wslview"
        opener.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$CURIO_TEST_OPENED"\n')
        opener.chmod(0o700)
        env["PATH"] = str(tools) + os.pathsep + os.defpath
        env["CURIO_TEST_OPENED"] = str(tmp_path / "opened")

    data = tmp_path.resolve() / "实例数据"
    data.mkdir(mode=0o700)
    (data / "launch.env").write_text("CURIO_NO_OPEN=1\n", encoding="utf-8")
    command = [str(launcher), "--data", str(data)]
    run = data / ".launcher"
    base = f"http://localhost:{unused_tcp_port}"

    def cli(*args, expected=0):
        result = subprocess.run([*command, *args], check=False, env=env, capture_output=True, timeout=35)
        assert result.returncode == expected, result.stderr
        return result

    assert subprocess.check_output([launcher, "--version"], env=env).strip() == b"1.2.3"
    with httpx.Client(base_url=base, trust_env=False, timeout=2) as client:
        for via_settings in (False, True):
            launch = [*command, "--open", "none" if windows else "browser"] if via_settings else command
            with subprocess.Popen(launch, env=env, stderr=subprocess.PIPE) as owner:
                try:
                    # On Linux the second launch actually waits and invokes the
                    # captured browser command. Windows uses its same-instance
                    # quiet path; its native wake channel has a separate check.
                    deadline = time.monotonic() + 15
                    while not (run / "launcher.lock").exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    cli("--open", "none" if windows else "browser")
                    while not main.read_state(run).get("ready") and owner.poll() is None:
                        assert time.monotonic() < deadline
                        time.sleep(0.05)
                    assert owner.poll() is None, owner.stderr.read().decode(errors="replace")
                    assert client.get(API + "/health/ready").status_code == 204
                    assert client.get("/assets/ui.js").text == "void 0"
                    generation = main.read_state(run)["id"]
                    if not windows:
                        opened = tmp_path / "opened"
                        count = 3 if via_settings else 1
                        while len(opened.read_text().splitlines()) < count and time.monotonic() < deadline:
                            time.sleep(0.05)
                        assert opened.read_text().splitlines() == [base + "/app"] * count
                    assert (run / "launcher.log").read_text(encoding="utf-8", errors="replace").count(
                        "[launcher] 正在启动本机服务。"
                    ) == (2 if via_settings else 1)
                    if via_settings:
                        view = initialize(client, secrets.token_urlsafe())
                        assert ok(call(client, view, "POST", "/admin/shutdown"), 202) == {"status": "stopping"}
                    else:
                        cli("--stop")
                    assert owner.wait(timeout=20) == 0
                    assert not main.read_state(run)
                    with main.control_lock(run) as acquired:
                        assert acquired, "the Python service left its lock held"
                    attach = subprocess.run(
                        [str(python), "-B", str(package / "app/backend/src/main.py"),
                         "--data", str(data), "--open", "none", "--attach-generation", generation],
                        check=False, env=env, capture_output=True, timeout=10,
                    )
                    assert attach.returncode == 1
                    assert not main.read_state(run), "an expired attach started a new backend"
                finally:
                    if owner.poll() is None:
                        subprocess.run([*command, "--stop"], check=False, env=env, capture_output=True, timeout=25)
                        if owner.poll() is None:
                            owner.terminate()


def symlink(path: Path, target: Path):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("creating symlinks requires additional OS privileges")


@pytest.mark.parametrize(
    "case",
    ["relative", "missing", "symbolic-root", "symbolic-marker", "version", "assertion"],
)
def test_invalid_package_marker_stops_before_settings(
    case, package, tmp_path, monkeypatch
):
    marker = package / app_paths.PACKAGE_MARKER
    if case == "relative":
        monkeypatch.setenv("CURIO_APP_ROOT", ".")
    elif case == "symbolic-root":
        link = tmp_path / "linked"
        symlink(link, package)
        monkeypatch.setenv("CURIO_APP_ROOT", str(link))
    elif case == "symbolic-marker":
        target = tmp_path / "real.json"
        marker.rename(target)
        symlink(marker, target)
    elif case == "version":
        marker.write_text(
            json.dumps(app_paths.package_meta() | {"version": "1.2.3-alpha"}),
            encoding="utf-8",
        )
    else:
        marker.unlink()
        if case == "assertion":
            monkeypatch.delenv("CURIO_APP_ROOT")
            monkeypatch.setenv("CURIO_PACKAGED", "1")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    with pytest.raises(LaunchError, match="curio-package.json"):
        main.arguments()


@pytest.mark.parametrize(
    "platform, expected_data, expected_cache",
    [
        ("win32", "win/Curio", "win/Curio/runtime-cache"),
        ("linux", "xdg-data/curio", "xdg-cache/curio/runtime"),
        ("darwin", "Library/Application Support/Curio", "Library/Caches/Curio/runtime"),
    ],
)
def test_platform_default_paths(
    package, tmp_path, monkeypatch, platform, expected_data, expected_cache
):
    # Resolve layout using this host's filesystem, with each platform's policy.
    monkeypatch.setattr(app_paths, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(app_paths, "check_writable_path", lambda _path: None)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    for key, folder in (
        ("LOCALAPPDATA", "win"),
        ("XDG_DATA_HOME", "xdg-data"),
        ("XDG_CACHE_HOME", "xdg-cache"),
    ):
        monkeypatch.setenv(key, str(tmp_path / folder))
    monkeypatch.delenv("CURIO_DATA", raising=False)
    assert app_paths.default_instance_dir() == tmp_path / expected_data / "instance"
    assert app_paths.default_https_root() == tmp_path / expected_data / "https"
    assert app_paths.writable_tools_dir() == tmp_path / expected_cache


def test_launch_env_is_loaded_after_resolving_instance(package, tmp_path, monkeypatch):
    default = tmp_path.resolve() / "user" / "instance"
    default.mkdir(mode=0o700, parents=True)
    (default / "launch.env").write_text(
        "\ufeff# private config\nCURIO_HTTPS = 'on'\nCURIO_TUNNEL_PORT=8001\n"
        'CURIO_PORT=8003\nHTTPS_PROXY="http://test.invalid/$VAR#path"\n',
        encoding="utf-8",
    )
    for key in (
        "CURIO_DATA",
        "CURIO_HTTPS",
        "CURIO_TUNNEL_PORT",
        "CURIO_NO_OPEN",
        "HTTPS_PROXY",
    ):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.setenv("CURIO_PORT", "8002")
    monkeypatch.setattr(app_paths, "default_instance_dir", lambda: default)
    main.prepare_packaged_settings(None)
    settings = launch_settings()
    assert settings.data == default and settings.port == 8002
    assert tunnel_port(settings) == 8001
    assert os.environ["HTTPS_PROXY"] == "http://test.invalid/$VAR#path"
    explicit = tmp_path.resolve() / "override"
    explicit.mkdir(mode=0o700)
    (explicit / "launch.env").write_text("CURIO_NO_OPEN=1\n", encoding="utf-8")
    main.prepare_packaged_settings(explicit, explicit_open=True)
    assert launch_settings().data == explicit
    assert os.environ["CURIO_NO_OPEN"] == "0"
    with pytest.raises(LaunchError):
        main.prepare_packaged_settings(package / "instance")


@pytest.mark.parametrize(
    "case",
    [
        "symlink",
        "hardlink",
        "directory",
        "oversize",
        "writeable",
        "syntax",
        "duplicate",
        "PATH",
        "CURIO_DATA",
        "LD_PRELOAD",
        "encoding",
    ],
)
def test_launch_env_rejects_unsafe_files_without_disclosing_values(tmp_path, case):
    path = tmp_path / "launch.env"
    secret = "example-value"
    content = b"CURIO_HTTPS=on\n"
    if case == "symlink":
        target = tmp_path / "other"
        target.write_bytes(content)
        symlink(path, target)
    elif case == "hardlink":
        target = tmp_path / "other"
        target.write_bytes(content)
        path.hardlink_to(target)
    elif case == "directory":
        path.mkdir()
    else:
        additions = {
            "oversize": b"#" * 16_385,
            "syntax": b"export HTTPS_PROXY=example-value",
            "duplicate": b"CURIO_HTTPS=example-value",
            "encoding": b"\xff",
            "writeable": b"",
        }
        path.write_bytes(content + additions.get(case, f"{case}={secret}".encode()))
        path.chmod(0o600)
        if case == "writeable":
            if os.name == "nt":
                pytest.skip("POSIX write permission bits")
            path.chmod(0o620)
    env = {}
    with pytest.raises(LaunchError) as rejected:
        load_launch_env(tmp_path, env)
    assert secret not in str(rejected.value) and not env


def test_package_disallows_development_and_build(package, tmp_path, monkeypatch):
    data = tmp_path / "unused"
    monkeypatch.setenv("CURIO_DATA", str(data))
    for args in (["--mode", "development"], ["--build"]):
        monkeypatch.setattr(sys, "argv", ["main.py", *args])
        with pytest.raises(LaunchError, match="仅支持生产"):
            main.main()
        assert not data.exists()
    monkeypatch.setattr(sys, "argv", ["main.py", "--launcher"])
    assert not main.arguments().build


@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux archive layout")
def test_bundled_node_is_verified_and_repair_uses_private_cache(
    package, tmp_path, monkeypatch
):
    runtime = process.reviewed_node()
    if not runtime or runtime.digest != node_runtime.LINUX_X64:
        pytest.skip("requires reviewed Linux x64 Node policy")
    local_node = shutil.which("node")
    if not local_node or node_runtime.digest(Path(local_node)) != runtime.digest:
        pytest.skip("requires locally prepared Node from the lock")
    binary = package / "runtime/node/node"
    binary.parent.mkdir(parents=True)
    shutil.copyfile(local_node, binary)
    binary.chmod(0o555)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path.resolve() / "cache"))
    denied = Mock(side_effect=AssertionError("unexpected download"))
    monkeypatch.setattr(node_runtime, "download", denied)
    assert node_runtime.ensure() == inventory.node() == binary
    instance = tmp_path.resolve() / "instance"
    instance.mkdir(mode=0o700)
    root = instance / "programs" / "codex"
    root.parent.mkdir(mode=0o700)
    assert dependency.prepare(root, instance)
    assert node_runtime.digest(dependency.verify(root)) == runtime.digest
    assert not app_paths.writable_tools_dir().exists()
    denied.assert_not_called()
    binary.chmod(0o700)
    binary.write_bytes(b"invalid Node")

    # Use a tiny fixture for the pinned download path, independent of the network.
    fixture = b"mock Node archive entry"
    archive = tmp_path / "node.tar.gz"
    with tarfile.open(archive, "w:gz") as out:
        member = tarfile.TarInfo(f"node-v{node_runtime.VERSION}-linux-x64/bin/node")
        member.mode = 0o755
        member.size = len(fixture)
        out.addfile(member, io.BytesIO(fixture))
    executable = tmp_path / "expected"
    executable.write_bytes(fixture)
    digest = node_runtime.digest(executable)
    monkeypatch.setattr(node_runtime, "LINUX_X64", digest)
    monkeypatch.setitem(node_runtime.EXECUTABLES, "linux-x64", digest)
    monkeypatch.setitem(
        node_runtime.ARCHIVES, "linux-x64", node_runtime.digest(archive)
    )
    download = Mock(
        side_effect=lambda _url, target, _expected: shutil.copyfile(archive, target)
    )
    monkeypatch.setattr(node_runtime, "download", download)
    repaired = node_runtime.ensure()
    assert repaired == app_paths.writable_tools_dir() / "node/bin/node"
    assert repaired.read_bytes() == fixture and binary.read_bytes() == b"invalid Node"
    assert node_runtime.ensure() == repaired
    download.assert_called_once()


def test_packaged_desktop_uses_an_isolated_dependency_directory(package, monkeypatch):
    desktop = package / "app/desktop"
    source = desktop / "src"
    source.mkdir(parents=True)
    site = package / "desktop-site"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(package / "foreign"))
    monkeypatch.setenv("CURIO_DESKTOP_SITE", str(package / "foreign"))
    monkeypatch.setattr(app_paths, "sys", SimpleNamespace(platform="win32", executable=sys.executable))
    assert desktop_launcher.command() == [
        sys.executable,
        "-I",
        "-B",
        str(desktop / "start.py"),
        "--attach",
    ]
    monkeypatch.setattr(app_paths, "sys", SimpleNamespace(platform="darwin"))
    assert desktop_launcher.command() == [
        str(package.parent / "Helpers/Curio.app/Contents/MacOS/Curio"),
        "-I",
        "-B",
        str(desktop / "start.py"),
        "--attach",
    ]
    env = desktop_launcher.environment()
    assert env["CURIO_DESKTOP_SITE"] == str(site) and "PYTHONPATH" not in env
    with pytest.raises(ValueError, match="Invalid desktop"):
        bundled_site(package, source)
    monkeypatch.setenv("CURIO_DESKTOP_SITE", env["CURIO_DESKTOP_SITE"])
    assert bundled_site(package, source) == site
    assert app_paths.desktop_icon() == package / "assets/curio.ico"
    monkeypatch.setattr(version_git, "CHECKOUT", package)
    version_git.record_local(Mock(side_effect=AssertionError))


def test_shutdown_requires_a_local_admin_and_current_generation(
    package, tmp_path, monkeypatch
):
    run = tmp_path / "launcher"
    run.mkdir(mode=0o700)
    session = main.Session(run, "production", 8000, "a" * 32)
    signalled = threading.Event()

    def request_shutdown():
        session.request_shutdown()
        signalled.set()

    use_checkout_version(package)
    with configured(
        tmp_path, monkeypatch, request_shutdown=request_shutdown
    ) as (app, admin, password):
        local = browser(app)
        local.portal = app.state.portal
        anon = bootstrap(local)
        assert "permissions" not in anon
        denied(call(local, anon, "POST", "/admin/shutdown"), 401, "SESSION_INVALID")
        owner = login(local, "admin@example.org", password)
        assert "host.shutdown" in owner["permissions"]
        denied(
            call(local, owner, "POST", "/admin/shutdown", **{"X-CSRF-Token": ""}),
            403,
            "CSRF_INVALID",
        )
        remote = browser(app, "public")
        remote.portal = app.state.portal
        public_admin = login(remote, "admin@example.org", password)
        assert "host.shutdown" not in public_admin["permissions"]
        denied(
            call(remote, public_admin, "POST", "/admin/shutdown"),
            403,
            "PERMISSION_DENIED",
        )
        ok(admin("/admin/demo", "PATCH", {"enabled": True}))
        demo = browser(app, "public")
        demo.portal = app.state.portal
        visitor = ok(enter(demo, prepare(demo, link(admin))))
        assert "host.shutdown" not in visitor["permissions"]
        denied(call(demo, visitor, "POST", "/admin/shutdown"), 403, "PERMISSION_DENIED")
        assert not session.command.exists()
        for _ in range(2):
            assert ok(call(local, owner, "POST", "/admin/shutdown"), 202) == {
                "status": "stopping"
            }
        assert signalled.wait(timeout=2)
        assert session.stopping()
        assert not main.Session(run, "production", 8000, "b" * 32).stopping()
        events = ok(call(local, owner, "GET", "/admin/audit"))["items"]
        assert [e["result"] for e in events if e["event"] == "host.shutdown"] == ["ok"]


@pytest.mark.parametrize("packaged", [False, True])
def test_shutdown_is_absent_without_packaged_launcher(
    package, tmp_path, monkeypatch, packaged
):
    callback = Mock()
    if not packaged:
        monkeypatch.delenv("CURIO_APP_ROOT")
    else:
        use_checkout_version(package)
    app = application(tmp_path, request_shutdown=None if packaged else callback)
    with browser(app) as local:
        view = initialize(local, secrets.token_urlsafe())
        assert "host.shutdown" not in view["permissions"]
        denied(call(local, view, "POST", "/admin/shutdown"), 404, "NOT_FOUND")
    callback.assert_not_called()


def use_checkout_version(package):
    marker = package / app_paths.PACKAGE_MARKER
    current = json.loads((ROOT.parent / "frontend/package.json").read_bytes())[
        "version"
    ]
    marker.write_text(
        json.dumps(json.loads(marker.read_bytes()) | {"version": current}),
        encoding="utf-8",
    )

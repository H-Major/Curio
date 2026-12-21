"""Shared foreground, desktop and background launcher for the account edition."""

import argparse
import asyncio
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

from db import ROOT, Settings
from identity.storage import StorageError, require_owned
from listeners import LaunchError, LocalTLS, bind, serve
from local_https import ManagedHTTPS, launch_settings, manual
from private_files import is_link, write_private

FRONTEND = ROOT.parent / "frontend"


def control_directory(data: Path) -> Path:
    if not os.getenv("CURIOTREE_DATA") or not data.is_absolute():
        raise LaunchError("请先将 CURIOTREE_DATA 指向专用实例的绝对目录。")
    if ".." in data.parts or any(is_link(p) for p in (data, *data.parents)):
        raise LaunchError("数据根不能是链接。")
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_owned(data)
    if os.name != "nt" and data.stat().st_mode & 0o077:
        raise LaunchError("实例数据目录须由服务账号独占，请检查目录权限。")
    run = data / ".launcher"
    run.mkdir(mode=0o700, exist_ok=True)
    require_owned(run)
    if is_link(run) or (os.name != "nt" and run.stat().st_mode & 0o077):
        raise LaunchError("启动控制目录须仅由服务账号访问。")
    return run


@contextlib.contextmanager
def control_lock(run: Path):
    """Per-instance control files. Never use a persisted PID as a kill target."""
    with (run / "lock").open("a+b") as handle:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


def read_state(run: Path) -> dict:
    try:
        return json.loads((run / "runtime.json").read_bytes())
    except (OSError, ValueError):
        return {}


def stop(run: Path):
    with control_lock(run) as acquired:
        if acquired:
            print("当前实例未运行。")
            return
    state = read_state(run)
    if not state.get("id"):
        raise LaunchError("服务正在启动或停止，请稍后重试。")
    write_private(run / "stop.json", state["id"])
    for _ in range(200):
        with control_lock(run) as acquired:
            if acquired:
                print("已停止 CurioTree。")
                return
        time.sleep(0.2)
    raise LaunchError("服务仍在退出，请检查后台任务。")


def announce(port: int):
    url = f"https://localhost:{port}/"
    print(f"CurioTree {url}", flush=True)
    if os.getenv("CURIOTREE_NO_OPEN") == "1":
        return
    if sys.platform == "linux" and shutil.which("wslview"):
        subprocess.Popen(
            ["wslview", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    else:
        webbrowser.open(url)


def build_frontend(dist: Path):
    # Do not pass any application credentials or unrelated VITE_* values to Node.
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper()
        in {
            "PATH",
            "PATHEXT",
            "HOME",
            "USERPROFILE",
            "SYSTEMROOT",
            "COMSPEC",
            "APPDATA",
            "LOCALAPPDATA",
            "TMPDIR",
            "TEMP",
            "TMP",
            "LANG",
            "LC_ALL",
        }
    }
    env["VITE_USE_MOCK"] = "false"
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        raise LaunchError("请先运行当前系统的 setup 脚本安装 pnpm。")
    print("正在构建 CurioTree…", flush=True)
    result = subprocess.run(
        [pnpm, "build", "--outDir", str(dist)],
        cwd=FRONTEND,
        check=False,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode != 0:
        raise LaunchError("前端构建失败，请在 app/frontend 检查 pnpm build。")


def run_service(
    settings: Settings,
    run: Path,
    tls: LocalTLS,
    *,
    build: bool,
    child: bool,
    managed: ManagedHTTPS | None = None,
):
    from api import build as build_app

    with contextlib.ExitStack() as stack:
        tunnel = None
        if raw := os.getenv("CURIOTREE_TUNNEL_PORT"):
            tunnel = stack.enter_context(bind(int(raw)))
        strict = os.getenv("CURIOTREE_STRICT_PORT") == "1"
        local = stack.enter_context(bind(settings.port, strict=strict))
        settings.port = local.getsockname()[1]
        dist = FRONTEND / "dist"
        if build:
            dist = Path(
                stack.enter_context(tempfile.TemporaryDirectory(prefix="ct-ui-"))
            )
            build_frontend(dist)
        app = build_app(
            settings=settings, dist=dist, tunnel_configured=tunnel is not None
        )
        instance = secrets.token_hex(16)
        status = run / "runtime.json"
        command = run / "stop.json"
        status.unlink(missing_ok=True)
        command.unlink(missing_ok=True)

        def ready():
            write_private(
                status,
                {
                    "id": instance,
                    "port": settings.port,
                    "tunnel_port": tunnel.getsockname()[1] if tunnel else None,
                },
            )
            if not child:
                announce(settings.port)

        def stopping():
            return command.exists() and json.loads(command.read_bytes()) == instance

        try:
            if managed:
                managed.attach(tls)
            asyncio.run(
                serve(
                    app,
                    local,
                    tunnel,
                    tls,
                    ready,
                    stopping,
                    renew=managed.renew if managed else None,
                )
            )
        finally:
            status.unlink(missing_ok=True)
            command.unlink(missing_ok=True)


def background(run: Path, tls: LocalTLS, build: bool):
    args = [sys.executable, str(Path(__file__).resolve()), "--child"]
    if build:
        args.append("--build")
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    try:
        for _ in range(1200):
            if process.poll() is not None:
                raise LaunchError(
                    "后台启动失败，请以前台模式检查证书、构建和服务状态。"
                )
            if (port := read_state(run).get("port")) and tls.ready(port):
                announce(port)
                return
            time.sleep(0.2)
        raise LaunchError("后台启动超时。")
    except BaseException:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)
        raise


def main():
    parser = argparse.ArgumentParser(description="CurioTree HTTPS")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--provider", choices=("registered", "codex", "fake"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--stop", action="store_true")
    mode.add_argument("-s", "--silent", action="store_true")
    args = parser.parse_args()
    if args.provider:
        os.environ["CURIOTREE_PROVIDER"] = args.provider
    if os.name != "nt":
        os.umask(0o077)
    settings = launch_settings()
    if args.stop:
        stop(control_directory(settings.data))
        return
    configured = LocalTLS.load() if manual() else None
    run = control_directory(settings.data)
    silent = args.silent or os.getenv("CURIOTREE_SILENT", "").lower() in {
        "1",
        "true",
        "yes",
    }
    with control_lock(run) as acquired:
        managed = None
        if configured is None:
            managed = ManagedHTTPS(settings.data)
            tls = managed.load(active_only=not acquired)
        else:
            tls = configured
        if not acquired:
            if (
                not args.child
                and (port := read_state(run).get("port"))
                and tls.ready(port)
            ):
                announce(port)
                return
            raise LaunchError("当前实例已在启动或运行。")
        if args.child or not silent:
            run_service(
                settings, run, tls, build=args.build, child=args.child, managed=managed
            )
            return
        (run / "runtime.json").unlink(missing_ok=True)
    background(run, tls, args.build)


if __name__ == "__main__":
    try:
        main()
    except (LaunchError, StorageError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001 - never expose tracebacks to launcher logs
        # Pydantic, server and OS errors can include raw input, paths or keys.
        sys.exit("CurioTree 启动或运行失败，请核对环境设置并检查本机服务状态。")

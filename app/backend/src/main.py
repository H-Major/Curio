"""Shared foreground, desktop and background launcher for the account edition."""

import argparse
import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import app_paths
import desktop_launcher
from db import ROOT, Settings
from identity.storage import StorageError, require_owned
from launch_env import load_launch_env
from listeners import (
    LaunchError,
    LocalSite,
    LocalTLS,
    bind,
    local_hostname,
    local_origin,
    serve,
    windows_loop,
)
from local_https import ManagedHTTPS, https_folder, launch_settings, manual, tunnel_port
from private_files import is_link, write_private

FRONTEND = ROOT.parent / "frontend"


def control_directory(data: Path, *, create: bool = True) -> Path:
    if not os.getenv("CURIO_DATA") or not data.is_absolute():
        raise LaunchError("请先将 CURIO_DATA 指向专用实例的绝对目录。")
    if os.name == "nt":
        from windows_files import local

        if not local(data):
            raise LaunchError("请使用本地磁盘上的专用数据目录。")
    if ".." in data.parts or any(is_link(p) for p in (data, *data.parents)):
        raise LaunchError("数据根不能是链接。")
    if not create and not (data / ".launcher").exists():
        return data / ".launcher"
    if create:
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_private_instance(data)
    run = data / ".launcher"
    if create:
        run.mkdir(mode=0o700, exist_ok=True)
    require_owned(run)
    if is_link(run) or (os.name != "nt" and run.stat().st_mode & 0o077):
        raise LaunchError("启动控制目录须仅由服务账号访问。")
    return run


def require_private_instance(data: Path, *, packaged: bool = False):
    require_owned(data)
    info = data.stat()
    mode = stat.S_IMODE(info.st_mode)
    if not stat.S_ISDIR(info.st_mode) or (
        os.name != "nt" and (mode & 0o077 or (packaged and mode != 0o700))
    ):
        raise LaunchError("实例数据目录须由服务账号独占，请检查目录权限。")


def prepare_packaged_settings(data: Path | None, *, explicit_open: bool = False):
    if data is None:
        data = (
            Path(os.environ["CURIO_DATA"])
            if "CURIO_DATA" in os.environ
            else app_paths.default_instance_dir()
        )
    app_paths.check_writable_path(data)
    https_folder(data)
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_private_instance(data, packaged=True)
    os.environ["CURIO_DATA"] = str(data)
    if explicit_open:
        os.environ.setdefault("CURIO_NO_OPEN", "0")
    load_launch_env(data)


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
        state = json.loads((run / "runtime.json").read_bytes())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def stop_requested(command: Path, generation: str) -> bool:
    try:
        return json.loads(command.read_bytes()) == generation
    except (OSError, ValueError):
        return False


def check_state(run: Path, mode: str | None) -> dict:
    state = read_state(run)
    actual = state.get("mode", "production")  # Pre-mode launchers host production.
    port = state.get("port")
    tunnel = state.get("tunnel_port")
    if (
        ("mode" not in state and set(state) != {"id", "port", "tunnel_port"})
        or actual not in ("production", "development")
        or not isinstance(state.get("id"), str)
        or not re.fullmatch(r"[a-f0-9]{32}", state["id"])
        or type(port) is not int
        or not 1 <= port <= 65535
        or "tunnel_port" not in state
        or type(state.get("https", True)) is not bool
        or (state.get("https") is False and tunnel is not None)
        or (
            tunnel is not None
            and (type(tunnel) is not int or not 1 <= tunnel <= 65535 or port == tunnel)
        )
        or type(state.get("ready", True)) is not bool
    ):
        raise LaunchError("无法确认当前实例，服务可能正在启动或停止，请稍后重试。")
    if mode is not None and actual != mode:
        command = (
            f"stop.ps1 -Mode {actual}"
            if os.name == "nt"
            else f"stop.sh --mode {actual}"
        )
        raise LaunchError(f"当前实例正在运行 {actual}，请先使用 {command} 停止该模式。")
    return state


def stop(run: Path, mode: str = "production"):
    if not (run / "lock").exists():
        print("当前实例未运行。")
        return
    with control_lock(run) as acquired:
        if acquired:
            print("当前实例未运行。")
            return
    state = check_state(run, mode)
    write_private(run / "stop.json", state["id"])
    for _ in range(200):
        with control_lock(run) as acquired:
            if acquired:
                print("已停止 Curio。")
                return
        if read_state(run).get("id", state["id"]) != state["id"]:
            raise LaunchError("实例已换代，停止指令不会影响新服务。")
        time.sleep(0.2)
    raise LaunchError("服务仍在退出，请检查后台任务。")


def announce(
    port: int, mode: str = "production", tunnel: int | None = None, *, https: bool = False
):
    url = local_origin(local_hostname(mode), port, https=https) + "/app"
    detail = (
        "开发联调，前端热更新，后端空闲时重载，正在使用当前实例的真实数据"
        if mode == "development"
        else "生产运行，不自动重载"
    )
    print(f"Curio {url} （{detail}）", flush=True)
    if tunnel is not None:
        print(
            f"专用隧道上游 127.0.0.1:{tunnel}，公网访问仍需登记域名并打开公网开关。",
            flush=True,
        )


def open_client(
    run: Path,
    instance: str,
    port: int,
    mode: str,
    tunnel: int | None,
    opening: str,
    *,
    foreground: bool = False,
    https: bool = False,
):
    """Once ready, neither launcher I/O nor a GUI error may roll back the service."""
    with contextlib.suppress(Exception):
        announce(port, mode, tunnel, https=https)
    if opening == "none" or os.getenv("CURIO_NO_OPEN") == "1":
        return
    url = local_origin(local_hostname(mode), port, https=https) + "/"
    args = (run, instance, port, mode, url, opening)
    try:
        if foreground:
            threading.Thread(
                target=desktop_launcher.dispatch, args=args, daemon=True
            ).start()
        else:
            desktop_launcher.dispatch(*args)
    except Exception:  # noqa: BLE001 - isolate optional native UI failures
        with contextlib.suppress(OSError):
            print(f"请手动访问 {url}app", file=sys.stderr)


def node_environment() -> dict[str, str]:
    # Do not pass any application credentials or unrelated VITE_* values to Node.
    return {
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


def build_frontend(dist: Path):
    env = node_environment()
    env["VITE_USE_MOCK"] = "false"
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        raise LaunchError("请先运行当前系统的 setup 脚本安装 pnpm。")
    print("正在构建 Curio…", flush=True)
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


class BuildOutput:
    """One disposable bundle, owned only by the current launcher."""

    def __init__(self):
        self.path = Path(tempfile.mkdtemp(prefix="ct-ui-"))
        self.identity = self.path.lstat()
        self.pending = True

    def release(self):
        if not self.pending:
            return
        # A temporary lock must not prevent startup. Retry on normal exit,
        # but never remove another directory that has reused the name.
        with contextlib.suppress(OSError):
            if not is_link(self.path) and os.path.samestat(
                self.identity, self.path.lstat()
            ):
                shutil.rmtree(self.path)
            self.pending = False


class Session:
    """One start id for the whole launch, including periods without a worker."""

    def __init__(
        self, run: Path, mode: str, port: int, child: str | None, opening: str = "auto",
        *, https: bool = False, generation: str | None = None,
    ):
        self.status = run / "runtime.json"
        self.command = run / "stop.json"
        self.mode = mode
        self.https = https
        self.port = port
        self.child = child
        self.opening = opening
        self.id = generation or child or secrets.token_hex(16)
        self.opened = False
        self.tunnel_port: int | None = None

    def publish(self, ready: bool):
        write_private(
            self.status,
            {
                "id": self.id,
                "mode": self.mode,
                "https": self.https,
                "port": self.port,
                "tunnel_port": self.tunnel_port,
                "ready": ready,
            },
        )
        if ready and not self.opened:
            self.opened = True
            if not self.child:
                open_client(
                    self.status.parent,
                    self.id,
                    self.port,
                    self.mode,
                    self.tunnel_port,
                    self.opening,
                    foreground=True,
                    https=self.https,
                )

    def request_shutdown(self):
        write_private(self.command, self.id)

    def stopping(self):
        return stop_requested(self.command, self.id)

    def clear(self):
        self.status.unlink(missing_ok=True)
        self.command.unlink(missing_ok=True)


def run_service(
    settings: Settings,
    run: Path,
    site: LocalSite,
    *,
    build: bool,
    child: str | None,
    managed: ManagedHTTPS | None = None,
    mode: str = "production",
    opening: str = "auto",
    generation: str | None = None,
):
    session = Session(
        run, mode, settings.port, child, opening, https=settings.https, generation=generation
    )
    session.clear()
    try:
        with contextlib.ExitStack() as stack:
            tunnel = None
            if port := tunnel_port(settings):
                if port == settings.port:
                    raise LaunchError("本机端口和专用隧道端口不能相同。")
                tunnel = stack.enter_context(bind(port))
                session.tunnel_port = tunnel.getsockname()[1]
            strict = mode == "development" or os.getenv("CURIO_STRICT_PORT") == "1"
            local = stack.enter_context(bind(settings.port, strict=strict))
            settings.port = session.port = local.getsockname()[1]
            session.publish(False)
            if mode == "development" or build:
                from node_runtime import ensure

                try:
                    node = ensure()
                    os.environ["PATH"] = (
                        str(node.parent) + os.pathsep + os.environ.get("PATH", "")
                    )
                except OSError as exc:
                    raise LaunchError(
                        "无法准备 Curio 的运行环境，请检查网络和磁盘空间。"
                    ) from exc
            if mode == "development":
                from development_supervisor import supervise

                supervise(session, settings, local, tunnel, node_environment())
                return

            from api import build as build_app

            dist = app_paths.frontend_dist()
            output = BuildOutput() if build else None
            if output:
                stack.callback(output.release)
                dist = output.path
                build_frontend(dist)
            if session.stopping():
                return
            app = build_app(
                settings=settings,
                dist=dist,
                tunnel_configured=tunnel is not None,
                tunnel_port=session.tunnel_port,
                release_session=session if generation else None,
                request_shutdown=session.request_shutdown if app_paths.packaged() else None,
            )
            if managed:
                if not isinstance(site, LocalTLS):
                    raise LaunchError("本机 HTTPS 配置不一致。")
                managed.attach(site)

            def ready():
                # Distribution.load already owns the verified bytes in memory.
                if output:
                    output.release()
                if (updates := app.state.identity.updater) and updates.verified():
                    session.opening = "desktop"
                session.publish(True)

            asyncio.run(
                serve(
                    app,
                    local,
                    tunnel,
                    site,
                    ready,
                    session.stopping,
                    renew=managed.renew if managed else None,
                ),
                loop_factory=(
                    (lambda: windows_loop((local, tunnel))) if sys.platform == "win32" else None
                ),
            )
            if session.stopping() and (updates := app.state.identity.updater):
                updates.released()
    finally:
        session.clear()


def background(run: Path, site: LocalSite, build: bool, mode: str, opening: str = "auto"):
    instance = secrets.token_hex(16)
    args = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        "--child",
        instance,
        "--mode",
        mode,
    ]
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
                    "后台启动失败，请以前台模式检查配置、构建和服务状态。"
                )
            state = read_state(run)
            if (
                state.get("id") == instance
                and state.get("mode") == mode
                and state.get("ready")
                and state.get("https", True) == site.https
                and site.ready(state["port"])
                and read_state(run) == state
            ):
                break
            time.sleep(0.2)
        else:
            raise LaunchError("后台启动超时。")
    except BaseException:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)
        raise
    open_client(
        run, instance, state["port"], mode, state["tunnel_port"], opening, https=site.https
    )


def arguments():
    parser = argparse.ArgumentParser(description="Curio", allow_abbrev=False)
    parser.add_argument("--launcher", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--mode",
        action="append",
        choices=("production", "development"),
        help="默认 production 使用构建产物。development 启用热更新。两者共用数据库和可选的专用隧道。",
    )
    parser.add_argument("--data", type=Path, help="使用指定的实例数据目录。")
    parser.add_argument("--build", action="store_true", help="启动生产模式前构建页面。")
    parser.add_argument("--provider", choices=("registered", "fake"))
    parser.add_argument(
        "--open",
        dest="opening",
        action="append",
        choices=("auto", "desktop", "browser", "none"),
        help="选择本机入口。桌面窗口仅支持 Windows 和 macOS。",
    )
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--child", help=argparse.SUPPRESS)
    operation.add_argument("--managed-generation", help=argparse.SUPPRESS)
    operation.add_argument("--attach-generation", help=argparse.SUPPRESS)
    operation.add_argument(
        "--stop", action="store_true", help="停止当前实例的指定模式。"
    )
    operation.add_argument("-s", "--silent", action="store_true", help="在后台运行。")
    parser.add_argument("--reuse-running", action="store_true", help="沿用运行中实例的模式与协议。")
    args = parser.parse_args()
    if args.reuse_running and (
        args.mode or args.build or args.stop or args.child or app_paths.packaged()
    ):
        parser.error("--reuse-running 仅用于未指定模式的源码启动。")
    if args.mode and len(args.mode) != 1:
        parser.error("--mode 只能指定一次。")
    args.mode = args.mode[0] if args.mode else "production"
    if args.opening and (len(args.opening) != 1 or args.stop or args.child):
        parser.error("--open 仅可在启动时指定一次。")
    args.explicit_open = bool(args.opening)
    args.opening = args.opening[0] if args.opening else "auto"
    if args.child is not None and not re.fullmatch(r"[a-f0-9]{32}", args.child):
        parser.error("无效后台启动标识。")
    packaged = app_paths.packaged()
    generation = (
        args.managed_generation if args.managed_generation is not None else args.attach_generation
    )
    if generation is not None and (not packaged or not re.fullmatch(r"[a-f0-9]{32}", generation)):
        parser.error("无效安装包启动标识。")
    if packaged and (args.mode == "development" or args.build):
        raise LaunchError("Curio 安装包仅支持生产模式，不能重新构建前端。")
    if args.build and (args.mode == "development" or args.stop):
        parser.error("--build 仅可用于生产启动。")
    if not packaged and args.launcher and args.mode == "production" and not args.stop:
        args.build = True
    return args


def main():
    args = arguments()
    if args.provider:
        os.environ["CURIO_PROVIDER"] = args.provider
    if os.name != "nt":
        os.umask(0o077)
    if app_paths.packaged():
        prepare_packaged_settings(args.data, explicit_open=args.explicit_open)
    elif args.data is not None:
        os.environ["CURIO_DATA"] = str(args.data)
    settings = launch_settings(args.mode)
    if args.stop:
        stop(control_directory(settings.data, create=False), args.mode)
        return
    run = control_directory(settings.data)
    silent = args.silent or os.getenv("CURIO_SILENT", "").lower() in {
        "1",
        "true",
        "yes",
    }
    with control_lock(run) as acquired:
        # The Go launcher owns a single child. An attach must never take over
        # service startup when the requested generation has just stopped.
        if (args.managed_generation and not acquired) or (args.attach_generation and acquired):
            raise LaunchError("当前实例状态已变化，请重新打开 Curio。")
        state = None
        https = settings.https
        if not acquired:
            # A second double-click can arrive before the first build publishes
            # its port. Wait for that launch, never acquire another service here.
            if (
                not args.child
                and not args.attach_generation
                and sys.platform in ("darwin", "win32")
                and args.opening != "none"
                and os.getenv("CURIO_NO_OPEN") != "1"
            ):
                for _ in range(1200):
                    active = read_state(run)
                    if active and (
                        active.get("ready", True) or active.get("mode") != args.mode
                    ):
                        break
                    if (run / "stop.json").exists():
                        break
                    with control_lock(run) as released:
                        if released:
                            raise LaunchError("启动已结束，请重新打开 Curio。")
                    time.sleep(0.2)
            state = check_state(run, None if args.reuse_running else args.mode)
            if args.reuse_running:
                args.mode = state.get("mode", "production")
                https = state.get("https", True)
            if args.attach_generation and (
                state["id"] != args.attach_generation
                or stop_requested(run / "stop.json", args.attach_generation)
            ):
                raise LaunchError("当前实例状态已变化，请重新打开 Curio。")
            if state.get("https", True) != https:
                raise LaunchError("当前实例的协议不同，请先停止服务，再切换 CURIO_HTTPS。")
            if args.child or not state.get("ready", True):
                raise LaunchError("当前实例正在启动、重载或退出，请稍后重试。")
        else:
            (run / "runtime.json").unlink(missing_ok=True)
        managed = None
        if not https:
            site = LocalSite(local_hostname(args.mode))
        elif manual(args.mode):
            site = LocalTLS.load(args.mode)
        else:
            if acquired and args.launcher and sys.platform == "linux":
                prepare = app_paths.app_root() / "scripts/linux/prepare-nss.sh"
                if prepare.is_file():
                    env = {
                        k: v for k, v in os.environ.items() if not k.startswith("CURIO_TLS_")
                    }
                    if subprocess.run([prepare], env=env, check=False).returncode:
                        print(
                            "请检查浏览器 NSS 工具，见 app/backend/README.md。",
                            file=sys.stderr,
                        )
                elif app_paths.packaged():
                    print(
                        "如浏览器不信任本机 HTTPS，请检查系统证书信任设置。",
                        file=sys.stderr,
                    )
            managed = ManagedHTTPS(settings.data, args.mode)
            site = managed.load(active_only=not acquired)
        if state is not None:
            if site.ready(state["port"]) and read_state(run) == state:
                open_client(
                    run,
                    state["id"],
                    state["port"],
                    args.mode,
                    state["tunnel_port"],
                    args.opening,
                    https=https,
                )
                return
            raise LaunchError("当前实例尚未就绪，请检查运行终端。")
        if args.child or args.managed_generation or not silent:
            run_service(
                settings,
                run,
                site,
                build=args.build,
                child=args.child,
                managed=managed,
                mode=args.mode,
                opening=args.opening,
                generation=args.managed_generation,
            )
            return
    background(run, site, args.build, args.mode, args.opening)


if __name__ == "__main__":
    try:
        main()
    except (LaunchError, StorageError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001 - never expose tracebacks to launcher logs
        # Pydantic, server and OS errors can include raw input, paths or keys.
        sys.exit("Curio 启动或运行失败，请核对环境设置并检查本机服务状态。")

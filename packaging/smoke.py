"""Run the six release gates against an isolated, relocated installation."""

import http.client
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from package_formats import MAC_DESKTOP_APP, mac_bundle
from runtime_assets import BuildError, digest, linked, regular

CORE_IMPORTS = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "app/backend/src"))
import db
db.guard()
import sherpa_onnx, argon2, cryptography, zstandard, numpy, aiosqlite, alembic
import fastapi, uvicorn, PIL, docx, pptx, openpyxl
if sys.platform == 'win32':
    import win32pipe, win32file, win32security
"""

DESKTOP_IMPORTS = """
import importlib.util, sys
from pathlib import Path
root = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("curio_desktop_start", root / "app/desktop/start.py")
start = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start)
site = start.bundled_site(root, root / "app/desktop/src")
assert site is not None
sys.path.insert(0, str(site))
import webview
assert Path(webview.__file__).is_relative_to(site)
if sys.platform == "win32":
    import win32pipe
else:
    from Foundation import NSBundle
    import WebKit
    assert Path(WebKit.__file__).is_relative_to(site)
    assert NSBundle.mainBundle().bundleIdentifier() == "org.curiotree.desktop.window"
"""

# Elevated Windows runners may default to group-owned files. Set the owner
# for this isolated launcher process tree before it creates identity files.
WINDOWS_SMOKE_LAUNCH = """
import subprocess, sys
import win32api, win32con, win32security as security

token = security.OpenProcessToken(
    win32api.GetCurrentProcess(), win32con.TOKEN_QUERY | win32con.TOKEN_ADJUST_DEFAULT
)
try:
    user = security.GetTokenInformation(token, security.TokenUser)[0]
    if security.GetTokenInformation(token, security.TokenOwner) != user:
        security.SetTokenInformation(token, security.TokenOwner, user)
finally:
    token.Close()
sys.exit(subprocess.call(sys.argv[1:]))
"""

VERIFY_LOCKS = """
import os, sys
from pathlib import Path
run = Path(sys.argv[1])
for name in ("lock", "launcher.lock"):
    with (run / name).open("r+b") as handle:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
"""


def check(condition, gate, message):
    if not condition:
        raise BuildError(f"{gate}：{message}")


def passed(gate):
    print(f"{gate} 通过。", flush=True)


def snapshot(root):
    result = {}
    for path in (root, *root.rglob("*")):
        info = path.lstat()
        result[path.relative_to(root)] = (info.st_mtime_ns, info.st_size, info.st_mode)
    return result


def freeze(root):
    original = {}
    if os.name != "nt":
        for path in (root, *root.rglob("*")):
            if not linked(path):
                mode = stat.S_IMODE(path.stat().st_mode)
                original[path] = mode
                path.chmod(mode & ~0o222)
    return original


def isolated_environment(env, home, data, port):
    for name in ("local", "config", "cache", "roaming", "tmp"):
        (home / name).mkdir(parents=True, mode=0o700, exist_ok=True)
    clean = {k: v for k, v in env.items()
             if not k.upper().startswith(("CURIO_", "PYTHON", "UV_", "LD_", "DYLD_"))
             and k.upper() not in ("VIRTUAL_ENV", "APPIMAGE", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")}
    system_path = os.defpath
    if os.name == "nt":
        system = Path(clean.get("SYSTEMROOT", "C:/Windows"))
        system_path = os.pathsep.join(map(str, (system / "System32", system)))
    return clean | {
        "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "local"),
        "APPDATA": str(home / "roaming"), "XDG_DATA_HOME": str(home / "local"),
        "XDG_CONFIG_HOME": str(home / "config"), "XDG_CACHE_HOME": str(home / "cache"),
        "TMPDIR": str(home / "tmp"), "TEMP": str(home / "tmp"), "TMP": str(home / "tmp"),
        "PATH": system_path,
        "CURIO_DATA": str(data), "CURIO_PORT": str(port), "CURIO_STRICT_PORT": "1",
        "CURIO_NO_OPEN": "1", "CURIO_NO_DIALOG": "1",
    }


def request(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", path, headers={"Host": f"localhost:{port}"})
        reply = conn.getresponse()
        return reply.status, reply.read()
    finally:
        conn.close()


def ready(owner, run, port):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and owner.poll() is None:
        try:
            state = json.loads((run / "runtime.json").read_bytes())
            if (
                state.get("ready") is True and state.get("port") == port
                and re.fullmatch("[a-f0-9]{32}", state.get("id", ""))
                and request(port, "/api/v1/health/ready")[0] == 204
            ):
                return state
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(0.1)
    raise BuildError("SM-04：本机服务未在 30 秒内就绪。")


def cleanup(owner, launcher, data, folder, env):
    if owner.poll() is not None:
        return
    try:
        subprocess.run([launcher, "--stop", "--data", data], env=env, cwd=folder,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=22, check=False)
        owner.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if owner.poll() is None and os.name == "nt":
            # Only on failure, reap the process tree we spawned for this isolated fixture.
            subprocess.run(["taskkill.exe", "/pid", str(owner.pid), "/t", "/f"],
                           env=env, cwd=folder, timeout=5, check=False)
        elif owner.poll() is None:
            owner.terminate()
        try:
            owner.wait(timeout=25)
        except subprocess.TimeoutExpired:
            owner.kill()
            owner.wait(timeout=5)


def smoke_service(root, launcher, python, data, folder, port, env, before, installed):
    run = data / ".launcher"
    output_path = folder / "service.log"
    command = [launcher, "--data", data]
    if os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true":
        command = [python, "-I", "-B", "-c", WINDOWS_SMOKE_LAUNCH, *command]
    with output_path.open("wb") as output:
        owner = subprocess.Popen(command, cwd=folder, env=env,
                                 stdout=output, stderr=subprocess.STDOUT)
        try:
            state = ready(owner, run, port)
            code, body = request(port, "/app")
            check(code == 200 and body == (root / "app/frontend/dist/index.html").read_bytes(),
                  "SM-04", "未交付校验过的生产 HTML。")
            check(snapshot(installed) == before, "SM-04", "只读安装树发生变动。")
            passed("SM-04")

            log = run / "launcher.log"
            count = log.read_bytes().count("正在启动本机服务。".encode())
            second = subprocess.run([launcher, "--open", "none", "--data", data], env=env, cwd=folder,
                                    timeout=5, check=False)
            check(second.returncode == 0 and owner.poll() is None and count == 1
                  and log.read_bytes().count("正在启动本机服务。".encode()) == count
                  and json.loads((run / "runtime.json").read_bytes())["id"] == state["id"],
                  "SM-05", "二次启动未沿用原服务代次。")
            passed("SM-05")

            deadline = time.monotonic() + 15
            subprocess.run([launcher, "--stop", "--data", data], env=env, cwd=folder, timeout=15, check=True)
            check(owner.wait(timeout=max(0.01, deadline - time.monotonic())) == 0,
                  "SM-06", "托管进程退出失败。")
            subprocess.run([python, "-I", "-B", "-c", VERIFY_LOCKS, run], env=env, cwd=folder,
                           timeout=max(0.01, deadline - time.monotonic()), check=True)
            check(not any((run / name).exists() for name in ("runtime.json", "stop.json")),
                  "SM-06", "运行代次文件未清理。")
            check(snapshot(installed) == before, "SM-06", "停服后安装树发生变动。")
            passed("SM-06")
        except (BuildError, OSError, subprocess.SubprocessError) as exc:
            log = run / "launcher.log"
            if not log.exists():
                log = output_path
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 4096))
                tail = stream.read().decode("utf-8", errors="replace").strip()
            raise BuildError(f"{exc}\n隔离实例诊断：\n{tail}") from exc
        finally:
            cleanup(owner, launcher, data, folder, env)


def run_smoke(stage, meta, repo, env):
    target = meta["target"]
    windows = target.startswith("windows-")
    with tempfile.TemporaryDirectory(prefix="Curio 打包验证 ") as tmp:
        folder = Path(tmp).resolve()
        check(not folder.is_relative_to(repo), "SM-01", "请使用仓库之外的系统临时目录。")
        installed = folder / "app"
        if target == "macos-arm64":
            installed = folder / "Curio.app"
            root, launcher = mac_bundle(stage, installed, meta["version"])
        else:
            root = installed
            shutil.copytree(stage, root, symlinks=True)
            launcher = root / ("Curio.exe" if windows else "Curio")
        python = root / ("python/python.exe" if windows else "python/bin/python3")
        data = folder / "实例数据"
        if not windows:
            data.mkdir(mode=0o700)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        smoke_env = isolated_environment(env, folder / "home", data, port)
        original = freeze(installed)
        try:
            before = snapshot(installed)
            version = subprocess.check_output([launcher, "--version"], env=smoke_env, cwd=folder, timeout=10)
            check(version.strip() == meta["version"].encode(), "SM-01", "启动壳版本与发布版本不一致。")
            passed("SM-01")
            subprocess.run([python, "-I", "-B", "-c", CORE_IMPORTS, root],
                           env=smoke_env, cwd=folder, timeout=30, check=True)
            if not target.startswith("linux-"):
                desktop_env = smoke_env | {
                    "CURIO_APP_ROOT": str(root), "CURIO_DESKTOP_SITE": str(root / "desktop-site"),
                }
                desktop_python = python if windows else installed / MAC_DESKTOP_APP / "Contents/MacOS/Curio"
                subprocess.run([desktop_python, "-I", "-B", "-c", DESKTOP_IMPORTS, root],
                               env=desktop_env, cwd=folder, timeout=30, check=True)
            agent = root / "runtime/remote" / ("curio-link.exe" if windows else "curio-link")
            regular(agent)
            subprocess.run([sys.executable, "-I", "-B",
                            Path(__file__).resolve().parents[1] / "app/remote/tests/agent_handshake.py", agent],
                           env=smoke_env, cwd=folder, timeout=15, check=True)
            mount = root / "app/frontend/portal-mount"
            manifest = json.loads((mount / "manifest.json").read_bytes())
            regular(mount / manifest["entry"])
            passed("SM-02")
            node = root / "runtime/node" / ("node.exe" if windows else "node")
            regular(node)
            marker = json.loads((root / "curio-package.json").read_bytes())
            check(digest(node) == meta["node_sha256"] == marker["node_sha256"],
                  "SM-03", "内置 Node 摘要与审定清单不一致。")
            passed("SM-03")
            smoke_service(root, launcher, python, data, folder, port, smoke_env, before, installed)
        finally:
            for path, mode in original.items():
                if path.exists() and not linked(path):
                    path.chmod(mode)

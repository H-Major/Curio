"""Open a local client without making it part of service startup or shutdown."""

import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from listeners import local_hostname, local_origin

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
# Desktop defaults are independent of native execution and project support.
VERIFIED: frozenset[tuple[str, str]] = frozenset({("win32", "amd64"), ("win32", "x86_64")})
START_TIMEOUT = 25


def interactive() -> bool:
    if os.getenv("SSH_CONNECTION") or os.getenv("SSH_TTY"):
        return False
    if sys.platform == "darwin":
        return os.stat("/dev/console").st_uid == os.getuid()
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        user = ctypes.WinDLL("user32")
        user.GetProcessWindowStation.restype = wintypes.HANDLE
        flags = (wintypes.DWORD * 3)()
        size = wintypes.DWORD()
        return bool(
            user.GetUserObjectInformationW(
                wintypes.HANDLE(user.GetProcessWindowStation()),
                1,
                ctypes.byref(flags),
                ctypes.sizeof(flags),
                ctypes.byref(size),
            )
            and flags[2] & 1
        )
    return True


def supported() -> bool:
    if sys.platform == "win32":
        return platform.machine().lower() in {"amd64", "x86_64"}
    if sys.platform == "darwin" and platform.machine().lower() == "arm64":
        return int(platform.mac_ver()[0].split(".")[0]) >= 14
    return False


def command() -> list[str]:
    if sys.platform == "win32":
        return [
            str(DESKTOP / ".venv/Scripts/python.exe"),
            "-I",
            "-B",
            str(DESKTOP / "start.py"),
            "--attach",
        ]
    return [
        str(DESKTOP.parents[1] / ".local/macos/Curio.app/Contents/MacOS/Curio"),
        "--attach",
    ]


def environment() -> dict[str, str]:
    keep = {
        "HOME",
        "USER",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "TEMP",
        "TMP",
        "SYSTEMROOT",
        "COMSPEC",
        "WINDIR",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "USERNAME",
        "USERDOMAIN",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "PATHEXT",
        "HOMEDRIVE",
        "HOMEPATH",
        "LOGNAME",
        "SESSIONNAME",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env["PATH"] = os.defpath
    if os.name == "nt":
        env["PATH"] = str(Path(os.environ["SYSTEMROOT"]) / "System32")
    return env


def same_launch(run: Path, launch: dict) -> bool:
    try:
        current = json.loads((run / "runtime.json").read_bytes())
        return (
            isinstance(current, dict)
            and current.get("ready", True) is True
            and current.get("mode", "production") == launch["mode"]
            and current.get("id") == launch["id"]
            and current.get("port") == launch["port"]
            and current.get("https", True) is launch["https"]
            and not (run / "stop.json").exists()
        )
    except (OSError, ValueError):
        return False


def attach(launch: dict) -> bool:
    """Only the launcher that created the child can reclaim it on timeout."""
    process = subprocess.Popen(
        command(),
        cwd=DESKTOP,
        env=environment(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    finished = threading.Event()
    answer = b""

    def exchange():
        nonlocal answer
        try:
            assert process.stdin is not None and process.stdout is not None
            with process.stdout:
                with process.stdin:
                    process.stdin.write(json.dumps(launch).encode("ascii") + b"\n")
                answer = process.stdout.readline(32).strip()
        except OSError:
            pass
        finally:
            finished.set()

    threading.Thread(target=exchange, daemon=True).start()
    if finished.wait(START_TIMEOUT) and answer in (
        b"ready",
        b"activated",
        b"cancelled",
    ):
        threading.Thread(target=process.wait, daemon=True).start()
        return True
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)
    return False


def dispatch(run: Path, instance: str, port: int, mode: str, url: str, opening: str):
    """Invoked once per user request. Never reopen a published window on exit."""
    try:
        https = url.startswith("https://")
        if url != local_origin(local_hostname(mode), port, https=https) + "/":
            return
        local_gui = sys.platform in {"win32", "darwin"}
        if local_gui and not interactive():
            return
        use_window = opening == "desktop" or (
            opening == "auto" and (sys.platform, platform.machine().lower()) in VERIFIED
        )
        if local_gui and use_window:
            launch = {
                "run": str(run),
                "id": instance,
                "port": port,
                "mode": mode,
                "https": https,
            }
            if not same_launch(run, launch):
                return
            try:
                opened = supported() and attach(launch)
            except subprocess.TimeoutExpired:
                # The child may still show a window. Never open a second one.
                return
            except Exception:  # noqa: BLE001 - a GUI library must not interrupt startup
                opened = False
            if opened:
                return
            if not same_launch(run, launch):
                return
            if opening == "desktop":
                checks = "桌面组件、系统架构和证书" if https else "桌面组件和系统架构"
                print(
                    f"桌面窗口不可用，请检查{checks}。已改用浏览器。",
                    file=sys.stderr,
                )
            url += "app"
        if sys.platform == "linux" and shutil.which("wslview"):
            subprocess.Popen(
                ["wslview", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        elif not webbrowser.open(url):
            print(f"请手动打开 {url}", file=sys.stderr)
    except Exception:  # noqa: BLE001 - platform browser handlers can fail arbitrarily
        print(f"无法自动打开，请手动访问 {url}", file=sys.stderr)

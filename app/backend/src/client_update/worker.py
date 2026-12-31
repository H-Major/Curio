"""Runs outside the installation. Never kills a service or chooses a download source."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from formats import check, launcher, native, stage_files, swap, verify
from state import available, lock, problem, read, record_step

home = Path(__file__).resolve().parent
key = home.name
folder = home.parent
journal = folder / f"operation-{key}.json"
op = read(journal)
entry, asset = Path(op["entry"]), Path(op["asset"])
run = Path(op["instance"]) / ".launcher"
fmt = op["format"]
suffix = "" if fmt == "dmg" else entry.suffix
backup = entry.with_name(f".curio-previous-{key}" + suffix)
stage = entry.with_name(f".curio-next-{key}" + suffix)
managed = fmt in ("deb", "inno")
env = {
    k: v
    for k, v in os.environ.items()
    if k
    not in (
        "CURIO_APP_ROOT",
        "CURIO_RELEASE_GENERATION",
        "CURIO_PACKAGED",
        "CURIO_NO_OPEN",
        "CURIO_UPDATE_RESUME",
        "APPIMAGE",
        "APPDIR",
        "OWD",
        "ARGV0",
        "CURIO_MACOS_LAUNCHER_HOST",
    )
}
env.update(CURIO_PORT=str(op["port"]), CURIO_STRICT_PORT="1", CURIO_DATA=op["instance"])


def warn(text):
    message = text + "\n操作编号 " + key
    command = f'"{sys.executable}" -E -s -S -B "{home / "worker.py"}" --recover'
    (folder / "recovery.txt").write_text(
        message + "\n修复程序后，可在本机终端复核已安装版本\n" + command,
        encoding="utf-8",
    )
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "Curio", 48)
    elif sys.platform == "darwin":
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'display alert "Curio" message "' + message + '"',
            ],
            check=False,
        )
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", "Curio", message], check=False)


def log_failure(phase, exc):
    # Keep call sites without exception messages, arguments or local paths.
    trace = exc.__traceback__
    lines = [f"{phase}: {type(exc).__name__}"]
    while trace:
        code = trace.tb_frame.f_code
        lines.append(f"{Path(code.co_filename).name}:{trace.tb_lineno} {code.co_name}")
        trace = trace.tb_next
    try:
        with (home / "failure.txt").open("a", encoding="utf-8") as file:
            file.write("\n".join(lines) + "\n")
    except OSError:
        pass  # Diagnostic failures must not prevent recovery.


def repair(code):
    text = "无法确认更新结果。请保留实例数据和安装文件，使用对应版本安装包修复 Curio。"
    record_step(journal, op, "repair_required", error=problem(code, text))
    warn(text)


def stopped():
    return (
        not (run / "runtime.json").exists()
        and available(run / "lock")
        and available(run / "launcher.lock")
        and available(folder / "scheduler.lock")
        and all(available(path) for path in folder.glob("running-*.lock"))
    )


def wait_shutdown():
    state = read(run / "runtime.json")
    check(state and state.get("ready") and state["id"] == op["generation"])
    (home / "waiting").touch()
    for _ in range(450):
        op.update(read(journal))
        if op["status"] == "failed":
            return False
        if (
            op["status"] == "installing"
            and read(home / "released") == op["generation"]
            and stopped()
        ):
            # Give the native window time to consume its generation exit notification.
            time.sleep(1.3)
            check(stopped())
            return True
        time.sleep(0.1)
    if op["status"] == "installing":
        repair("UPDATE_UNAVAILABLE")
    return False


def start(version, outcome, error=None):
    verify(entry, fmt, version, env)
    check(stopped())
    record_step(journal, op, "starting", expected=version, outcome=outcome, error=error)
    args = [launcher(entry, fmt), "--data", op["instance"], "--open", "none"]
    child = subprocess.Popen(
        args,
        env=env | {"CURIO_UPDATE_RESUME": key},
        cwd=entry.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        op.update(read(journal))
        if op["status"] == outcome and op.get("stage") == "serving":
            state = read(run / "runtime.json")
            if (
                state
                and state["ready"]
                and state["id"] == op["new_generation"]
                and state["port"] == op["port"]
            ):
                if op["opening"] in ("desktop", "auto") and sys.platform in (
                    "win32",
                    "darwin",
                ):
                    try:
                        subprocess.Popen(
                            [*args[:-1], op["opening"]], env=env, cwd=entry.parent
                        )
                    except OSError:
                        warn("服务已就绪，请重新打开 Curio。")
                return True
        if child.poll() is not None:
            break
        time.sleep(0.25)
    op.update(read(journal))
    return False


def recover_offline():
    """An explicit repair may verify the installed copy, never run the installer twice."""
    check(stopped())
    if op["status"] not in (
        "starting",
        "installing",
        "rolling_back",
        "repair_required",
    ):
        return
    try:
        verify(entry, fmt, op["to_version"], env)
    except (ValueError, OSError, subprocess.SubprocessError):
        check(not managed or op["stage"] == "untouched")
        recover()
    else:
        if not start(op["to_version"], "succeeded"):
            repair("UPDATE_RECOVERY_FAILED")


def install():
    check(op["stage"] == "untouched")
    verify(entry, fmt, op["from_version"], env)
    old_lock = None
    if sys.platform != "win32":
        marker = (
            entry
            if fmt == "appimage"
            else (entry / "Contents/Resources" if fmt == "dmg" else entry)
            / "curio-package.json"
        )
        old_lock = lock(marker, create=False)
        check(old_lock)
    try:
        if managed:
            code = native(op, entry, asset)
            if fmt == "inno" and code == 3010:
                record_step(
                    journal, op, "awaiting_reboot", boot=time.time() - time.monotonic()
                )
                warn("请在方便时重启电脑，然后重新打开 Curio 完成更新。")
                return
            if code:
                if code not in ((2, 8) if fmt == "inno" else (126, 127)):
                    repair("UPDATE_INSTALL_FAILED")
                    return
                if old_lock:
                    old_lock.close()
                cancelled = code in (2, 126)
                if not start(
                    op["from_version"],
                    "cancelled" if cancelled else "failed",
                    None
                    if cancelled
                    else problem("UPDATE_INSTALL_FAILED", "安装未开始，请稍后重试。"),
                ):
                    repair("UPDATE_START_FAILED")
                return
        else:
            stage_files(op, entry, asset, stage, env)
            check(stopped())
            record_step(
                journal, op, "installing", backup=str(backup), staged=str(stage)
            )
            swap(stage, entry, backup)
    finally:
        if old_lock:
            old_lock.close()
    if not start(op["to_version"], "succeeded"):
        raise RuntimeError("startup")


def recover():
    op.update(read(journal))
    if (
        op.get("stage") not in ("untouched", "reverted")
        or not stopped()
        or op.get("rollback")
    ):
        repair(
            "UPDATE_MIGRATION_FAILED"
            if op.get("stage") == "writing"
            else "UPDATE_RECOVERY_FAILED"
        )
        return
    changed = backup.exists()
    if changed and not managed:
        record_step(journal, op, "rolling_back", rollback=True)
        if entry.exists():
            swap(backup, entry, stage)
        else:
            backup.rename(entry)
    verify(entry, fmt, op["from_version"], env)
    code = "UPDATE_START_FAILED" if changed else "UPDATE_INSTALL_FAILED"
    error = problem(code, "更新未完成，已恢复原版本。")
    if not start(op["from_version"], "rolled_back" if changed else "failed", error):
        repair("UPDATE_RECOVERY_FAILED")


if __name__ == "__main__":
    guard = lock(folder / "install.lock")
    # Reserve the instance before acknowledging handoff, through verified restart.
    if guard and fmt == "dmg":
        launch_guard = lock(run / "update.lock")
        if not launch_guard:
            sys.exit(1)
    if guard and op["operation_id"] == key and sys.argv[1:] == ["--recover"]:
        try:
            recover_offline()
        except (ValueError, OSError, subprocess.SubprocessError):
            warn("无法安全恢复，请保留实例数据并核对安装版本和程序占用。")
    elif guard and op["operation_id"] == key and not sys.argv[1:] and wait_shutdown():
        try:
            install()
        except Exception as exc:  # noqa: BLE001 - preserve journal on adapter failure
            log_failure("install", exc)
            try:
                recover()
            except Exception as recovery_error:  # noqa: BLE001 - no second attempt
                log_failure("recover", recovery_error)
                repair("UPDATE_RECOVERY_FAILED")

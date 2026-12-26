"""Isolated Windows helper for one administrator operation. No shell expansion."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from importlib import import_module
from pathlib import Path, PureWindowsPath

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import windows_files
from development import worker


def inspect_local(path, stack):
    # No resolve(), stat(), chdir() or expansion of another user's home before
    # the drive has been checked and all reparse points have been excluded.
    windows_files.checked(path)
    stack.enter_context(windows_files.pinned(path, directory=True))
    os.chdir(path)
    return worker.inspect(".")


def enter(directory, stack):
    state = inspect_local(Path(directory["path"]), stack)
    if directory["identity"] != state["identity"]:
        raise worker.Problem("DIRECTORY_CHANGED")


@contextmanager
def lock(parent):
    # Serialize Curio editors even if case or spelling differs.
    info = parent.stat()
    event = import_module("win32event")
    mutex = event.CreateMutex(
        None, False, f"Local\\CurioEditor-{info.st_dev}-{info.st_ino}"
    )
    try:
        if event.WaitForSingleObject(mutex, 10000) not in (0, 128):
            raise worker.Problem("SOURCE_CHANGED")
        try:
            yield
        finally:
            event.ReleaseMutex(mutex)
    finally:
        mutex.Close()


def replace(temp, path):
    # ReplaceFile retains the destination ACL. Do not ignore merge failures.
    ctypes = import_module("ctypes")

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel.ReplaceFileW(str(path), str(temp), None, 0, None, None):
        raise OSError(ctypes.get_last_error(), "ReplaceFileW failed")


def operate(body, stack):
    action = body["action"]
    entry = body.get("path") or ""
    if action in ("resolve", "browse", "mkdir"):
        root = Path(entry) if entry else Path.home()
        info = inspect_local(root, stack)
        if action == "resolve":
            return info
        if action == "mkdir":
            name = body["name"]
            if not windows_files.component(name):
                raise worker.Problem("INVALID_PATH")
            root = root / name
            root.mkdir(exist_ok=True)
            info = inspect_local(root, stack)
        return dict(
            info,
            parent=str(root.parent),
            drives=[
                p
                for p in import_module("win32api").GetLogicalDriveStrings().split("\0")
                if p and windows_files.local(PureWindowsPath(p))
            ],
            **worker.listing(".", body["offset"], for_picker=True),
        )
    if action in ("status", "tree_status", "history", "diff", "switch", "worktree"):
        # Resolve before entering the project. A local git.exe in an untrusted
        # working tree must not be executed when opening the Git panel.
        git = shutil.which("git.exe")
        if not git or not Path(git).is_absolute():
            raise worker.Problem("GIT_FAILED", "未找到 Git for Windows。")
        worker.GIT = git
    directory = body.pop("directory")
    enter(directory, stack)
    if action in ("list", "read", "save"):
        path = worker.relative(entry)
        if action == "list":
            stack.enter_context(windows_files.pinned(path, directory=True))
        else:
            stack.enter_context(windows_files.pinned(path.parent, directory=True))
    if action == "worktree":
        dest = Path(entry)
        windows_files.checked(dest)
        stack.enter_context(windows_files.pinned(dest.parent, directory=True))
        if dest.exists(follow_symlinks=False):
            stack.enter_context(windows_files.pinned(dest, directory=True))
    if action == "diff":
        for name in (entry, body.get("original_path")):
            if name:
                path = worker.relative(name)
                if path.parent != Path.cwd():
                    stack.enter_context(
                        windows_files.pinned(path.parent, directory=True)
                    )
                if path.exists(follow_symlinks=False):
                    stack.enter_context(windows_files.pinned(path))
    return worker.operate(body)


def respond():
    try:
        with ExitStack() as stack:
            result = operate(json.load(sys.stdin), stack)
    except worker.Problem as e:
        result = {"error": e.args[0], "detail": e.args[1] if len(e.args) > 1 else ""}
    except UnicodeError:
        result = {"error": "SOURCE_FORMAT"}
    except (OSError, ValueError):
        result = {"error": "PATH_UNAVAILABLE"}
    print(json.dumps(result), flush=True)


def start():
    directory, command, size = json.loads(sys.stdin.buffer.readline())
    with ExitStack() as stack:
        if directory:
            try:
                enter(directory, stack)
            except (OSError, ValueError, worker.Problem):
                os.write(1, b"D")
                return 126
        if size:
            from development.conpty import run

            return run(command, *size)
        if directory:
            if (
                not command
                or not Path(command[0]).is_absolute()
                or Path(command[0]).suffix.lower() != ".exe"
            ):
                return 126
            # Reuse the original ACP pipes. The parent sends no further input
            # until the target process has been created in the bound directory.
            with subprocess.Popen(command, stdin=0, stdout=1, stderr=2) as child:
                os.write(1, b"+")
                return child.wait()
        os.write(1, b"+")
        respond()
        return 0


if __name__ == "__main__":
    sys.exit(start())

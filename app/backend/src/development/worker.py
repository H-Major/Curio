"""Short-lived stdlib worker. Files and subprocesses share the same OS identity."""

import hashlib
import json
import os
import platform
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_TEXT = 1536 * 1024


class Problem(Exception):
    pass


def identity():
    info = os.stat(".")
    machine = Path("/etc/machine-id")
    name = machine.read_text().strip() if machine.is_file() else platform.node()
    return hashlib.sha256(
        f"{name}:{os.getuid()}:{info.st_dev}:{info.st_ino}".encode()
    ).hexdigest()


def enter(directory):
    os.chdir(directory["path"])
    if identity() != directory["identity"]:
        raise Problem("DIRECTORY_CHANGED")


def inspect(path):
    os.chdir(os.path.expanduser(path or "~"))
    return {
        "path": os.getcwd(),
        "identity": identity(),
        "environment": os.getenv("WSL_DISTRO_NAME") or platform.system(),
    }


def relative(name):
    p = Path(name)
    if p.is_absolute() or ".." in p.parts:
        raise Problem("INVALID_PATH")
    result = p.resolve()
    if not result.is_relative_to(Path.cwd()):
        raise Problem("OUTSIDE_PROJECT")
    return result


def listing(path, offset, *, for_picker):
    with os.scandir(path) as items:
        rows = []
        for entry in items:
            if for_picker and (
                entry.name.startswith(".")
                or entry.name in {"__pycache__", "node_modules"}
            ):
                continue
            try:
                folder = entry.is_dir()
                if not folder and (for_picker or not entry.is_file()):
                    continue
                entry.name.encode("utf-8")
                rows.append((not folder, entry.name))
            except (OSError, UnicodeError):
                continue
    rows.sort(key=lambda row: (row[0], row[1].casefold(), row[1]))
    end = offset + 150
    return {
        "entries": [
            {"name": name, "folder": not file} for file, name in rows[offset:end]
        ],
        "next_offset": end if end < len(rows) else None,
    }


def contents(p):
    s = p.stat()
    if not stat.S_ISREG(s.st_mode):
        raise Problem("INVALID_PATH")
    with p.open("rb") as f:
        data = f.read(MAX_TEXT + 1)
    if len(data) > MAX_TEXT or b"\0" in data:
        raise Problem("SOURCE_FORMAT")
    return data, hashlib.sha256(data).hexdigest()


def edit(p, text, revision):
    import fcntl

    # Serialize Curio editors on the directory, including across worker processes.
    fd = os.open(p.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        original, digest = contents(p)
        if digest != revision:
            raise Problem("SOURCE_CHANGED")
        if b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT or b"\0" in data:
            raise Problem("SOURCE_FORMAT")
        with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
            temp = Path(f.name)
            try:
                f.write(data)
                f.flush()
                os.fchmod(f.fileno(), p.stat().st_mode & 0o777)
                os.fsync(f.fileno())
                if contents(p)[1] != revision:
                    raise Problem("SOURCE_CHANGED")
                temp.replace(p)
            finally:
                temp.unlink(missing_ok=True)
        return hashlib.sha256(data).hexdigest()
    finally:
        os.close(fd)


def git(*args):
    result = subprocess.run(
        ["git", "--no-pager", "-c", "color.ui=false", *args],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    if result.returncode:
        raise Problem("GIT_FAILED", result.stderr[:4096].decode(errors="replace"))
    return result.stdout.decode(errors="replace")


def repository(body):
    op = body["action"]
    if op == "switch":
        git("switch", "--", body["branch"])
    elif op == "worktree":
        dest = Path(body["path"]).expanduser()
        if not dest.is_absolute():
            raise Problem("INVALID_PATH")
        git("worktree", "add", "-b", body["branch"], "--", str(dest), "HEAD")
    elif op == "diff":
        diff = git("diff", "--no-ext-diff", "--cached", "--")
        diff += git("diff", "--no-ext-diff", "--")
        return {"text": diff[:MAX_TEXT], "truncated": len(diff) > MAX_TEXT}
    records = git(
        "-c", "core.quotePath=false", "worktree", "list", "--porcelain"
    ).splitlines()
    return {
        "status": git("status", "--short", "--branch", "--untracked-files=normal")[
            :MAX_TEXT
        ],
        "branches": git("branch", "--format=%(refname:short)").splitlines(),
        "branch": git("branch", "--show-current").strip(),
        "worktrees": [i[9:] for i in records if i.startswith("worktree ")],
    }


def operate(body):
    if directory := body.get("directory"):
        enter(directory)
    op = body["action"]
    name = body.get("path", "")
    if op == "check":
        return {}
    if op == "resolve":
        return inspect(name)
    if op in ("browse", "mkdir"):
        info = inspect(name)
        if op == "mkdir":
            child = body["name"]
            if Path(child).name != child or child in ("", ".", ".."):
                raise Problem("INVALID_PATH")
            Path(child).mkdir(exist_ok=True)
            info = inspect(child)
        return dict(
            info,
            parent=str(Path.cwd().parent),
            **listing(".", body["offset"], for_picker=True),
        )
    if op in ("status", "diff", "switch", "worktree"):
        return repository(body)
    p = relative(name)
    if op == "list":
        return listing(p, body["offset"], for_picker=False)
    if op == "read":
        data, revision = contents(p)
        return {"text": data.decode("utf-8"), "revision": revision}
    if op == "save":
        return {"revision": edit(p, body["text"], body["revision"])}
    raise Problem("INVALID_PATH")


def launch():
    directory, command, terminal, profile = json.loads(sys.argv[1])
    enter(directory)
    if profile:
        config = Path(profile)
        overrides = json.loads(config.read_text())
        config.unlink()
        os.environ.update(overrides)
    if terminal:
        import fcntl
        import termios

        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        os.environ["TERM"] = "xterm-256color"
        if not command:
            command = [os.environ.get("SHELL") or "/bin/bash", "-i"]
    os.execvpe(command[0], command, os.environ)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            launch()
        except (Problem, OSError):
            print("Cannot start program or working directory changed.", file=sys.stderr)
            sys.exit(126)
    try:
        response = operate(json.load(sys.stdin))
    except Problem as e:
        response = {"error": e.args[0], "detail": e.args[1] if len(e.args) > 1 else ""}
    except UnicodeError:
        response = {"error": "SOURCE_FORMAT"}
    except (OSError, ValueError):
        response = {"error": "PATH_UNAVAILABLE"}
    print(json.dumps(response))

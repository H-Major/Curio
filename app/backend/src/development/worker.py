"""Short-lived stdlib worker. Files and subprocesses share the same OS identity."""

import hashlib
import heapq
import json
import os
import platform
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

MAX_TEXT = 1536 * 1024
GIT = "git"


class Problem(Exception):
    pass


def identity(path: str | Path = "."):
    info = os.stat(path)
    if os.name == "nt":
        from windows_files import current_sid

        name, account = platform.node(), current_sid()
    else:
        machine = Path("/etc/machine-id")
        name = machine.read_text().strip() if machine.is_file() else platform.node()
        account = os.getuid()
    return hashlib.sha256(
        f"{name}:{account}:{info.st_dev}:{info.st_ino}".encode()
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


def relative(name, *, root=None):
    p = Path(name)
    if os.name == "nt":
        from windows_files import component

        if p.anchor or any(not component(piece) for piece in p.parts):
            raise Problem("INVALID_PATH")
        return (root if root is not None else Path.cwd()) / p
    if p.is_absolute() or ".." in p.parts:
        raise Problem("INVALID_PATH")
    result = p.resolve()
    try:
        result.relative_to(Path.cwd())
    except ValueError:
        raise Problem("OUTSIDE_PROJECT") from None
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
                if (
                    os.name == "nt"
                    and entry.stat(follow_symlinks=False).st_file_attributes
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    continue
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
    if os.name == "nt":
        from windows_files import open_regular

        with os.fdopen(open_regular(p), "rb") as stream:
            return read_text(stream)
    s = p.stat()
    if not stat.S_ISREG(s.st_mode):
        raise Problem("INVALID_PATH")
    with p.open("rb") as f:
        return read_text(f)


def read_text(f):
    data = f.read(MAX_TEXT + 1)
    if len(data) > MAX_TEXT or b"\0" in data:
        raise Problem("SOURCE_FORMAT")
    return data, hashlib.sha256(data).hexdigest()


def edit(p, text, revision):
    if os.name == "nt":
        from development.windows_worker import lock

        with lock(p.parent):
            return save(p, text, revision)

    import fcntl

    # Serialize Curio editors on the directory, including across worker processes.
    fd = os.open(p.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return save(p, text, revision)
    finally:
        os.close(fd)


def save(p, text, revision):
    original, digest = contents(p)
    if digest != revision:
        raise Problem("SOURCE_CHANGED")
    if b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    data = text.encode("utf-8")
    if len(data) > MAX_TEXT or b"\0" in data:
        raise Problem("SOURCE_FORMAT")
    folder = p.parent
    if os.name == "nt":
        from windows_files import io_path

        folder = io_path(folder)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            if os.name != "nt":
                os.fchmod(f.fileno(), p.stat().st_mode & 0o777)
            os.fsync(f.fileno())
            staged = os.fstat(f.fileno()) if os.name == "nt" else None
            f.close()
            if contents(p)[1] != revision:
                raise Problem("SOURCE_CHANGED")
            if os.name == "nt":
                from development.windows_worker import replace

                replace(temp, p, staged)
            else:
                temp.replace(p)
        finally:
            f.close()
            temp.unlink(missing_ok=True)
    return hashlib.sha256(data).hexdigest()


def git(*args):
    result = subprocess.run(
        [GIT, "--no-pager", "-c", "color.ui=false", *args],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    if result.returncode:
        raise Problem("GIT_FAILED", result.stderr[:4096].decode(errors="replace"))
    return result.stdout.decode(errors="replace")


def git_page(*args, limit=MAX_TEXT, no_index=False):
    # Stop consuming large patches/status output at the worker, before JSON encoding.
    command = [
        GIT,
        "--no-pager",
        "--no-optional-locks",
        "--literal-pathspecs",
        "-c",
        "color.ui=false",
        "-c",
        "core.quotePath=false",
        *args,
    ]
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=errors,
            env=dict(
                os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C"
            ),
        )
        with proc as process:
            assert process.stdout
            data = process.stdout.read(limit + 1)
            if len(data) > limit:
                process.kill()
                return data[:limit], True
            code = process.wait()
            if code and not (no_index and code == 1):
                errors.seek(0)
                raise Problem("GIT_FAILED", errors.read(4096).decode(errors="replace"))
            return data, False


def parse_porcelain_v2(raw, prefix, *, include_ignored=False):
    headers = {}
    changes = []
    ignored = []
    truncated = False
    # Drop any incomplete last record, including renames missing the second path.
    records = iter(raw.split(b"\0")[:-1])
    for row in records:
        if row.startswith(b"# "):
            key, _, value = row[2:].decode(errors="replace").partition(" ")
            headers[key] = value
            continue
        kind = row[:1]
        if kind == b"!":
            if not include_ignored:
                continue
            if len(ignored) >= 10000:
                truncated = True
                continue
            try:
                path = row[2:].decode()
            except UnicodeError:
                truncated = True
                continue
            if path.startswith(prefix):
                ignored.append(path[len(prefix) :])
            elif prefix and path.endswith("/") and prefix.startswith(path):
                ignored.append("")
            continue
        original = next(records, None) if kind == b"2" else b""
        if original is None:
            break
        if len(changes) >= 10000:
            truncated = True
            if not include_ignored:
                break
            continue
        if kind == b"?":
            xy, name = "??", row[2:]
        elif kind in (b"1", b"2", b"u"):
            # Ordinary, rename/copy and unmerged entries have differing field counts.
            name = row.split(b" ", {b"1": 8, b"2": 9, b"u": 10}[kind])[-1]
            xy = row[2:4].decode()
        else:
            continue
        try:
            path = name.decode()
            prior = original.decode()
        except UnicodeError:
            truncated = True
            continue
        if not path.startswith(prefix):
            continue
        changes.append(
            {
                "path": path[len(prefix) :],
                "original_path": prior[len(prefix) :]
                if prior.startswith(prefix)
                else "",
                "xy": xy,
            }
        )
    return headers, changes, ignored, truncated


def worktree_records():
    # Git 2.25 does not support worktree list -z. Only accept absolute roots.
    records = git("-c", "core.quotePath=false", "worktree", "list", "--porcelain")
    trees = []
    for block in records.split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        path = Path(fields.get("worktree", ""))
        if path.is_absolute() and "bare" not in fields:
            trees.append(
                {
                    "path": str(path),
                    "branch": fields.get("branch", "").removeprefix("refs/heads/"),
                    "head": fields.get("HEAD", ""),
                    "locked": "locked" in fields,
                }
            )
    return trees


def view_key(root):
    # Directory names and branch names can be reused after removal. Include the
    # linked tree's registration file, but ignore changes inside the main .git dir.
    marker = root / ".git"
    info = marker.lstat()
    stamp = info.st_ctime_ns if stat.S_ISREG(info.st_mode) else 0
    return hashlib.sha256(
        f"{identity(root)}:{identity(marker)}:{stamp}".encode()
    ).hexdigest()


def registered_views():
    for tree in worktree_records():
        root = Path(tree["path"])
        try:
            if os.name == "nt":
                from windows_files import checked

                checked(root)
            tree["view_id"] = view_key(root)
        except (OSError, ValueError):
            tree["view_id"] = None
        yield tree


def git_common_dir():
    return Path(git("rev-parse", "--git-common-dir").removesuffix("\n")).resolve()


def enter_view(view_id, stack=None):
    """Resolve from the bound repository, never from a client-supplied path."""
    tree = next((t for t in registered_views() if t["view_id"] == view_id), None)
    if not tree:
        raise Problem("DIRECTORY_CHANGED")
    root = Path(tree["path"])
    common = git_common_dir()
    if stack is not None:
        from windows_files import pinned

        stack.enter_context(pinned(root, directory=True))
    os.chdir(root)
    if (
        git_common_dir() != common
        or git("rev-parse", "--show-prefix") != "\n"
        or view_key(Path.cwd()) != view_id
    ):
        raise Problem("DIRECTORY_CHANGED")
    return inspect(".")


def worktree_views():
    trees = list(registered_views())
    # A positive ancestry result covers only this commit, never uncommitted files.
    if len(trees) > 1:
        try:
            merged = set(
                git("branch", "--merged=HEAD", "--format=%(objectname)").splitlines()
            )
        except Problem:
            merged = set()
        for tree in trees:
            tree["included"] = tree["head"] in merged
    return trees


def git_status(previous):
    # Porcelain v2 uses repository-root paths even when the binding is a subdirectory.
    prefix = git("rev-parse", "--show-prefix")[:-1]
    raw, truncated = git_page(
        "status",
        "--porcelain=v2",
        "--branch",
        "-z",
        "--untracked-files=all",
        "--find-renames",
        "--",
        ".",
        limit=4 * 1024**2,
    )
    branches = git("branch", "--format=%(refname:short)")
    worktrees = worktree_views()
    # The list can stay identical while the actual patch changes. Never cache a diff by this ID.
    digest = hashlib.sha256(raw)
    digest.update(json.dumps([truncated, prefix, branches, worktrees]).encode())
    revision = digest.hexdigest()
    if previous == revision:
        return {"unchanged": True}
    headers, changes, _, extra_truncated = parse_porcelain_v2(raw, prefix)
    truncated = truncated or extra_truncated
    branch = headers.get("branch.head", "")
    head = headers.get("branch.oid", "")
    ahead = behind = None
    if "branch.ab" in headers:
        plus, minus = headers["branch.ab"].split()
        if plus[1:].isdigit() and minus[1:].isdigit():
            ahead, behind = int(plus[1:]), int(minus[1:])
    return {
        "revision": revision,
        "branch": "" if branch == "(detached)" else branch,
        "branches": branches.splitlines(),
        "head": "" if head == "(initial)" else head,
        "upstream": headers.get("branch.upstream", ""),
        "ahead": ahead,
        "behind": behind,
        "changes": changes,
        "worktrees": worktrees,
        "truncated": truncated,
    }


def git_tree_status(previous):
    empty = {
        "repository": False,
        "revision": "",
        "changes": [],
        "ignored": [],
        "truncated": False,
    }
    try:
        probe = git("rev-parse", "--is-inside-work-tree", "--show-prefix")
    except (Problem, FileNotFoundError):
        return empty
    inside, _, rest = probe.partition("\n")
    if inside.strip() != "true":
        return empty
    prefix = rest[:-1]
    try:
        raw, truncated = git_page(
            "status",
            "--porcelain=v2",
            "-z",
            "--untracked-files=all",
            "--ignored=matching",
            "--find-renames",
            "--",
            ".",
            limit=4 * 1024**2,
        )
    except (Problem, FileNotFoundError):
        return empty
    digest = hashlib.sha256(raw)
    digest.update(json.dumps([truncated, prefix]).encode())
    revision = digest.hexdigest()
    if previous == revision:
        return {"unchanged": True}
    _, changes, ignored, extra_truncated = parse_porcelain_v2(
        raw, prefix, include_ignored=True
    )
    return {
        "repository": True,
        "revision": revision,
        "changes": changes,
        "ignored": ignored,
        "truncated": truncated or extra_truncated,
    }


def git_history(body):
    offset = body["offset"]
    data, truncated = git_page(
        "log",
        "-z",
        "--format=%h%x00%an%x00%aI%x00%s",
        "--no-show-signature",
        "--max-count=21",
        f"--skip={offset}",
        body["revision"],
        "--",
    )
    fields = iter(data.decode(errors="replace").split("\0")[:-1])
    commits = [
        {"hash": h, "author": author, "date": date, "title": title[:1024]}
        for h, author, date, title in zip(fields, fields, fields, fields)
    ]
    if truncated and not commits:
        raise Problem("GIT_FAILED", "提交摘要过大。")
    more = len(commits) > 20 or truncated
    return {
        "commits": commits[:20],
        "next_offset": offset + min(len(commits), 20) if more else None,
    }


def git_file_diff(body):
    scope = body["scope"]
    path = body["path"]
    paths = [path]
    if body.get("original_path"):
        paths.insert(0, body["original_path"])
    for name in paths:
        if not Path(name).parts or Path(name).is_absolute() or ".." in Path(name).parts:
            raise Problem("INVALID_PATH")
    args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
    if scope == "untracked":
        # --no-index can otherwise compare arbitrary directories or special files.
        file = relative(path)
        if (
            not stat.S_ISREG(Path(path).lstat().st_mode)
            or file.stat().st_size > MAX_TEXT
        ):
            raise Problem("SOURCE_FORMAT")
        data, truncated = git_page(
            *args, "--no-index", "--", os.devnull, "./" + path, no_index=True
        )
    else:
        if scope == "staged":
            args.extend(["--cached", "--find-renames"])
        if scope == "conflict":
            args.append("--ours")
        data, truncated = git_page(*args, "--relative", "--", *paths)
    # A patch made of very short lines can exhaust the browser long before MAX_TEXT.
    if data.count(b"\n") > 20000:
        data = b"\n".join(data.split(b"\n", 20000)[:-1])
        truncated = True
    return {"text": data.decode(errors="replace"), "truncated": truncated}


def repository(body):
    op = body["action"]
    if op == "tree_status":
        return git_tree_status(body.get("revision"))
    if op == "switch":
        git("switch", "--", body["branch"])
    elif op == "worktree":
        dest = Path(body["path"]).expanduser()
        if not dest.is_absolute():
            raise Problem("INVALID_PATH")
        git("worktree", "add", "-b", body["branch"], "--", str(dest), "HEAD")
    elif op == "history":
        return git_history(body)
    elif op == "diff":
        if body.get("scope"):
            return git_file_diff(body)
        diff = git("diff", "--no-ext-diff", "--cached", "--")
        diff += git("diff", "--no-ext-diff", "--")
        return {"text": diff[:MAX_TEXT], "truncated": len(diff) > MAX_TEXT}
    if body.get("panel"):
        return git_status(body.get("revision") if op == "status" else None)
    return {
        "status": git("status", "--short", "--branch", "--untracked-files=normal")[
            :MAX_TEXT
        ],
        "branches": git("branch", "--format=%(refname:short)").splitlines(),
        "branch": git("branch", "--show-current").strip(),
        "worktrees": [t["path"] for t in worktree_records()],
    }


def candidates(paths, resolve):
    result = {}
    for path in paths:
        try:
            info = resolve(path)
            info["path"].encode()
            result[path] = info
        except (OSError, ValueError, Problem):
            continue
    return result


@contextmanager
def search_folder(relative_path):
    # Reopen every component without following links, even after a rename.
    with ExitStack() as stack:
        if os.name == "nt":
            import windows_files

            path = Path.cwd() / relative_path
            stack.enter_context(windows_files.pinned(path, directory=True))
            yield windows_files.io_path(path)
        else:
            fd = None
            for component in [".", *Path(relative_path).parts]:
                fd = os.open(
                    component, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd
                )
                stack.callback(os.close, fd)
            yield fd


def search_entries(recursive):
    folders = [""]
    git = bool(GIT)
    while folders:
        paths = []
        for folder in folders:
            try:
                with search_folder(folder) as root, os.scandir(root) as entries:
                    for entry in entries:
                        name = entry.name
                        if name.casefold() in {
                            ".git",
                            "node_modules",
                            ".venv",
                            "__pycache__",
                        }:
                            continue
                        try:
                            name.encode("utf8")
                            if "\r" in name or "\n" in name or entry.is_symlink():
                                continue
                            if (
                                os.name == "nt"
                                and entry.stat(follow_symlinks=False).st_file_attributes
                                & stat.FILE_ATTRIBUTE_REPARSE_POINT
                            ):
                                continue
                            directory = entry.is_dir(follow_symlinks=False)
                            if directory or entry.is_file(follow_symlinks=False):
                                paths.append(folder + name + ("/" if directory else ""))
                        except (UnicodeError, OSError):
                            continue
            except (OSError, ValueError):
                if not folder:
                    raise
        if not paths:
            break
        if git:
            try:
                result = subprocess.run(
                    [
                        GIT,
                        "--no-optional-locks",
                        "check-ignore",
                        "--no-index",
                        "--stdin",
                        "-z",
                    ],
                    input=("\0".join(paths) + "\0").encode(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                if result.returncode in (0, 1):
                    ignored = set(result.stdout.decode().split("\0"))
                    paths = [p for p in paths if p not in ignored]
                else:
                    git = False
            except FileNotFoundError:
                git = False
        yield from paths
        if not recursive:
            break
        folders = [p for p in paths if p.endswith("/")]


def match_width(text, query):
    if query in text:
        return len(query)
    start = end = -1
    for char in query:
        end = text.find(char, end + 1)
        if end < 0:
            return None
        if start < 0:
            start = end
    return end - start + 1


def rank_paths(paths, query):
    query = query.casefold().replace("\\", "/")

    def matches():
        for path in paths:
            full = path.casefold()
            bare = full.rstrip("/")
            name = bare.rsplit("/", 1)[-1]
            width = len(query)
            if not query:
                group = 0 if full.endswith("/") else 1
            elif query == name:
                group = 0
            elif name.startswith(query):
                group = 1
            elif query in name:
                group = 2
            elif (width := match_width(name, query)) is not None:
                group = 3
            elif (width := match_width(full, query)) is not None:
                group = 4
            else:
                continue
            yield group, width, bare.count("/"), full, path

    return [
        {"path": path, "kind": "directory" if path.endswith("/") else "file"}
        for *_, path in heapq.nsmallest(20, matches())
    ]


def search_index(query):
    entries = search_entries(bool(query))
    if not query:
        return {"items": rank_paths(entries, query)}
    paths = []
    size = 0
    for path in entries:
        paths.append(path)
        size += sys.getsizeof(path) + 8
        if size > 8 * 1024 * 1024:
            # Still search the entire tree when it exceeds the cache budget.
            from itertools import chain

            return {"items": rank_paths(chain(paths, entries), query)}
    return {"paths": paths}


def operate(body):
    if directory := body.get("directory"):
        enter(directory)
    op = body["action"]
    name = body.get("path", "")
    if op == "worktrees":
        return {"views": worktree_views()}
    if body.get("view_id"):
        resolved = enter_view(body["view_id"])
        if op == "view":
            return resolved
    if op == "search":
        return search_index(body["query"])
    if op == "check":
        return {}
    if op == "native_import":
        # The sudo launcher uses system Python. The shared adapters need Curio's
        # interpreter and dependencies. Pass only opaque selection IDs in argv.
        python = body["interpreter"]
        script = Path(__file__).resolve().with_name("import_worker.py")
        args = body["session_ids"] if body.get("directory") else None
        os.execv(python, [python, "-I", str(script), json.dumps(args)])
    if op == "candidates":
        return candidates(body["paths"], inspect)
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
    if op in ("status", "tree_status", "diff", "history", "switch", "worktree"):
        return repository(body)
    return file_action(body, relative(name))


def file_action(body, p):
    op = body["action"]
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
        if sys.platform == "win32":
            # Windows uses the ConPTY entry point in windows_worker.start.
            raise Problem("DEVELOPMENT_PLATFORM")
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

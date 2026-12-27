"""Local automatic acceptance and opt-in remote publication of one data file."""

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from app_paths import packaged
from db import ROOT
from harness_versions import metadata as md

from . import repository
from .execution import Combo

CHECKOUT = ROOT.parents[1]
MANIFEST = repository.PATH.relative_to(CHECKOUT).as_posix()
MAIN = "refs/heads/main"
TRACKING = "refs/remotes/origin/main"
_local_write = threading.Lock()


def git(*args: str, data: bytes | None = None, index: Path | None = None) -> bytes:
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "SSH_AUTH_SOCK",
            "XDG_CONFIG_HOME",
            "XDG_RUNTIME_DIR",
            "SystemRoot",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "NO_PROXY",
            "http_proxy",
            "https_proxy",
            "no_proxy",
        )
        if k in os.environ
    }
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_SSH_COMMAND="ssh -o BatchMode=yes",
    )
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=CHECKOUT,
        env=env,
        input=data or b"",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=40,
        check=True,
    ).stdout


def message(record: Combo) -> str:
    return f"chore(harness): 收录 {record.harness_id} {record.cli_version} 的验收组合"


def record_local(record: Combo) -> None:
    """Merge only verified combinations. Never use the remote publishing path."""
    if packaged() or not (CHECKOUT / ".git").exists():
        return
    path = CHECKOUT / MANIFEST
    with _local_write:
        if not record.current or path.resolve() != path or not path.is_file():
            raise ValueError("invalid local manifest or combination")
        with path.open("rb") as stream:
            original = stream.read(md.MAX_SIZE + 1)
        records = repository.decode(original)
        if md.digest(record.model_dump()) in records:
            return
        content = repository.encode([*records.values(), record])
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / path.name
            temp.write_bytes(content)
            shutil.copymode(path, temp)
            if path.is_symlink() or path.read_bytes() != original:
                raise ValueError("concurrent manifest edit")
            os.replace(temp, path)
        if path == repository.PATH:
            repository.bundled.cache_clear()

        if not shutil.which("git"):
            return
        # Preserve both staged and unstaged edits to this file. Git's --only
        # stages and commits the named tracked path, ignoring other staged work.
        git("diff", "--cached", "--quiet", "--", MANIFEST)
        if git("show", f"HEAD:{MANIFEST}") != original or path.read_bytes() != content:
            raise ValueError("local manifest already edited")
        git("commit", "--only", "-m", message(record), "--", MANIFEST)


def destination() -> str:
    """A checkout can opt in to exactly one matching fetch and push destination."""
    if packaged() or not (CHECKOUT / ".git").exists():
        raise ValueError("missing checkout")
    remote = git("remote", "get-url", "--all", "origin").splitlines()
    if (
        len(remote) != 1
        or not remote[0]
        or remote != git("remote", "get-url", "--push", "--all", "origin").splitlines()
    ):
        raise ValueError("ambiguous origin")
    return md.digest(remote[0].decode())


def fetch(expected: str):
    if destination() != expected:
        raise ValueError("origin changed")
    git("fetch", "--no-tags", "--no-recurse-submodules", "origin", f"{MAIN}:{TRACKING}")
    base = git("rev-parse", "--verify", TRACKING).decode().strip()
    obj = f"{base}:{MANIFEST}"
    if int(git("cat-file", "-s", obj)) > md.MAX_SIZE:
        raise ValueError("oversized version manifest")
    return base, repository.decode(git("cat-file", "blob", obj))


def commit(base: str, content: bytes, record: Combo) -> str:
    # Generate the tree from the remote commit, without reading the working tree
    # or its staging area. A concurrent commit in the checkout cannot leak out.
    with tempfile.TemporaryDirectory(prefix="curio-versions-") as folder:
        index = Path(folder) / "index"
        git("read-tree", base, index=index)
        blob = git("hash-object", "-w", "--stdin", data=content).decode().strip()
        git("update-index", "--cacheinfo", "100644", blob, MANIFEST, index=index)
        tree = git("write-tree", index=index).decode().strip()
    revision = (
        git("commit-tree", tree, "-p", base, "-m", message(record)).decode().strip()
    )
    if (
        git("diff-tree", "--no-commit-id", "--name-only", "-r", "-z", base, revision)
        != MANIFEST.encode() + b"\0"
    ):
        raise ValueError("unexpected change")
    return revision


def publish(record: Combo, expected: str) -> None:
    if not record.current:
        raise ValueError("obsolete combination")
    key = md.digest(record.model_dump())
    base, records = fetch(expected)
    for _ in range(3):
        if key in records:
            return
        revision = commit(base, repository.encode([*records.values(), record]), record)
        if destination() != expected:
            raise ValueError("origin changed")
        try:
            git(
                "push",
                "--no-follow-tags",
                "--recurse-submodules=no",
                "origin",
                f"{revision}:{MAIN}",
            )
        except subprocess.SubprocessError:
            # A lost response is indistinguishable from a concurrent writer
            # until main has been read back. Never force a reference update.
            pass
        head, records = fetch(expected)
        if key in records:
            return
        if head == base:
            break
        base = head
    raise ValueError("version not confirmed on main")

"""Publish a single reviewed data file on top of remote main, never a developer branch."""

import os
import subprocess
import tempfile
from pathlib import Path

from db import ROOT
from harness_versions import metadata as md

from . import repository
from .execution import Combo

CHECKOUT = ROOT.parents[1]
MANIFEST = repository.PATH.relative_to(CHECKOUT).as_posix()
MAIN = "refs/heads/main"
TRACKING = "refs/remotes/origin/main"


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


def destination() -> str:
    """A checkout can opt in to exactly one matching fetch and push destination."""
    if not (CHECKOUT / ".git").exists():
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
    message = (
        f"chore(harness): 收录 {record.harness_id} {record.cli_version} 的验收组合"
    )
    revision = git("commit-tree", tree, "-p", base, "-m", message).decode().strip()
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

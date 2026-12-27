"""Private transport between Curio and its trusted, independent workers."""

import asyncio
import os
import shutil
import sys
from pathlib import Path

from ..contract import LocalReview
from .ipc import begin_exercise, cleanup_exercise, exercise_clean, peer

__all__ = [
    "begin_exercise",
    "cleanup_exercise",
    "connect",
    "exercise_clean",
    "local_review",
    "serve",
    "spawn",
]


LOCAL_KEYS = Path.home() / ".local/state/curio/harness-review/public.json"


def local_socket():
    return Path("/run/user") / str(os.getuid()) / "curio-review/control.sock"


def local_review() -> LocalReview | None:
    import httpx

    endpoint = local_socket()
    directory = endpoint.parent
    if (
        LOCAL_KEYS.is_file()
        and directory.is_dir()
        and not directory.is_symlink()
        and directory.stat().st_uid == os.getuid()
        and not directory.stat().st_mode & 0o077
        and endpoint.is_socket()
        and not endpoint.is_symlink()
    ):
        return LocalReview(
            LOCAL_KEYS,
            lambda: httpx.AsyncHTTPTransport(uds=str(endpoint), trust_env=False),
        )
    return None


def environment(home: Path):
    node = shutil.which("node")
    paths = [str(Path(node).parent)] if node else []
    return {
        "PATH": os.pathsep.join([*paths, "/usr/bin", "/bin"]),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
    }


async def spawn(entry, args, cwd, home, *, extra=None, persistent=False):
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-IB",
        str(entry),
        *args,
        cwd=cwd,
        env=environment(home) | (extra or {}),
        stdin=asyncio.subprocess.PIPE if persistent else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=persistent,
    )


def endpoint(address):
    if sys.platform == "darwin":
        return f"/tmp/{address}/control"
    return "\0" + address


async def connect(address):
    return await asyncio.open_unix_connection(endpoint(address))


async def serve(address, receive):
    async def connected(reader, writer):
        try:
            if peer(writer)[0] == os.getppid():
                await receive(reader, writer)
        finally:
            writer.close()

    # EOF also arrives if Curio is killed without running its shutdown hooks.
    lifetime = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(lifetime), sys.stdin.buffer
    )
    name = endpoint(address)
    # On macOS the random private parent keeps the socket short and
    # accessible only to this account. Reject an existing directory.

    if sys.platform == "darwin":
        import re

        if not re.fullmatch("curio-[0-9a-f]{48}", address):
            raise ValueError("invalid worker address")
        directory = Path(name).parent
        directory.mkdir(mode=0o700)
    try:
        async with await asyncio.start_unix_server(connected, name):
            print("ready", flush=True)
            await lifetime.read(1)
    finally:
        if sys.platform == "darwin":
            Path(name).unlink(missing_ok=True)
            Path(name).parent.rmdir()

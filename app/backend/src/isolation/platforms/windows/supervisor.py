"""Private worker IPC. A socket is duplicated to a specific child over stdin."""

from __future__ import annotations

import asyncio
import base64
import os
import socket
import sys
from contextlib import suppress
from pathlib import Path

from sandbox import windows_host

from . import host

_children: dict[str, asyncio.subprocess.Process] = {}
_watchers = set()


def local_review():
    # The Linux-only local review daemon must never receive a Windows submission.
    return None


async def spawn(entry, args, cwd, home, *, extra=None, persistent=False):
    env = windows_host.host_env()
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        env[key] = str(home)
    env["PATH"] = os.pathsep.join([str(host.node().parent), str(windows_host.system())])
    # On Windows the venv redirector starts another process. Socket.share()
    # and the parent check both need the PID of the actual interpreter.
    env["__PYVENV_LAUNCHER__"] = sys.executable
    interpreter = getattr(sys, "_base_executable", sys.executable)
    command = [interpreter, "-IB", "-X", "utf8", str(entry), *args]
    job = host.Job()
    child = None
    try:
        child = await asyncio.create_subprocess_exec(
            *command,
            env=env | (extra or {}),
            cwd=cwd,
            stdin=-1 if persistent else -3,
            stdout=-1,
            stderr=-3,
            creationflags=0x08000000,
        )
        job.attach(child.pid)
    except BaseException:
        job.close()
        if child and child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()
        raise
    if persistent:
        _children[args[-1]] = child

    async def watch():
        try:
            await child.wait()
        finally:
            if persistent and _children.get(args[-1]) is child:
                _children.pop(args[-1], None)
            job.close()

    task = asyncio.create_task(watch())
    _watchers.add(task)
    task.add_done_callback(_watchers.discard)
    return child


async def connect(address) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    if sys.platform != "win32":
        raise OSError("Windows sockets required")
    child = _children.get(address)
    if not child or child.returncode is not None or not child.stdin:
        raise OSError("worker unavailable")
    local, remote = socket.socketpair()
    try:
        with remote:
            child.stdin.write(base64.b64encode(remote.share(child.pid)) + b"\n")
            await child.stdin.drain()
            # Keep the source socket live until the target has imported it.
            if (
                not child.stdout
                or await asyncio.wait_for(child.stdout.readline(), 5) != b"connected\n"
            ):
                raise OSError("worker channel failed")
        return await asyncio.open_connection(sock=local)
    except BaseException:
        local.close()
        raise


async def serve(address, receive):
    if sys.platform != "win32":
        raise OSError("Windows sockets required")
    live = set()

    async def handle(sock):
        reader, writer = await asyncio.open_connection(sock=sock)
        sys.stdout.buffer.write(b"connected\n")
        sys.stdout.buffer.flush()
        try:
            await receive(reader, writer)
        finally:
            writer.close()

    sys.stdout.buffer.write(b"ready\n")
    sys.stdout.buffer.flush()
    try:
        while data := await asyncio.to_thread(sys.stdin.buffer.readline, 4096):
            sock = socket.fromshare(base64.b64decode(data.rstrip(), validate=True))
            task = asyncio.create_task(handle(sock))
            live.add(task)
            task.add_done_callback(live.discard)
    finally:
        for task in live:
            task.cancel()
        await asyncio.gather(*live, return_exceptions=True)


def begin_exercise(folder: Path, parent: int):
    if (
        os.getppid() != parent
        or folder != Path.cwd()
        or not folder.name.startswith("run-")
    ):
        raise ValueError("invalid worker")
    host.exercise(folder)


def exercise_clean():
    return host.clean()


async def cleanup_exercise(folder):
    await asyncio.to_thread(host.sweep, folder)
    if not host.clean(folder):
        raise OSError("worker resources still live")

"""Lifecycle for native CLI, document reader and transient tool processes."""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path
from weakref import WeakSet

from db import finish_io

_WINDOWS = os.name == "nt"
_jobs = {}
_terminated: WeakSet[asyncio.subprocess.Process] = WeakSet()


def environment(home: Path) -> dict[str, str]:
    """Do not implicitly select a different account via inherited environment."""
    tmp = home / "tmp"
    tmp.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TEMP": str(tmp),
        "TMPDIR": str(tmp),
        "TMP": str(tmp),
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
    }
    if _WINDOWS:
        for name in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"):
            if name in os.environ:
                env[name] = os.environ[name]
        env["PATH"] = os.pathsep.join(
            [
                str(Path(sys.executable).parent),
                str(Path(os.environ["SYSTEMROOT"]) / "System32"),
            ]
        )
        env["APPDATA"] = env["LOCALAPPDATA"] = str(home)
    for key, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
        ("XDG_RUNTIME_DIR", ".runtime"),
    ):
        directory = home / suffix
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        env[key] = str(directory)
    return env


async def spawn(command, *, env, cwd, limited=False, merge=False):
    extra = {}
    job = None
    if _WINDOWS:
        from ..windows.host import Job

        job = Job()
        command = [
            getattr(sys, "_base_executable", sys.executable),
            "-ISB",
            str(Path(__file__).parents[1] / "windows/launch.py"),
            *command,
        ]
        extra["creationflags"] = 0x08000000
    else:
        extra.update(start_new_session=True, umask=0o077)
        command = [
            sys.executable,
            "-ISB",
            str(Path(__file__).with_name("limits.py")),
            str(os.getpid()),
            "bounded" if limited else "cli",
            *command,
        ]

    child = None

    async def start():
        nonlocal child
        child = await asyncio.create_subprocess_exec(
            *command,
            env=env,
            cwd=cwd,
            stdin=-1,
            stdout=-1,
            stderr=asyncio.subprocess.STDOUT if merge else asyncio.subprocess.DEVNULL,
            limit=8 * 1024**2,
            **extra,
        )
        if job:
            job.attach(child.pid)
            _jobs[child] = job
            assert child.stdin is not None
            child.stdin.write(b"1")
            await child.stdin.drain()
        return child

    try:
        return await finish_io(asyncio.create_task(start()))
    except BaseException:
        if child:
            if job and child not in _jobs:
                job.close()
                with suppress(ProcessLookupError):
                    child.kill()
            await finish_io(asyncio.create_task(reap(child)))
        elif job:
            job.close()
        raise


def kill(child):
    if _WINDOWS:
        if job := _jobs.pop(child, None):
            job.close()
    elif sys.platform == "darwin":
        # close, cancellation and reap can converge on the same child. Darwin
        # can return EPERM for a second SIGKILL while the group is exiting.
        if child not in _terminated:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            _terminated.add(child)
    else:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)


async def reap(child):
    kill(child)
    if child.stdin:
        child.stdin.close()
    if child.stdout:
        with suppress(OSError, RuntimeError, TimeoutError):
            async with asyncio.timeout(3):
                while await child.stdout.read(65536):
                    pass
    await child.wait()
    if child.stdin:
        with suppress(ConnectionError):
            await child.stdin.wait_closed()

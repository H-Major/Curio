"""Only the deployment selects its native backend. Never borrow a managed session."""

import asyncio
import json
import os
import sys
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from db import Fault, require


class Terminal(Protocol):
    """Deliver bytes before wait returns, including any trailing buffered output."""

    async def send(self, data: bytes, cols: int | None, rows: int | None) -> None: ...
    async def wait(self) -> int: ...
    async def stop(self) -> None: ...


class Backend(Protocol):
    def identity(self) -> int | str: ...
    def delegated_account(self) -> int | str | None: ...
    async def grant_access(self, root, account, *, writable=True) -> None: ...
    async def share_profile(self, root, env, account) -> str: ...
    async def spawn(
        self, *, directory=None, command=None, env=None, profile=None
    ) -> asyncio.subprocess.Process: ...
    async def terminate(self, proc: asyncio.subprocess.Process) -> None: ...
    async def terminal(
        self, directory, command, cols, rows, output: Callable[[bytes], None]
    ) -> Terminal: ...
    def attachments(
        self, broker, token, check
    ) -> AbstractAsyncContextManager[dict]: ...
    def background(
        self, root, handle, delegated
    ) -> AbstractAsyncContextManager[dict]: ...


# Windows development has its own release decision (WIN-19 and WIN-20).
WINDOWS_RELEASED = True
MACOS_RELEASED = True


def backend() -> Backend:
    if sys.platform == "linux" or (sys.platform == "darwin" and MACOS_RELEASED):
        from isolation.platforms.linux.host import machine

        from . import linux

        if machine():
            return linux
    if sys.platform == "win32" and WINDOWS_RELEASED:
        from isolation.platforms.windows.host import machine

        from . import windows

        if machine():
            return windows
    raise Fault("DEVELOPMENT_PLATFORM", 503)


class Personal:
    """Ordinary answers run as the server user, never as a project delegate."""

    def __init__(self):
        from isolation import platforms

        # AC-47 authorization of ordinary questions is independent of WIN-19/20.
        platforms.required()
        self.platform: Backend
        if sys.platform == "win32":
            from . import windows

            self.platform = windows
        elif sys.platform in ("linux", "darwin"):
            from . import linux

            self.platform = linux
        else:
            raise Fault("HARNESS_UNAVAILABLE", 503)

    async def spawn(self, *, directory, command, env, profile=None):
        require(not profile, "DEVELOPMENT_ACCOUNT", 503)
        if sys.platform == "win32":
            from . import windows

            return await windows.spawn(
                directory=directory, command=command, env=env, personal=True
            )
        from isolation.platforms.native import processes

        from . import worker

        # Same parent-death supervisor as the other native calls. The worker
        # rechecks the identity after chdir and before starting the CLI.
        return await processes.spawn(
            [
                sys.executable,
                "-I",
                worker.__file__,
                json.dumps((directory, command, False, None)),
            ],
            env=env,
            cwd=directory["path"],
        )

    async def terminate(self, proc):
        if sys.platform == "win32":
            return await self.platform.terminate(proc)
        from isolation.platforms.native import processes

        await processes.reap(proc)


def environment():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("CURIO_")
        and k not in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV")
    }


async def share_profile(root, env, account):
    return await backend().share_profile(root, env, account)


async def grant_access(root, account, *, writable=True):
    await backend().grant_access(root, account, writable=writable)


async def spawn(*, directory=None, command=None, env=None, profile=None):
    return await backend().spawn(
        directory=directory, command=command, env=env, profile=profile
    )


async def terminate(proc):
    await backend().terminate(proc)


async def call(action, *, directory=None, **params):
    proc = await spawn()
    try:
        async with asyncio.timeout(60):
            raw, _ = await proc.communicate(
                json.dumps(dict(action=action, directory=directory, **params)).encode()
            )
        require(proc.returncode == 0, "DEVELOPMENT_ACCOUNT", 503)
        result = json.loads(raw)
        if error := result.get("error"):
            if error == "GIT_FAILED":
                return result
            raise Fault(error, 409)
        return result
    except (TimeoutError, ValueError):
        raise Fault("DEVELOPMENT_UNAVAILABLE", 503) from None
    finally:
        await terminate(proc)


async def delegated_import(*, directory=None, session_ids=()):
    """Use the installed Python environment under the worker's OS identity."""
    return await call(
        "native_import",
        directory=directory,
        interpreter=sys.executable,
        session_ids=list(session_ids),
    )

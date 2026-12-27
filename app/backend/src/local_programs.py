"""Native process lifetimes for standalone CLI diagnostics."""

import asyncio
import platform
import sys
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from db import remote_request, require

Platform = Literal["linux", "wsl2", "windows", "macos", "other"]


def host_platform() -> Platform:
    if sys.platform == "linux":
        return "wsl2" if "microsoft" in platform.release().lower() else "linux"
    if sys.platform == "win32":
        return "windows"
    return "macos" if sys.platform == "darwin" else "other"


def identity(path: Path | None):
    if path is None:
        return None
    try:
        info = path.stat()
        return (
            str(path),
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )
    except OSError:
        return (str(path),)


@dataclass(frozen=True)
class Plan:
    mode: Literal["direct"]
    generation: int


class Target:
    """Legacy local CLI selector. Account traffic uses the registered adapters."""

    def __init__(self, owner: "Programs", harness_id: str):
        self.owner = owner
        self.harness_id = harness_id
        self.binary: Path | None = None
        self.program_id = None
        self.generation = 0
        self.processes: dict[int, tuple[Plan, asyncio.subprocess.Process]] = {}
        self.on_change: Callable[[], None] = lambda: None
        self.recheck: Callable[[], Awaitable[None]] | None = None
        self.enabled: Callable[[], bool] = lambda: True

    @property
    def plan(self) -> Plan:
        return Plan("direct", self.generation)

    @property
    def changed(self):
        return self.program_id != identity(self.binary)

    def invalidate(self):
        self.generation += 1
        self.on_change()

    async def select(self, binary: Path):
        async with self.owner.lock:
            stamp = identity(binary)
            if (self.binary, self.program_id) != (binary, stamp):
                self.binary, self.program_id = binary, stamp
                self.invalidate()

    def authorize(self):
        require(not remote_request.get(), "PERMISSION_DENIED", 403)
        require(not self.changed, "PROGRAM_CHANGED", 409)
        return self.plan

    @contextmanager
    def active(self, plan: Plan):
        require(plan == self.authorize(), "PROGRAM_CHANGED", 409)
        yield


class Programs:
    def __init__(self, data: Path):
        self.platform = host_platform()
        self.lock = asyncio.Lock()
        self.targets: dict[str, Target] = {}

    def register(self, harness_id: str):
        return self.targets.setdefault(harness_id, Target(self, harness_id))


async def launch(command, env, cwd):
    from isolation.platforms.native.processes import spawn

    return await spawn(command, env=env, cwd=cwd)


async def stop(proc):
    from isolation.platforms.native.processes import reap

    if proc is not None:
        await reap(proc)

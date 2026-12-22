"""One transient user slice above every process scope in an answer tree."""

from __future__ import annotations

import asyncio
import itertools
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from uuid import uuid4

from db import finish_io

from .host import environment, installed, trusted_file

BUS = "/usr/bin/busctl"


slots = itertools.count()


@dataclass(frozen=True)
class Slice:
    name: str
    cpu_slot: int


def groups_available():
    return installed() and trusted_file(BUS)


async def _manager(*arguments):
    child = await asyncio.create_subprocess_exec(
        BUS,
        "--user",
        "--timeout=5s",
        "call",
        "org.freedesktop.systemd1",
        "/org/freedesktop/systemd1",
        "org.freedesktop.systemd1.Manager",
        *arguments,
        stdin=-3,
        stdout=-3,
        stderr=-3,
        env=environment(),
    )
    try:
        async with asyncio.timeout(7):
            return await child.wait() == 0
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()


@asynccontextmanager
async def group():
    """No child may run outside its parent's slice."""
    name = "curiorun" + uuid4().hex + ".slice"
    try:
        started = False
        with suppress(OSError, TimeoutError):
            started = await finish_io(
                asyncio.create_task(
                    _manager(
                        "StartTransientUnit",
                        "ssa(sv)a(sa(sv))",
                        name,
                        "fail",
                        "4",
                        "MemoryMax",
                        "t",
                        str(2048 * 1024**2),
                        "MemorySwapMax",
                        "t",
                        "0",
                        "TasksMax",
                        "t",
                        "192",
                        "CPUQuotaPerSecUSec",
                        "t",
                        "200000",
                        "0",
                    )
                )
            )
        yield Slice(name, next(slots)) if started else None
    finally:
        with suppress(OSError, TimeoutError):
            await finish_io(
                asyncio.create_task(_manager("StopUnit", "ss", name, "replace"))
            )

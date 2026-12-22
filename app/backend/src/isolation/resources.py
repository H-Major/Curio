"""One transient user slice above every process scope in an answer tree."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from db import finish_io
from harness_plugins import activity as clock

from . import process

BUS = "/usr/bin/busctl"


def available():
    return process.installed() and process.trusted_file(BUS)


def environment():
    return {
        "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
    }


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
async def group(enabled):
    """Refuse optional operations if the shared parent limits cannot be established."""
    activity = clock.current()
    if not enabled or activity is None or not available():
        yield False
        return
    resources = activity.resources
    if resources.slice_name:
        yield True
        return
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
        if started:
            resources.slice_name = name
            resources.cpu_slot = next(process.slots)
        yield started
    finally:
        resources.slice_name = None
        with suppress(OSError, TimeoutError):
            await finish_io(
                asyncio.create_task(_manager("StopUnit", "ss", name, "replace"))
            )

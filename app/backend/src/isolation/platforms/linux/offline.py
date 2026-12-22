"""Credential-free code execution. This image never has a management socket."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from db import finish_io, require

from ..contract import Image
from . import ipc
from .host import PYTHON, environment, kill, trusted_file
from .launch import command
from .resources import groups_available
from .session import reap

UNAVAILABLE = "TOOL_EXECUTION_UNAVAILABLE"


def languages():
    if not groups_available() or not hasattr(os, "memfd_create"):
        return []
    return ["python", "shell"] if trusted_file("/usr/bin/dash") else ["python"]


def image(language):
    require(language in languages(), UNAVAILABLE, 503)
    plan = Image([PYTHON])
    if language == "shell":
        plan.mounts["/bin/sh"] = Path("/usr/bin/dash")
        for name in (
            "cat",
            "printf",
            "sort",
            "head",
            "tail",
            "wc",
            "tr",
            "cut",
            "uniq",
        ):
            path = Path("/usr/bin") / name
            if trusted_file(path) and not path.is_symlink():
                plan.mounts["/bin/" + name] = path
    return plan


async def stop(child):
    kill(child)
    await reap(child)


@asynccontextmanager
async def compute(language, inputs, group, check):
    plan = image(language)
    child: asyncio.subprocess.Process | None = None
    try:
        # Data is copied into a read-only anonymous file by bwrap. Nothing
        # from the model becomes a host path, process argument or log entry.
        with os.fdopen(os.memfd_create("input"), "w+b") as source:
            source.write(inputs)
            source.seek(0)
            unit = ipc.scope_name()
            cmd = command(
                plan, {}, unit, False, group, compute=(language, source.fileno())
            )

            async def spawn():
                check()
                return await asyncio.create_subprocess_exec(
                    *cmd,
                    start_new_session=True,
                    pass_fds=(source.fileno(),),
                    env=environment(),
                    cwd="/",
                    stdin=-1,
                    stdout=-1,
                    stderr=-2,
                )

            starting = asyncio.create_task(spawn())
            try:
                child = await finish_io(starting)
            except asyncio.CancelledError:
                if (
                    starting.done()
                    and not starting.cancelled()
                    and not starting.exception()
                ):
                    child = starting.result()
                raise
        assert (
            child is not None and child.stdout is not None and child.stdin is not None
        )
        require(
            await child.stdout.readline() == b"curio-compute-ready\n",
            UNAVAILABLE,
            503,
        )
        yield child
    finally:
        if child:
            await finish_io(asyncio.create_task(stop(child)))

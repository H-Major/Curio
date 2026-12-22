"""Credential-free code execution. This image never has a management socket."""

from __future__ import annotations

import asyncio
import os
import signal
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from db import Fault, finish_io, require
from harness_plugins import activity as clock
from personal_credentials.safe import encode

from . import process, resources

LIMIT = 64 * 1024
UNAVAILABLE = "TOOL_EXECUTION_UNAVAILABLE"


def languages():
    if not resources.available() or not hasattr(os, "memfd_create"):
        return []
    return ["python", "shell"] if process.trusted_file("/usr/bin/dash") else ["python"]


def image(language):
    require(language in languages(), UNAVAILABLE, 503)
    plan = process.Image([process.PYTHON])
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
            if process.trusted_file(path) and not path.is_symlink():
                plan.mounts["/bin/" + name] = path
    return plan


async def stop(child):
    if child.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
    await process.Process._reap(child)


async def execute(language, script, inputs, authorize):
    """Return bounded output only. Inputs contain already authorized parser results."""
    authorize()
    plan = image(language)
    raw = encode(inputs)
    if len(raw) > 2 * 1024**2:
        raise clock.resource_limit("compute_input")
    program = script.encode()
    require(
        program and len(program) <= 256 * 1024 and b"\0" not in program,
        UNAVAILABLE,
        422,
    )
    child: asyncio.subprocess.Process | None = None
    try:
        # Data is copied into a read-only anonymous file by bwrap. Nothing
        # from the model becomes a host path, process argument or log entry.
        with os.fdopen(os.memfd_create("input"), "w+b") as source:
            source.write(raw)
            source.seek(0)
            unit = "curio-" + uuid4().hex + ".scope"
            cmd = process.command(
                plan, {}, unit, False, compute=(language, source.fileno())
            )

            async def spawn():
                authorize()
                return await asyncio.create_subprocess_exec(
                    *cmd,
                    start_new_session=True,
                    pass_fds=(source.fileno(),),
                    env=resources.environment(),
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
        async with asyncio.timeout(clock.INITIALIZE):
            require(
                await child.stdout.readline() == b"curio-compute-ready\n",
                UNAVAILABLE,
                503,
            )
        authorize()
        clock.progress()
        child.stdin.write(program)
        child.stdin.close()
        output = bytearray()
        truncated = False
        while data := await child.stdout.read(16384):
            authorize()
            room = LIMIT - len(output)
            if room:
                output.extend(data[:room])
                clock.progress()
            if len(data) > room:
                truncated = True
        status = await child.wait()
        authorize()
        if status in (-9, -24, -25, 137, 152, 153):
            raise clock.resource_limit("compute_exit")
        return {
            "exit_code": status,
            "output": output.decode("utf-8", "replace"),
            "truncated": truncated,
        }
    except (OSError, ValueError, TimeoutError):
        raise Fault(UNAVAILABLE, 503) from None
    finally:
        if child:
            await finish_io(asyncio.create_task(stop(child)))

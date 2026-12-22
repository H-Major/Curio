"""Credential-free code execution. This image never has a management socket."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

from db import Fault, require
from harness_plugins import activity as clock
from personal_credentials.safe import encode

from . import platforms

LIMIT = 64 * 1024
UNAVAILABLE = "TOOL_EXECUTION_UNAVAILABLE"


def languages():
    platform = platforms.current()
    return platform.languages() if platform else []


async def execute(language, script, inputs, authorize):
    """Return bounded output only. Inputs contain already authorized parser results."""
    authorize()
    active = clock.current()
    if (
        not active
        or active.resources.execution_group is None
        or language not in languages()
    ):
        raise Fault(UNAVAILABLE, 503)
    platform = platforms.required()
    raw = encode(inputs)
    if len(raw) > 2 * 1024**2:
        raise clock.resource_limit("compute_input")
    program = script.encode()
    require(
        program and len(program) <= 256 * 1024 and b"\0" not in program,
        UNAVAILABLE,
        422,
    )
    try:
        async with AsyncExitStack() as stack:
            async with asyncio.timeout(clock.INITIALIZE):
                child = await stack.enter_async_context(
                    platform.compute(
                        language, raw, active.resources.execution_group, authorize
                    )
                )
            assert child.stdout and child.stdin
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
            if platform.limit_exit(status):
                raise clock.resource_limit("compute_exit")
            return {
                "exit_code": status,
                "output": output.decode("utf-8", "replace"),
                "truncated": truncated,
            }
    except (OSError, ValueError, TimeoutError):
        raise Fault(UNAVAILABLE, 503) from None

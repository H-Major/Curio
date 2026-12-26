"""Fresh credential-free command process per invocation."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

import answer_files
from db import finish_io, require

from .. import public_web
from ..contract import FAILURE, Image
from . import channel, host
from .session import Session


def languages():
    return ["python", "shell"] if host.installed() else []


@asynccontextmanager
async def compute(language, inputs, group, check):
    require(language in languages() and group is not None, FAILURE, 503)
    workspace = answer_files.current.get()
    async with AsyncExitStack() as stack:
        bindings = []
        plan = Image([language])
        if workspace and workspace.base and workspace.private:
            await workspace.stage_inputs()
            plan.work = workspace.work
            endpoint = await stack.enter_async_context(
                public_web.bridge(check, channel.listen)
            )
            bindings.append(channel.binding(endpoint))
        run = Session(check, lambda: run.kill(), lambda: None, target=host.new_target())
        run.computation = language, inputs
        try:
            yield await run.start(plan, bindings, group)
        finally:
            await finish_io(asyncio.create_task(run.close()))

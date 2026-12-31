"""Own per-answer background job authorization and outstanding requests."""

import asyncio
import json
from contextlib import asynccontextmanager

from db import Fault, finish_io, uid

from . import host


@asynccontextmanager
async def bridge(hub, trace, run_id, directory, root, check, delegated=None):
    active = set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        active.add(task)
        try:
            async with asyncio.timeout(10):
                args = json.loads(await reader.readline())
                check()
                if (
                    not isinstance(args, dict)
                    or not isinstance(args.get("command"), str)
                    or not args["command"].strip()
                ):
                    return
                job = await finish_io(
                    asyncio.create_task(
                        hub.start(
                            directory,
                            args["command"],
                            uid(),
                            run_id=run_id,
                            authorize=check,
                        )
                    )
                )
                check()
                if execution := getattr(trace, "execution", None):
                    from timeline.runtime import watch_job

                    await watch_job(execution, job)
                trace.add_background(args["command"])
                trace.write("\n后台运行 · " + args["command"] + "\n")
                writer.write(job.id.encode())
                await writer.drain()
        except (Fault, OSError, ValueError, TimeoutError):
            return
        finally:
            active.discard(task)
            writer.close()

    try:
        async with host.backend().background(root, handle, delegated) as config:
            yield config
    finally:
        for item in active:
            item.cancel()
        await asyncio.gather(*active, return_exceptions=True)

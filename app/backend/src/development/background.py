"""Optional stdio MCP tool for intentionally detached development commands."""

import asyncio
import json
import os
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

TOOL = {
    "name": "start_background",
    "description": "Start a persistent program in the current project ONLY when the user explicitly requests background execution. Output and stop controls remain in Curio after this answer.",
    "inputSchema": {
        "type": "object",
        "properties": {"command": {"type": "string", "minLength": 1}},
        "required": ["command"],
        "additionalProperties": False,
    },
}


def execute(msg):
    if msg["method"] == "initialize":
        return {
            "protocolVersion": msg["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "curio-jobs", "version": "1"},
        }
    if msg["method"] == "tools/list":
        return {"tools": [TOOL]}
    if msg["method"] == "tools/call" and msg["params"]["name"] == TOOL["name"]:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(os.environ["CURIO_TASK_SOCKET"])
            client.sendall(json.dumps(msg["params"]["arguments"]).encode() + b"\n")
            result = client.recv(256).decode()
        return {
            "content": [{"type": "text", "text": result or "Job unavailable"}],
            "isError": not result,
        }
    return {}


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if "id" in request:
            print(
                json.dumps(
                    {"jsonrpc": "2.0", "id": request["id"], "result": execute(request)}
                ),
                flush=True,
            )


@asynccontextmanager
async def bridge(hub, trace, run_id, directory, root, check):
    from db import Fault, finish_io, uid

    endpoint = str(Path(root) / "jobs.sock")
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
                trace.add_background(args["command"])
                trace.write("\n后台运行 · " + args["command"] + "\n")
                writer.write(job.id.encode())
                await writer.drain()
        except (Fault, OSError, ValueError, TimeoutError):
            return
        finally:
            active.discard(task)
            writer.close()

    server = await asyncio.start_unix_server(handle, endpoint)
    try:
        yield {
            "name": "curio-jobs",
            "command": sys.executable,
            "args": [__file__],
            "env": [{"name": "CURIO_TASK_SOCKET", "value": endpoint}],
        }
    finally:
        server.close()
        await server.wait_closed()
        for item in active:
            item.cancel()
        await asyncio.gather(*active, return_exceptions=True)

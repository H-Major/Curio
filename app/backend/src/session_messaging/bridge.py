"""Run-scoped transport shared by personal and project ACP sessions."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from db import Fault, require
from workspaces.tasks import STORAGE_FAILURE

from . import store


async def invoke(ticket, name, args):
    jobs = ticket.jobs

    def call(d):
        ticket.check()
        run = jobs.runs.get(ticket.run)
        require(
            ticket.grant.role == "admin"
            and run
            and run["status"] == "running"
            and not run.get("finishing")
            and jobs.tickets.get(ticket.run) is ticket
            and isinstance(args, dict),
            "PERMISSION_DENIED",
            403,
        )
        branch = run["branch_id"]
        if name == "list_references" and not args:
            return [store.describe(t) for t in store.held(d, branch, jobs.network)]
        require(name == "send_message", store.INVALID)
        return store.send(d, branch, ticket.run, ticket.grant, args, jobs.network)

    if name == "list_references":
        return json.dumps(await jobs.db.read(call), ensure_ascii=False)
    async with jobs.mail.capacity():
        sent = await jobs.db.call(call)
    if sent is None:
        return "相同消息已受理，本次无需再发。"
    jobs.mail.wake()
    return "Curio 已受理，无需等待回执。"


async def tool_response(ticket, name, args):
    try:
        text = await invoke(ticket, name, args)
    except Fault as exc:
        text = {
            store.OFFLINE: "设备离线",
            store.INVALID: "引用或参数已失效",
            "STORAGE_LIMIT": "没有可用存储空间",
        }.get(exc.code, "本轮授权已失效")
    except (ValueError, TypeError, *STORAGE_FAILURE):
        text = "Curio 无法保存此次请求。"
    else:
        return {"isError": False, "content": [{"type": "text", "text": text}]}
    prefix = "查询失败：" if name == "list_references" else "发送失败："
    return {"isError": True, "content": [{"type": "text", "text": prefix + text}]}


@asynccontextmanager
async def bridge(platform, root, ticket, delegated=None):
    active = set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        active.add(task)
        try:
            try:
                async with asyncio.timeout(5):
                    name, args = json.loads(await reader.readline())
            except (TimeoutError, ValueError, TypeError):
                response = {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": "发送失败：Curio 无法读取此次请求。"}
                    ],
                }
            else:
                response = await tool_response(ticket, name, args)
            writer.write(json.dumps(response).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()
            active.discard(task)

    try:
        async with platform.background(root, handle, delegated) as config:
            yield dict(
                config,
                name="curio-sessions",
                args=[*config["args"][:-1], str(Path(__file__).with_name("mcp.py"))],
            )
    finally:
        if active:
            await asyncio.gather(*active, return_exceptions=True)

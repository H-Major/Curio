"""Per-invocation MCP endpoint for detached computation and same-target children."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections import Counter
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace
from pathlib import Path

from db import Fault, finish_io, require
from harness_plugins import activity as clock
from personal_credentials.safe import decode, encode
from session_messaging.mcp import TOOLS as SESSION_TOOLS

from . import compute, platforms, process, resources
from .turn import Feedback

EXECUTE = "execute_code"
DELEGATE = "delegate_task"
TOOLS = (EXECUTE, DELEGATE)
MESSAGING = {tool["name"]: tool for tool in SESSION_TOOLS}
UNAVAILABLE = "TOOL_EXECUTION_UNAVAILABLE"
EXHAUSTED = "EXECUTION_RESOURCE_LIMIT"
DENIED = "PERMISSION_DENIED"


def definitions(turn):
    if turn.private or not turn.target or turn.target.purpose != "answer":
        return {}
    schemas = {}
    if turn.messaging:
        schemas.update(MESSAGING)
    files = (
        {
            "attachments": {
                "type": "array",
                "items": {"type": "string"},
                "uniqueItems": True,
            }
        }
        if turn.token
        else {}
    )
    languages = compute.languages() if turn.target.execution else []
    if languages:
        paths = process.target().paths
        inputs = paths.attachments / "<attachment_id>" / "<name>"
        schemas[EXECUTE] = {
            "name": EXECUTE,
            "annotations": {
                "readOnlyHint": False,
                "destructiveHint": True,
                "openWorldHint": True,
            },
            "description": (
                f"Run Python or shell in the task directory. When {paths.outputs} exists, use {paths.command_work or paths.work} for "
                f"scripts and intermediate files (saved with this answer), {inputs} "
                f"for read-only authorized copies and {paths.outputs} for finished files only. "
                f"When asked for files, save them directly in {paths.outputs} and link [download](outputs/name.ext). "
                f"Use {paths.install} for missing dependencies and retry tool failures when safe. "
                "Public HTTP(S) via proxy. Do not send private files or secrets to other services. "
                f"Optional authorized attachment IDs give read-only parser results in {paths.inputs}. "
                f"Exit code and bounded stdout/stderr return. Without {paths.outputs}, files are temporary."
            ),
            "inputSchema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "runtime": {"type": "string", "enum": languages},
                    "code": {"type": "string"},
                    **files,
                },
                "required": ["runtime", "code"],
            },
        }
    if turn.target.delegation:
        schemas[DELEGATE] = {
            "name": DELEGATE,
            # The child may spend model quota but cannot commit or mutate user data.
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "openWorldHint": True,
            },
            "description": (
                "Delegate a self-contained task to a fresh session of this same agent and model. "
                "It receives only this task and optional authorized attachment IDs."
            ),
            "inputSchema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"task": {"type": "string"}, **files},
                "required": ["task"],
            },
        }
    return schemas


def result(text, *, error=False):
    return {"isError": error, "content": [{"type": "text", "text": text}]}


def names(turn, prefix):
    operations = getattr(turn, "operations", None)
    return {prefix + name for name in operations.tools} if operations else set()


def digest(name, args):
    if isinstance(args, str):
        args = decode(args.encode())
    require(isinstance(args, dict), DENIED, 403)
    return hashlib.sha256(
        json.dumps(
            [name, args], sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).digest()


class Channel:
    """Only the mounted stdio bridge has this short-lived capability."""

    def __init__(self, ctx, turn, dispatch, tools):
        from answer_files import current

        self.workspace = current.get() if EXECUTE in tools else None
        self.ctx = ctx
        self.turn = turn
        self.dispatch = dispatch
        self.tools = tools
        self.token = secrets.token_urlsafe(32)
        self.used = set()
        self.receipts = Counter()
        self.bound = {}
        self.work = set()
        self.closed = False
        self.serial = asyncio.Lock()
        self.path: Path | None = None

    def check(self):
        self.ctx.authorize()
        require(not self.closed and self.turn.operations is self, DENIED, 403)

    def confirm(self, calls):
        """Bind each newly delivered result to one native call ID and its exact arguments."""
        self.check()
        fresh = {}
        for cid, name, args in calls:
            require(
                isinstance(cid, str) and cid and len(cid) <= 512 and name in self.tools,
                DENIED,
                403,
            )
            key = digest(name, args)
            require(self.bound.get(cid, key) == key and cid not in fresh, DENIED, 403)
            if cid not in self.bound:
                fresh[cid] = key
        cost = Counter(fresh.values())
        require(cost <= self.receipts, DENIED, 403)
        clock.reserve(sum(160 + len(cid.encode()) for cid in fresh))
        self.receipts -= cost
        self.bound.update(fresh)

    def server(self, plan):
        self.check()
        plan.operations = self.path
        command, *args = process.target().paths.operations
        return {
            "name": "runtime",
            "command": command,
            "args": args,
            "env": [{"name": "CURIO_OPERATION_TOKEN", "value": self.token}],
        }

    def receive(self, reader, writer):
        # Bound outstanding socket buffers independently from model calls.
        if self.closed or len(self.work) >= 6:
            writer.close()
            return
        task = asyncio.create_task(self.handle(reader, writer))
        self.work.add(task)
        task.add_done_callback(self.work.discard)

    async def handle(self, reader, writer):
        try:
            async with asyncio.timeout(10):
                req = decode(await reader.readline())
            self.check()
            require(
                isinstance(req, dict)
                and isinstance(req.get("token"), str)
                and secrets.compare_digest(req["token"].encode(), self.token.encode()),
                DENIED,
                403,
            )
            receipt = None
            if req.get("method") == "tools/list":
                response = {"tools": list(self.tools.values())}
            else:
                try:
                    require(req.get("method") == "tools/call", DENIED, 403)

                    def accept(name, args):
                        nonlocal receipt
                        receipt = digest(name, args)

                    response = await self.call(
                        req["id"], req["name"], req.get("arguments"), accept
                    )
                except Fault as exc:
                    response = result(
                        exc.code
                        if exc.code
                        in {
                            DENIED,
                            EXHAUSTED,
                            "RUN_IDLE_TIMEOUT",
                            "NETWORK_TIMEOUT",
                            "HARNESS_INIT_TIMEOUT",
                            "MODEL_REFUSED",
                        }
                        else UNAVAILABLE,
                        error=True,
                    )
                except Exception:  # noqa: BLE001 - redact all protocol and OS errors from tools
                    response = result(UNAVAILABLE, error=True)
            self.check()
            writer.write(encode(response) + b"\n")
            async with asyncio.timeout(10):
                await writer.drain()
            if receipt:
                self.receipts[receipt] += 1
                clock.progress()
        except Exception:  # noqa: BLE001 - reject malformed IPC without logging its sensitive payload
            return
        finally:
            writer.close()

    async def call(self, identifier, name, args, accept=None):
        self.check()
        current = clock.current()
        require(
            current
            and current.code == "RUN_IDLE_TIMEOUT"
            and current.resources.execution_group is not None,
            DENIED,
            403,
        )
        require(
            type(identifier) in (int, str)
            and 0 < len(str(identifier)) <= 512
            and identifier not in self.used,
            DENIED,
            403,
        )
        require(
            isinstance(name, str) and name in self.tools and isinstance(args, dict),
            DENIED,
            403,
        )
        shape = self.tools[name]["inputSchema"]
        require(
            set(shape.get("required", ())) <= args.keys() <= shape["properties"].keys(),
            DENIED,
            403,
        )
        ids = args.get("attachments", [])
        require(
            isinstance(ids, list)
            and all(isinstance(i, str) and 0 < len(i) <= 64 for i in ids)
            and len(set(ids)) == len(ids),
            DENIED,
            403,
        )
        turn = self.turn
        require(not ids or turn.broker and turn.token and turn.target.read, DENIED, 403)
        clock.reserve(320 + len(str(identifier).encode()))
        self.used.add(identifier)
        if accept:
            accept(name, args)
        # Siblings borrow the waiting parent's one fair slot sequentially.
        # A nested child gets its own channel, never a recursive pool wait.
        async with self.serial:
            self.check()
            async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT", dependent=True):
                if turn.messaging and name in MESSAGING:
                    response = await turn.messaging(name, args)
                    self.check()
                    return response
                with (
                    turn.broker.subset(turn.token, ids)
                    if ids
                    else nullcontext(None) as token
                ):
                    if name == EXECUTE:
                        require(
                            isinstance(args["code"], str)
                            and args["runtime"] in compute.languages(),
                            DENIED,
                            403,
                        )
                        inputs = {}
                        size = 0
                        for aid in ids:
                            self.check()
                            data = await turn.broker.invoke(
                                token, {"attachment_id": aid}
                            )
                            self.check()
                            require(data.get("ok") is True, UNAVAILABLE, 503)
                            size += len(encode(data))
                            if size > 2 * 1024**2:
                                raise clock.resource_limit("compute_input")
                            inputs[aid] = data
                            clock.progress()
                        answer = await compute.execute(
                            args["runtime"], args["code"], inputs, self.check
                        )
                        return result(encode(answer).decode())
                    require(
                        name == DELEGATE
                        and isinstance(args["task"], str)
                        and args["task"].strip(),
                        DENIED,
                        403,
                    )
                    return await self.delegate(args["task"], ids, token)

    async def delegate(self, prompt, ids, token):
        self.check()
        output = bytearray()
        truncated = False

        def delta(value):
            nonlocal truncated
            self.check()
            raw = value.encode()
            room = compute.LIMIT - len(output)
            output.extend(raw[:room])
            truncated |= len(raw) > room

        def correct(value):
            nonlocal truncated
            output.clear()
            truncated = False
            delta(value)

        if ids:
            prompt += "\n\nAuthorized attachment IDs: " + encode(ids).decode()
        child = replace(
            self.turn,
            prompt=prompt,
            images=None,
            delta=delta,
            replace=correct,
            usage=lambda *_: None,
            token=token,
            reader=self.turn.reader if token else None,
            broker=self.turn.broker if token else None,
            operations=None,
            messaging=None,
            native=None,
            results={},
            feedback=Feedback(),
        )
        # A delegated prompt receives only its authorized subset. In particular
        # never pass the parent directory or let the child publish a reply.
        from answer_files import current as workspace

        reset = workspace.set(None)
        try:
            await self.dispatch(child, self.check)
        finally:
            workspace.reset(reset)
        self.check()
        return result(
            output.decode(errors="replace") + ("\n[truncated]" if truncated else "")
        )

    async def close(self):
        self.closed = True
        tasks = tuple(self.work)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.token = ""
        self.turn.operations = None


@asynccontextmanager
async def attach(ctx, turn, dispatch):
    tools = definitions(turn)
    async with resources.group(bool(tools)) as ready:
        if not ready:
            yield
            return
        channel = Channel(ctx, turn, dispatch, tools)
        async with platforms.required().operations(channel.receive) as endpoint:
            if endpoint is None:
                yield
                return
            channel.path = endpoint
            turn.operations = channel
            if (
                channel.workspace
                and channel.workspace.base
                and isinstance(turn.prompt, str)
            ):
                paths = process.target().paths
                inputs = paths.attachments / "<附件ID>" / "<文件名>"
                turn.prompt += (
                    "\n\n【本轮工作环境】按需使用 runtime 的 execute_code（Python 或 Shell）。"
                    f"工作目录 {paths.command_work or paths.work} 随回答保存。授权输入位于 {inputs}，只读。"
                    f"缺库可在此环境运行 {paths.install}，按需从公网获取依赖。"
                    f"只把要交付的成品放在 {paths.outputs} 顶层，用 [下载](outputs/文件名) 引用。"
                    "先检查结果，工具失败时尝试安全的解决办法。"
                )
            try:
                yield
            finally:
                await finish_io(asyncio.create_task(channel.close()))

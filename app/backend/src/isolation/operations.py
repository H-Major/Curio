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

from . import compute, ipc, process, resources
from .turn import Feedback

EXECUTE = "execute_code"
DELEGATE = "delegate_task"
TOOLS = (EXECUTE, DELEGATE)
UNAVAILABLE = "TOOL_EXECUTION_UNAVAILABLE"
EXHAUSTED = "EXECUTION_RESOURCE_LIMIT"
DENIED = "PERMISSION_DENIED"


def definitions(turn):
    if turn.private or not turn.target or turn.target.purpose != "answer":
        return {}
    schemas = {}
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
        schemas[EXECUTE] = {
            "name": EXECUTE,
            # This endpoint can only read immutable inputs. Its scratch tree
            # cannot modify the caller or any external resource.
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "openWorldHint": False,
            },
            "description": (
                "Run a script in a new offline sandbox. Python standard library or minimal shell. "
                "Optional authorized attachment IDs give read-only parser results in /inputs.json. "
                "Only exit code and bounded stdout/stderr return. Files are temporary."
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
        return {
            "name": "runtime",
            "command": process.PYTHON,
            "args": ["-ISB", "/opt/operations.py"],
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
            and current.resources.slice_name,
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
            set(shape["required"]) <= args.keys() <= shape["properties"].keys(),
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
            results={},
            feedback=Feedback(),
        )
        await self.dispatch(child, self.check)
        self.check()
        return result(
            output.decode(errors="replace") + ("\n[truncated]" if truncated else "")
        )

    async def close(self, server):
        self.closed = True
        server.close()
        tasks = tuple(self.work)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await server.wait_closed()
        self.token = ""
        self.turn.operations = None


@asynccontextmanager
async def attach(ctx, turn, dispatch):
    tools = definitions(turn)
    async with resources.group(bool(tools)) as ready:
        if not ready:
            yield
            return
        with ipc.handshake() as root:
            channel = Channel(ctx, turn, dispatch, tools)
            channel.path = root / "operations"
            try:
                server = await asyncio.start_unix_server(
                    channel.receive, str(channel.path), backlog=6, limit=512 * 1024
                )
            except OSError:
                yield
                return
            turn.operations = channel
            try:
                yield
            finally:
                await finish_io(asyncio.create_task(channel.close(server)))

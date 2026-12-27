"""Private ACP extension for the foreground prompt. Never starts an idle turn."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import Context, ContextVar, copy_context

from db import require, uid

from .client import NS, Client, Unsupported

METHOD = "_" + NS + "steer"
current: ContextVar[Window | None] = ContextVar("foreground_prompt", default=None)


class Window:
    def __init__(
        self, ticket, provider, token, workspace, budget, image_count, image_bytes
    ):
        self.ticket = ticket
        self.jobs = ticket.jobs
        self.run = ticket.run
        self.provider = provider
        self.reader_token = token
        self.workspace = workspace
        self.budget = budget
        self.image_count = image_count
        self.image_bytes = image_bytes
        self.client = Client(self.exchange, ticket.check)
        self.client.session = uid()
        self.sender: Callable[[str, list], Awaitable[str]] | None = None
        self.ready = lambda: False
        self.context: Context | None = None
        self.pending = None
        self.observed = asyncio.Event()
        self.ended = asyncio.Event()
        self.sent = False
        self.enabled = True
        self.images = False
        self.claim = None
        self.used = set()
        self.rejected = {}
        self.managed = False
        self.parallel = False
        self.received = False
        self.error = None
        self.offset: int | None = None

    def mark_offset(self, *, break_next: bool = False):
        row = self.jobs.runs.get(self.run)
        if not row:
            return
        self.offset = len(row["partial_text"])
        if break_next and row["partial_text"].strip():
            row["_guidance_break"] = True

    async def exchange(self, packet):
        params = packet["params"]
        if packet["method"] == "initialize":
            result = {
                "protocolVersion": 1,
                "agentCapabilities": {"_meta": {METHOD[1:]: {"version": 1}}},
            }
        elif packet["method"] == METHOD:
            op = params["operationId"]
            require(
                params["sessionId"] == self.client.session and op not in self.used,
                "QUEUE_CHANGED",
            )
            if (
                not self.sender
                or not self.ready()
                or not self.enabled
                or self.ended.is_set()
            ):
                raise Unsupported
            self.used.add(op)
            self.pending = params["prompt"]
            self.offset = None
            self.observed.clear()
            self.sent = True
            try:
                result = await self.sender(op, self.pending)
                if result == "not_sent" or self.observed.is_set():
                    self.pending = None
                if result == "uncertain":
                    self.enabled = False
                result = {"outcome": result}
            except BaseException:
                self.enabled = False
                raise
        else:
            raise Unsupported
        return {"jsonrpc": "2.0", "id": packet["id"], "result": result}

    def match(self, text, images=()):
        """Only an exact, unspent user increment can extend a managed transcript."""
        blocks = self.pending
        return bool(
            blocks
            and blocks[0]["text"] == text
            and list(images)
            == ["data:" + p["mimeType"] + ";base64," + p["data"] for p in blocks[1:]]
        )

    def consume(self):
        require(self.pending is not None, "PERMISSION_DENIED", 403)
        self.pending = None
        self.mark_offset(break_next=True)
        self.observed.set()

    def status(self):
        row = self.jobs.runs.get(self.run)
        if row and row["status"] == "running" and not row.get("finishing"):
            self.jobs.tick(row)
            self.jobs.status(row)

    async def wait_delivery(self):
        task = self.jobs.followups.deliveries.get(self.run)
        if task:
            await asyncio.shield(task)

    async def extension(self, call, sid, op, blocks):
        async with asyncio.timeout(15):
            reply = await call(
                "_session/steering",
                {
                    "sessionId": sid,
                    "prompt": blocks,
                    "_meta": {"steering": {"idleBehavior": "promptRequired"}},
                },
            )
        if reply.get("outcome") == "promptRequired":
            return "not_sent"
        if reply.get("outcome") != "injected":
            return "uncertain"
        if not self.managed:
            self.mark_offset(break_next=False)
            return "accepted"
        return await self.wait_observed()

    async def wait_observed(self):
        # OpenCode can park an accepted message as the loop exits. Wait for
        # the matching outbound input or the end of this exact prompt.
        waiters = [asyncio.create_task(e.wait()) for e in (self.observed, self.ended)]
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
            return "observed" if self.observed.is_set() else "uncertain"
        finally:
            for task in waiters:
                task.cancel()

    def dsh_result(self, update):
        if (
            self.claim
            and update.get("operationId") == self.claim[0]
            and not self.claim[1].done()
        ):
            outcome = update.get("outcome")
            if outcome in ("observed", "not_sent", "uncertain"):
                self.claim[1].set_result(outcome)

    async def dsh(self, notify, sid, op, blocks):
        result = asyncio.get_running_loop().create_future()
        self.claim = (op, result)
        try:
            await notify(
                "_cn.curio/steer",
                {"sessionId": sid, "operationId": op, "text": blocks[0]["text"]},
            )
            outcome = await result
            if outcome == "observed" and self.managed:
                return await self.wait_observed()
            if outcome == "observed":
                self.mark_offset(break_next=True)
            return outcome
        finally:
            self.claim = None


@asynccontextmanager
async def foreground(sender, ready=lambda: True, *, images=False):
    handle = current.get()
    if not handle or not sender or handle.sender is not None:
        yield
        return
    handle.sender = sender
    handle.ready = ready
    handle.images = images
    handle.context = copy_context()
    await handle.client.initialize()
    handle.jobs.followups.channels[handle.run] = handle
    handle.status()
    try:
        yield
    finally:
        handle.ended.set()
        if handle.claim:
            handle.dsh_result({"operationId": handle.claim[0], "outcome": "uncertain"})
        handle.jobs.followups.channels.pop(handle.run, None)
        handle.status()
        # agy yields the old prompt before finishing the second one. Its
        # reader, callbacks and permission channel belong to the logical turn.
        if (owner := asyncio.current_task()) and owner.cancelling():
            task = handle.jobs.followups.deliveries.get(handle.run)
            if task:
                task.cancel()
        await handle.wait_delivery()
        handle.sender = None
        if handle.error:
            raise handle.error


def supports(info):
    meta = (
        info.get("_meta")
        if isinstance(info, dict)
        else getattr(info, "field_meta", None)
    )
    option = meta.get("steering") if isinstance(meta, dict) else None
    return isinstance(option, dict) and option.get("supported") is True


def sdk_window(connection, sid, *, parallel=False):
    handle = current.get()

    async def call(method, args):
        return await connection._conn.send_request(method, args)

    async def send(op, blocks):
        assert handle is not None
        if parallel:
            from harness_plugins.protocol import finish_reason

            if not handle.managed:
                handle.mark_offset(break_next=True)
            response = await call(
                "session/prompt", {"sessionId": sid, "prompt": blocks}
            )
            finish_reason(response.get("stopReason"))
            if handle.managed:
                return "observed" if handle.observed.is_set() else "uncertain"
            return "accepted"
        return await handle.extension(call, sid, op, blocks)

    if handle:
        handle.parallel = parallel
    enabled = handle and (parallel or getattr(connection, "curio_steering", False))
    return foreground(
        send if enabled else None, images=getattr(connection, "curio_images", False)
    )

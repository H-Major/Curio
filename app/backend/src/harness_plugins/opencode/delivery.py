"""Correlate Code Mode and shell receipts with native background results."""

import asyncio
from pathlib import Path

import httpx

from acp_proxy.client import Unsupported
from db import Fault
from harness_plugins.delivery import Context, Delivery

from .api import read, session_api


class Jobs(Delivery):
    def __init__(self, launch):
        super().__init__()
        self.launch = launch
        self.received = {}

    def observe(self, update):
        if update.get("sessionUpdate") == "agent_message_chunk":
            key = update.get("messageId")
            block = update.get("content") or {}
            if key and block.get("type") == "text":
                self.received[key] = self.received.get(key, 0) + len(block["text"])
            return
        if (
            update.get("sessionUpdate") != "tool_call_update"
            or update.get("status") != "completed"
        ):
            return
        output = update.get("rawOutput")
        if not isinstance(output, dict):
            return
        meta = output.get("metadata")
        if not isinstance(meta, dict):
            return
        self.register(meta, update.get("name"))
        for call in meta.get("toolCalls") or ():
            if isinstance(call, dict):
                self.register(call.get("metadata"), call.get("tool"))

    def register(self, meta, tool):
        if not isinstance(meta, dict):
            return
        job = meta.get("jobID")
        if not job and meta.get("status") == "running":
            job = meta.get("shellID")
        if isinstance(job, str) and job:
            self.start(job)
            path = meta.get("path")
            if isinstance(path, str) and path:
                self.expected[Path(path)] = "image/" if tool == "generate_image" else ""

    def reconcile(self, rows):
        # Newest first. The initial idle predates the synthetic notification.
        # A later idle alone also isn't enough if stdout hasn't drained yet.
        if not rows or rows[0].get("type") != "idle":
            return
        outcome = rows[0].get("outcome")
        replied = False
        for row in rows[1:]:
            kind = row.get("type")
            if kind == "user":
                break
            if kind == "assistant":
                length = sum(
                    len(part["text"])
                    for part in row.get("content", ())
                    if part.get("type") == "text"
                )
                if self.received.get(row.get("id"), 0) < length:
                    return
                replied = True
            if kind != "synthetic":
                continue
            meta = row.get("metadata") or {}
            job = meta.get("jobID")
            if job not in self.pending:
                continue
            if outcome != "succeeded":
                raise Fault("UNCONFIRMED_COMPLETION", 503)
            if replied:
                self.finish(
                    job,
                    failed=meta.get("state") != "completed" or meta.get("exit", 0) != 0,
                )

    async def wait(self, context: Context):
        try:
            async with session_api(
                self.launch, context.directory, context.session, context.check
            ) as (api, path):
                delay = 0.25
                while self.pending:
                    context.check()
                    try:
                        async with api.stream("GET", path + "/message") as response:
                            response.raise_for_status()
                            rows = await read(response, 16 * 1024**2)
                    except (httpx.TimeoutException, httpx.ReadError):
                        # Retry only the read. The parent idle deadline stays active.
                        pass
                    else:
                        context.check()
                        self.reconcile(rows)
                    if self.pending:
                        await asyncio.sleep(delay)
                        delay = min(delay * 2, 2)
        except (
            Unsupported,
            httpx.HTTPError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            raise Fault("UNCONFIRMED_COMPLETION", 503) from exc

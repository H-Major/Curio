"""Codex App Server v2. One stdio channel and exactly one turn/start per lease."""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from pathlib import Path

from acp_proxy import steering
from acp_proxy.history import CannotResume, Reference, signature
from db import Fault, require
from harness_plugins import activity
from timeline.interactions import form
from timeline.runtime import before_prompt, current

UNKNOWN = "UNCONFIRMED_COMPLETION"


def inputs(blocks):
    return [
        {"type": "image", "url": "data:" + b["mimeType"] + ";base64," + b["data"]}
        if b.get("type") == "image"
        else {"type": "text", "text": b["text"], "text_elements": []}
        for b in blocks
    ]


def mcp(servers):
    result = {}
    for server in servers:
        name = server["name"]
        if "command" in server:
            result[name] = {
                "command": server["command"],
                "args": server.get("args", []),
                "env": {p["name"]: p["value"] for p in server.get("env", [])},
            }
        elif "url" in server:
            result[name] = {
                "url": server["url"],
                "http_headers": {
                    p["name"]: p["value"] for p in server.get("headers", [])
                },
            }
    return result


class AppServer:
    def __init__(self, launch, directory, check, trace, delta, usage, replace=None):
        self.launch, self.directory, self.check = launch, directory, check
        self.trace, self.delta, self.usage, self.replace = trace, delta, usage, replace
        self.model = launch.model
        self.used_tools = False
        self.thread = self.turn = None
        self.pending = {}
        self.requests = set()
        self.serial = 0
        self.messages = {}
        self.early = []
        self.tools = set()
        self.closed = set()
        self.execution = current.get()

    async def write(self, **packet):
        self.proc.stdin.write((json.dumps(packet, ensure_ascii=False) + "\n").encode())
        await self.proc.stdin.drain()

    async def call(self, method, **params):
        self.check()
        self.serial += 1
        key = self.serial
        self.pending[key] = future = asyncio.get_running_loop().create_future()
        try:
            await self.write(id=key, method=method, params=params)
            await asyncio.wait(
                (future, self.reader), return_when=asyncio.FIRST_COMPLETED
            )
            if not future.done():
                self.reader.result()
            reply = future.result()
            require("result" in reply, UNKNOWN, 503)
            return reply["result"]
        finally:
            self.pending.pop(key, None)

    async def receive(self):
        while line := await self.proc.stdout.readline():
            self.check()
            packet = json.loads(line)
            key = packet.get("id")
            method = packet.get("method")
            if not method:
                future = self.pending.get(key)
                if future and not future.done():
                    future.set_result(packet)
                continue
            params = packet.get("params") or {}
            if key is not None:
                task = asyncio.create_task(self.respond(key, method, params))
                self.requests.add(task)
                task.add_done_callback(self.replied)
            elif self.thread and params.get("threadId") == self.thread:
                if not self.turn:
                    require(len(self.early) < 2048, UNKNOWN, 503)
                    self.early.append((method, params))
                else:
                    self.notify(method, params)
        raise Fault("DEVELOPMENT_EXITED", 503)

    def replied(self, task):
        self.requests.discard(task)
        if not task.cancelled() and task.exception() and not self.completed.done():
            self.completed.set_exception(Fault("DEVELOPMENT_INTERACTION", 503))

    async def respond(self, key, method, params):
        if (
            not self.thread
            or params.get("threadId") != self.thread
            or (self.turn and params.get("turnId") not in (None, self.turn))
        ):
            return await self.write(
                id=key, error={"code": -32602, "message": "Unknown turn"}
            )
        if method in (
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
        ):
            allowed = params.get("availableDecisions")
            result = {
                "decision": "accept"
                if allowed is None or "accept" in allowed
                else "decline"
            }
        elif method == "item/tool/requestUserInput":
            fields = []
            for question in params["questions"]:
                choices = [
                    {"id": o["label"], "label": o["label"]}
                    for o in question.get("options") or ()
                ]
                fields.append(
                    {
                        "id": question["id"],
                        "label": question["question"],
                        "kind": "single" if choices else "text",
                        "required": True,
                        "choices": choices,
                    }
                )
            values = await self.trace.ask("需要补充信息", [], fields=fields)
            result = {
                "answers": {k: {"answers": [v]} for k, v in (values or {}).items()}
            }
        elif method == "mcpServer/elicitation/request":
            value = await form(self.trace, params)
            result = (
                {"action": "accept", "content": value}
                if value
                else {"action": "cancel"}
            )
        elif method == "item/permissions/requestApproval":
            result = {"permissions": params["permissions"], "scope": "turn"}
        else:
            return await self.write(
                id=key, error={"code": -32601, "message": "Unsupported request"}
            )
        self.check()
        await self.write(id=key, result=result)

    def message(self, key, value, *, full=False):
        old = self.messages.get(key, "")
        text = value if full else old + value
        if text == old:
            return
        first = key not in self.messages
        self.messages[key] = text
        if self.execution:
            self.execution.message(key)
        if text.startswith(old) and key == next(reversed(self.messages)):
            self.delta(
                ("\n\n" if first and len(self.messages) > 1 else "") + text[len(old) :]
            )
        else:
            require(self.replace, UNKNOWN, 503)
            assert self.replace
            self.replace("\n\n".join(self.messages.values()))
        activity.progress("message")

    def item(self, item, done):
        key = item["id"]
        kind = item["type"]
        if key in self.closed:
            return
        if done:
            self.closed.add(key)
        if kind == "agentMessage":
            if done:
                self.message(key, item.get("text", ""), full=True)
            return
        if kind in (
            "reasoning",
            "userMessage",
            "hookPrompt",
            "functionCallOutput",
            "plan",
        ):
            return
        self.used_tools = True
        if done:
            self.tools.discard(key)
        else:
            self.tools.add(key)
        state = "completed" if done else "in_progress"
        if (
            item.get("status") in ("failed", "declined", "cancelled")
            or item.get("success") is False
        ):
            state = "failed"
        update = {
            "sessionUpdate": "tool_call_update" if done else "tool_call",
            "toolCallId": key,
            "name": kind,
            "title": kind,
            "kind": "other",
            "status": state,
            "content": [],
        }
        if kind == "commandExecution":
            update.update(
                name="exec_command",
                title="运行命令",
                kind="execute",
                rawInput={"command": item.get("command")},
            )
            if item.get("aggregatedOutput"):
                update["content"].append(
                    {"type": "text", "text": item["aggregatedOutput"]}
                )
            if type(item.get("exitCode")) is int:
                update["_meta"] = {"terminal_exit": {"exit_code": item["exitCode"]}}
        elif kind == "fileChange":
            changes = item.get("changes") or []
            update.update(
                title="修改文件",
                kind="edit",
                locations=[{"path": c["path"]} for c in changes],
            )
            update["content"] = [
                {"type": "text", "text": c.get("diff", "")} for c in changes
            ]
        elif kind in ("imageView", "imageGeneration"):
            path = item.get("path") or item.get("savedPath")
            update.update(
                title="读取图片" if kind == "imageView" else "生成图片",
                kind="read" if kind == "imageView" else "other",
                name="image_generation" if kind == "imageGeneration" else kind,
            )
            if path and done:
                update["content"].append({"type": "image", "path": path})
        elif kind == "webSearch":
            update.update(title=item.get("query") or "搜索", kind="search")
        elif kind == "mcpToolCall":
            update.update(
                title=item.get("tool") or kind,
                rawInput={"server": item.get("server"), "tool": item.get("tool")},
            )
            update["content"] = (item.get("result") or {}).get("content", [])
        elif kind in ("subAgentActivity", "collabAgentToolCall") and self.execution:
            self.execution.job(
                key,
                "子任务",
                role="required",
                kind="agent",
                state=state if done else "running",
            )
            return
        self.trace.observe_update(update)

    def notify(self, method, p):
        if method == "turn/completed":
            if p["turn"]["id"] == self.turn and not self.completed.done():
                self.completed.set_result(p["turn"])
            return
        if p.get("turnId") != self.turn:
            return
        if (
            self.completed.done()
            and method == "item/completed"
            and p["item"]["id"] in self.tools
        ):
            self.item(p["item"], True)
        if self.completed.done():
            return
        if method == "item/agentMessage/delta" and p["itemId"] not in self.closed:
            self.message(p["itemId"], p["delta"])
        elif method in ("item/started", "item/completed"):
            self.item(p["item"], method == "item/completed")
        elif (
            method == "item/commandExecution/outputDelta"
            and p["itemId"] not in self.closed
        ):
            self.trace.observe_update(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": p["itemId"],
                    "_meta": {"terminal_output_delta": {"data": p["delta"]}},
                }
            )
        elif method == "turn/plan/updated":
            self.trace.observe_update(
                {
                    "sessionUpdate": "plan",
                    "entries": [
                        {
                            "content": t["step"],
                            "status": "in_progress"
                            if t["status"] == "inProgress"
                            else t["status"],
                        }
                        for t in p["plan"]
                    ],
                }
            )
        elif method == "thread/tokenUsage/updated":
            usage = p.get("tokenUsage", {})
            if size := usage.get("modelContextWindow"):
                self.usage(usage.get("last", {}).get("totalTokens", 0), size)

    async def check_items(self):
        if not self.tools:
            return
        if self.execution:
            self.execution.move("settling")
        # thread/read is scoped to this exact thread and turn. A missing
        # item is never evidence of exit code 0 or authority to kill a PID.
        start = asyncio.get_running_loop().time()
        for when in (0, 1, 3, 7):
            if not self.tools:
                break
            await asyncio.sleep(
                max(0, start + when - asyncio.get_running_loop().time())
            )
            try:
                async with asyncio.timeout(3):
                    state = await self.call(
                        "thread/read", threadId=self.thread, includeTurns=True
                    )
            except (TimeoutError, Fault):
                self.check()
                continue
            for turn in state["thread"].get("turns", ()):
                if turn["id"] == self.turn:
                    for item in turn.get("items", ()):
                        if item["id"] in self.tools and item.get("status") in (
                            "completed",
                            "failed",
                            "declined",
                        ):
                            self.item(item, True)

    async def send(self, prompt, effort, servers, *, images=None, attempt=None):
        self.completed = asyncio.get_running_loop().create_future()
        self.proc = await self.launch.host.spawn(
            directory=self.directory, command=self.launch.command, env=self.launch.env
        )
        self.reader = asyncio.create_task(self.receive())
        try:
            async with asyncio.timeout(activity.INITIALIZE):
                await self.call(
                    "initialize", clientInfo={"name": "curio", "version": "1.0"}
                )
                await self.write(method="initialized")
                cfg = json.loads(self.launch.env["CODEX_CONFIG"])
                cfg["mcp_servers"] = mcp(servers)
                cwd = self.directory["path"]
                identity = signature(
                    [
                        "app-server",
                        self.launch.program.fingerprint,
                        self.directory["identity"],
                        cfg["model_provider"],
                        self.launch.approval_mode,
                    ]
                )
                options = {
                    "model": self.model,
                    "modelProvider": cfg["model_provider"],
                    "cwd": cwd,
                    "sandbox": "danger-full-access",
                    "approvalPolicy": "never",
                    "config": cfg,
                }
                source = attempt.source if attempt else None
                if source and attempt:
                    if source.identity != identity or not attempt.state:
                        raise CannotResume
                    session = await self.call(
                        "thread/fork",
                        threadId=source.session,
                        lastTurnId=attempt.state,
                        **options,
                    )
                else:
                    session = await self.call(
                        "thread/start",
                        ephemeral=not self.launch.persistent_thread,
                        **options,
                    )
                require(
                    session["model"] == self.model
                    and session["modelProvider"] == cfg["model_provider"]
                    and Path(session["cwd"]).resolve() == Path(cwd).resolve(),
                    "MODEL_UNAVAILABLE",
                    503,
                )
                require(
                    session["approvalPolicy"] == "never"
                    and session["sandbox"]["type"] == "dangerFullAccess",
                    "PERMISSION_DENIED",
                    403,
                )
                self.thread = session["thread"]["id"]
                if self.launch.check_connection:
                    await asyncio.to_thread(self.launch.check_connection)
                self.trace.set_model(session["model"])
            await before_prompt()
            activity.generating()
            blocks = [{"type": "text", "text": prompt}] + [
                {"type": "image", "mimeType": i["mime_type"], "data": i["data"]}
                for i in images or []
            ]
            if attempt:
                attempt.delivered = True
            args = {"threadId": self.thread, "input": inputs(blocks)}
            if effort and effort != "default":
                args["effort"] = effort
            started = await self.call("turn/start", **args)
            self.turn = started["turn"]["id"]
            for method, p in self.early:
                self.notify(method, p)
            self.early.clear()

            async def steer(op, blocks):
                window = steering.current.get()
                if window:
                    window.mark_offset(break_next=True)
                state = await self.call(
                    "turn/steer",
                    threadId=self.thread,
                    expectedTurnId=self.turn,
                    input=inputs(blocks),
                )
                return "accepted" if state.get("turnId") == self.turn else "uncertain"

            async with steering.foreground(
                steer, lambda: not self.completed.done(), images=True
            ):
                await asyncio.wait(
                    (self.completed, self.reader), return_when=asyncio.FIRST_COMPLETED
                )
                if not self.completed.done():
                    self.reader.result()
                result = self.completed.result()
            require(result["status"] != "interrupted", "HARNESS_CANCELLED", 503)
            require(
                result["status"] == "completed" and not result.get("error"),
                UNKNOWN,
                503,
            )
            for item in result.get("items", ()):
                if item.get("type") == "agentMessage" or item.get("status") in (
                    "completed",
                    "failed",
                    "declined",
                ):
                    self.item(item, True)
            await self.check_items()
            if (
                attempt
                and self.launch.persistent_thread
                and not self.used_tools
                and not images
            ):
                attempt.completed = Reference(
                    self.thread,
                    signature(self.messages),
                    len(self.messages),
                    identity,
                    attempt.auth,
                )
                attempt.state = self.turn
        finally:
            if self.turn and not self.completed.done():
                with suppress(Exception):
                    async with asyncio.timeout(2):
                        await self.write(
                            id="stop",
                            method="turn/interrupt",
                            params={"threadId": self.thread, "turnId": self.turn},
                        )
            tasks = [self.reader, *self.requests]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.launch.host.terminate(self.proc)

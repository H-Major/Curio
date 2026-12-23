"""ACP over one private stdio pair per turn. No shared user or project daemon."""

import asyncio
import base64
import json
from contextlib import suppress

from db import Fault, require
from harness_plugins import activity
from harness_plugins.protocol import finish_reason

from . import host


def items(options):
    for option in options or ():
        if isinstance(option, dict):
            if "options" in option:
                yield from items(option["options"])
            else:
                yield option


def block_text(block):
    if not isinstance(block, dict):
        return ""
    if block.get("type") == "diff":
        return "\n".join(
            [
                str(block.get("path", "")),
                *["- " + line for line in (block.get("oldText") or "").splitlines()],
                *["+ " + line for line in (block.get("newText") or "").splitlines()],
            ]
        )
    return block.get("text") or block_text(block.get("content"))


class Conversation:
    def __init__(self, launch, directory, check, trace, delta, usage):
        self.launch = launch
        self.directory = directory
        self.check = check
        self.trace = trace
        self.seen_tools = set()
        self.delta = delta
        self.usage = usage
        self.sid = None
        self.seq = 0
        self.responses = {}
        self.replies = set()
        self.finished = False
        self.answered = False
        self.model = None
        self.active = set()
        self.tools = {}
        self.waiting = None

    async def write(self, **packet):
        assert self.proc.stdin
        self.proc.stdin.write(
            (
                json.dumps({"jsonrpc": "2.0", **packet}, ensure_ascii=False) + "\n"
            ).encode()
        )
        await self.proc.stdin.drain()

    async def answer(self, key, method, data):
        if data.get("sessionId") != self.sid or not self.sid:
            return await self.write(
                id=key, error={"code": -32602, "message": "Unknown session"}
            )
        if method == "session/request_permission":
            call = data.get("toolCall", {})
            title = call.get("title") or call.get("name") or "Harness 请求授权"
            if detail := call.get("rawInput"):
                title += "\n" + json.dumps(detail, ensure_ascii=False, indent=2)
            options = [
                {"id": o["optionId"], "label": o.get("name", o["optionId"])}
                for o in data.get("options", [])
                if o.get("optionId")
            ]
            require(options, "DEVELOPMENT_INTERACTION", 503)
            selection = await self.trace.ask(title, options)
            result = {"outcome": {"outcome": "selected", "optionId": selection}}
        elif method in ("session/request_input", "session/request_user_input"):
            value = await self.trace.ask(
                data.get("prompt") or data.get("question") or "输入", [], text=True
            )
            result = {"text": value}
        else:
            return await self.write(
                id=key, error={"code": -32601, "message": "Method not supported"}
            )
        self.check()
        await self.write(id=key, result=result)

    def update(self, change):
        kind = change.get("sessionUpdate")
        if kind == "agent_message_chunk":
            message = block_text(change.get("content"))
            if message:
                self.delta(message)
                self.answered |= bool(message.strip())
        elif kind in ("tool_call", "tool_call_update"):
            cid = change.get("toolCallId")
            status = change.get("status")
            tool = change.get("kind") or self.tools.get(cid)
            self.tools[cid] = tool
            title = change.get("title", "")
            summary = " · ".join(str(v) for v in (title, status) if v)
            if summary and (cid, summary) not in self.seen_tools:
                self.seen_tools.add((cid, summary))
                self.trace.write("\n" + summary + "\n")
            for block in change.get("content") or ():
                if text := block_text(block):
                    self.trace.write(text + "\n")
            if status in ("completed", "failed", "cancelled"):
                self.active.discard(cid)
            elif tool == "execute" and status == "in_progress":
                self.active.add(cid)
            if self.active and not self.waiting:
                self.waiting = activity.waiting()
                self.waiting.__enter__()
            elif not self.active:
                self.resume()
        elif kind == "usage_update":
            used, size = change.get("used"), change.get("size")
            if type(used) is int and type(size) is int and size > 0:
                self.usage(used, size)
        elif kind == "config_option_update":
            self.show_model(change)

    def resume(self):
        if self.waiting:
            self.waiting.__exit__(None, None, None)
            self.waiting = None

    def show_model(self, data):
        for o in data.get("configOptions", []):
            if o.get("id") == "model" and o.get("currentValue"):
                self.model = str(o["currentValue"])
                self.trace.write("模型 · " + self.model + "\n")

    async def receive(self):
        assert self.proc.stdout
        while line := await self.proc.stdout.readline():
            packet = json.loads(line)
            self.check()
            key, method = packet.get("id"), packet.get("method")
            if not method:
                result = self.responses.get(key)
                if result and not result.done():
                    if "error" in packet:
                        error = packet["error"]
                        code = (
                            "LOGIN_REQUIRED"
                            if error.get("code") == -32000
                            else "DEVELOPMENT_PROTOCOL"
                        )
                        result.set_exception(Fault(code, 503))
                    else:
                        result.set_result(packet["result"])
            elif key is not None:
                task = asyncio.create_task(
                    self.answer(key, method, packet.get("params", {}))
                )
                self.replies.add(task)
                task.add_done_callback(self.replied)
            elif method == "session/update":
                data = packet["params"]
                if data.get("sessionId") == self.sid and self.sid:
                    self.update(data["update"])
                    activity.progress()
        raise Fault("DEVELOPMENT_EXITED", 503)

    def replied(self, task):
        self.replies.discard(task)
        if not task.cancelled() and task.exception():
            for future in self.responses.values():
                if not future.done():
                    future.set_exception(Fault("DEVELOPMENT_INTERACTION", 503))

    async def call(self, method, **params):
        self.check()
        self.seq += 1
        key = self.seq
        self.responses[key] = result = asyncio.get_running_loop().create_future()
        try:
            await self.write(id=key, method=method, params=params)
            await asyncio.wait(
                [result, self.reader], return_when=asyncio.FIRST_COMPLETED
            )
            if not result.done():
                self.reader.result()
            return result.result()
        finally:
            self.responses.pop(key, None)

    async def select(self, state, effort):
        for name, value in (("model", self.launch.model), ("effort", effort)):
            if value is None:
                continue
            names = (
                ("model",)
                if name == "model"
                else ("effort", "reasoning_effort", "thought_level", "reasoning-effort")
            )
            option = next(
                (o for o in state.get("configOptions", []) if o["id"] in names), None
            )
            if not option and name == "model" and state.get("models"):
                await self.call("session/set_model", sessionId=self.sid, modelId=value)
                self.trace.write("模型 · " + value + "\n")
                continue
            error = "MODEL_UNAVAILABLE" if name == "model" else "UNSUPPORTED_EFFORT"
            if not option and name == "effort" and value == "default":
                continue
            if not option:
                raise Fault(error, 422)
            allowed = [o.get("value") for o in items(option.get("options"))]
            if value == "default" and "" in allowed and "default" not in allowed:
                value = ""
            if option.get("currentValue") != value:
                state = await self.call(
                    "session/set_config_option",
                    sessionId=self.sid,
                    configId=option["id"],
                    value=value,
                )
                require(
                    any(
                        o["id"] == option["id"] and o.get("currentValue") == value
                        for o in state.get("configOptions", [])
                    ),
                    error,
                    503,
                )
        self.show_model(state)

    async def prompt_blocks(self, prompt, images, initialized):
        blocks = [{"type": "text", "text": prompt}]
        caps = initialized.get("agentCapabilities", {}).get("promptCapabilities", {})
        for index, image in enumerate(images or []):
            if caps.get("image"):
                blocks.append(
                    {
                        "type": "image",
                        "mimeType": image["mime_type"],
                        "data": image["data"],
                    }
                )
            else:
                # A text-only ACP client can still use the agent's native image tools.
                suffix = {"image/png": "png", "image/webp": "webp"}.get(
                    image["mime_type"], "jpg"
                )
                path = await asyncio.to_thread(
                    self.launch.write,
                    f"images/{index}.{suffix}",
                    base64.b64decode(image["data"]),
                )
                blocks.append(
                    {
                        "type": "text",
                        "text": f"图片附件 {image['attachment_id']} 的本轮临时文件为 {path}",
                    }
                )
        if images and not caps.get("image") and self.launch.delegated:
            await host.grant_access(self.launch.root / "images", self.launch.delegated)
        return blocks

    async def send(self, prompt, effort, servers, *, images=None):
        profile = None
        if self.launch.delegated:
            profile = await host.share_profile(
                self.launch.root, self.launch.env, self.launch.delegated
            )
            self.check()
        self.proc = await host.spawn(
            directory=self.directory,
            command=self.launch.command,
            env=None if profile else self.launch.env,
            profile=profile,
        )
        self.reader = asyncio.create_task(self.receive())
        try:
            async with asyncio.timeout(activity.INITIALIZE):
                result = await self.call(
                    "initialize", protocolVersion=1, clientCapabilities={}
                )
                require(result.get("protocolVersion") == 1, "DEVELOPMENT_PROTOCOL", 503)
                if self.launch.auth:
                    await self.call("authenticate", methodId=self.launch.auth)
                session = await self.call(
                    "session/new", cwd=self.directory["path"], mcpServers=servers
                )
                self.sid = session["sessionId"]
                await self.select(session, effort)
            result = await self.call(
                "session/prompt",
                sessionId=self.sid,
                prompt=await self.prompt_blocks(prompt, images, result),
            )
            finish_reason(result.get("stopReason"))
            self.finished = True
            require(self.answered, "EMPTY_RESPONSE", 503)
        except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
            raise Fault("DEVELOPMENT_PROTOCOL", 503) from exc
        finally:
            self.resume()
            if (
                not self.finished
                and self.sid
                and not self.reader.done()
                and self.proc.returncode is None
            ):
                with suppress(Exception):
                    async with asyncio.timeout(1):
                        await self.write(
                            method="session/cancel", params={"sessionId": self.sid}
                        )
            self.reader.cancel()
            tasks = [self.reader, *self.replies]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await host.terminate(self.proc)

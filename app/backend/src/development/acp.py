"""ACP over one private stdio pair per turn. No shared user or project daemon."""

import asyncio
import base64
import json
from contextlib import asynccontextmanager, suppress
from functools import partial

import answer_files
from acp_proxy.client import Unsupported
from acp_proxy.history import CannotResume, Transcript, signature
from acp_proxy.native import Native
from db import Fault, require
from harness_plugins import activity
from harness_plugins.delivery import Context
from harness_plugins.permissions import option_id
from harness_plugins.protocol import completed, finish_reason
from timeline import runtime as timeline
from timeline.reducer import current as current_execution

from . import host
from .trace import extract_command, strip_shell_wrapper


def items(options):
    for option in options if isinstance(options, list) else ():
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
    def __init__(self, launch, directory, check, trace, delta, usage, *, replace=None):
        self.launch = launch
        self.host = getattr(launch, "host", host)
        self.directory = directory
        self.check = check
        self.trace = trace
        self.execution = current_execution.get()
        if self.trace and hasattr(self.trace, "configure"):
            self.trace.configure(
                cwd=directory.get("path"),
                adapter=getattr(launch, "trace_adapter", None),
            )
        self.seen_tools = set()
        factory = getattr(launch, "stream_factory", None)
        self.stream = factory(delta, replace) if factory and delta and replace else None
        self.delta = delta
        self.usage = usage
        self.sid = None
        self.replaying = None
        self.record = Transcript()
        supplement = getattr(launch, "fork_before", None)
        internal = getattr(launch, "internal_fork", None)
        if not supplement and internal and internal.applies_to(launch.program):
            supplement = internal.call
        self.proxy = Native(
            self,
            check,
            directory.get("path"),
            supplement=partial(supplement, launch, directory) if supplement else None,
            prompt_error=getattr(launch, "prompt_error", None),
        )
        self.peer = self.proxy.client
        self.identity = None
        self.responses = {}
        self.replies = set()
        self.finished = False
        self.answered = False
        self.generating = False
        self.delivery = getattr(launch, "delivery", None)
        self.prompt_keys = set()
        self.steering = None
        self.last_message = None
        self.model = None

    async def write(self, **packet):
        assert self.proc.stdin
        self.proc.stdin.write(
            (
                json.dumps({"jsonrpc": "2.0", **packet}, ensure_ascii=False) + "\n"
            ).encode()
        )
        await self.proc.stdin.drain()

    async def answer(self, key, method, data):
        if not self.trace or data.get("sessionId") != self.sid or not self.sid:
            return await self.write(
                id=key, error={"code": -32602, "message": "Unknown session"}
            )
        if method == "session/request_permission":
            call = data.get("toolCall", {})
            raw_input = call.get("rawInput")
            command = extract_command(raw_input)
            title = call.get("title") or call.get("name") or "Harness 请求授权"
            detail = None
            if command:
                command = strip_shell_wrapper(command)
                if title == command and call.get("name"):
                    title = str(call["name"])
            if isinstance(raw_input, dict) and raw_input:
                rest = {
                    k: v
                    for k, v in raw_input.items()
                    if not (command and k in ("command", "CommandLine", "cmd"))
                }
                if rest:
                    detail = json.dumps(rest, ensure_ascii=False, indent=2)
            elif raw_input and not command:
                detail = json.dumps(raw_input, ensure_ascii=False, indent=2)
            raw = data.get("options", [])
            self.check()
            selection = None
            if self.launch.approval_mode == "auto" and not any(
                field in data or field in call
                for field in ("questions", "form", "schema")
            ):
                selection = option_id(raw, "allow_once")
            if not selection:
                options = [
                    {
                        "id": o["optionId"],
                        "label": (
                            "始终允许 · " if o.get("kind") == "allow_always" else ""
                        )
                        + (o.get("name") or o["optionId"]),
                        "kind": o.get("kind"),
                    }
                    for o in raw
                    if o.get("optionId")
                ]
                require(options, "DEVELOPMENT_INTERACTION", 503)
                warning = (
                    "选择始终允许后，Harness 可能记住该授权，今后不再询问。"
                    if any(o.get("kind") == "allow_always" for o in raw)
                    else None
                )
                selection = await self.trace.ask(
                    title,
                    options,
                    detail=detail,
                    command=command,
                    warning=warning,
                )
            result = {
                "outcome": (
                    {"outcome": "selected", "optionId": selection}
                    if selection
                    else {"outcome": "cancelled"}
                )
            }
        elif method in (
            "elicitation/create",
            "session/request_input",
            "session/request_user_input",
        ) and ("requestedSchema" in data or "schema" in data):
            from timeline.interactions import form

            value = await form(self.trace, data)
            result = (
                {"action": "accept", "content": value}
                if value
                else {"action": "cancel"}
            )
        elif method in ("session/request_input", "session/request_user_input"):
            value = await self.trace.ask(
                data.get("prompt") or data.get("question") or "输入", [], text=True
            )
            if value is None:
                return await self.write(
                    id=key, error={"code": -32800, "message": "Expired"}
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
        if kind == "cn.curio/preview":
            if self.stream:
                self.stream.event(change)
            return
        if kind == "cn.curio/steer":
            if self.steering:
                self.steering.dsh_result(change)
            return
        if self.delivery:
            change = self.delivery.normalize(change)
            self.delivery.observe(change)
            if (
                self.execution
                and self.delivery.after_prompt
                and not hasattr(self.delivery, "grace")
            ):
                self.execution.waiting(self.delivery.pending, self.delivery.failed)
        if kind == "agent_message_chunk":
            if self.execution:
                self.execution.message(change.get("messageId"))
                timeline.media.capture(self.execution, change)
            message = block_text(change.get("content"))
            if message:
                identifier = change.get("messageId")
                if (
                    self.answered
                    and (
                        identifier
                        and self.last_message
                        and identifier != self.last_message
                        or self.execution
                        and self.execution.text
                        and self.execution.segment is None
                    )
                    and not message.startswith("\n")
                ):
                    message = "\n\n" + message
                self.last_message = identifier
                if self.stream:
                    self.stream.committed += message
                    if self.stream.attempt is None:
                        self.stream.correct(self.stream.committed)
                else:
                    self.delta(message)
                activity.progress("text")
                self.answered |= bool(message.strip())
        elif kind in ("tool_call", "tool_call_update"):
            cid = change.get("toolCallId")
            if self.trace and hasattr(self.trace, "observe_update"):
                collector = getattr(self.trace, "collector", None)
                prior = collector.version if collector else None
                self.trace.observe_update(change)
                child = getattr(self.delivery, "child", None)
                if child and self.execution and (info := child(change)):
                    self.execution.child(*info)
                if collector and self.delivery and prior != collector.version:
                    self.delivery.progressed(cid)
            status = change.get("status")
            title = change.get("title", "")
            summary = " · ".join(str(v) for v in (title, status) if v)
            if self.trace and summary and (cid, summary) not in self.seen_tools:
                self.seen_tools.add((cid, summary))
                self.trace.write("\n" + summary + "\n")
            if self.trace:
                for block in change.get("content") or ():
                    if text := block_text(block):
                        self.trace.write(text + "\n")
        elif kind == "usage_update":
            used, size = change.get("used"), change.get("size")
            if type(used) is int and type(size) is int and size > 0:
                self.usage(used, size)
        elif kind == "config_option_update":
            self.show_model(change)
        elif self.trace and hasattr(self.trace, "observe_update"):
            self.trace.observe_update(change)

    def show_model(self, data):
        for o in data.get("configOptions", []):
            if o.get("id") == "model" and o.get("currentValue"):
                self.model = str(o["currentValue"])
                if self.trace and (
                    not hasattr(self.trace, "set_model")
                    or self.trace.set_model(self.model)
                ):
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
                    # The reader can drain multiple lines before send() resumes.
                    if key in self.prompt_keys:
                        self.prompt_keys.remove(key)
                    if not self.prompt_keys and self.generating:
                        self.generating = False
                        reply = packet.get("result")
                        if self.delivery and isinstance(reply, dict):
                            self.delivery.after_prompt = completed(
                                reply.get("stopReason")
                            )
                    result.set_result(packet)
            elif key is not None:
                if not self.generating:
                    await self.write(
                        id=key, error={"code": -32601, "message": "No active prompt"}
                    )
                    continue
                task = asyncio.create_task(
                    self.answer(key, method, packet.get("params", {}))
                )
                self.replies.add(task)
                task.add_done_callback(self.replied)
            elif method == "session/update":
                data = packet["params"]
                if self.replaying and data.get("sessionId") == self.replaying[0]:
                    self.replaying[1].observe(data["update"])
                elif (
                    self.accepting() and data.get("sessionId") == self.sid and self.sid
                ):
                    self.record.observe(data["update"])
                    self.update(data["update"])
                elif self.accepting() and self.execution:
                    self.execution.observe_child(
                        data.get("sessionId"), data.get("update", {})
                    )
        raise Fault("DEVELOPMENT_EXITED", 503)

    def replied(self, task):
        self.replies.discard(task)
        if not task.cancelled() and task.exception():
            for future in self.responses.values():
                if not future.done():
                    future.set_exception(Fault("DEVELOPMENT_INTERACTION", 503))

    async def call(self, method, **params):
        return await self.peer.call(method, **params)

    async def exchange(self, packet):
        key = packet["id"]
        if packet["method"] == "session/prompt":
            self.prompt_keys.add(key)
        self.responses[key] = result = asyncio.get_running_loop().create_future()
        try:
            await self.write(**packet)
            await asyncio.wait(
                [result, self.reader], return_when=asyncio.FIRST_COMPLETED
            )
            if not result.done():
                self.reader.result()
            return result.result()
        finally:
            self.prompt_keys.discard(key)
            self.responses.pop(key, None)

    def accepting(self):
        return self.generating or bool(
            self.delivery and self.delivery.after_prompt and self.delivery.pending
        )

    async def deliver(self):
        delivery = self.delivery
        if not delivery:
            return
        if delivery.pending:
            if self.execution:
                self.execution.move("settling")
                if not hasattr(delivery, "grace"):
                    self.execution.waiting(delivery.pending)
            if self.trace:
                if hasattr(self.trace, "add_notice"):
                    self.trace.add_notice(
                        "等待后台任务交付…",
                        code="DELIVERY_WAIT",
                        key="delivery",
                    )
                self.trace.write("\n等待后台任务交付…\n")
            assert self.sid
            context = Context(self.sid, self.directory, self.check)
            waiter = asyncio.create_task(delivery.wait(context))
            try:
                while not waiter.done() and not self.reader.done():
                    await asyncio.wait(
                        [waiter, self.reader],
                        timeout=delivery.remaining(),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                self.check()
                if not waiter.done():
                    self.reader.result()
                waiter.result()
                if self.execution:
                    self.execution.waiting(delivery.pending, delivery.failed)
                require(not delivery.pending, "UNCONFIRMED_COMPLETION", 503)
            finally:
                if self.trace and hasattr(self.trace, "clear_notice"):
                    self.trace.clear_notice("delivery")
                delivery.after_prompt = False
                waiter.cancel()
                await asyncio.gather(waiter, return_exceptions=True)
        delivery.verify(answer_files.current.get())

    async def select(self, state, effort):
        current_options = True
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
                result = await self.call(
                    "session/set_model", sessionId=self.sid, modelId=value
                )
                # Legacy replies can omit options for the newly selected model.
                current_options = isinstance(result.get("configOptions"), list)
                if current_options:
                    state = result
                self.model = str(value)
                if self.trace and (
                    not hasattr(self.trace, "set_model") or self.trace.set_model(value)
                ):
                    self.trace.write("模型 · " + value + "\n")
                continue
            error = "MODEL_UNAVAILABLE" if name == "model" else "UNSUPPORTED_EFFORT"
            if not option and name == "effort" and value == "default":
                continue
            if not option:
                raise Fault(error, 422)
            advertised = option.get("options")
            allowed = [o.get("value") for o in items(advertised)]
            if value == "default" and "" in allowed and "default" not in allowed:
                value = ""
            if option.get("currentValue") != value:
                if (
                    name == "effort"
                    and current_options
                    and isinstance(advertised, list)
                ):
                    require(value in allowed, error, 422)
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

    @asynccontextmanager
    async def connected(self):
        profile = None
        if self.launch.delegated:
            profile = await host.share_profile(
                self.launch.root, self.launch.env, self.launch.delegated
            )
            self.check()
        self.proc = await self.host.spawn(
            directory=self.directory,
            command=self.launch.command,
            env=None if profile else self.launch.env,
            profile=profile,
        )
        self.reader = asyncio.create_task(self.receive())
        try:
            async with asyncio.timeout(activity.INITIALIZE):
                result = await self.peer.initialize()
                if self.launch.auth:
                    await self.call("authenticate", methodId=self.launch.auth)
                checkpoint = getattr(self.launch, "checkpoint", None)
                self.identity = checkpoint.identity if checkpoint else signature(
                    [self.launch.identity(), result.get("agentInfo")]
                )
            try:
                yield result
            finally:
                if (
                    self.proxy.active
                    and not self.reader.done()
                    and (self.finished or not self.sid)
                ):
                    # Give the agent time to release the native writer lease.
                    # The process tree is still reaped on timeout or cancellation.
                    with suppress(TimeoutError, OSError):
                        async with asyncio.timeout(2):
                            for session in tuple(self.proxy.active):
                                await self.proxy.release(session)
                            if self.proc.stdin:
                                self.proc.stdin.close()
                            await self.proc.wait()
        except Fault as exc:
            if exc.code == "HARNESS_PROTOCOL":
                raise Fault("DEVELOPMENT_PROTOCOL", 503) from None
            raise
        except (OSError, ValueError, KeyError, TypeError, EOFError, Unsupported) as exc:
            raise Fault("DEVELOPMENT_PROTOCOL", 503) from exc
        finally:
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
            await self.host.terminate(self.proc)

    async def fork(self, ref, operation, effort):
        try:
            async with asyncio.timeout(activity.INITIALIZE), self.connected():
                if ref.identity != self.identity:
                    return None
                child = await self.proxy.fork(ref, operation)
                self.sid = child.session
                try:
                    await self.select(self.proxy.child_options, effort)
                except Fault as exc:
                    if exc.code not in ("MODEL_UNAVAILABLE", "UNSUPPORTED_EFFORT"):
                        raise
                    return None
                finally:
                    self.sid = None
                return child
        except Exception as exc:
            self.check()
            if self.proxy.created:
                # A lost creation reply must not be interpreted as a missing capability.
                raise Fault("DEVELOPMENT_PROTOCOL", 503) from exc
            if isinstance(exc, Fault) and exc.code in (
                "LOGIN_REQUIRED",
                "DIRECTORY_CHANGED",
            ):
                raise
            return None

    def live_window(self, info):
        from acp_proxy.steering import current, foreground, supports

        window = current.get()
        if not window:
            return foreground(None)
        self.steering = window
        parallel = getattr(self.launch, "steer_with_prompt", False)
        inbox = getattr(self.launch, "inbox_steering", False)
        if not (supports(info) or parallel or inbox):
            return foreground(None)
        window.parallel = parallel

        async def call(method, args):
            return await self.call(method, **args)

        async def notify(method, args):
            await self.write(method=method, params=args)

        async def steer(op, blocks):
            self.check()
            self.record.unsafe = True
            if inbox:
                return await window.dsh(notify, self.sid, op, blocks)
            if parallel:
                window.mark_offset(break_next=True)
                response = await self.call(
                    "session/prompt", sessionId=self.sid, prompt=blocks
                )
                finish_reason(response.get("stopReason"))
                return "accepted"
            outcome = await window.extension(call, self.sid, op, blocks)
            confirm = getattr(self.delivery, "confirm_guidance", None)
            if outcome == "accepted" and confirm:
                assert self.sid
                return await confirm(
                    Context(self.sid, self.directory, self.check),
                    blocks[0]["text"],
                    window.ended,
                )
            return outcome

        caps = info.get("agentCapabilities", {}).get("promptCapabilities", {})
        return foreground(
            steer,
            lambda: self.generating and not self.replies,
            images=not inbox and caps.get("image", False),
        )

    async def send(self, prompt, effort, servers, *, images=None, attempt=None):
        source = attempt.source if attempt else None
        async with self.connected() as result:
            async with asyncio.timeout(activity.INITIALIZE):
                if source:
                    try:
                        if source.identity != self.identity:
                            raise Unsupported
                        session = await self.proxy.restore(source, servers)
                        self.sid = source.session
                        await self.select(session, effort)
                    except (Unsupported, Fault, KeyError, ValueError, TypeError) as exc:
                        self.check()
                        if isinstance(exc, Fault) and exc.code not in (
                            "DEVELOPMENT_PROTOCOL",
                            "HARNESS_PROTOCOL",
                            "UNSUPPORTED_EFFORT",
                            "MODEL_UNAVAILABLE",
                        ):
                            raise
                        self.sid = None
                        raise CannotResume from None
                else:
                    session = await self.call(
                        "session/new", cwd=self.directory["path"], mcpServers=servers
                    )
                    self.sid = session["sessionId"]
                    await self.select(session, effort)
            blocks = await self.prompt_blocks(prompt, images, result)
            if self.launch.check_connection:
                await asyncio.to_thread(self.launch.check_connection)
            await timeline.before_prompt()
            self.record.live(source)
            self.record.chunk("user", prompt)
            if attempt:
                attempt.delivered = True
            activity.generating()
            self.generating = True
            try:
                async with self.live_window(result):
                    result = await self.call(
                        "session/prompt", sessionId=self.sid, prompt=blocks
                    )
            finally:
                self.generating = False
            finish_reason(result.get("stopReason"))
            await self.deliver()
            if self.stream:
                self.stream.finish()
            self.finished = True
            require(
                self.answered or answer_files.awaiting_files(), "EMPTY_RESPONSE", 503
            )
            if (
                attempt
                and self.peer.capabilities.get("loadSession") is True
                and not images
                and self.launch.persistent
                and self.identity
                and self.sid
                and len(self.sid) <= 4096
            ):
                self.record.save(self.sid, self.identity, attempt)

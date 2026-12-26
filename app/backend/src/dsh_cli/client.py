"""One serial ACP client per branch. Never forward raw provider exceptions."""

import asyncio
import json
import re
from contextlib import suppress

import answer_files
from db import Fault, require
from harness_plugins import activity as clock
from harness_plugins import agent, permissions
from harness_plugins.catalog import valid
from harness_plugins.protocol import finish_reason

from .profiles import AUTH, FAILURE, POLICY
from .runtime import CHECKLIST, READ, SEARCH


def classify(exc):
    if isinstance(exc, Fault):
        return exc.code
    if isinstance(exc, TimeoutError):
        return "DSH_TIMEOUT"
    return FAILURE


def error(value):
    msg = str(value).casefold()
    for pattern, code in [
        (r"401|403|missing_credential|invalid.?(api.?)?key|unauthorized", AUTH),
        (r"402|quota|insufficient", "DSH_QUOTA"),
        (r"429|rate.limit", "DSH_RATE_LIMIT"),
        (
            r"model.not.found|no.such.model|model.+not supported|model_unsupported",
            "MODEL_UNAVAILABLE",
        ),
    ]:
        if re.search(pattern, msg):
            return Fault(code, 503)
    return Fault(FAILURE, 503)


class Stream:
    def __init__(self, delta, replace):
        self.delta = delta
        self.replace = replace
        self.visible = ""
        self.committed = ""
        self.attempt = None
        self.start = ""
        self.index = -1
        self.seen = set()

    def event(self, p):
        kind = p["event"]
        key = p.get("id")
        if kind == "start" and key not in self.seen:
            self.seen.add(key)
            self.attempt = key
            self.start = self.visible
            self.index = -1
        elif key == self.attempt and self.attempt is not None:
            if kind == "delta" and p["index"] > self.index:
                self.index = p["index"]
                self.visible += p["text"]
                if p["text"]:
                    clock.progress()
                if self.replace:
                    self.delta(p["text"])
            elif kind == "end":
                if not p["committed"]:
                    self.correct(self.start)
                self.attempt = None

    def correct(self, text):
        if self.replace and text != self.visible:
            if text.startswith(self.visible):
                self.delta(text[len(self.visible) :])
            else:
                self.replace(text)
        self.visible = text

    def finish(self):
        require(
            self.committed.strip() or answer_files.awaiting_files(),
            "EMPTY_RESPONSE",
            503,
        )
        self.correct(self.committed)
        if not self.replace:
            self.delta(self.committed)


class Client:
    def __init__(self, runtime):
        self.runtime = runtime
        self.agent = getattr(
            getattr(getattr(runtime, "turn", None), "model", None), "agent", None
        )
        self.serial = 0
        self.sid = ""
        self.ready = False
        self.completed = set()
        self.options = {}
        self.events = []
        self.broken = False
        self.steering = None
        self.stream = None
        self.callbacks = None

    @property
    def alive(self):
        return not self.broken and self.runtime.valid()

    def send(self, **packet):
        self.runtime.proc.stdin.write(
            (
                json.dumps({"jsonrpc": "2.0", **packet}, ensure_ascii=False) + "\n"
            ).encode()
        )

    async def receive(self):
        line = await self.runtime.proc.stdout.readline()
        require(line, FAILURE, 503)
        packet = json.loads(line)
        if packet.get("method") == "_curio/event":
            p = packet["params"]
            require(p.get("nonce") == self.runtime.nonce, POLICY, 503)
            if p["event"] == "ready":
                self.ready = True
            elif p["event"] == "violation":
                raise Fault(POLICY, 503)
            elif self.runtime.login:
                self.events.append(p)
            elif self.stream:
                self.stream.event(p)
        elif packet.get("method") == "session/update":
            p = packet["params"]
            if self.callbacks and p.get("sessionId") == self.sid:
                if (
                    p["update"].get("sessionUpdate") == "cn.curio/steer"
                    and self.steering
                ):
                    self.steering.dsh_result(p["update"])
                else:
                    self.update(p["update"])
        elif "method" in packet and "id" in packet:
            if packet["method"] == "session/request_permission":
                await self.permission(packet)
            else:
                self.send(
                    id=packet["id"],
                    error={"code": -32601, "message": "Unsupported method"},
                )
        return packet

    async def call(self, method, **params):
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        while True:
            p = await self.receive()
            if p.get("id") == self.serial and "method" not in p:
                if "error" in p:
                    raise error(p["error"])
                return p["result"]

    def config(self, result):
        self.options = agent.options(result)
        if getattr(self.runtime, "native_program", None):
            self.agent = agent.confirm(
                self.agent,
                agent.identity(self.runtime.native_program, self.options, fixed=True),
            )
        require("model" in self.options, POLICY, 503)

    async def open(self):
        await self.runtime.start()
        clock.progress()
        init = await self.call("initialize", protocolVersion=1, clientCapabilities={})
        require(
            init.get("protocolVersion") == 1
            and init.get("agentInfo", {}).get("name") == "deepseek-harness-acp",
            POLICY,
            503,
        )
        if self.runtime.login:
            return
        clock.progress()
        created = await self.call(
            "session/new", cwd=self.runtime.cwd, mcpServers=self.runtime.mcp
        )
        self.sid = created["sessionId"]
        clock.progress()
        self.config(created)
        require(self.ready and self.sid, POLICY, 503)
        require(any(self.candidates()), POLICY, 503)

    def candidates(self):
        for group in self.options["model"].get("options", []):
            if not isinstance(group, dict):
                continue
            rows = group.get("options", [group])
            for opt in rows if isinstance(rows, list) else ():
                if not isinstance(opt, dict):
                    continue
                try:
                    value = json.loads(opt["value"])
                except (KeyError, ValueError, TypeError):
                    continue
                if (
                    isinstance(value, list)
                    and len(value) == 2
                    and value[0] == self.runtime.route.provider
                    and valid(value[1])
                ):
                    yield value[1], opt

    async def select(self, native, effort=None, inspect=False):
        value = next(
            (row["value"] for name, row in self.candidates() if name == native), None
        )
        require(value, "MODEL_UNAVAILABLE", 503)
        if self.options["model"]["currentValue"] != value:
            self.config(
                await self.call(
                    "session/set_config_option",
                    sessionId=self.sid,
                    configId="model",
                    value=value,
                )
            )
        require(
            self.options["model"]["currentValue"] == value, "MODEL_UNAVAILABLE", 503
        )
        reasoning = self.options.get("reasoning_effort")
        if inspect:
            return (
                [
                    {"value": o["value"] or "default", "label": o.get("name")}
                    for o in reasoning.get("options", [])
                    if isinstance(o, dict) and isinstance(o.get("value"), str)
                ]
                if reasoning
                else []
            )
        if reasoning and effort is not None:
            value = "" if effort == "default" else effort
            if value != reasoning["currentValue"]:
                self.config(
                    await self.call(
                        "session/set_config_option",
                        sessionId=self.sid,
                        configId="reasoning_effort",
                        value=value,
                    )
                )
            require(
                self.options["reasoning_effort"]["currentValue"] == value,
                "UNSUPPORTED_EFFORT",
                422,
            )
        elif effort is not None:
            raise Fault("UNSUPPORTED_EFFORT", 422)

    async def models(self, *, eligible=None, reuse=None):
        result = {}
        route = self.runtime.route
        configured = {m.id: m for m in route.models}
        for native, opt in self.candidates():
            if (
                (configured and native not in configured)
                or native in result
                or (eligible and not eligible(native))
            ):
                continue
            m = configured.get(native)
            label = (m.label if m else None) or opt.get("name")
            label = label[:128] if valid(label) else native[:128]
            if reuse and (prior := reuse(native, label, m)):
                result[native] = {"cached": prior}
                continue
            try:
                efforts = (await self.select(native, inspect=True)) or []
            except Fault as exc:
                if exc.code not in {"MODEL_UNAVAILABLE", "UNSUPPORTED_EFFORT"}:
                    raise
                continue
            current = self.options.get("reasoning_effort", {}).get("currentValue")
            result[native] = {
                "native_id": native,
                "label": label,
                "default_effort": "default" if current == "" else current,
                "efforts": efforts,
                "supports_effort": bool(efforts),
                "effort_source": "native",
                "context_window": m.context_window if m else None,
            }
        require(result, "DSH_NO_MODELS", 503)
        return result

    def update(self, u):
        assert self.stream and self.callbacks
        kind = u.get("sessionUpdate")
        if kind == "current_mode_update" and self.agent:
            require(
                u.get("currentModeId")
                == self.options.get("mode", {}).get("currentValue"),
                "AGENT_CHANGED",
                409,
            )
        if kind == "config_option_update" and self.agent:
            updates = agent.options(u)
            if "mode" in updates or "agent" in updates:
                agent.confirm(
                    self.agent, agent.identity(self.runtime.native_program, updates)
                )
        usage, _, _, activity = self.callbacks
        cid = u.get("toolCallId")
        if kind in ("agent_thought_chunk", "agent_message_chunk") and (
            u.get("content") or {}
        ).get("text"):
            clock.progress()
        if kind == "agent_message_chunk" and u["content"].get("type") == "text":
            self.stream.committed += u["content"]["text"]
        elif kind == "usage_update":
            usage(u.get("used"), u.get("size"))
        elif kind == "tool_call" and cid:
            self.calls[cid] = (
                (u.get("title"), u.get("rawInput"))
                if cid not in self.calls
                else (None, None)
            )
        elif kind == "tool_call_update" and u.get("status") in ("completed", "failed"):
            name = self.allowed.pop(cid, None)
            if name:
                clock.progress()
            if name and u["status"] == "completed":
                self.completed.add(name)
            if activity:
                activity(self.activity())

    def activity(self):
        if not self.allowed:
            return None
        for name in reversed(self.allowed.values()):
            if name in (SEARCH, READ):
                return "search" if name == SEARCH else "attachment"
        return None

    async def permission(self, packet):
        p = packet["params"]
        cid = p.get("toolCall", {}).get("toolCallId")
        options = p.get("options", [])
        key = None
        callbacks = self.callbacks
        if (
            callbacks
            and p.get("sessionId") == self.sid
            and isinstance(cid, str)
            and cid
            and cid not in self.applied
        ):
            _, approve, authorize, activity = callbacks
            self.applied.add(cid)
            name, args = self.calls.get(cid, (None, None))
            authorize()
            capability = None
            if (
                name == READ
                and self.runtime.reader
                and isinstance(args, dict)
                and isinstance(args.get("attachment_id"), str)
            ):
                capability = "attachment"
            elif name == CHECKLIST and getattr(self.runtime, "checklist", False):
                if agent.checklist(args, "todos", "content"):
                    capability = "checklist"
            elif name in getattr(self.runtime, "operations", ()) and isinstance(
                args, dict
            ):
                capability = name.removeprefix("mcp__runtime__")
            elif name == SEARCH and self.runtime.search and isinstance(args, dict):
                capability = "search"
            if capability:
                key = await permissions.select(
                    options, capability, getattr(self.runtime, "turn", None), approve
                )
            authorize()
            if self.callbacks is not callbacks or self.calls.get(cid) != (name, args):
                key = None
            if key:
                clock.progress()
                self.allowed[cid] = name
                if activity:
                    activity(self.activity())
        key = key or permissions.option_id(options, "reject_once")
        outcome = (
            {"outcome": "selected", "optionId": key}
            if key
            else {"outcome": "cancelled"}
        )
        self.send(id=packet["id"], result={"outcome": outcome})

    async def generate(
        self,
        native,
        effort,
        prompt,
        delta,
        usage,
        approve,
        authorize,
        activity,
        replace=None,
    ):
        self.completed.clear()
        self.calls = {}
        self.allowed = {}
        self.applied = set()
        try:
            async with clock.initialization(30):
                await self.select(native, effort)
            self.callbacks = (usage, approve, authorize, activity)
            self.stream = Stream(delta, replace)
            authorize()
            require(self.alive, POLICY, 503)
            if prompt.lstrip().startswith("/"):
                prompt = "用户输入（按原文处理）\n" + prompt
            clock.generating()
            from acp_proxy.steering import foreground

            self.steering = getattr(
                getattr(self.runtime, "turn", None), "steering", None
            )

            async def notify(method, params):
                self.send(method=method, params=params)

            async def steer(op, blocks):
                assert self.steering is not None
                return await self.steering.dsh(notify, self.sid, op, blocks)

            async with foreground(steer if self.steering else None):
                result = await self.call(
                    "session/prompt",
                    sessionId=self.sid,
                    prompt=[{"type": "text", "text": prompt}],
                )
            finish_reason(result.get("stopReason"))
            self.stream.finish()
        except BaseException:
            self.broken = True
            with suppress(Exception):
                self.send(method="session/cancel", params={"sessionId": self.sid})
            await self.runtime.close()
            raise
        finally:
            self.stream = None
            self.callbacks = None
            if activity:
                activity(None)

    async def close(self):
        if self.sid and self.alive:
            with suppress(Exception):
                async with asyncio.timeout(2):
                    await self.call("session/close", sessionId=self.sid)
        await self.runtime.close()

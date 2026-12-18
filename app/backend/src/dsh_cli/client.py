"""One serial ACP client per branch. Never forward raw provider exceptions."""

import asyncio
import json
import re
from contextlib import suppress

from db import Fault, require

from .profiles import AUTH, FAILURE, POLICY
from .runtime import READ, SEARCH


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
        require(self.committed.strip(), FAILURE, 503)
        self.correct(self.committed)
        if not self.replace:
            self.delta(self.committed)


class Client:
    def __init__(self, runtime):
        self.runtime = runtime
        self.serial = 0
        self.sid = ""
        self.ready = False
        self.completed = set()
        self.options = {}
        self.events = []
        self.broken = False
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
        if packet.get("method") == "_curiotree/event":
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
        self.options = {x["id"]: x for x in result.get("configOptions", [])}
        require("model" in self.options, POLICY, 503)

    async def open(self):
        await self.runtime.start()
        init = await self.call("initialize", protocolVersion=1, clientCapabilities={})
        require(
            init.get("protocolVersion") == 1
            and init.get("agentInfo", {}).get("name") == "deepseek-harness-acp",
            POLICY,
            503,
        )
        if self.runtime.login:
            return
        created = await self.call(
            "session/new", cwd=self.runtime.cwd, mcpServers=self.runtime.mcp
        )
        self.sid = created["sessionId"]
        self.config(created)
        require(self.ready and self.sid, POLICY, 503)
        require(
            any(
                json.loads(option["value"])[0] == self.runtime.route.provider
                for group in self.options["model"]["options"]
                for option in group.get("options", [])
            ),
            POLICY,
            503,
        )

    async def select(self, native, effort=None, inspect=False):
        value = json.dumps(
            [self.runtime.route.provider, native],
            separators=(",", ":"),
            ensure_ascii=False,
        )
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
                    {"value": o["value"] or "default", "label": o["name"]}
                    for o in reasoning["options"]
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

    async def models(self):
        result = {}
        route = self.runtime.route
        configured = {m.id: m for m in route.models}
        for group in self.options["model"]["options"]:
            for opt in group.get("options", []):
                provider, native = json.loads(opt["value"])
                if provider != route.provider or (
                    configured and native not in configured
                ):
                    continue
                m = configured.get(native)
                efforts = (await self.select(native, inspect=True)) or []
                if len(efforts) == 1:
                    efforts = []
                result[native] = {
                    "native_id": native,
                    "label": (m.label if m else None) or opt["name"],
                    "efforts": efforts,
                    "supports_effort": len(efforts) > 1,
                    "effort_source": "native",
                    "context_window": m.context_window if m else None,
                }
        require(result, "DSH_NO_MODELS", 503)
        return result

    def update(self, u):
        assert self.stream and self.callbacks
        kind = u.get("sessionUpdate")
        usage, _, _, activity = self.callbacks
        cid = u.get("toolCallId")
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
            if name and u["status"] == "completed":
                self.completed.add(name)
            if activity:
                activity(self.activity())

    def activity(self):
        if not self.allowed:
            return None
        return "search" if list(self.allowed.values())[-1] == SEARCH else "attachment"

    async def permission(self, packet):
        p = packet["params"]
        cid = p.get("toolCall", {}).get("toolCallId")
        grant = False
        if (
            self.callbacks
            and p.get("sessionId") == self.sid
            and cid not in self.applied
        ):
            _, approve, authorize, activity = self.callbacks
            self.applied.add(cid)
            name, args = self.calls.get(cid, (None, None))
            authorize()
            if (
                name == READ
                and self.runtime.reader
                and isinstance(args, dict)
                and isinstance(args.get("attachment_id"), str)
            ):
                grant = True  # ReaderBroker checks the active run, identity and blob.
            elif name == SEARCH and self.runtime.search and isinstance(args, dict):
                grant = await approve()
            authorize()
            if grant:
                self.allowed[cid] = name
                if activity:
                    activity(self.activity())
        kind = "allow_once" if grant else "reject_once"
        opts = [o["optionId"] for o in p.get("options", []) if o.get("kind") == kind]
        outcome = (
            {"outcome": "selected", "optionId": opts[0]}
            if len(opts) == 1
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
            async with asyncio.timeout(30):
                await self.select(native, effort)
            self.callbacks = (usage, approve, authorize, activity)
            self.stream = Stream(delta, replace)
            authorize()
            require(self.alive, POLICY, 503)
            if prompt.lstrip().startswith("/"):
                prompt = "用户输入（按原文处理）\n" + prompt
            result = await self.call(
                "session/prompt",
                sessionId=self.sid,
                prompt=[{"type": "text", "text": prompt}],
            )
            require(result.get("stopReason") == "end_turn", FAILURE, 503)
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

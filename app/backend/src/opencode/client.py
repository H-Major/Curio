"""ACP transport for one isolated native identity, with no client file or terminal APIs."""

import asyncio
import re
import secrets
from contextlib import suppress
from typing import Any, cast

import acp
from acp.schema import (
    ClientCapabilities,
    McpServerStdio,
    TextContentBlock,
)

from db import Fault, require
from harness_plugins import activity as clock
from harness_plugins import agent, permissions
from harness_plugins.catalog import choices
from harness_plugins.protocol import finish_reason, prompt_reason
from tool_activity import ToolActivity

from .runtime import (
    ISOLATION,
    READER,
    SEARCH,
    UNAVAILABLE,
    WORK_TOOLS,
    Manager,
    Runtime,
    configuration,
    stop,
)


async def check_protocol(runtime: Runtime):
    """Exercise authenticated management and ACP with a disposable empty profile."""
    runtime.write_config(configuration({}))
    async with asyncio.timeout(40):
        async with Manager(runtime) as manager:
            await manager.request("model")
        client = Client(runtime)
        try:
            await client.start()
        finally:
            await client.close()


def prompt_error(error: dict) -> str | None:
    """Translate only OpenCode provider failures. Never expose the raw RPC text."""
    data = error.get("data")
    if not isinstance(data, dict) or data.get("service") != "session":
        return None
    name = data.get("errorName")
    if not isinstance(name, str) or not name.startswith("provider."):
        return None
    return classify({**data, "message": error.get("message", "")})


def classify(exc):
    # Only fixed error codes cross this boundary. A provider error may quote a
    # credential, a raw upstream URL, or the user's question.
    if isinstance(exc, Fault):
        return exc.code
    if getattr(exc, "code", None) == -32000:
        # ACP maps both rejected credentials and some access denials to authRequired.
        return "OPENCODE_AUTH"
    data = exc if isinstance(exc, dict) else getattr(exc, "data", None)
    if isinstance(data, dict):
        status = data.get("status")
        if type(status) is int and status in (401, 402, 403, 429):
            return {
                401: "OPENCODE_AUTH",
                402: "OPENCODE_BALANCE",
                403: "OPENCODE_ACCESS",
                429: "OPENCODE_LIMIT",
            }[status]
        name = data.get("errorName") or data.get("type") or ""
        message = data.get("message", "") if isinstance(exc, dict) else str(exc)
        text = f"{name} {message}".lower()
        if name == "provider.invalid-request":
            if "model_not_found" in text or "no longer available to new users" in text:
                return "MODEL_UNAVAILABLE"
            if "refers to an agent" in text:
                return "MODEL_REQUIRES_AGENT"
            if "modality contain audio" in text:
                return "MODEL_REQUIRES_AUDIO"
            if "no available route" in text:
                return "PROVIDER_NO_ROUTE"
            if "tools is not supported" in text:
                return "MODEL_TOOLS_UNSUPPORTED"
    else:
        text = str(exc).lower()
    if re.search(
        r"\b401\b|auth.required|invalid.api.key|unauthorized|invalid.grant", text
    ):
        return "OPENCODE_AUTH"
    if re.search(
        r"\b402\b|insufficient.balance|insufficient.credit|insufficient.quota", text
    ):
        return "OPENCODE_BALANCE"
    if re.search(r"\b403\b|forbidden|no.subscription", text):
        return "OPENCODE_ACCESS"
    if re.search(r"\b429\b|rate.limit|too many requests", text):
        return "OPENCODE_LIMIT"
    if "model" in text and ("not found" in text or "unavailable" in text):
        return "MODEL_UNAVAILABLE"
    if "context" in text and ("length" in text or "window" in text):
        return "INPUT_TOO_LONG"
    if isinstance(data, dict) and data.get("errorName") == "provider.invalid-request":
        return "PROVIDER_REQUEST_REJECTED"
    return UNAVAILABLE


def options(response):
    return {o.id: o for o in (response.config_options or [])}


class Client:
    def __init__(self, runtime: Runtime):
        self.runtime = runtime
        self.program = getattr(runtime, "native_program", None)
        self.agent = None
        self.proc = None
        self.conn: Any = None
        self.sessions = set()
        self.callbacks = {}
        self.interrupted: dict[str, Fault] = {}
        self.channel = secrets.token_urlsafe(32)
        self.calls: dict[str, ToolActivity] = {}

    async def interrupt(self, session_id, error: Fault):
        if session_id not in self.callbacks or session_id in self.interrupted:
            return
        self.interrupted[session_id] = error
        with suppress(Exception):
            await asyncio.wait_for(self.conn.cancel(session_id=session_id), 2)

    async def request_permission(
        self, session_id, options=(), tool_call=None, **kwargs
    ):
        turn = getattr(self.runtime, "turn", None)
        calls = self.calls.get(session_id)
        callback = self.callbacks.get(session_id)
        if (
            turn
            and turn.approval_mode
            and calls
            and callback
            and tool_call
            and session_id not in self.interrupted
        ):
            call = tool_call.model_dump(mode="json", by_alias=True)
            tool = calls.name_for(call.get("toolCallId"))
            if (
                tool
                and tool in self.runtime.tools
                and call.get("name") in (None, tool)
                and (tool in WORK_TOOLS or not call.get("locations"))
            ):
                capability = {SEARCH: "search", READER: "attachment"}.get(
                    tool, tool.removeprefix("runtime_")
                )
                key = await permissions.select(options, capability, turn, turn.approve)
                if (
                    self.callbacks.get(session_id) is callback
                    and session_id not in self.interrupted
                    and calls.name_for(call.get("toolCallId")) == tool
                ):
                    return permissions.response(key)
        if not self.program:
            await self.interrupt(session_id, Fault("PERMISSION_DENIED", 403))
        return permissions.response()

    async def session_update(self, session_id, update, **kwargs):
        if session_id not in self.callbacks or session_id in self.interrupted:
            return
        delta, usage, activity = self.callbacks[session_id]
        item = update.model_dump(mode="json", by_alias=True)
        kind = item["sessionUpdate"]
        if kind == "agent_thought_chunk" and (item.get("content") or {}).get("text"):
            clock.progress()
        if self.program and kind in ("config_option_update", "current_mode_update"):
            try:
                if kind == "current_mode_update":
                    require(
                        item.get("currentModeId") == self.mode, "AGENT_CHANGED", 409
                    )
                elif "mode" in agent.options(item):
                    agent.confirm(self.agent, agent.identity(self.program, item))
            except Fault as exc:
                await self.interrupt(session_id, exc)
            return
        if kind == "session_info_update":
            # v2.5 surfaces an impending native retry before the backoff. Interrupt
            # this turn only. Never relay provider metadata or replay the question.
            retry = (item.get("_meta") or {}).get("opencode/retry")
            if isinstance(retry, dict):
                await self.interrupt(
                    session_id, Fault(classify(retry.get("error")), 503)
                )
        elif kind == "agent_message_chunk" and item["content"]["type"] == "text":
            delta(item["content"]["text"])
        elif kind == "usage_update":
            usage(item.get("used"), item.get("size"))
        elif kind in ("tool_call", "tool_call_update"):
            calls = self.calls.get(session_id)
            key = item.get("toolCallId")
            if calls is None or not isinstance(key, str) or not key:
                await self.interrupt(session_id, Fault("PERMISSION_DENIED", 403))
                return
            registered = calls.name_for(key)
            tool = item.get("name")
            if kind == "tool_call_update" and tool is None:
                tool = registered
            if (
                not isinstance(tool, str)
                or tool not in self.runtime.tools
                or (registered is not None and registered != tool)
                or (kind == "tool_call_update" and registered is None)
            ):
                await self.interrupt(session_id, Fault("PERMISSION_DENIED", 403))
                return
            previous = calls.current
            calls.start(
                key,
                tool,
                "search"
                if tool == SEARCH
                else "attachment"
                if tool == READER
                else None,
            )
            if item.get("status") in ("failed", "completed"):
                calls.finish(key)
            if activity and previous != calls.current:
                activity(calls.current)
            if not self.program and tool == SEARCH and item.get("status") == "failed":
                await self.interrupt(session_id, Fault("SEARCH_UNAVAILABLE", 503))

    async def start(self):
        self.proc = await self.runtime.start("acp", "--log-level", "none")
        self.conn = acp.connect_to_agent(
            cast(Any, self),
            self.proc.stdin,
            self.proc.stdout,
            use_unstable_protocol=True,
        )
        info = await self.conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )
        from acp_proxy.steering import supports

        self.conn.curio_steering = supports(info)
        self.capabilities = info.agent_capabilities
        clock.progress()
        require(info.protocol_version == acp.PROTOCOL_VERSION, "OPENCODE_VERSION", 503)
        # Only delete sessions created by this client. Process generations can
        # overlap during a policy change, including within the same account.

    @property
    def alive(self):
        return self.proc is not None and self.proc.returncode is None

    def servers(self):
        servers = [
            McpServerStdio.model_validate(s)
            for s in getattr(self.runtime, "operation_servers", ())
        ]
        if READER in self.runtime.tools:
            python, script, socket = self.runtime.reader
            servers.append(
                McpServerStdio.model_validate(
                    {
                        "name": "curio",
                        "command": python,
                        "args": ["-IS", script],
                        "env": [
                            {
                                "name": "CURIO_READER_SOCK",
                                "value": socket,
                            },
                            {"name": "CURIO_READER_CHANNEL", "value": self.channel},
                        ],
                    }
                )
            )
        return servers

    async def open(self):
        servers = self.servers()
        # On a cold Console start, built-in modes can be returned before the
        # managed configuration has loaded. Never send a prompt in that state.
        for _ in range(32):
            result = await self.conn.new_session(
                cwd=self.runtime.cwd, mcp_servers=servers
            )
            sid = result.session_id
            self.sessions.add(sid)
            mode = options(result).get("mode")
            if self.program:
                self.mode = mode.current_value if mode else None
                clock.progress("session")
                self.agent = agent.confirm(
                    getattr(self.runtime, "expected_agent", None),
                    agent.identity(self.program, result),
                )
                return sid
            if not self.program and mode and mode.current_value == "curio":
                return sid
            await self.release(sid)
            await asyncio.sleep(0.25)
        raise Fault(ISOLATION, 503)

    async def select(self, sid, model, effort):
        opts = options(
            await self.conn.set_config_option(
                session_id=sid, config_id="model", value=model
            )
        )
        # Older profiles saved null when no controls were offered. Explicitly
        # reset the ACP session so the previous turn's level never carries over.
        current = opts.get("effort")
        if self.program:
            agent.confirm(self.agent, agent.identity(self.program, opts))
        if (current and (effort is not None or not self.program)) or effort not in (
            None,
            "default",
        ):
            effort = effort or "default"
            require(
                current
                and effort in choices(agent.options(opts)["effort"].get("options")),
                "UNSUPPORTED_EFFORT",
                422,
            )
            opts = options(
                await self.conn.set_config_option(
                    session_id=sid, config_id="effort", value=effort
                )
            )
        if self.program:
            agent.confirm(self.agent, agent.identity(self.program, opts))
        else:
            require(
                "mode" in opts and opts["mode"].current_value == "curio", ISOLATION, 503
            )
        require(
            "model" in opts and opts["model"].current_value == model,
            "MODEL_UNAVAILABLE",
            503,
        )
        require(
            (self.program and effort is None)
            or getattr(opts.get("effort"), "current_value", "default")
            == (effort or "default"),
            "UNSUPPORTED_EFFORT",
            422,
        )

    async def generate(
        self, sid, model, effort, prompt, delta, usage, authorize, *, activity=None
    ):
        await self.select(sid, model, effort)
        # OpenCode interprets a leading slash as a command even after trimming.
        if prompt.lstrip().startswith("/"):
            prompt = "用户输入（按原文处理）\n" + prompt
        self.callbacks[sid] = (delta, usage, activity)
        self.calls[sid] = ToolActivity()
        try:
            authorize()
            try:
                reason = await prompt_reason(
                    self.conn,
                    session_id=sid,
                    prompt=[TextContentBlock(type="text", text=prompt)],
                )
            except acp.RequestError:
                if sid in self.interrupted:
                    raise self.interrupted[sid] from None
                raise
            if sid in self.interrupted:
                raise self.interrupted[sid]
            finish_reason(reason)
        except asyncio.CancelledError:
            with suppress(Exception):
                await asyncio.wait_for(self.conn.cancel(session_id=sid), 2)
            raise
        finally:
            pending = self.calls.pop(sid, None)
            self.interrupted.pop(sid, None)
            self.callbacks.pop(sid, None)
            if activity and pending and pending.current:
                activity(None)

    async def release(self, sid):
        self.sessions.discard(sid)
        self.interrupted.pop(sid, None)
        self.callbacks.pop(sid, None)
        if self.alive:
            with suppress(Exception):
                await asyncio.wait_for(self.conn.delete_session(session_id=sid), 3)

    async def close(self):
        if self.conn:
            await asyncio.gather(*(self.release(sid) for sid in list(self.sessions)))
            with suppress(Exception):
                await asyncio.wait_for(self.conn.close(), 2)
        await stop(self.proc)
        await self.runtime.cleanup()

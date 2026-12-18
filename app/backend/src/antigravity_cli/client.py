"""ACP adapter for a single official agy session. No client filesystem or terminal APIs."""

import asyncio
import re
from contextlib import suppress
from typing import Any, cast

import acp
from acp.schema import (
    ClientCapabilities,
    McpServerStdio,
    RequestPermissionResponse,
    TextContentBlock,
)

from db import Fault, require
from tool_activity import ToolActivity

from .profiles import AUTH, ISOLATION, UNAVAILABLE, VERSION
from .runtime import AGENT, READ, SEARCH, Runtime

RESTRICTED_COMMANDS = ({"plan", "learn"}, {"plan", "learn", "usage"})


def classify(exc: Exception) -> str:
    if isinstance(exc, Fault):
        return exc.code
    # Provider errors may contain URLs, account names or prompt fragments.
    message = str(exc).lower()
    for pattern, code in (
        (
            r"\b401\b|invalid.grant|not signed in|api.key.not.valid|invalid.api.key|api_key_invalid",
            AUTH,
        ),
        (r"\b429\b|resource.exhausted|rate.limit|quota.exceeded", "ANTIGRAVITY_LIMIT"),
        (r"\b403\b|permission.denied|forbidden", "ANTIGRAVITY_ACCESS"),
        (r"context.length|token.limit|context.window", "INPUT_TOO_LONG"),
    ):
        if re.search(pattern, message):
            return code
    if getattr(exc, "code", None) == -32000:
        return AUTH
    return UNAVAILABLE


def options(response) -> dict:
    return {o.id: o for o in (response.config_options or [])}


def allowed_read(item: dict):
    args = item.get("rawInput")
    return bool(
        item.get("name") == READ
        and isinstance(args, dict)
        and set(args) == {"ServerName", "ToolName", "Arguments"}
        and args["ServerName"] == "curiotree"
        and args["ToolName"] == "read_attachment"
        and isinstance(args["Arguments"], dict)
    )


def reader_server(runtime: Runtime, token: str):
    if not runtime.reader:
        raise Fault("FILE_READER_UNAVAILABLE", 422)
    python, script, socket = runtime.reader
    return McpServerStdio.model_validate(
        {
            "name": "curiotree",
            "command": python,
            "args": ["-IS", script],
            "env": [
                {"name": "CURIOTREE_READER_SOCK", "value": socket},
                {"name": "CURIOTREE_READER_TOKEN", "value": token},
            ],
        }
    )


class Client:
    def __init__(self, runtime: Runtime, version: str):
        self.runtime = runtime
        self.version = version
        self.conn: Any = None
        self.sid = ""
        self.current: dict = {}
        self.commands: dict[str, frozenset[str]] = {}
        self.command_event = asyncio.Event()
        self.window_event = asyncio.Event()
        self.callbacks = None
        self.calls = ToolActivity()
        self.completed: set[str] = set()
        self.error: Fault | None = None
        self.window: int | None = None

    @property
    def alive(self):
        proc = self.runtime.proc
        return bool(
            proc
            and proc.returncode is None
            and self.runtime.valid()
            and self.error is None
        )

    async def start(self):
        proc = await self.runtime.start(
            "acp",
            "--process-per-session",
            "--disable-telemetry",
            "--agent",
            AGENT,
            "--include-default-customizations=false",
        )
        self.conn = acp.connect_to_agent(
            cast(Any, self), proc.stdin, proc.stdout, use_unstable_protocol=True
        )
        info = await self.conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )
        agent = info.agent_info
        require(
            info.protocol_version == acp.PROTOCOL_VERSION
            and agent
            and agent.name == "Antigravity ACP Server"
            and agent.version == self.version
            and {"oauth-personal", "gemini-api-key"}
            <= {m.id for m in info.auth_methods or []},
            VERSION,
            503,
        )

    def confirm(self):
        # agy accepts a missing --agent and silently falls back to the full tool
        # set. Its built-in commands (goal, schedule, compact, ...) then differ.
        # Require the restricted session acknowledgement as well as our files.
        self.runtime.confirm()
        require(
            self.alive
            and self.commands.get(self.sid) in RESTRICTED_COMMANDS
            and getattr(self.current.get("mode"), "current_value", None) == "default",
            ISOLATION,
            503,
        )

    async def open(self, token=None):
        await self.start()
        servers = [reader_server(self.runtime, token)] if token else []
        response = await self.conn.new_session(
            cwd=self.runtime.cwd, mcp_servers=servers
        )
        self.sid = response.session_id
        self.current = options(response)
        await asyncio.wait_for(self.command_event.wait(), 10)
        self.confirm()
        require("model" in self.current, VERSION, 503)
        # The initial window arrives in a separate notification after session/new.
        with suppress(TimeoutError):
            await asyncio.wait_for(self.window_event.wait(), 1)

    async def select(self, native: str, effort=None, *, listing=False):
        require(
            any(o.value == native for o in self.current["model"].options),
            "MODEL_UNAVAILABLE",
            503,
        )
        if self.current["model"].current_value != native:
            self.current = options(
                await self.conn.set_config_option(
                    session_id=self.sid, config_id="model", value=native
                )
            )
        level = self.current.get("thought_level")
        if not listing:
            require(
                effort
                in (
                    [e.value for e in level.options]
                    if level and level.options
                    else [None]
                ),
                "UNSUPPORTED_EFFORT",
                422,
            )
            if level and level.current_value != effort:
                self.current = options(
                    await self.conn.set_config_option(
                        session_id=self.sid, config_id="thought_level", value=effort
                    )
                )
                level = self.current.get("thought_level")
            require(
                getattr(level, "current_value", None) == effort,
                "UNSUPPORTED_EFFORT",
                422,
            )
        self.confirm()
        require(
            getattr(self.current.get("model"), "current_value", None) == native,
            "MODEL_UNAVAILABLE",
            503,
        )
        return level

    async def models(self):
        choices = self.current["model"]
        # session/new reports the window of its initial selection. Switching a
        # config option alone does not produce a usage update for every model.
        initial, window = choices.current_value, self.window
        result = []
        for option in sorted(
            choices.options, key=lambda o: o.value != choices.current_value
        ):
            level = await self.select(option.value, listing=True)
            efforts = (
                [{"value": e.value, "label": e.name} for e in level.options]
                if level
                else []
            )
            result.append(
                {
                    "native_id": option.value,
                    "label": " ".join(option.name.split())[:120],
                    "supports_effort": bool(efforts),
                    "efforts": efforts,
                    "effort_source": "native" if efforts else None,
                    "effort_disabled_reason": None if efforts else "模型不支持调整",
                    "context_window": window if option.value == initial else None,
                }
            )
        return result

    async def interrupt(self, error: Fault):
        if not self.error:
            self.error = error
            if self.callbacks:
                with suppress(Exception):
                    await asyncio.wait_for(self.conn.cancel(session_id=self.sid), 2)

    async def request_permission(self, options, session_id, tool_call, **kwargs):
        item = tool_call.model_dump(mode="json", by_alias=True)
        once = next((o for o in options if o.kind == "allow_once"), None)
        turn = self.callbacks
        if (
            turn
            and session_id == self.sid
            and self.alive
            and once
            and not item.get("locations")
        ):
            permitted = bool(self.runtime.reader and allowed_read(item))
            if (
                self.runtime.search
                and item.get("name") == SEARCH
                and item.get("kind") == "search"
            ):
                permitted = await turn[2]()
            if permitted and self.callbacks is turn and self.alive:
                return RequestPermissionResponse.model_validate(
                    {"outcome": {"outcome": "selected", "optionId": once.option_id}}
                )
        await self.interrupt(Fault("PERMISSION_DENIED", 403))
        return RequestPermissionResponse.model_validate(
            {"outcome": {"outcome": "cancelled"}}
        )

    async def session_update(self, session_id, update, **kwargs):
        if self.sid and session_id != self.sid:
            return
        item = update.model_dump(mode="json", by_alias=True)
        kind = item["sessionUpdate"]
        if kind == "available_commands_update":
            self.commands[session_id] = frozenset(
                o["name"] for o in item["availableCommands"]
            )
            self.command_event.set()
            if self.commands[session_id] not in RESTRICTED_COMMANDS:
                await self.interrupt(Fault(ISOLATION, 503))
            return
        if kind == "usage_update" and item.get("size"):
            self.window = item["size"]
            self.window_event.set()
        if not self.callbacks or self.error or self.sid != session_id:
            return
        delta, usage, _, activity = self.callbacks
        if kind == "agent_message_chunk" and item["content"]["type"] == "text":
            delta(item["content"]["text"])
        elif kind == "usage_update":
            usage(item.get("used"), item.get("size"))
        elif kind in ("tool_call", "tool_call_update"):
            key = item.get("toolCallId")
            prev = self.calls.name_for(key)
            tool = item.get("name") or prev
            first = kind == "tool_call"
            allowed = (tool == SEARCH and self.runtime.search) or (
                tool == READ
                and self.runtime.reader
                and (allowed_read(item) or (not first and not item.get("rawInput")))
            )
            if (
                not key
                or not isinstance(tool, str)
                or not allowed
                or (not first and not prev)
                or (prev and prev != tool)
                or item.get("locations")
            ):
                await self.interrupt(Fault("PERMISSION_DENIED", 403))
                return
            before = self.calls.current
            self.calls.start(key, tool, "search" if tool == SEARCH else "attachment")
            if item.get("status") in ("failed", "completed"):
                self.calls.finish(key)
            if item.get("status") == "completed":
                self.completed.add(tool)
            if activity and self.calls.current != before:
                activity(self.calls.current)
            if item.get("status") == "failed" and tool == SEARCH:
                await self.interrupt(Fault("SEARCH_UNAVAILABLE", 503))

    async def generate(
        self, native, effort, prompt, delta, usage, approve, authorize, activity
    ):
        async with asyncio.timeout(30):
            await self.select(native, effort)
        self.completed.clear()
        self.callbacks = (delta, usage, approve, activity)
        try:
            if prompt.lstrip().startswith("/"):
                prompt = "用户输入（按原文处理）\n" + prompt
            authorize()
            self.confirm()
            try:
                result = await self.conn.prompt(
                    session_id=self.sid,
                    prompt=[TextContentBlock(type="text", text=prompt)],
                )
            except acp.RequestError:
                if self.error:
                    raise self.error from None
                raise
            if self.error:
                raise self.error
            require(result.stop_reason == "end_turn", UNAVAILABLE, 503)
        except asyncio.CancelledError:
            await self.interrupt(Fault("SESSION_LOST", 409))
            raise
        finally:
            self.callbacks = None
            if activity and self.calls.current:
                activity(None)
            self.calls = ToolActivity()

    async def close(self):
        if self.conn:
            with suppress(Exception):
                await asyncio.wait_for(self.conn.close(), 2)
            self.conn = None
        await self.runtime.close()

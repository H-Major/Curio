"""ACP adapter for a single official agy session. No client filesystem or terminal APIs."""

import asyncio
import re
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
from harness_plugins import agent as native_agent
from harness_plugins import permissions
from harness_plugins.catalog import choices as native_choices
from harness_plugins.protocol import finish_reason, prompt_reason
from tool_activity import ToolActivity

from .profiles import AUTH, ISOLATION, UNAVAILABLE, VERSION
from .runtime import AGENT, READ, SEARCH, STEPS, Runtime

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
        and args["ServerName"] == "curio"
        and args["ToolName"] == "read_attachment"
        and isinstance(args["Arguments"], dict)
    )


def allowed_operation(item: dict, tools):
    args = item.get("rawInput")
    return bool(
        item.get("name") == READ
        and isinstance(args, dict)
        and set(args) == {"ServerName", "ToolName", "Arguments"}
        and args["ServerName"] == "runtime"
        and isinstance(args["ToolName"], str)
        and args["ToolName"] in tools
        and isinstance(args["Arguments"], dict)
    )


def reader_server(runtime: Runtime, token: str):
    if not runtime.reader:
        raise Fault("FILE_READER_UNAVAILABLE", 422)
    python, script, socket = runtime.reader
    return McpServerStdio.model_validate(
        {
            "name": "curio",
            "command": python,
            "args": ["-IS", script],
            "env": [
                {"name": "CURIO_READER_SOCK", "value": socket},
                {"name": "CURIO_READER_TOKEN", "value": token},
            ],
        }
    )


def acp_arguments(*, native: bool):
    return (
        "acp",
        "--process-per-session",
        "--disable-telemetry",
        *([] if native else ["--agent", AGENT]),
        "--include-default-customizations=false",
    )


class Client:
    def __init__(self, runtime: Runtime, version: str):
        self.runtime = runtime
        self.version = version
        self.program = getattr(runtime, "native_program", None)
        self.agent = getattr(runtime, "expected_agent", None)
        self.operations = getattr(runtime, "operations", set())
        self.checklist = getattr(runtime, "checklist", False)
        self.operation_keys = set()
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
        proc = await self.runtime.start(*acp_arguments(native=bool(self.program)))
        self.conn = acp.connect_to_agent(
            cast(Any, self), proc.stdin, proc.stdout, use_unstable_protocol=True
        )
        info = await self.conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )
        clock.progress()
        agent = info.agent_info
        require(
            info.protocol_version == acp.PROTOCOL_VERSION
            and agent
            and agent.name == "Antigravity ACP Server"
            and agent.version == self.version
            and (
                {
                    "oauth-personal"
                    if getattr(self.runtime, "oauth", False)
                    else "gemini-api-key"
                }
                if self.program
                else {"oauth-personal", "gemini-api-key"}
            )
            <= {m.id for m in info.auth_methods or []},
            VERSION,
            503,
        )

        if self.program and getattr(self.runtime, "oauth", False):
            sessions = getattr(info.agent_capabilities, "session_capabilities", None)
            if getattr(sessions, "list", None) is not None:
                await self.wait_for_login()

    async def wait_for_login(self):
        """Wait on the initialized ACP connection without replaying session/new or prompts."""
        for delay in (0, 0.15, 0.25, 0.4):
            if delay:
                await asyncio.sleep(delay)
            self.runtime.confirm()
            try:
                await self.conn.list_sessions(cwd=self.runtime.cwd)
                return
            except acp.RequestError as exc:
                if exc.code != -32000 or "authentication required" not in str(exc).lower():
                    raise
        raise Fault(AUTH, 403)

    def confirm(self):
        self.runtime.confirm()
        if self.program:
            require(self.alive, ISOLATION, 503)
            self.agent = native_agent.confirm(
                self.agent,
                native_agent.identity(self.program, self.current, fixed=True),
            )
            return
        # The legacy desktop transport still depends on its restricted agent.
        require(
            self.alive
            and self.commands.get(self.sid) in RESTRICTED_COMMANDS
            and getattr(self.current.get("mode"), "current_value", None) == "default",
            ISOLATION,
            503,
        )

    async def open(self, token=None):
        await self.start()
        clock.progress()
        servers = [reader_server(self.runtime, token)] if token else []
        servers.extend(
            McpServerStdio.model_validate(s)
            for s in getattr(self.runtime, "operation_servers", ())
        )
        response = await self.conn.new_session(
            cwd=self.runtime.cwd, mcp_servers=servers
        )
        self.sid = response.session_id
        self.current = options(response)
        clock.progress()
        if not self.program:
            await asyncio.wait_for(self.command_event.wait(), 10)
        self.confirm()
        require("model" in self.current, VERSION, 503)
        # The initial window arrives in a separate notification after session/new.
        if not self.program:
            with suppress(TimeoutError):
                await asyncio.wait_for(self.window_event.wait(), 1)

    async def select(self, native: str, effort=None, *, listing=False):
        require(
            native in self.values("model"),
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
        if not listing and effort is not None:
            require(
                effort in self.values("thought_level"),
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

    def values(self, option):
        return native_choices(
            native_agent.options(self.current).get(option, {}).get("options")
        )

    async def models(self, *, eligible=None, reuse=None):
        choices = self.current["model"]
        # session/new reports the window of its initial selection. Switching a
        # config option alone does not produce a usage update for every model.
        initial, window = choices.current_value, self.window
        result = []
        values = self.values("model")
        for name in sorted(values, key=lambda value: value != initial):
            if eligible and not eligible(name):
                continue
            label = " ".join(values[name].split())[:120]
            if reuse and (
                prior := reuse(name, label, window if name == initial else None)
            ):
                result.append({"native_id": name, "cached": prior})
                continue
            try:
                level = await self.select(name, listing=True)
            except Fault as exc:
                if exc.code not in {"MODEL_UNAVAILABLE", "UNSUPPORTED_EFFORT"}:
                    raise
                continue
            efforts = (
                [
                    {"value": value, "label": label}
                    for value, label in self.values("thought_level").items()
                ]
                if level
                else []
            )
            result.append(
                {
                    "native_id": name,
                    "default_effort": getattr(level, "current_value", None),
                    "label": label,
                    "supports_effort": bool(efforts),
                    "efforts": efforts,
                    "effort_source": "native" if efforts else None,
                    "effort_disabled_reason": None if efforts else "模型不支持调整",
                    "context_window": window if name == initial else None,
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
        turn = self.callbacks
        if turn and session_id == self.sid and self.alive and not item.get("locations"):
            capability = None
            if self.runtime.reader and allowed_read(item):
                capability = "attachment"
            elif allowed_operation(item, self.operations):
                capability = item["rawInput"]["ToolName"]
            elif (
                self.checklist
                and item.get("name") == STEPS
                and native_agent.checklist(item.get("rawInput"), "steps", "title")
            ):
                capability = "checklist"
            elif (
                self.runtime.search
                and item.get("name") == SEARCH
                and item.get("kind") == "search"
            ):
                capability = "search"
            if capability:
                key = await permissions.select(
                    options, capability, getattr(self.runtime, "turn", None), turn[2]
                )
                if key and self.callbacks is turn and self.alive:
                    return permissions.response(key)
        if not self.program:
            await self.interrupt(Fault("PERMISSION_DENIED", 403))
        return permissions.response()

    async def session_update(self, session_id, update, **kwargs):
        if self.sid and session_id != self.sid:
            return
        item = update.model_dump(mode="json", by_alias=True)
        kind = item["sessionUpdate"]
        if kind == "agent_thought_chunk" and (item.get("content") or {}).get("text"):
            clock.progress()
        if kind == "available_commands_update":
            self.commands[session_id] = frozenset(
                o["name"] for o in item["availableCommands"]
            )
            self.command_event.set()
            if (
                not self.program
                and self.commands[session_id] not in RESTRICTED_COMMANDS
            ):
                await self.interrupt(Fault(ISOLATION, 503))
            return
        if (
            self.program
            and self.agent
            and kind in ("current_mode_update", "config_option_update")
        ):
            try:
                if kind == "current_mode_update":
                    require(
                        item.get("currentModeId")
                        == getattr(self.current.get("mode"), "current_value", None),
                        "AGENT_CHANGED",
                        409,
                    )
                elif "mode" in native_agent.options(item):
                    native_agent.confirm(
                        self.agent, native_agent.identity(self.program, item)
                    )
            except Fault as exc:
                await self.interrupt(exc)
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
            operation = allowed_operation(item, self.operations)
            if not first and not item.get("rawInput"):
                operation = key in self.operation_keys
            steps = (
                self.checklist
                and tool == STEPS
                and (
                    native_agent.checklist(item.get("rawInput"), "steps", "title")
                    or not first
                    and not item.get("rawInput")
                )
            )
            allowed = (
                steps
                or (tool == SEARCH and self.runtime.search)
                or (
                    tool == READ
                    and (
                        operation
                        or (
                            self.runtime.reader
                            and (
                                allowed_read(item)
                                or (not first and not item.get("rawInput"))
                            )
                        )
                    )
                )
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
            if operation:
                self.operation_keys.add(key)
            self.calls.start(
                key,
                tool,
                None
                if operation or steps
                else "search"
                if tool == SEARCH
                else "attachment",
            )
            if item.get("status") in ("failed", "completed"):
                self.calls.finish(key)
                self.operation_keys.discard(key)
            if item.get("status") == "completed":
                self.completed.add(tool)
            if activity and self.calls.current != before:
                activity(self.calls.current)
            if not self.program and item.get("status") == "failed" and tool == SEARCH:
                await self.interrupt(Fault("SEARCH_UNAVAILABLE", 503))

    async def generate(
        self, native, effort, prompt, delta, usage, approve, authorize, activity
    ):
        async with clock.initialization(30):
            await self.select(native, effort)
        self.completed.clear()
        self.callbacks = (delta, usage, approve, activity)
        try:
            if prompt.lstrip().startswith("/"):
                prompt = "用户输入（按原文处理）\n" + prompt
            authorize()
            self.confirm()
            try:
                reason = await prompt_reason(
                    self.conn,
                    steer_with_prompt=True,
                    session_id=self.sid,
                    prompt=[TextContentBlock(type="text", text=prompt)],
                )
            except acp.RequestError:
                if self.error:
                    raise self.error from None
                raise
            if self.error:
                raise self.error
            finish_reason(reason)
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

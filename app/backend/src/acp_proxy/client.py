"""Backend-only ACP v1 client. A transport belongs to one authorized invocation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from db import Fault, require

NS = "cn.curio/"
FORK = "_" + NS + "forkAtAnswer"
PROTOCOL = "HARNESS_PROTOCOL"


class Unsupported(Exception):
    """No side effect. The requested capability isn't present in this session."""


class Client:
    def __init__(
        self,
        exchange: Callable[[dict], Awaitable[dict]],
        check: Callable,
        *,
        prompt_error: Callable[[dict], str | None] | None = None,
    ):
        self.prompt_error = prompt_error
        self.exchange = exchange
        self.check = check
        self.seq = 0
        self.sink: Any = None
        self.session: str | None = None
        self.native_steering = False
        self.capabilities: dict[str, Any] = {}

    async def initialize(self, *, cursors=False):
        capabilities = {"session": {"cursors": {}}} if cursors else {}
        info = await self.call(
            "initialize", protocolVersion=1, clientCapabilities=capabilities
        )
        require(info.get("protocolVersion") == 1, PROTOCOL, 503)
        from .steering import supports

        self.native_steering = supports(info)
        self.capabilities = info.get("agentCapabilities") or {}
        require(isinstance(self.capabilities, dict), PROTOCOL, 503)
        return info

    def supports(self, name):
        if name == "_session/steering":
            return self.native_steering
        if name.startswith("_"):
            meta = self.capabilities.get("_meta") or {}
            option = meta.get(name[1:]) if isinstance(meta, dict) else None
            return isinstance(option, dict) and option.get("version") == 1
        sessions = self.capabilities.get("sessionCapabilities")
        return isinstance(sessions, dict) and isinstance(sessions.get(name), dict)

    def notify(self, method, params):
        """Reverse messages are scoped to the handshaken session."""
        sink = self.sink
        if not sink or not self.session or params.get("sessionId") != self.session:
            return
        if method == "session/update":
            change = params["update"]
            kind = change["sessionUpdate"]
            if kind == "agent_message_chunk":
                sink.delta(change["content"]["text"])
            elif kind == "usage_update":
                sink.usage(change["used"], change["size"])
        elif method == "_" + NS + "replace" and sink.replace:
            sink.replace(params["text"])
        elif method == "_" + NS + "activity" and sink.activity:
            sink.activity(params["activity"])
        elif method == "_" + NS + "usage" and sink.quota:
            sink.quota(params["reading"])

    async def permission(self, session, *args):
        self.check()
        if self.session != session or self.sink is None:
            return False
        allowed = await self.sink.approve(*args)
        self.check()
        return allowed and self.session == session

    async def call(self, method, **params):
        self.check()
        if method.startswith("_") and not self.supports(method):
            raise Unsupported
        self.seq += 1
        key = self.seq
        reply = await self.exchange(
            {"jsonrpc": "2.0", "id": key, "method": method, "params": params}
        )
        self.check()
        require(
            isinstance(reply, dict)
            and reply.get("jsonrpc") == "2.0"
            and type(reply.get("id")) is int
            and reply["id"] == key
            and ("error" in reply) != ("result" in reply),
            PROTOCOL,
            503,
        )
        if "error" in reply:
            require(isinstance(reply["error"], dict), PROTOCOL, 503)
            code = reply["error"].get("code")
            if code == -32601 or (code == -32602 and method in ("session/fork", FORK)):
                raise Unsupported
            if code == -32000:
                raise Fault("LOGIN_REQUIRED", 503)
            reason = None
            if method == "session/prompt" and self.prompt_error:
                reason = self.prompt_error(reply["error"])
            raise Fault(reason or PROTOCOL, 503)
        value = reply["result"]
        require(isinstance(value, dict), PROTOCOL, 503)
        return value

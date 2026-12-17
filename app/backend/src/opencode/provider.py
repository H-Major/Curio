"""The OpenCode Harness and connection-specific execution boundary."""

import asyncio
import json
import re
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from db import Fault, now, remote_request, require, uid
from providers import AgentProvider, capabilities, default_files_capability

from .client import classify
from .connection import Connection
from .models import GoUsage, fields
from .runtime import UNAVAILABLE, Runtime, locate, sandbox_program, write_private


class OpenCodeAcpProvider(AgentProvider):
    harness_id = "opencode"

    def __init__(self, data: Path):
        super().__init__()
        self.root = data.absolute() / "opencode-home"
        self.manifest = self.root / "connections.json"
        self.profiles = self.root / "profiles"
        self.path = ""
        self.version = None
        self.program_error = None
        self.enabled = False
        self.connections: dict[str, Connection] = {}
        self.models: dict[str, dict] = {}
        self.bindings = {}
        self.operation = asyncio.Lock()
        self.probes = asyncio.Semaphore(3)
        self.lan_allowed: Callable[[], bool] = lambda: False
        self.on_usage = lambda: None
        self.login: asyncio.Task | None = None
        self.sync()

    def sync(self):
        usable = self.enabled and self.version and not self.program_error
        self.models = {
            m["id"]: dict(
                m,
                available=bool(usable and not c.error),
                lan_enabled=c.profile["lan_enabled"],
            )
            for c in self.connections.values()
            if c.enabled
            for m in c.models.values()
        }
        self.windows = {
            key: m["context_window"] or 8192 for key, m in self.models.items()
        }
        self.caps = capabilities(
            {},
            None,
            None,
            "unknown",
            "connected" if usable else "disconnected",
            files=default_files_capability(False),
        )
        self.caps.update(
            connection_message=None if usable else "请在 Harness 设置中连接 OpenCode",
            models=list(self.models.values()),
            supported_usage_fields=fields(),
            search_available=False,
        )

    def save(self):
        write_private(
            self.manifest,
            {
                "enabled": self.enabled,
                "path": self.path,
                "connections": [c.profile for c in self.connections.values()],
            },
        )
        self.sync()

    async def detect(self, path=None):
        sandbox_program()
        require(not self.root.is_symlink(), "OPENCODE_ISOLATION", 503)
        binary = locate(self.root, self.path if path is None else path)
        if not binary:
            raise Fault("OPENCODE_MISSING", 503)
        version = await Runtime(binary, self.root / "probe").version()
        self.binary = binary
        self.version = version
        self.program_error = None
        return binary

    def connection(self, profile):
        require(re.fullmatch("[0-9a-f-]{36}", profile["id"]), UNAVAILABLE, 503)
        directory = self.profiles / profile["id"]
        require(
            not self.root.is_symlink()
            and not self.profiles.is_symlink()
            and not directory.is_symlink(),
            "OPENCODE_ISOLATION",
            503,
        )
        return Connection(Runtime(self.binary, directory), profile)

    async def check(self, prefs):
        # Do not launch an optional executable during startup until opted in.
        if not self.manifest.is_file():
            return self.caps
        saved = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.path = saved.get("path", "")
        self.enabled = bool(saved["enabled"])
        if self.enabled:
            try:
                await self.detect()
            except Fault as exc:
                self.program_error = exc.code
        if not hasattr(self, "binary"):
            self.binary = Path(self.path or "opencode")
        for profile in saved["connections"]:
            if profile["id"] not in self.connections:
                self.connections[profile["id"]] = self.connection(profile)
        if self.enabled and not self.program_error:
            await self.reload()
        self.sync()
        return self.caps

    async def probe(self, c: Connection):
        async with self.probes:
            c.runtime.binary = self.binary
            c.configure()
            await c.check()

    async def reload(self):
        async def one(c):
            try:
                await self.probe(c)
            except Exception as exc:  # noqa: BLE001 - sanitize provider data at the adapter boundary
                c.error = exc.code if isinstance(exc, Fault) else UNAVAILABLE

        await asyncio.gather(*(one(c) for c in self.connections.values() if c.enabled))
        self.sync()
        self.on_usage()

    def resolve(self, model):
        require(
            self.enabled and not self.program_error,
            self.program_error or UNAVAILABLE,
            503,
        )
        item = self.models.get(model)
        if not item:
            if model and any(
                not c.enabled and model.startswith(f"oc:{c.id}:")
                for c in self.connections.values()
            ):
                raise Fault(UNAVAILABLE, 503)
            raise Fault("OPENCODE_CHANGED", 409)
        connection = self.connections[item["connection_id"]]
        require(
            item["available"] and not connection.error and not connection.retired,
            connection.error or UNAVAILABLE,
            503,
        )
        if remote_request.get():
            require(
                self.lan_allowed() and connection.profile["lan_enabled"],
                "PERMISSION_DENIED",
                403,
            )
        return connection, item

    def validate(self, m, e):
        _, item = self.resolve(m)
        require(
            e in ([o["value"] for o in item["efforts"]] or [None]),
            "UNSUPPORTED_EFFORT",
            422,
        )

    def quota_for(self, model):
        item = self.models.get(model)
        if not item or not item["available"]:
            return GoUsage().snapshot("opencode:pending")
        return self.connections[item["connection_id"]].usage.snapshot(item["pool_id"])

    def remote_usage(self, snapshot):
        """Filter at delivery time. The same event may also have local subscribers."""
        quota = snapshot["quota"]
        harness, _, pool = quota["pool_id"].partition(":")
        if harness != self.harness_id:
            return snapshot
        c = self.connections.get(pool.partition(":")[0])
        if c and c.enabled and c.profile["lan_enabled"] and self.lan_allowed():
            return snapshot
        return dict(
            snapshot,
            quota={
                "pool_id": quota["pool_id"],
                "seq": quota["seq"],
                "supported_usage_fields": quota.get("supported_usage_fields"),
                "five_hour_percent": None,
                "week_percent": None,
                "monthly_percent": None,
                "resets_at": {},
                "expires_at": {},
            },
        )

    async def refresh(self):
        if self.enabled and not self.program_error and not self.operation.locked():
            await asyncio.gather(
                *(c.refresh_usage() for c in list(self.connections.values()))
            )
            self.sync()
            self.on_usage()

    async def open(self, search, *, mcp_servers=None):
        raise Fault("MODEL_UNAVAILABLE", 422)

    async def open_for(self, model, search, *, mcp_servers=None):
        require(not mcp_servers, "FILE_READER_UNAVAILABLE", 422)
        c, _ = self.resolve(model)
        try:
            client, native = await c.open()
        except Fault:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitize provider data at the adapter boundary
            raise Fault(classify(exc), 503) from None
        sid = uid()
        self.bindings[sid] = (c, client, native, model)
        return sid

    def valid(self, sid):
        item = self.bindings.get(sid)
        return bool(
            item
            and not item[0].retired
            and item[1].alive
            and item[2] in item[1].sessions
        )

    def compatible(self, sid, model):
        return self.valid(sid) and self.bindings[sid][3] == model

    async def generate(
        self, sid, model, effort, prompt, delta, usage, approve, *, images=None
    ):
        require(not images, "FILE_READER_UNAVAILABLE", 422)
        require(self.compatible(sid, model), UNAVAILABLE, 503)
        c, client, native, _ = self.bindings[sid]
        try:
            _, item = self.resolve(model)
            # A Console credential may also authorize paid inference. Recheck a
            # zero-price selection before every call under that credential.
            if item["billing"] == "free" and (
                c.profile["method"] != "anonymous"
                or time.monotonic() - c.last_check >= 60
            ):
                await c.check()
                self.sync()
            self.validate(model, effort)
            await client.generate(
                native,
                item["native_id"],
                effort,
                prompt,
                delta,
                usage,
                lambda: self.validate(model, effort),
            )
            c.last_success[model] = now()
            c.last_call_error = None
            c.next_usage = 0
        except Exception as exc:
            code = exc.code if isinstance(exc, Fault) else classify(exc)
            c.last_call_error = code
            if isinstance(exc, Fault):
                raise
            raise Fault(code, 503) from None

    async def release(self, sid):
        if entry := self.bindings.pop(sid, None):
            _, client, native, _ = entry
            await client.release(native)

    async def close(self):
        if self.login:
            self.login.cancel()
            with suppress(asyncio.CancelledError):
                await self.login
        await asyncio.gather(*(c.close() for c in self.connections.values()))
        self.connections.clear()
        self.bindings.clear()
        self.enabled = False
        self.sync()

import asyncio
import json
import os
import re
import signal
import tempfile
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import acp
from acp.schema import (
    ClientCapabilities,
    EnvVariable,
    ImageContentBlock,
    McpServerStdio,
    RequestPermissionResponse,
    TextContentBlock,
)

from attachments import ToolEnv
from codex_programs.manager import Selection
from codex_programs.paths import allowed, isolated_env
from credentials import (
    auth_revision,
    refresh_account,
    refresh_due,
    snapshot,
)
from db import Fault, Settings, require
from harness_plugins import activity as clock
from harness_plugins.protocol import finish_reason, prompt_reason
from providers import AgentProvider, capabilities, default_files_capability
from tool_activity import ActivityKind, ToolActivity

FEATURES = (
    "shell_tool",
    "unified_exec",
    "multi_agent",
    "multi_agent_v2",
    "plugins",
    "apps",
    "browser_use",
    "in_app_browser",
    "computer_use",
    "view_image",
)


def environment(home, search, codex, auth: Path):
    home.mkdir(mode=0o700)
    if not allowed(auth):
        raise PermissionError
    if auth.is_file():
        dst = home / "auth.json"
        snapshot(auth, dst)
    (home / "config.toml").write_text(
        'sandbox_mode = "read-only"\napproval_policy = "on-request"\nproject_doc_max_bytes = 0\n'
    )
    config = {
        "cli_auth_credentials_store": "file",
        "sandbox_mode": "read-only",
        "approval_policy": "on-request",
        "project_doc_max_bytes": 0,
        "web_search": "live" if search else "disabled",
        "features": dict.fromkeys(FEATURES, False),
    }
    return dict(
        **isolated_env(),
        CODEX_HOME=str(home),
        CODEX_PATH=codex,
        CODEX_CONFIG=json.dumps(config),
        INITIAL_AGENT_MODE="read-only",
    )


WINDOW_FIELDS = {"PT5H": "five_hour", "P7D": "week"}


def quota_meters(data):
    pools = data.get("pools") if isinstance(data, dict) else None
    if not isinstance(pools, list):
        return []
    for pool in pools:
        if not isinstance(pool, dict) or pool.get("poolId") != "codex":
            continue
        meters = pool.get("meters")
        if pool.get("state") in ("available", "exhausted") and isinstance(meters, list):
            return meters
    return []


def readings(meters):
    values = {}
    now = datetime.now(UTC)
    for meter in meters:
        if not isinstance(meter, dict):
            continue
        used = meter.get("usedPercent")
        reset = meter.get("resetsAt")
        try:
            ttl = (
                min(180, (datetime.fromisoformat(reset) - now).total_seconds())
                if reset
                else 180
            )
            if ttl <= 0:
                continue
        except (TypeError, ValueError):
            continue
        if (
            isinstance(used, (int, float))
            and not isinstance(used, bool)
            and 0 <= used <= 100
            and meter.get("window") in tuple(WINDOW_FIELDS)
        ):
            values[meter["window"]] = (100 - used, ttl)
    return values


def quota(data):
    values = {k: v for k, (v, _) in readings(quota_meters(data)).items()}
    return "codex", values.get("PT5H"), values.get("P7D")


def options(response):
    return response.model_dump(by_alias=True, mode="json").get("configOptions") or []


def option(opts, *keys):
    return next(
        (x for x in opts if x.get("id") in keys or x.get("category") in keys), {}
    )


def efforts(opts):
    return option(opts, "reasoning_effort", "thought_level", "reasoningEffort")


def values(opt):
    from harness_plugins.catalog import choices

    return list(choices(opt.get("options")))


def _tool_kind(item: dict) -> ActivityKind | None:
    # Codex ACP reports MCP calls as "execute". Use the exact server/tool pair,
    # falling back to the canonical title if structured metadata is absent.
    raw = item.get("rawInput")
    if isinstance(raw, dict) and ("server" in raw or "tool" in raw):
        if (
            raw.get("server") == "curio-attachments"
            and raw.get("tool") == "read_attachment"
        ):
            return "attachment"
        return None
    if item.get("title") == "curio-attachments: read_attachment":
        return "attachment"
    if (
        item.get("kind") == "search"
        and item.get("name") in (None, "web_search")
        and not item.get("locations")
    ):
        return "search"
    return None


@dataclass
class _Turn:
    delta: Callable[[str], None]
    usage: Callable[[int, int], None]
    approve: Callable[[], Awaitable[bool]] | None
    model: str
    activity: Callable[[ActivityKind | None], None] | None
    tools: ToolActivity = field(default_factory=ToolActivity)
    error: str | None = None
    invocation: Any = None

    def tool_event(self, item: dict, search_enabled: bool) -> None:
        call_id = item.get("toolCallId")
        if not call_id:
            return
        before = self.tools.current
        kind = _tool_kind(item)
        if item.get("status") in ("completed", "failed"):
            # Terminal updates generally only carry the call ID and status.
            name = self.tools.name_for(call_id) or kind
            if (
                self.invocation
                and name == "attachment"
                and item["status"] == "completed"
            ):
                self.invocation.read_receipt()
            if (
                not self.invocation
                and search_enabled
                and name == "search"
                and item["status"] == "failed"
            ):
                self.error = self.error or "SEARCH_UNAVAILABLE"
            self.tools.finish(call_id)
        elif kind and (kind != "search" or search_enabled):
            self.tools.start(call_id, kind, kind)
        if self.activity and self.tools.current != before:
            self.activity(self.tools.current)


class Client:
    def __init__(self, search, provider):
        self.search = search
        self.provider = provider
        self.callbacks: dict[str, _Turn] = {}
        self.auth = "unknown"
        self.supports_image = False

    async def auth_status_update(self, **kwargs):
        self.auth = kwargs.get("state", "unknown")

    async def request_permission(self, options, session_id, tool_call, **kwargs):
        callback = self.callbacks.get(session_id)
        allow = next((o for o in options if o.kind == "allow_once"), None)
        if (
            callback
            and callback.invocation
            and allow
            and not getattr(tool_call, "locations", None)
        ):
            raw = getattr(tool_call, "raw_input", None)
            invocation = callback.invocation
            if isinstance(raw, dict) and (
                invocation.reader
                and raw.get("server") == "curio-attachments"
                and raw.get("tool") == "read_attachment"
                or raw.get("server") == "runtime"
                and raw.get("tool") in invocation.operation_names("")
            ):
                return RequestPermissionResponse.model_validate(
                    {"outcome": {"outcome": "selected", "optionId": allow.option_id}}
                )
        if (
            callback
            and self.search
            and tool_call.kind == "search"
            and getattr(tool_call, "name", None) in (None, "web_search")
            and not getattr(tool_call, "locations", None)
            and allow
            and callback.approve
            and await callback.approve()
            and self.callbacks.get(session_id) is callback
        ):
            return RequestPermissionResponse.model_validate(
                {"outcome": {"outcome": "selected", "optionId": allow.option_id}}
            )
        if callback and not callback.invocation:
            callback.error = "PERMISSION_DENIED"
        return RequestPermissionResponse.model_validate(
            {"outcome": {"outcome": "cancelled"}}
        )

    async def session_update(self, session_id, update, **kwargs):
        turn = self.callbacks.get(session_id)
        if turn is None:
            return
        item = update.model_dump(by_alias=True, mode="json")
        kind = item["sessionUpdate"]
        if kind == "agent_thought_chunk" and (item.get("content") or {}).get("text"):
            clock.progress()
        if kind == "agent_message_chunk":
            turn.delta(item["content"].get("text", ""))
        elif kind == "usage_update":
            turn.usage(item["used"], item["size"])
            if item["size"]:
                self.provider.windows[turn.model] = item["size"]
        elif kind in ("tool_call", "tool_call_update"):
            turn.tool_event(item, self.search)

    async def start(self, prefs):
        self.revision = auth_revision(self.provider.auth_file)
        self.tmp = tempfile.TemporaryDirectory(prefix="curio-")
        root = Path(self.tmp.name)
        self.cwd = root / "empty"
        self.cwd.mkdir()

        self.proc = await asyncio.create_subprocess_exec(
            *self.provider.selection.adapter_command(),
            stdin=-1,
            stdout=-1,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=self.cwd,
            env=environment(
                root / "home", self.search, self.provider.selection.command()[0], self.provider.auth_file
            ),
            start_new_session=os.name == "posix",
            limit=2**23,
        )
        conn: Any = acp.connect_to_agent(
            cast(Any, self),
            self.proc.stdin,
            self.proc.stdout,
            use_unstable_protocol=True,
        )
        self.conn = conn
        # SDK 1.1.0 prefixes ext_method calls with "_". Route only the missing quota method.
        original = conn._conn._handler

        async def route(method, params, notification):
            if method == "quota/status_update":
                self.provider.publish_quota(params or {})
                return None
            return await original(method, params, notification)

        conn._conn._handler = route
        init_resp = await conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )
        prompt_caps = getattr(
            getattr(init_resp, "agent_capabilities", None), "prompt_capabilities", None
        )
        self.supports_image = bool(getattr(prompt_caps, "image", False))

    async def close(self):
        if hasattr(self, "conn"):
            with suppress(Exception):
                await asyncio.wait_for(self.conn.close(), 2)
        if hasattr(self, "proc"):
            if os.name == "posix":
                with suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGTERM)
                try:
                    await asyncio.wait_for(self.proc.wait(), 2)
                except TimeoutError:
                    self.proc.kill()
                    await self.proc.wait()
            elif self.proc.returncode is None:
                with suppress(OSError):
                    killer = await asyncio.create_subprocess_exec(
                        "taskkill.exe",
                        "/PID",
                        str(self.proc.pid),
                        "/T",
                        "/F",
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    await asyncio.wait_for(killer.wait(), 5)
                with suppress(TimeoutError):
                    await asyncio.wait_for(self.proc.wait(), 2)
        if hasattr(self, "tmp"):
            with suppress(OSError):
                self.tmp.cleanup()


def auth_rejected(exc: Exception) -> bool:
    message = str(exc).lower()
    return bool(re.search(r"\b401\b", message)) or any(
        marker in message
        for marker in (
            "authentication required",
            "unauthorized",
            "invalid_grant",
            "refresh_token_reused",
            "refresh_token_expired",
        )
    )


class CodexAcpProvider(AgentProvider):
    harness_id = "codex"

    def __init__(self, tool_env: ToolEnv | None = None):
        super().__init__()
        self.tool_env = tool_env or ToolEnv.detect(Settings())
        self.reader_ready = False
        self.reader_vision = False
        self.clients = {}
        self.bindings = {}
        self.lock = asyncio.Lock()
        self.prefs = {}
        self.selection = Selection()
        self.applied = Selection()
        self.applied_auth_file = None
        self.program_problem: str | None = None
        self.app_auth_file = Settings().codex_home / "auth.json"
        self.auth_file = self.app_auth_file
        self.rotation_lock = asyncio.Lock()
        self.rotation_attempt = None
        self.rotation_retry = None
        self.auth_revision = None
        self.quota_epoch = 0
        self.meters = {}
        self.quota_windows = None
        self.expiry = None
        self.next_refresh = 0
        self.refresh_lock = asyncio.Lock()

    def update_reader(self, ready: bool):
        """Refresh independent parser support without touching Codex credentials."""
        self.reader_ready = ready
        if self.caps["connection_status"] != "connected":
            return
        files = self.tool_env.model_files_capability(vision=self.reader_vision)
        if ready:
            self.caps["files"] = self.tool_env.files_capability()
        else:
            native = files["native_image_extensions"]
            files["readable_extensions"] = list(native)
            self.caps["files"] = {
                **default_files_capability(False),
                "enabled": bool(native),
                "extensions": list(native),
            }
        for model in self.caps["models"]:
            model["files"] = files.copy()

    def sync_usage_fields(self):
        if self.quota_windows is not None:
            self.caps["supported_usage_fields"].update(
                {
                    field: key in self.quota_windows
                    for key, field in WINDOW_FIELDS.items()
                }
            )

    def publish_quota(self, data, *, complete=False):
        loop = asyncio.get_running_loop()
        meters = quota_meters(data)
        fresh = readings(meters)
        declared = {
            m["window"]
            for m in meters
            if isinstance(m, dict) and m.get("window") in tuple(WINDOW_FIELDS)
        }
        if not declared:
            return
        # Only a full, well-formed status can remove a window. Pushes may be partial.
        if complete and all(
            isinstance(m, dict) and isinstance(m.get("window"), str) for m in meters
        ):
            self.quota_windows = declared
            self.meters = {k: v for k, v in self.meters.items() if k in declared}
        elif self.quota_windows is not None:
            self.quota_windows.update(declared)
        self.sync_usage_fields()
        self.quota_epoch += 1
        for key, (value, ttl) in fresh.items():
            self.meters[key] = (value, loop.time() + ttl)
        self.broadcast_quota()

    def broadcast_quota(self):
        if self.expiry:
            self.expiry.cancel()
            self.expiry = None
        loop = asyncio.get_running_loop()
        self.meters = {k: v for k, v in self.meters.items() if v[1] > loop.time()}
        if self.meters:
            deadline = min(end for _, end in self.meters.values())
            self.expiry = loop.call_at(deadline, self.broadcast_quota)
        self.on_quota(
            "codex", *(self.meters.get(key, (None,))[0] for key in WINDOW_FIELDS)
        )

    def rotation_due(self, *, force=False):
        path = self.auth_file
        if not self.selection.valid() or path != self.app_auth_file:
            return False
        revision = auth_revision(path)
        if self.rotation_attempt:
            previous, deadline = self.rotation_attempt
            if previous == revision and asyncio.get_running_loop().time() < deadline:
                return False
        retry = self.rotation_retry and self.rotation_retry[0] == revision
        return refresh_due(path, force=force or bool(retry))

    async def rotate(self, revision, *, force=False):
        async with self.rotation_lock:
            path = self.auth_file
            if revision != auth_revision(path):
                return auth_revision(path) is not None
            if not self.rotation_due(force=force):
                return False
            loop = asyncio.get_running_loop()
            delay = 60
            if self.rotation_retry and self.rotation_retry[0] == revision:
                delay = max(60, min(3600, self.rotation_retry[1] * 2))
            self.rotation_retry = None
            try:
                await refresh_account(path.parent, self.selection)
            except (OSError, ValueError, TimeoutError, Fault):
                self.rotation_retry = (revision, delay)
            current = auth_revision(path)
            changed = current is not None and current != revision
            if changed:
                self.rotation_retry = None
            self.rotation_attempt = (current, loop.time() + (60 if changed else delay))
            return changed

    async def client(self, search):
        search_key = bool(search)
        async with self.lock:
            require(self.selection.valid(), "CODEX_UNREACHABLE", 503)
            c = self.clients.get(search_key)
            if c and c.proc.returncode is None and c.revision == auth_revision(self.auth_file):
                return c
            if c:
                if c.callbacks:
                    # Retire after the last concurrent answer has finished.
                    self.clients.pop(search_key)
                else:
                    await c.close()
            c = Client(search_key, self)
            try:
                await asyncio.wait_for(c.start(self.prefs), 15)
            except BaseException:
                await c.close()
                raise
            self.clients[search_key] = c
            return c

    async def _evict_client(self, search, failed_client):
        search_key = bool(search)
        removed = None
        async with self.lock:
            if self.clients.get(search_key) is failed_client:
                removed = self.clients.pop(search_key, None)
        if removed is not None:
            with suppress(Exception):
                await removed.close()

    def validate(self, m, e):
        require(not self.selection.blocked, "VERSION_REVOKED", 503)
        super().validate(m, e)

    def valid(self, sid):
        if sid not in self.bindings or not self.selection.valid():
            return False
        c = self.bindings[sid][0]
        return c.proc.returncode is None and c.revision == auth_revision(self.auth_file)

    async def open(self, search, *, mcp_servers=None):
        search_key = bool(search)
        servers = [
            McpServerStdio(
                name=m["name"],
                command=m["command"],
                args=list(m.get("args", [])),
                env=[
                    EnvVariable(name=e["name"], value=e["value"])
                    for e in m.get("env", [])
                ],
            )
            for m in (mcp_servers or [])
        ]
        last_exc: Exception | None = None
        for attempt in range(2):
            c = await self.client(search_key)
            try:
                s = await asyncio.wait_for(
                    c.conn.new_session(cwd=str(c.cwd), mcp_servers=servers), 20
                )
                self.bindings[s.session_id] = (c, options(s))
                return s.session_id
            except Exception as exc:  # evict dead ACP client and retry once
                last_exc = exc
                if auth_rejected(exc):
                    if attempt or not await self.rotate(c.revision, force=True):
                        raise
                    continue
                await self._evict_client(search_key, c)
                if attempt == 1:
                    raise
        assert last_exc is not None
        raise last_exc

    async def switch(self, sid, opt, value):
        c, _ = self.bindings[sid]
        res = await c.conn.set_config_option(
            session_id=sid, config_id=opt["id"], value=value
        )
        opts = options(res)
        self.bindings[sid] = (c, opts)
        return opts

    def needs_restart(self, prefs):
        return (
            self.auth_revision != auth_revision(self.auth_file)
            or self.applied_auth_file != self.auth_file
            or self.applied != self.selection
            or (self.applied.ready and not self.applied.valid())
        )

    async def check(self, prefs):
        if self.selection != self.applied or self.applied_auth_file != self.auth_file:
            self.rotation_attempt = self.rotation_retry = None
        if self.rotation_due():
            await self.rotate(auth_revision(self.auth_file))
        if self.needs_restart(prefs):
            await self.close()
        self.auth_revision = auth_revision(self.auth_file)
        self.applied_auth_file = self.auth_file
        self.applied = self.selection
        self.prefs = dict(prefs)
        if not self.selection.valid():
            self.caps = capabilities({}, None, None, "unknown", "disconnected")
            self.caps["connection_message"] = self.program_problem or (
                "请在 Codex 设置中检测本机程序和连接组件。"
            )
            return self.caps
        auth = "unknown"
        sid = None
        try:
            async with asyncio.timeout(45):
                c = await self.client(bool(prefs["search_enabled"]))
                for _ in range(20):
                    auth = (await c.conn.auth_status()).state
                    if auth != "unknown":
                        break
                    await asyncio.sleep(0.1)
                sid = await self.open(c.search)
                c = self.bindings[sid][0]
                self.auth_revision = c.revision
                auth = (await c.conn.auth_status()).state
                if auth == "unknown":
                    auth = c.auth
                opts = self.bindings[sid][1]
                model = option(opts, "model")
                default = efforts(opts).get("currentValue")
                matrix = {}
                for m in values(model):
                    opts = await self.switch(sid, model, m)
                    matrix[m] = values(efforts(opts))
                require(matrix, "MODEL_UNAVAILABLE", 503)
                self.reader_vision = c.supports_image
                self.caps = capabilities(
                    matrix,
                    model["currentValue"],
                    default,
                    auth,
                    files=default_files_capability(False),
                )
                self.update_reader(self.reader_ready)
                self.sync_usage_fields()
                await self.refresh()
        except Exception as exc:  # noqa: BLE001 - sanitize SDK and transport failures
            if auth_rejected(exc):
                auth = "unauthenticated"
            self.caps = capabilities(
                {},
                None,
                None,
                auth,
                "disconnected",
                files=default_files_capability(False),
            )
        finally:
            if sid:
                await self.release(sid)
        self.caps["supports_logout"] = True
        if self.caps["auth_status"] == "unauthenticated" or (
            self.caps["auth_status"] == "unknown" and self.auth_revision is None
        ):
            self.caps["auth_status"] = "unauthenticated"
            self.caps["connection_message"] = "请先登录 Codex，登录后即可提问。"
        return self.caps

    async def probe_auth(self, prefs, auth_file: Path) -> bool:
        if not allowed(auth_file) or not auth_file.is_file():
            return False
        if "check" in self.__dict__:
            saved_file, saved_caps, saved_rev = (
                self.auth_file,
                self.caps,
                self.auth_revision,
            )
            self.auth_file = auth_file
            try:
                caps = await self.check(prefs)
                return caps.get("auth_status") == "authenticated"
            finally:
                self.auth_file = saved_file
                self.caps = saved_caps
                self.auth_revision = saved_rev

        if not self.selection.valid():
            return False
        probe = CodexAcpProvider(self.tool_env)
        probe.auth_file = auth_file
        probe.prefs = dict(prefs)
        probe.selection = self.selection
        c = Client(False, probe)
        sid = None
        try:
            async with asyncio.timeout(20):
                await c.start(probe.prefs)
                auth = "unknown"
                for _ in range(20):
                    auth = (await c.conn.auth_status()).state
                    if auth != "unknown":
                        break
                    await asyncio.sleep(0.1)
                if auth == "unknown":
                    auth = c.auth
                if auth != "authenticated":
                    return False
                s = await asyncio.wait_for(
                    c.conn.new_session(cwd=str(c.cwd), mcp_servers=[]), 15
                )
                sid = s.session_id
                return True
        except Exception:  # noqa: BLE001 - sanitize all probe failures
            return False
        finally:
            if sid:
                with suppress(Exception):
                    await asyncio.wait_for(c.conn.close_session(session_id=sid), 3)
            await c.close()

    async def signed_out(self):
        self.auth_revision = None
        self.caps = capabilities({}, None, None, "unauthenticated", "disconnected",
                                 files=default_files_capability(False))
        self.caps["supports_logout"] = True
        self.caps["connection_message"] = "请先登录 Codex，登录后即可提问。"
        await self.close()
        return self.caps

    async def refresh(self):
        # HTTP reads, subscriptions and the periodic refresh share one account query.
        async with self.refresh_lock:
            if not self.selection.valid():
                return
            loop = asyncio.get_running_loop()
            if loop.time() < self.next_refresh:
                return
            self.next_refresh = loop.time() + 10
            epoch = self.quota_epoch
            try:
                c = next(x for x in self.clients.values() if x.proc.returncode is None)
                data = await asyncio.wait_for(
                    c.conn._conn.send_request("quota/status", {}), 6
                )
                if epoch == self.quota_epoch:
                    self.publish_quota(data, complete=True)
                if self.quota_windows and self.quota_windows <= self.meters.keys():
                    self.next_refresh = loop.time() + 30
            except Exception as exc:  # noqa: BLE001 - retain unexpired readings
                # Refresh outside the quota lock on the next idle pass.
                if auth_rejected(exc) and self.auth_revision and not self.rotation_retry:
                    self.rotation_retry = (self.auth_revision, 0)
                return

    async def generate(
        self,
        sid,
        model,
        effort,
        prompt,
        delta,
        usage,
        approve,
        *,
        images=None,
        activity=None,
    ):
        self.validate(model, effort)
        require(self.selection.valid(), "CODEX_UNREACHABLE", 503)
        c, opts = self.bindings[sid]
        turn = _Turn(delta, usage, approve, model, activity)
        c.callbacks[sid] = turn
        dispatched = False
        try:
            try:
                opts = await self.switch(sid, option(opts, "model"), model)
            except Exception as exc:
                if "session" in str(exc).lower() and (
                    "not found" in str(exc).lower() or "unknown" in str(exc).lower()
                ):
                    raise Fault("SESSION_LOST", 503) from None
                raise
            if effort is not None:
                opts = await self.switch(sid, efforts(opts), effort)
            require(
                option(opts, "model").get("currentValue") == model
                and efforts(opts).get("currentValue") == effort,
                "UNSUPPORTED_EFFORT",
                422,
            )
            blocks: list[Any] = [TextContentBlock(type="text", text=prompt)]
            for img in images or []:
                blocks.append(
                    ImageContentBlock(
                        type="image", data=img["data"], mime_type=img["mime_type"]
                    )
                )
            require(not self.selection.blocked, "VERSION_REVOKED", 503)
            dispatched = True
            reason = await prompt_reason(c.conn, session_id=sid, prompt=blocks)
            if turn.error:
                raise Fault(turn.error, 503)
            finish_reason(reason)
        except asyncio.CancelledError:
            with suppress(Exception):
                await asyncio.wait_for(c.conn.cancel(session_id=sid), 2)
            raise
        except Fault:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitize all SDK and transport failures
            if auth_rejected(exc):
                if await self.rotate(c.revision, force=True):
                    # Never replay a prompt once handed to the transport.
                    code = "CODEX_UNREACHABLE" if dispatched else "SESSION_LOST"
                    raise Fault(code, 503) from None
                self.caps["auth_status"] = "unauthenticated"
                self.caps["connection_status"] = "disconnected"
                self.caps["connection_message"] = "请重新登录 Codex。"
            msg = str(exc).lower()
            code = turn.error or (
                "SEARCH_UNAVAILABLE"
                if "search" in msg and c.search
                else "CONTEXT_FULL"
                if "context" in msg and ("length" in msg or "window" in msg)
                else "CODEX_UNREACHABLE"
            )
            raise Fault(code, 503) from None
        finally:
            c.callbacks.pop(sid, None)
            if activity and turn.tools.current is not None:
                activity(None)
            if not c.callbacks and c not in self.clients.values():
                await c.close()

    async def release(self, sid):
        binding = self.bindings.pop(sid, None)
        if binding:
            with suppress(Exception):
                await asyncio.wait_for(binding[0].conn.close_session(session_id=sid), 3)

    async def close(self):
        for c in self.clients.values():
            await c.close()
        self.windows.clear()
        self.quota_epoch += 1
        self.next_refresh = 0
        self.meters.clear()
        self.quota_windows = None
        self.caps["supported_usage_fields"].update(dict.fromkeys(WINDOW_FIELDS.values(), True))
        self.broadcast_quota()
        self.clients.clear()
        self.bindings.clear()

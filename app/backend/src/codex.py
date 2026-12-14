import asyncio
import json
import os
import shutil
import signal
import tempfile
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import acp
from acp.schema import ClientCapabilities, RequestPermissionResponse, TextContentBlock

from db import ROOT, Fault, require
from providers import AgentProvider, capabilities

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


def environment(home, search, codex):
    home.mkdir(mode=0o700)
    auth = Path.home() / ".codex/auth.json"
    if auth.is_file():
        dst = home / "auth.json"
        shutil.copyfile(auth, dst)
        dst.chmod(0o400)
    (home / "config.toml").write_text(
        'sandbox_mode = "read-only"\napproval_policy = "on-request"\nproject_doc_max_bytes = 0\n'
    )
    config = {
        "sandbox_mode": "read-only",
        "approval_policy": "on-request",
        "project_doc_max_bytes": 0,
        "web_search": "live" if search else "disabled",
        "features": dict.fromkeys(FEATURES, False),
    }
    env = {
        k: v
        for k, v in os.environ.items()
        if k.lower().endswith("_proxy")
        or k
        in (
            "PATH",
            "HOME",
            "USER",
            "LANG",
            "SYSTEMROOT",
            "SSL_CERT_FILE",
            "NODE_EXTRA_CA_CERTS",
        )
    }
    return dict(
        **env,
        CODEX_HOME=str(home),
        CODEX_PATH=codex,
        CODEX_CONFIG=json.dumps(config),
        INITIAL_AGENT_MODE="read-only",
    )


def readings(data):
    pool = next((x for x in data.get("pools", []) if x.get("poolId") == "codex"), {})
    values = {}
    now = datetime.now(UTC)
    if pool.get("state") == "available":
        for meter in pool.get("meters", []):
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
                type(used) in (int, float)
                and 0 <= used <= 100
                and meter.get("window") in ("PT5H", "P7D")
            ):
                values[meter["window"]] = (100 - used, ttl)
    return values


def quota(data):
    values = {k: v for k, (v, _) in readings(data).items()}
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
    return [v["value"] for g in opt.get("options", []) for v in g.get("options", [g])]


def adapter_path(prefs) -> str | None:
    """Resolve at startup/recheck only. Never persist a machine-specific fallback."""
    explicit = prefs.get("acp_adapter_path")
    if explicit:
        return shutil.which(explicit) if Path(explicit).is_absolute() else None
    dirs = [entry for entry in os.get_exec_path() if Path(entry).is_absolute()]
    for folder in (ROOT, ROOT.parents[1] / "experiments" / "acp-verify"):
        dirs.append(str(folder / "node_modules" / ".bin"))
    return shutil.which("codex-acp", path=os.pathsep.join(dirs))


class Client:
    def __init__(self, search, provider):
        self.search = search
        self.provider = provider
        self.callbacks = {}
        self.errors = {}
        self.searches = set()
        self.auth = "unknown"

    async def auth_status_update(self, **kwargs):
        self.auth = kwargs.get("state", "unknown")

    async def request_permission(self, options, session_id, tool_call, **kwargs):
        callback = self.callbacks.get(session_id)
        allow = next((o for o in options if o.kind == "allow_once"), None)
        if (
            callback
            and self.search
            and tool_call.kind == "search"
            and allow
            and await callback[2]()
        ):
            return RequestPermissionResponse.model_validate(
                {"outcome": {"outcome": "selected", "optionId": allow.option_id}}
            )
        self.errors[session_id] = "PERMISSION_DENIED"
        return RequestPermissionResponse.model_validate(
            {"outcome": {"outcome": "cancelled"}}
        )

    async def session_update(self, session_id, update, **kwargs):
        if session_id not in self.callbacks:
            return
        delta, usage, _, model = self.callbacks[session_id]
        item = update.model_dump(by_alias=True, mode="json")
        kind = item["sessionUpdate"]
        if kind == "agent_message_chunk":
            delta(item["content"].get("text", ""))
        elif kind == "usage_update":
            usage(item["used"], item["size"])
            if item["size"]:
                self.provider.windows[model] = item["size"]
        elif kind in ("tool_call", "tool_call_update"):
            key = (session_id, item.get("toolCallId"))
            if item.get("kind") == "search" and self.search:
                self.searches.add(key)
            if key in self.searches and item.get("status") == "failed":
                self.errors[session_id] = "SEARCH_UNAVAILABLE"

    async def start(self, prefs):
        self.tmp = tempfile.TemporaryDirectory(prefix="curiotree-")
        root = Path(self.tmp.name)
        self.cwd = root / "empty"
        self.cwd.mkdir()

        def binary(key, name):
            path = prefs.get(key) or shutil.which(name)
            if not path or not Path(path).is_absolute():
                raise OSError
            return path

        self.proc = await asyncio.create_subprocess_exec(
            prefs["acp_adapter_path"],
            stdin=-1,
            stdout=-1,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=self.cwd,
            env=environment(root / "home", self.search, binary("codex_path", "codex")),
            start_new_session=True,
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
        await conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(),
        )

    async def close(self):
        if hasattr(self, "conn"):
            with suppress(Exception):
                await asyncio.wait_for(self.conn.close(), 2)
        if hasattr(self, "proc"):
            if os.name == "posix":
                with suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGTERM)
            elif self.proc.returncode is None:
                self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 2)
            except TimeoutError:
                self.proc.kill()
                await self.proc.wait()
        if hasattr(self, "tmp"):
            self.tmp.cleanup()


def auth_revision():
    try:
        stat = (Path.home() / ".codex/auth.json").stat()
        return stat.st_mtime_ns, stat.st_size, stat.st_ino
    except OSError:
        return None


class CodexAcpProvider(AgentProvider):
    def __init__(self):
        super().__init__()
        self.clients = {}
        self.bindings = {}
        self.lock = asyncio.Lock()
        self.prefs = {}
        self.auth_revision = None
        self.quota_epoch = 0
        self.meters = {}
        self.expiry = None
        self.next_refresh = 0
        self.refresh_lock = asyncio.Lock()

    def publish_quota(self, data):
        loop = asyncio.get_running_loop()
        fresh = readings(data)
        if not fresh:
            return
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
            "codex", *(self.meters.get(key, (None,))[0] for key in ("PT5H", "P7D"))
        )

    async def client(self, search):
        async with self.lock:
            c = self.clients.get(search)
            if c and c.proc.returncode is None:
                return c
            if c:
                await c.close()
            c = Client(search, self)
            try:
                await asyncio.wait_for(c.start(self.prefs), 15)
            except BaseException:
                await c.close()
                raise
            self.clients[search] = c
            return c

    def valid(self, sid):
        return sid in self.bindings and self.bindings[sid][0].proc.returncode is None

    async def open(self, search):
        c = await self.client(search)
        s = await asyncio.wait_for(
            c.conn.new_session(cwd=str(c.cwd), mcp_servers=[]), 20
        )
        self.bindings[s.session_id] = (c, options(s))
        return s.session_id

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
            self.auth_revision != auth_revision()
            or self.prefs.get("codex_path") != prefs.get("codex_path")
            or self.prefs.get("acp_adapter_path") != adapter_path(prefs)
        )

    async def check(self, prefs):
        if self.needs_restart(prefs):
            await self.close()
        self.auth_revision = auth_revision()
        path = adapter_path(prefs)
        self.prefs = {**prefs, "acp_adapter_path": path}
        if not path:
            self.caps = capabilities({}, None, None, "unknown", "disconnected")
            self.caps["connection_message"] = (
                "指定的 ACP 适配器不可执行，请检查路径或清空后重新检测。"
                if prefs.get("acp_adapter_path")
                else "未找到 codex-acp，请安装 ACP 适配器或指定可执行文件路径后重新检测。"
            )
            return self.caps
        auth = "unknown"
        sid = None
        try:
            async with asyncio.timeout(25):
                c = await self.client(bool(prefs["search_enabled"]))
                for _ in range(20):
                    auth = (await c.conn.auth_status()).state
                    if auth != "unknown":
                        break
                    await asyncio.sleep(0.1)
                sid = await self.open(c.search)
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
                self.caps = capabilities(matrix, model["currentValue"], default, auth)
                await self.refresh()
        except Exception:  # noqa: BLE001 - sanitize all SDK and transport failures
            self.caps = capabilities({}, None, None, auth, "disconnected")
        finally:
            if sid:
                await self.release(sid)
        return self.caps

    async def refresh(self):
        # HTTP reads, subscriptions and the periodic refresh share one account query.
        async with self.refresh_lock:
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
                    self.publish_quota(data)
                if len(self.meters) == 2:
                    self.next_refresh = loop.time() + 30
            except Exception:  # noqa: BLE001 - transient transport failure; keep unexpired readings
                return

    async def generate(self, sid, model, effort, prompt, delta, usage, approve):
        self.validate(model, effort)
        c, opts = self.bindings[sid]
        c.callbacks[sid] = (delta, usage, approve, model)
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
            res = await c.conn.prompt(
                session_id=sid, prompt=[TextContentBlock(type="text", text=prompt)]
            )
            if sid in c.errors:
                raise Fault(c.errors[sid], 503)
            require(res.stop_reason == "end_turn", "CODEX_UNREACHABLE", 503)
        except asyncio.CancelledError:
            with suppress(Exception):
                await asyncio.wait_for(c.conn.cancel(session_id=sid), 2)
            raise
        except Fault:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitize all SDK and transport failures
            msg = str(exc).lower()
            code = c.errors.get(
                sid,
                "SEARCH_UNAVAILABLE"
                if "search" in msg and c.search
                else "CONTEXT_FULL"
                if "context" in msg and ("length" in msg or "window" in msg)
                else "CODEX_UNREACHABLE",
            )
            raise Fault(code, 503) from None
        finally:
            c.callbacks.pop(sid, None)
            c.errors.pop(sid, None)
            c.searches = {k for k in c.searches if k[0] != sid}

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
        self.broadcast_quota()
        self.clients.clear()
        self.bindings.clear()

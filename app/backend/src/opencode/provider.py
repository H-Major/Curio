"""The OpenCode Harness and connection-specific execution boundary."""

import asyncio
import json
import re
import tempfile
import time
from collections.abc import Callable
from contextlib import nullcontext, suppress
from dataclasses import dataclass, field
from pathlib import Path

from codex_programs.models import Candidate
from codex_programs.paths import data_root, fingerprint
from db import Fault, execution_context, now, remote_request, require, uid
from harness_versions import storage
from harness_versions.catalog import Catalog
from harness_versions.metadata import digest
from harness_versions.models import File, History, Source
from private_files import is_link, write_private
from providers import AgentProvider, capabilities, default_files_capability
from reader_broker import ReaderBroker
from sandbox.policy import Plan, Sandbox, Target, identity

from . import desktop
from .client import Client, check_protocol, classify
from .connection import Connection
from .efforts import options, selected_levels
from .models import GoUsage, fields
from .runtime import (
    READER,
    SEARCH,
    UNAVAILABLE,
    Runtime,
    locate,
)


@dataclass(frozen=True)
class Binding:
    connection: Connection
    client: Client
    native: str
    model: str
    tool: str | None
    token: str | None = field(repr=False)
    plan: Plan


class OpenCodeAcpProvider(AgentProvider):
    harness_id = "opencode"

    def __init__(
        self,
        data: Path,
        broker: ReaderBroker | None = None,
        *,
        sandbox: Sandbox | None = None,
        catalog: Catalog | None = None,
    ):
        super().__init__()
        self.broker = broker
        self.root = data.absolute() / "opencode-home"
        self.catalog = catalog or Catalog(data)
        self.scope = data_root(data).name
        self.histories: dict[str, History] = {}
        self.history = History()
        self.managed: File | None = None
        self.source: Source = "auto"
        self.manifest = self.root / "connections.json"
        self.profiles = self.root / "profiles"
        self.path = ""
        self.desktop_identity = ""
        self.desktop_candidate: Candidate | None = None
        self.version = None
        self.program_error = None
        self.enabled = False
        self.connections: dict[str, Connection] = {}
        self.models: dict[str, dict] = {}
        self.bindings: dict[str, Binding] = {}
        self.target = (sandbox or Sandbox(data)).register(self.harness_id)
        self.target.on_change = self.retire
        self.target.enabled = lambda: self.enabled
        self.target.recheck = self.recheck_program
        self.inflight: set[str] = set()
        self.cleaners: set[asyncio.Task] = set()
        self.operation = asyncio.Lock()
        self.probes = asyncio.Semaphore(3)
        self.lan_allowed: Callable[[], bool] = lambda: False
        self.on_usage = lambda: None
        self.on_capabilities = lambda: None
        self.login: asyncio.Task | None = None
        self.sync()

    @property
    def revoked(self):
        return bool(self.version and ("opencode", self.version) in self.catalog.denied)

    @property
    def program_source(self):
        if self.managed:
            return "app"
        if self.desktop_identity:
            return "desktop"
        return "manual" if self.path else "path"

    def shared(self, c: Connection) -> bool:
        return bool(
            self.target.lan_allowed
            and self.lan_allowed()
            and self.enabled
            and self.version
            and not self.program_error
            and not self.revoked
            and not c.retired
            and self.connections.get(c.id) is c
            and c.enabled
            and c.profile["lan_enabled"]
            and not c.error
        )

    def authorize(self, c: Connection):
        require(not self.revoked, "VERSION_REVOKED", 503)
        if remote_request.get():
            require(self.shared(c), "PERMISSION_DENIED", 403)

    def retire(self):
        """Drop idle old sessions immediately, drain calls already in progress."""
        if self.bindings or any(c.clients for c in self.connections.values()):
            task = asyncio.create_task(self.cleanup(), context=execution_context())
            self.cleaners.add(task)
            task.add_done_callback(self.cleaners.discard)

    async def cleanup(self):
        for sid, binding in list(self.bindings.items()):
            if binding.plan != self.target.plan and sid not in self.inflight:
                if self.broker:
                    self.broker.revoke_session_token(binding.token)
                await self.release(sid)
        for c in list(self.connections.values()):
            async with c.lock:
                for key, client in list(c.clients.items()):
                    if key[0] != self.target.plan and not client.sessions:
                        del c.clients[key]
                        await client.close()

    def sync(self):
        usable = (
            self.enabled
            and self.version
            and not self.program_error
            and not self.revoked
        )
        tools = bool(
            usable
            and self.version
            and tuple(map(int, self.version.split("."))) >= (2, 5, 1)
        )
        files = default_files_capability(False)
        reader = None
        if tools and self.broker and self.broker.ready:
            env = self.broker.tool_env
            reader = env.model_files_capability(vision=False)
            files = env.files_capability()
            files["extensions"] = reader["readable_extensions"]
        self.models = {}
        for c in self.connections.values():
            if not c.enabled:
                continue
            for entry in c.models.values():
                model = entry.copy()
                if model["native_id"] in c.profile.get("effort_overrides", {}):
                    model["original_efforts"] = [o["value"] for o in entry["efforts"]]
                    model["efforts"] = options(selected_levels(c.profile, entry))
                    model["effort_source"] = "manual"
                supports_tools = model.pop("supports_tools") and tools
                model.update(
                    available=bool(usable and not c.error),
                    lan_enabled=c.profile["lan_enabled"],
                    search_available=supports_tools,
                )
                if supports_tools and reader:
                    model["files"] = reader
                self.models[model["id"]] = model
        supported = any(
            m["available"] and m["search_available"] for m in self.models.values()
        )
        self.windows = {
            key: m["context_window"] or 8192 for key, m in self.models.items()
        }
        self.caps = capabilities(
            {},
            None,
            None,
            "unknown",
            "connected" if usable else "disconnected",
            files=files if supported else default_files_capability(False),
        )
        self.caps.update(
            connection_message=None if usable else "请在 Harness 设置中连接 OpenCode",
            models=list(self.models.values()),
            supported_usage_fields=fields(),
            search_available=supported,
        )

    def save(self):
        require(
            not is_link(self.root) and not is_link(self.manifest),
            "OPENCODE_ISOLATION",
            503,
        )
        write_private(
            self.manifest,
            {
                "enabled": self.enabled,
                "path": self.path,
                "desktop_identity": self.desktop_identity,
                "download_source": self.source,
                "programs": {
                    k: v.model_dump()
                    for k, v in {**self.histories, self.scope: self.history}.items()
                },
                "connections": [c.profile for c in self.connections.values()],
            },
        )
        self.sync()
        self.on_capabilities()

    async def recheck_program(self):
        """Recheck the program after a file or sandbox change, without credentials."""
        if not self.enabled or self.operation.locked():
            return
        async with self.operation:
            old = self.version, self.program_error, self.target.plan
            await self.check_program()
            if self.version:
                for c in self.connections.values():
                    c.runtime.binary = self.binary
            else:
                self.target.program_id = identity(self.target.binary)
                self.target.invalidate()
            if old != (self.version, self.program_error, self.target.plan):
                self.sync()
                self.on_capabilities()

    async def check_program(self):
        try:
            await self.detect()
        except (Fault, OSError) as exc:
            self.version = None
            self.managed = None
            self.program_error = exc.code if isinstance(exc, Fault) else UNAVAILABLE
            await self.offer_desktop(self.path)

    async def inspect_desktop(
        self, binary: Path, *, expected: str | None = None, confirm=False
    ):
        """Inspect without selecting the program or giving it any provider credentials."""
        try:
            key = fingerprint(binary)
            token = digest([self.catalog.nonce, key])
            if expected:
                require(token == expected, "PROGRAM_CHANGED")
            # Signature verification can take several seconds on Windows. Reuse
            # it only for this process's unchanged, already confirmed executable.
            if confirm or not self.version or key != self.desktop_identity:
                await desktop.verify(binary)
            require(fingerprint(binary) == key, "PROGRAM_CHANGED")
            target = Target(self.target.owner, self.harness_id)
            await target.select(binary)
            mode = target.plan.mode
            with tempfile.TemporaryDirectory(prefix="curiotree-desktop-") as folder:
                runtime = Runtime(binary, Path(folder) / "probe", target=target)
                version = await runtime.version()
                if confirm and ("opencode", version) not in self.catalog.denied:
                    await check_protocol(runtime)
            require(
                not target.changed and fingerprint(binary) == key, "PROGRAM_CHANGED"
            )
            require(target.plan.mode == mode, "SANDBOX_CHECK_FAILED", 503)
            return Candidate(
                candidate_id=token, path=str(binary), source="desktop", version=version
            )
        except Fault:
            raise
        except TimeoutError:
            raise Fault("PROGRAM_TIMEOUT", 503) from None
        except Exception:  # noqa: BLE001 - do not expose installer paths or probe output
            raise Fault("OPENCODE_VERSION", 422) from None

    async def offer_desktop(self, preferred: str = ""):
        self.desktop_candidate = None
        if self.program_error not in (
            "OPENCODE_MISSING",
            "OPENCODE_VERSION",
            "PROGRAM_CHANGED",
        ):
            return
        seen: set[Path] = set()
        for entry in (preferred, *desktop.roots()):
            if not entry:
                continue
            binary = locate(self.root, str(entry))
            if not binary or not desktop.is_sidecar(binary) or binary in seen:
                continue
            seen.add(binary)
            try:
                candidate = await self.inspect_desktop(binary)
            except Fault as exc:
                self.program_error = exc.code
                if exc.code in ("OPENCODE_VERSION", "PROGRAM_TIMEOUT"):
                    continue
                return
            if ("opencode", candidate.version) not in self.catalog.denied:
                self.desktop_candidate = candidate
                return

    async def cli_version(self, binary: Path, managed: File | None, *, automatic: bool):
        """An incompatible CLI must not hide a working CLI later on PATH."""
        seen = set()
        while True:
            candidate = Target(self.target.owner, self.harness_id)
            await candidate.select(binary)
            if managed and ("opencode", managed.package.version) in self.catalog.denied:
                return binary, managed.package.version
            try:
                version = await Runtime(
                    binary, self.root / "probe", target=candidate
                ).version()
            except (Fault, OSError) as exc:
                if isinstance(exc, TimeoutError):
                    raise Fault("PROGRAM_TIMEOUT", 503) from None
                if not isinstance(exc, Fault):
                    raise Fault(UNAVAILABLE, 503) from None
                if exc.code != "OPENCODE_VERSION":
                    raise
                seen.add(binary)
                if automatic and not managed:
                    other = locate(self.root, skip=seen)
                    if other:
                        binary = other
                        continue
                raise
            require(not candidate.changed, "OPENCODE_CHANGED", 409)
            return binary, version

    async def detect(self, path=None, *, candidate_id=None):
        require(not is_link(self.root), "OPENCODE_ISOLATION", 503)
        chosen = self.path if path is None else path
        current = self.history.current.files.get("opencode") if not chosen else None
        managed = None
        if current:
            managed = await asyncio.to_thread(
                storage.identify, self.root, self.catalog, "opencode", current.directory
            )
            require(managed == current, "INSTALL_INTEGRITY", 503)
            binary = storage.entry(self.root, "opencode", current.directory)
        else:
            binary = locate(self.root, chosen)
            if (
                binary
                and not chosen
                and binary == storage.entry(self.root, "opencode", "legacy")
            ):
                managed = await asyncio.to_thread(
                    storage.identify, self.root, self.catalog, "opencode", "legacy"
                )
        if candidate_id:
            require(binary and desktop.is_sidecar(binary), "PROGRAM_CHANGED")
        if not binary:
            raise Fault("OPENCODE_MISSING", 503)
        if path is None and self.desktop_identity:
            require(desktop.is_sidecar(binary), "PROGRAM_CHANGED")
        # A failed attempt to change the CLI must leave the old selection intact.
        desktop_key = ""
        if desktop.is_sidecar(binary):
            desktop_key = fingerprint(binary)
            if path is None:
                require(self.desktop_identity == desktop_key, "PROGRAM_CHANGED")
            info = await self.inspect_desktop(
                binary,
                expected=candidate_id,
                confirm=path is not None
                or self.target.binary != binary
                or self.target.changed,
            )
            version = info.version
            require(fingerprint(binary) == desktop_key, "PROGRAM_CHANGED")
        else:
            binary, version = await self.cli_version(
                binary, managed, automatic=not chosen
            )
        if managed:
            require(managed.package.version == version, "INSTALL_INTEGRITY", 503)
        if path is not None:
            require(
                ("opencode", version) not in self.catalog.denied, "VERSION_REVOKED", 422
            )
        await self.target.select(binary)
        self.binary = binary
        self.version = version
        self.managed = managed
        self.desktop_identity = desktop_key
        self.desktop_candidate = None
        self.program_error = "VERSION_REVOKED" if self.revoked else None
        return binary

    def connection(self, profile):
        require(re.fullmatch("[0-9a-f-]{36}", profile["id"]), UNAVAILABLE, 503)
        directory = self.profiles / profile["id"]
        require(
            not any(is_link(p) for p in (self.root, self.profiles, directory)),
            "OPENCODE_ISOLATION",
            503,
        )
        runtime = Runtime(self.binary, directory, target=self.target)
        connection = Connection(runtime, profile)
        runtime.authorize = lambda: self.authorize(connection)
        return connection

    async def check(self, prefs):
        # Do not launch an optional executable during startup until opted in.
        if not self.manifest.is_file():
            return self.caps
        require(
            not is_link(self.root) and not is_link(self.manifest),
            "OPENCODE_ISOLATION",
            503,
        )
        saved = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.path = saved.get("path", "")
        self.desktop_identity = saved.get("desktop_identity", "")
        self.enabled = bool(saved["enabled"])
        source = saved.get("download_source", "auto")
        if source in ("auto", "domestic_first", "official"):
            self.source = source
        self.histories = {
            k: History.model_validate(v) for k, v in saved.get("programs", {}).items()
        }
        self.history = self.histories.get(self.scope, History())
        if not self.enabled and not self.path:
            current = self.history.current.files.get("opencode")
            directory = current.directory if current else "legacy"
            known = await asyncio.to_thread(
                storage.identify, self.root, self.catalog, "opencode", directory
            )
            if known and (current is None or known == current):
                self.managed = known
                self.binary = storage.entry(self.root, "opencode", directory)
                self.version = known.package.version
                self.program_error = "VERSION_REVOKED" if self.revoked else None
        if self.enabled:
            await self.check_program()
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
        self.on_capabilities()

    def resolve(self, model):
        require(not self.revoked, "VERSION_REVOKED", 503)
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
        self.authorize(connection)
        return connection, item

    def validate(self, m, e):
        _, item = self.resolve(m)
        require(
            e is None or any(o["value"] == e for o in item["efforts"]),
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
        if c and self.shared(c):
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
        if (
            self.enabled
            and not self.program_error
            and not self.revoked
            and not self.operation.locked()
        ):
            await asyncio.gather(
                *(
                    c.refresh_usage()
                    for c in list(self.connections.values())
                    if not remote_request.get() or self.shared(c)
                )
            )
            self.sync()
            self.on_usage()

    async def open(self, search, *, mcp_servers=None):
        raise Fault("MODEL_UNAVAILABLE", 422)

    async def open_for(self, model, search, *, mcp_servers=None):
        c, item = self.resolve(model)
        token = None
        sock = None
        tool = SEARCH if search else None
        if mcp_servers:
            require(not search, "PERMISSION_DENIED", 403)
            if not self.broker or not item["files"]["readable_extensions"]:
                raise Fault("FILE_READER_UNAVAILABLE", 422)
            token = self.broker.verified_token(mcp_servers)
            sock = self.broker.sock_path
            tool = READER
        elif search:
            require(item["search_available"], "SEARCH_UNAVAILABLE", 503)
        try:
            client, native = await c.open(tool, sock)
        except Fault:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitize provider data at the adapter boundary
            raise Fault(classify(exc), 503) from None
        sid = uid()
        plan = getattr(getattr(client, "runtime", None), "plan", self.target.plan)
        self.bindings[sid] = Binding(c, client, native, model, tool, token, plan)
        if plan != self.target.plan:
            self.retire()
        return sid

    def valid(self, sid):
        item = self.bindings.get(sid)
        return bool(
            item
            and not self.revoked
            and item.plan == self.target.plan
            and not self.target.changed
            and not item.connection.retired
            and item.client.alive
            and item.native in item.client.sessions
        )

    def compatible(self, sid, model):
        return self.valid(sid) and self.bindings[sid].model == model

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
        require(not images, "FILE_READER_UNAVAILABLE", 422)
        await self.target.owner.ensure()
        self.resolve(model)
        require(self.compatible(sid, model), "SESSION_LOST", 409)
        binding = self.bindings[sid]
        c = binding.connection

        def authorize():
            self.validate(model, effort)
            require(binding.plan == self.target.authorize(), "SESSION_LOST", 409)
            current = self.models[model]
            if binding.tool == SEARCH:
                require(current["search_available"], "SEARCH_UNAVAILABLE", 503)
            elif binding.tool == READER:
                require(
                    self.broker
                    and self.broker.ready
                    and current["files"]["readable_extensions"],
                    "FILE_READER_UNAVAILABLE",
                    422,
                )

        self.inflight.add(sid)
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
            authorize()
            route = (
                self.broker.native_session(
                    binding.client.channel, binding.native, binding.token
                )
                if binding.token and self.broker
                else nullcontext()
            )
            with route, self.target.active(binding.plan):
                await binding.client.generate(
                    binding.native,
                    item["native_id"],
                    effort,
                    prompt,
                    delta,
                    usage,
                    authorize,
                    activity=activity,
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
        finally:
            self.inflight.discard(sid)
            if binding.plan != self.target.plan:
                self.retire()

    async def release(self, sid):
        if entry := self.bindings.pop(sid, None):
            await entry.client.release(entry.native)

    async def close(self):
        if self.login:
            self.login.cancel()
            with suppress(asyncio.CancelledError):
                await self.login
        await asyncio.gather(*self.cleaners, return_exceptions=True)
        await asyncio.gather(*(c.close() for c in self.connections.values()))
        self.connections.clear()
        self.bindings.clear()
        self.enabled = False
        self.sync()

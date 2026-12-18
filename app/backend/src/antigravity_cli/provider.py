"""Antigravity registration, connection catalog, and per-node process lifetime."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from codex_programs.paths import data_root
from db import Fault, execution_context, remote_request, require, uid
from harness_versions.catalog import Catalog
from harness_versions.models import History
from providers import AgentProvider, capabilities, default_files_capability
from reader_broker import ReaderBroker
from sandbox.policy import Sandbox

from . import programs
from .client import Client, classify
from .profiles import (
    AUTH,
    CHANGED,
    HARNESS,
    MISSING,
    STORE,
    UNAVAILABLE,
    Connection,
    Quota,
    Settings,
    fields,
)
from .runtime import Runtime, check_google, credential_home


@dataclass(frozen=True)
class Binding:
    connection: Connection
    client: Client
    model: str


class AntigravityProvider(AgentProvider):
    harness_id = HARNESS
    unavailable_code = UNAVAILABLE

    def __init__(
        self,
        data: Path,
        broker: ReaderBroker | None = None,
        *,
        sandbox: Sandbox | None = None,
        catalog: Catalog | None = None,
    ):
        super().__init__()
        self.root = data.absolute() / "antigravity-home" / data_root(data).name
        self.settings = Settings()
        self.broker = broker
        self.catalog = catalog or Catalog(data, antigravity=True)
        self.candidates: dict[str, programs.Candidate] = {}
        self.scanned = False
        self.program: programs.Candidate | None = None
        self.error: str | None = MISSING
        self.connections: dict[str, Connection] = {}
        self.bindings: dict[str, Binding] = {}
        self.models: dict[str, dict] = {}
        self.inflight: set[str] = set()
        self.refreshing: set[str] = set()
        self.cleaners: set[asyncio.Task] = set()
        self.operation = asyncio.Lock()
        self.probes = asyncio.Semaphore(2)
        self.target = (sandbox or Sandbox(data)).register(HARNESS)
        self.target.enabled = lambda: self.program is not None
        self.target.recheck = self.recheck_program
        self.target.on_change = self.retire
        self.catalog.notify = self.changed
        self.lan_allowed: Callable[[], bool] = lambda: False
        self.on_capabilities = lambda: None
        self.on_usage = lambda: None
        self.sync()

    @property
    def ready(self):
        return bool(
            self.program
            and self.program.current
            and not self.error
            and not self.revoked
            and not self.target.changed
            and self.target.plan.mode != "blocked"
        )

    @property
    def revoked(self):
        return bool(
            self.program and (HARNESS, self.program.version) in self.catalog.denied
        )

    def selected(self):
        require(not self.revoked, "VERSION_REVOKED", 503)
        if not self.program or not self.ready:
            raise Fault(self.error or "PROGRAM_CHANGED", 409)
        return self.program

    def shared(self, c: Connection):
        return bool(
            self.lan_allowed()
            and self.target.lan_allowed
            and self.ready
            and c.profile.enabled
            and not c.error
            and self.connections.get(c.id) is c
        )

    def authorize(self, c: Connection):
        if remote_request.get():
            require(self.shared(c), "PERMISSION_DENIED", 403)
        require(self.connections.get(c.id) is c and c.profile.enabled, CHANGED, 409)
        self.selected()
        self.target.authorize()

    def retire(self):
        """A changed isolation policy takes effect at the next tool-free boundary."""
        for sid in list(self.bindings):
            if sid not in self.inflight and not self.valid(sid):
                task = asyncio.create_task(
                    self.release(sid), context=execution_context()
                )
                self.cleaners.add(task)
                task.add_done_callback(self.cleaners.discard)

    def sync(self):
        ready = self.ready
        reader = self.broker.tool_env if self.broker and self.broker.ready else None
        self.models = {}
        aliases = [
            c.profile.alias for c in self.connections.values() if c.profile.enabled
        ]
        for c in self.connections.values():
            if not c.profile.enabled:
                continue
            label = c.profile.alias
            if aliases.count(label) > 1:
                label += f" · {c.id[:6]}"
            source = "Google" if c.profile.source == "google" else "Gemini API Key"
            for key, entry in c.models.items():
                receipt = c.profile.verified_tools.get(entry["native_id"])
                if (
                    not self.program
                    or not receipt
                    or receipt.program != self.program.key
                    or c.error
                    or not ready
                ):
                    receipt = None
                model = entry.copy()
                model.update(
                    connection_label=label,
                    label=f"{entry['label']}（{label} · {source}）",
                    available=bool(ready and not c.error),
                    search_available=bool(receipt and receipt.search),
                    files=reader.model_files_capability(vision=False)
                    if receipt and receipt.read and reader
                    else {
                        "vision": False,
                        "native_image_extensions": [],
                        "readable_extensions": [],
                    },
                )
                self.models[key] = model
        active = [m for m in self.models.values() if m["available"]]
        tools = any(m["search_available"] for m in active)
        reads = any(m["files"]["readable_extensions"] for m in active)
        self.windows = {
            k: m["context_window"]
            for k, m in self.models.items()
            if m["context_window"]
        }
        self.caps = capabilities(
            {},
            None,
            None,
            "authenticated" if active else "unknown",
            "connected" if active else "disconnected",
            files=reader.files_capability()
            if reads and reader
            else default_files_capability(False),
        )
        self.caps.update(
            connection_message=None
            if active
            else "请在 Harness 设置中连接 Antigravity",
            models=list(self.models.values()),
            supported_usage_fields=fields(False),
            search_available=tools,
        )

    def changed(self):
        self.sync()
        self.retire()
        self.on_usage()
        self.on_capabilities()

    def save(self, *, connections: dict[str, Connection] | None = None, **patch):
        require(self.error != STORE, STORE, 503)
        if connections is not None:
            patch["connections"] = [c.profile for c in connections.values()]
        updated = Settings.model_validate({**self.settings.model_dump(), **patch})
        try:
            updated.save(self.root)
        except OSError:
            raise Fault(STORE, 503) from None
        self.settings = updated
        if connections is not None:
            self.connections = connections

    async def scan(self):
        require(self.error != STORE, STORE, 503)
        self.candidates, issue = await programs.discover(
            self.root, self.settings, self.target.owner, self.catalog
        )
        self.scanned = True
        pinned = self.settings.selection
        self.program = self.candidates.get(pinned.fingerprint) if pinned else None
        if self.program:
            await self.target.select(self.program.binary)
            self.error = None
        else:
            self.error = (
                "PROGRAM_CHANGED" if pinned else None if self.candidates else issue
            )
            if issue == "VERSION_REVOKED" and pinned:
                self.error = issue
            if self.target.binary:
                self.target.binary = None
                self.target.program_id = None
                self.target.invalidate()
        self.sync()

    async def choose(
        self, candidate: programs.Candidate | None, *, history: History | None = None
    ):
        if candidate:
            require(candidate.current, "PROGRAM_CHANGED")
            require(
                (HARNESS, candidate.version) not in self.catalog.denied,
                "VERSION_REVOKED",
                503,
            )
            await self.target.select(candidate.binary)
            require(candidate.current, "PROGRAM_CHANGED")
        previous = self.program
        try:
            self.save(
                selection=candidate.selection() if candidate else None,
                history=history or self.settings.history,
            )
        except BaseException:
            if previous:
                await self.target.select(previous.binary)
            raise
        self.program = candidate
        self.error = None
        if candidate:
            self.candidates[candidate.key] = candidate
        else:
            self.target.binary = None
            self.target.program_id = None
        self.target.invalidate()
        for connection in self.connections.values():
            connection.models.clear()
            connection.quota = Quota()
            connection.verified = False
        self.changed()

    async def recheck_program(self):
        if self.operation.locked() or not self.program:
            return
        async with self.operation:
            await self.scan()
            self.changed()

    async def check(self, prefs):
        async with self.operation:
            await self.drop_all()
            try:
                self.settings = Settings.read(self.root)
            except (Fault, ValueError, OSError):
                self.error = STORE
                self.program = None
                self.connections.clear()
                self.sync()
                return self.caps
            self.connections = {p.id: Connection(p) for p in self.settings.connections}
            if self.settings.selection:
                self.error = None
                await self.scan()
                await self.reload()
            self.sync()
            return self.caps

    async def reload(self):
        if self.ready:
            await asyncio.gather(
                *(
                    self.inspect(c)
                    for c in self.connections.values()
                    if c.profile.enabled
                )
            )
        self.changed()

    async def connect(
        self, c: Connection, *, search=False, socket=None, token=None, inspection=False
    ):
        candidate = self.selected()
        profile = c.profile
        home = (
            credential_home(self.root, profile) if profile.source == "google" else None
        )
        if not inspection:
            self.authorize(c)
        stamp = None
        if home:
            _, stamp = await check_google(self.target, home, profile.identity)
        require(self.selected() == candidate, "PROGRAM_CHANGED")
        runtime = Runtime(
            self.target, google=home, api_key=profile.key, search=search, reader=socket
        )
        client = Client(runtime, candidate.version)
        try:
            await client.open(token)
            require(
                self.selected() == candidate and stamp == runtime.auth_stamp,
                CHANGED,
                409,
            )
            if not inspection:
                self.authorize(c)
            return client
        except BaseException:
            await client.close()
            raise

    async def inspect(self, c: Connection):
        """Read account options without sending a prompt or changing the selected model."""
        try:
            async with self.probes, asyncio.timeout(65):
                client = await self.connect(c, inspection=True)
                try:
                    catalog = await client.models()
                    require(catalog, "ANTIGRAVITY_NO_MODELS", 503)
                    c.catalog(catalog)
                    c.error = None
                finally:
                    await client.close()
        except Exception as exc:  # noqa: BLE001 - classify ACP errors without logging payloads.
            c.error = classify(exc)
            c.quota = Quota()

    def resolve(self, model):
        self.selected()
        item = self.models.get(model)
        if not item:
            raise Fault(CHANGED, 409)
        c = self.connections[item["connection_id"]]
        self.authorize(c)
        require(item["available"] and not c.error, c.error or UNAVAILABLE, 503)
        return c, item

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
            return Quota().snapshot(f"{HARNESS}:pending")
        return self.connections[item["connection_id"]].quota.snapshot(item["pool_id"])

    def remote_usage(self, snapshot):
        quota = snapshot["quota"]
        h, _, pool_id = quota["pool_id"].partition(":")
        if h != HARNESS:
            return snapshot
        c = self.connections.get(pool_id.partition(":")[0])
        if c and self.shared(c):
            return snapshot
        return dict(
            snapshot,
            quota={
                **quota,
                "five_hour_percent": None,
                "week_percent": None,
                "monthly_percent": None,
                "resets_at": {},
                "expires_at": {},
            },
        )

    async def inspect_quota(self, c: Connection):
        if (
            c.id in self.refreshing
            or time.monotonic() - c.quota.updated < 60
            or c.profile.source != "google"
            or not c.profile.enabled
            or c.error
            or (remote_request.get() and not self.shared(c))
        ):
            return
        self.refreshing.add(c.id)
        try:
            self.authorize(c)
            home = credential_home(self.root, c.profile)
            _, stamp = await check_google(self.target, home, c.profile.identity)
            self.authorize(c)
            runtime = Runtime(self.target, google=home)
            raw = await runtime.output("usage", "--json")
            self.authorize(c)
            require(stamp == runtime.auth_stamp, CHANGED, 409)
            c.quota.update(raw)
        except (
            Fault,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            TimeoutError,
            OSError,
        ) as exc:
            if isinstance(exc, Fault) and exc.code in (AUTH, CHANGED):
                c.error = exc.code
                c.quota = Quota()
                self.changed()
        finally:
            self.refreshing.discard(c.id)

    async def refresh(self):
        if self.ready and not self.operation.locked():
            await asyncio.gather(
                *(self.inspect_quota(c) for c in list(self.connections.values()))
            )
            self.on_usage()

    async def open(self, search, *, mcp_servers=None):
        raise Fault("MODEL_UNAVAILABLE", 422)

    def check_tools(self, item, search, read):
        if search:
            require(item["search_available"], "SEARCH_UNAVAILABLE", 503)
        if read:
            require(
                self.broker
                and self.broker.ready
                and item["files"]["readable_extensions"],
                "FILE_READER_UNAVAILABLE",
                422,
            )

    async def open_for(self, model, search, *, mcp_servers=None):
        c, item = self.resolve(model)
        self.check_tools(item, search, bool(mcp_servers))
        socket = token = None
        if mcp_servers:
            if not self.broker:
                raise Fault("FILE_READER_UNAVAILABLE", 422)
            token = self.broker.verified_token(mcp_servers)
            socket = self.broker.sock_path
        try:
            async with asyncio.timeout(68):
                client = await self.connect(
                    c, search=search, socket=socket, token=token
                )
        except Exception as exc:
            code = classify(exc)
            if code in (AUTH, CHANGED):
                c.error = code
                self.changed()
            if isinstance(exc, Fault):
                raise
            raise Fault(code, 503) from None
        sid = uid()
        self.bindings[sid] = Binding(c, client, model)
        return sid

    def valid(self, sid):
        entry = self.bindings.get(sid)
        if not entry:
            return False
        c = entry.connection
        return bool(
            self.ready
            and self.connections.get(c.id) is c
            and c.profile.enabled
            and not c.error
            and entry.client.alive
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
        self.validate(model, effort)
        require(self.compatible(sid, model), "SESSION_LOST", 409)
        entry = self.bindings[sid]
        runtime = entry.client.runtime
        c = entry.connection

        def report_usage(used, size):
            if type(size) is int and size > 0 and model in c.models:
                c.models[model]["context_window"] = size
                if model in self.models:
                    self.models[model]["context_window"] = size
                    self.windows[model] = size
            usage(used, size)

        def authorize():
            self.validate(model, effort)
            require(
                self.compatible(sid, model) and runtime.plan == self.target.authorize(),
                CHANGED,
                409,
            )
            self.check_tools(self.models[model], runtime.search, bool(runtime.reader))

        self.inflight.add(sid)
        try:
            authorize()
            if runtime.auth_stamp == ():
                # A system keyring has no file generation to compare.
                await check_google(
                    self.target,
                    credential_home(self.root, c.profile),
                    c.profile.identity,
                )
            with self.target.active(self.target.plan):
                await entry.client.generate(
                    self.models[model]["native_id"],
                    effort,
                    prompt,
                    delta,
                    report_usage,
                    approve,
                    authorize,
                    activity,
                )
            c.verified = True
            c.last_error = None
        except Exception as exc:
            c.last_error = classify(exc)
            if c.last_error in (AUTH, CHANGED):
                c.error = c.last_error
                self.changed()
            if isinstance(exc, Fault):
                raise
            raise Fault(c.last_error, 503) from None
        finally:
            self.inflight.discard(sid)
            if not self.valid(sid):
                self.retire()

    async def release(self, sid):
        if entry := self.bindings.pop(sid, None):
            await entry.client.close()

    async def drop_all(self, connection: Connection | None = None):
        await asyncio.gather(
            *(
                self.release(sid)
                for sid, entry in list(self.bindings.items())
                if connection is None or entry.connection is connection
            )
        )

    async def close(self):
        await asyncio.gather(*self.cleaners, return_exceptions=True)
        await self.drop_all()
        await self.catalog.close()
        self.connections.clear()
        self.program = None
        self.sync()

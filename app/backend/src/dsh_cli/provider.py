"""Model and session routing. A model handle is valid for exactly one connection."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field

from codex_programs.paths import data_root
from db import Fault, execution_context, remote_request, require, uid
from harness_versions.catalog import Catalog
from providers import AgentProvider, capabilities, default_files_capability
from sandbox.policy import Sandbox

from . import imports, login, programs
from .client import Client, classify
from .profiles import (
    AUTH,
    CHANGED,
    FAILURE,
    HARNESS,
    MISSING,
    STORE,
    Profile,
    Settings,
    secret_path,
)
from .runtime import Runtime

FIELDS = {"context": True, "five_hour": False, "week": False, "monthly": False}


@dataclass
class Connection:
    profile: Profile
    models: dict = field(default_factory=dict)
    error: str | None = None
    last_error: str | None = None
    verified: bool = False
    balance: dict | None = None

    @property
    def id(self):
        return self.profile.id

    @property
    def auth(self):
        p = self.profile
        if self.error in (AUTH, CHANGED):
            return "unauthenticated"
        if not self.error and (p.identity or self.verified and p.masked_identity):
            return "authenticated"
        return "unknown"


@dataclass
class Binding:
    connection: Connection
    client: Client
    model: str


class DshProvider(AgentProvider):
    harness_id = HARNESS
    unavailable_code = FAILURE

    def __init__(self, data, broker=None, *, sandbox=None, catalog=None):
        super().__init__()
        self.root = data.absolute() / "dsh-home" / data_root(data).name
        self.settings = Settings()
        self.broker = broker
        self.catalog = catalog or Catalog(data, dsh=True)
        self.candidates = {}
        self.program = None
        self.scanned = False
        self.error = MISSING
        self.connections: dict[str, Connection] = {}
        self.bindings: dict[str, Binding] = {}
        self.inflight = set()
        self.cleaners = set()
        self.operation = asyncio.Lock()
        self.probes = asyncio.Semaphore(2)
        self.target = (sandbox or Sandbox(data)).register(HARNESS)
        self.target.enabled = lambda: self.program is not None
        self.target.on_change = self.retire
        self.target.recheck = self.recheck_program
        self.catalog.notify = self.changed
        self.lan_allowed: Callable[[], bool] = lambda: False
        self.on_capabilities = lambda: None
        self.on_usage = lambda: None
        self.sync()

    @property
    def revoked(self):
        return bool(
            self.program and (HARNESS, self.program.version) in self.catalog.denied
        )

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

    def selected(self):
        require(not self.revoked, "VERSION_REVOKED", 503)
        require(self.ready, self.error or "PROGRAM_CHANGED", 409)
        assert self.program is not None
        return self.program

    def shared(self, c):
        return (
            self.lan_allowed()
            and self.target.lan_allowed
            and self.ready
            and c.profile.enabled
            and not c.error
            and self.connections.get(c.id) is c
        )

    def authorize(self, c):
        if remote_request.get():
            require(self.shared(c), "PERMISSION_DENIED", 403)
        require(self.connections.get(c.id) is c and c.profile.enabled, CHANGED)
        self.selected()
        self.target.authorize()

    def credential(self, p):
        try:
            if p.source_id:
                item = next(
                    (
                        i
                        for i in imports.collect()
                        if not i.reason and i.source == p.source_id
                    ),
                    None,
                )
                if not item or self.settings.stamp(item.binding) != p.stamp:
                    raise ValueError
                return item.credential
            value = (
                json.loads(secret_path(self.root, p.secret).read_bytes())
                if p.secret
                else None
            )
            require(self.settings.stamp(value) == p.stamp, CHANGED)
            return value
        except Exception:  # noqa: BLE001 - imported data and host paths never leave this boundary
            raise Fault(CHANGED, 409) from None

    def save(self, *, connections=None, **kw):
        require(self.error != STORE, STORE, 503)
        if connections is not None:
            kw["connections"] = [c.profile for c in connections.values()]
        updated = Settings.model_validate({**self.settings.model_dump(), **kw})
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
        selection = self.settings.selection
        self.program = self.candidates.get(selection.fingerprint) if selection else None
        if self.program:
            await self.target.select(self.program.binary)
            self.error = None
        else:
            self.error = (
                "PROGRAM_CHANGED" if selection else None if self.candidates else issue
            )
            self.target.binary = None
            self.target.program_id = None
            self.target.invalidate()
        self.sync()

    async def choose(self, candidate, *, history=None):
        if candidate:
            require(candidate.current, "PROGRAM_CHANGED")
            require(
                (HARNESS, candidate.version) not in self.catalog.denied,
                "VERSION_REVOKED",
                503,
            )
            await self.target.select(candidate.binary)
        try:
            self.save(
                selection=candidate.selection() if candidate else None,
                history=history or self.settings.history,
            )
        except BaseException:
            if self.program:
                await self.target.select(self.program.binary)
            raise
        self.program = candidate
        self.error = None
        if candidate:
            self.candidates[candidate.key] = candidate
        else:
            self.target.binary = self.target.program_id = None
        self.target.invalidate()
        for c in self.connections.values():
            c.models = {}
            c.verified = False
        self.changed()

    async def recheck_program(self):
        if self.program and not self.operation.locked():
            async with self.operation:
                await self.scan()
                self.changed()

    async def check(self, prefs):
        async with self.operation:
            await self.drop_all()
            try:
                self.settings = Settings.read(self.root)
            except (OSError, ValueError, Fault):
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
        self, c, *, search=False, socket=None, token=None, inspection=False
    ):
        program = self.selected()
        if not inspection:
            self.authorize(c)
        credential = await asyncio.to_thread(self.credential, c.profile)
        if not inspection:
            self.authorize(c)
        runtime = Runtime(
            self.target,
            program,
            c.profile,
            credential,
            reader=(socket, token) if socket else None,
            search=search,
        )
        client = Client(runtime)
        try:
            async with asyncio.timeout(60):
                await client.open()
            require(program == self.selected(), CHANGED)
            if not inspection:
                self.authorize(c)
            return client
        except BaseException:
            await client.close()
            raise

    async def inspect(self, c, *, identified=False):
        try:
            async with self.probes, asyncio.timeout(65):
                if c.profile.kind == "account" and not identified:
                    c.balance = None
                    credential = await asyncio.to_thread(self.credential, c.profile)
                    item = await login.identify(self, credential)
                    require(item.identity == c.profile.identity, CHANGED)
                    c.balance = item.balance
                client = await self.connect(c, inspection=True)
                try:
                    c.models = await client.models()
                    c.error = c.last_error = None
                finally:
                    await client.close()
        except Exception as exc:  # noqa: BLE001 - no account or RPC details in the response
            c.error = classify(exc)
            c.verified = False

    def sync(self):
        self.models = {}
        ready = self.ready
        reader = self.broker.tool_env if self.broker and self.broker.ready else None
        aliases = [
            c.profile.alias for c in self.connections.values() if c.profile.enabled
        ]
        for c in self.connections.values():
            p = c.profile
            if not p.enabled:
                continue
            alias = (
                p.alias if aliases.count(p.alias) == 1 else p.alias + " · " + p.id[:6]
            )
            for native, m in c.models.items():
                receipt = p.verified_tools.get(native)
                if (
                    not ready
                    or c.error
                    or not receipt
                    or not self.program
                    or receipt.program != self.program.key
                ):
                    receipt = None
                files = (
                    reader.model_files_capability(vision=False)
                    if reader and receipt and receipt.read
                    else {
                        "vision": False,
                        "readable_extensions": [],
                        "native_image_extensions": [],
                    }
                )
                key = p.selection_id(native)
                self.models[key] = {
                    **m,
                    "id": key,
                    "label": m["label"] + " · " + alias,
                    "connection_id": p.id,
                    "connection_label": alias,
                    "available": bool(ready and not c.error),
                    "source": p.kind,
                    "billing": "paid" if p.kind == "api_key" else "unknown",
                    "pool_id": "dsh:" + p.id,
                    "lan_enabled": self.shared(c),
                    "files": files,
                    "search_available": bool(receipt and receipt.search),
                    "read_search_available": bool(
                        receipt and receipt.read_search and reader
                    ),
                    "supported_usage_fields": FIELDS,
                }
        active = [m for m in self.models.values() if m["available"]]
        self.windows = {
            k: m["context_window"]
            for k, m in self.models.items()
            if m.get("context_window")
        }
        reads = reader and any(m["files"]["readable_extensions"] for m in active)
        auth = any(
            self.connections[m["connection_id"]].auth == "authenticated" for m in active
        )
        self.caps = capabilities(
            {},
            None,
            None,
            "authenticated" if auth else "unknown",
            "connected" if active else "disconnected",
            files=reader.files_capability()
            if reads and reader
            else default_files_capability(False),
        )
        if active:
            self.caps.update(
                default_model=active[0]["id"],
                default_effort=active[0]["efforts"][0]["value"]
                if active[0]["efforts"]
                else None,
            )
        self.caps.update(
            connection_message=None
            if active
            else "请在 Harness 设置中连接 DeepSeek Harness",
            models=list(self.models.values()),
            supported_usage_fields=FIELDS,
            search_available=any(m["search_available"] for m in active),
        )

    def retire(self):
        for sid in list(self.bindings):
            if sid not in self.inflight and not self.valid(sid):
                task = asyncio.create_task(
                    self.release(sid), context=execution_context()
                )
                self.cleaners.add(task)
                task.add_done_callback(self.cleaners.discard)

    def changed(self):
        self.sync()
        self.retire()
        self.on_capabilities()
        self.on_usage()

    def quota_for(self, model):
        return {
            "pool_id": self.models.get(model, {}).get("pool_id", "dsh:pending"),
            "seq": 0,
            "supported_usage_fields": FIELDS,
            "five_hour_percent": None,
            "week_percent": None,
            "monthly_percent": None,
            "expires_at": {},
            "resets_at": {},
        }

    def resolve(self, model):
        self.selected()
        item = self.models.get(model)
        if not item:
            raise Fault("MODEL_UNAVAILABLE", 503)
        c = self.connections[item["connection_id"]]
        self.authorize(c)
        require(item["available"] and not c.error, c.error or FAILURE, 503)
        return c, item

    def validate(self, m, e):
        _c, item = self.resolve(m)
        require(
            e in ([o["value"] for o in item["efforts"]] or [None]),
            "UNSUPPORTED_EFFORT",
            422,
        )

    async def open(self, search, *, mcp_servers=None):
        raise Fault("MODEL_UNAVAILABLE", 422)

    def check_tools(self, item, search, read):
        require(not search or item["search_available"], "SEARCH_UNAVAILABLE", 503)
        require(
            not read
            or (
                self.broker
                and self.broker.ready
                and item["files"]["readable_extensions"]
            ),
            "FILE_READER_UNAVAILABLE",
            422,
        )
        require(
            not (read and search) or item["read_search_available"],
            "DSH_READ_SEARCH_UNVERIFIED",
            422,
        )

    async def open_for(self, model, search, *, mcp_servers=None):
        c, item = self.resolve(model)
        self.check_tools(item, search, bool(mcp_servers))
        socket = token = None
        if mcp_servers:
            assert self.broker
            token = self.broker.verified_token(mcp_servers)
            socket = self.broker.sock_path
        try:
            client = await self.connect(c, search=search, socket=socket, token=token)
        except Exception as exc:
            if classify(exc) in (AUTH, CHANGED):
                c.error = classify(exc)
                self.changed()
            if isinstance(exc, Fault):
                raise
            raise Fault(classify(exc), 503) from None
        sid = uid()
        self.bindings[sid] = Binding(c, client, model)
        return sid

    def valid(self, sid):
        binding = self.bindings.get(sid)
        if not binding:
            return False
        c = binding.connection
        return bool(
            self.ready
            and self.connections.get(c.id) is c
            and c.profile.enabled
            and not c.error
            and binding.client.alive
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
        replace=None,
    ):
        require(not images, "FILE_READER_UNAVAILABLE", 422)
        await self.target.owner.ensure()
        c, item = self.resolve(model)
        self.validate(model, effort)
        require(self.compatible(sid, model), "SESSION_LOST")
        client = self.bindings[sid].client
        runtime = client.runtime

        def authorize():
            self.validate(model, effort)
            require(
                self.compatible(sid, model) and runtime.plan == self.target.authorize(),
                CHANGED,
            )
            self.check_tools(self.models[model], runtime.search, bool(runtime.reader))

        def window(used, size):
            if type(size) is int and size > 0:
                c.models[item["native_id"]]["context_window"] = size
                item["context_window"] = self.windows[model] = size
            usage(used, size)

        self.inflight.add(sid)
        try:
            await asyncio.to_thread(self.credential, c.profile)
            authorize()
            with self.target.active(self.target.plan):
                await client.generate(
                    item["native_id"],
                    effort,
                    prompt,
                    delta,
                    window,
                    approve,
                    authorize,
                    activity,
                    replace,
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
        if binding := self.bindings.pop(sid, None):
            await binding.client.close()

    async def drop_all(self, connection=None):
        await asyncio.gather(
            *(
                self.release(k)
                for k, b in list(self.bindings.items())
                if connection is None or b.connection is connection
            )
        )

    async def close(self):
        await asyncio.gather(*self.cleaners, return_exceptions=True)
        await self.drop_all()
        await self.catalog.close()
        self.connections.clear()
        self.program = None
        self.sync()

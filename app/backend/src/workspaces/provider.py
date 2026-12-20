"""Project one owner's encrypted connections into the existing scheduler API."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from typing import cast
from uuid import UUID, uuid5

import db
from db import Fault, require, uid
from dsh_cli.profiles import digest
from isolation.turn import Turn
from personal_connections.driver import Operation
from personal_connections.policy import target
from personal_credentials import Connection, Harness, Model, VaultError
from providers import AgentProvider, capabilities, default_files_capability

from . import meters
from .tasks import Target, current_ticket

UNAVAILABLE = "HARNESS_UNAVAILABLE"
DENIED = "PERMISSION_DENIED"
USAGE = {"context": True, "five_hour": False, "week": False, "monthly": False}


def selection(h, owner, item, native):
    cid = item.connection_id
    name = native.id
    if h == "antigravity":
        return f"agy:{cid}:" + hashlib.sha256(name.encode()).hexdigest()[:32]
    if h == "dsh":
        return "dsh-" + digest([cid, name])[:40]
    if h == "opencode":
        return f"oc:{cid}:{native.source}:{native.billing}:{name}"
    # Only a migrated independent account owns legacy unqualified Codex IDs.
    # Replacement logins always get a new ID, including on the same device.
    if cid == str(uuid5(UUID(owner), "codex-legacy-login")):
        return name
    return f"codex:{cid}:{name}"


@dataclass(frozen=True, slots=True)
class Binding:
    item: Connection
    native: Model
    endpoint_revision: int | None
    program_fingerprint: str

    @property
    def id(self):
        return self.item.connection_id

    @property
    def verified(self):
        return (
            self.native.verified
            and self.native.program_fingerprint == self.program_fingerprint
        )


@dataclass(slots=True, repr=False)
class Session:
    target: Target
    search: bool
    token: str | None
    private: bool = False
    consumed: bool = False


class Provider(AgentProvider):
    """A session here is a single-use reader and model lease, never a host process."""

    unavailable_code = UNAVAILABLE
    # This adapter already reconstructs every turn. Errors after hand-off
    # cannot establish that an upstream did not receive the question.
    rebuild_on_session_error = False

    def __init__(self, runtime, h, broker, tools):
        self.runtime = runtime
        self.gateway = runtime.gateway
        self.owner = runtime.handle.owner
        self.harness_id = h
        self.broker = broker
        self.tools = tools
        self.sessions: dict[str, Session] = {}
        self.meters = meters.Meters(h)
        self.on_quota = lambda *args: None
        self.on_usage = lambda: None

    def enabled(self):
        h = self.harness_id
        return self.gateway.driver.supports(h, self.gateway.programs.get(h))

    def actor(self):
        ticket = current_ticket.get()
        if ticket:
            require(
                ticket.jobs is self.runtime.jobs
                and ticket.grant.user_id == self.owner
                and not ticket.revoked
                and not ticket.closed,
                DENIED,
                403,
            )
            return ticket.grant.entry == "public"
        who = db.current_principal.get()
        if who and who.user_id == self.owner and self.gateway.auth.live(who):
            return who.site.entry == "public"
        raise Fault(DENIED, 403)

    @property
    def vault(self):
        return self.gateway.tasks.execution_vault(self.runtime.jobs)

    def catalog(self, remote, *, state=None, key=None):
        h = self.harness_id
        program = self.gateway.programs.get(h)
        if not program or not self.gateway.driver.supports(h, program):
            return
        if state is None:
            state = self.vault.list(h)
        if not state.enabled:
            return
        for item in state.connections:
            if (
                not item.enabled
                or item.needs_reauth
                or item.pending_approval
                or remote
                and not item.remote_allowed
                or not self.gateway.driver.supports(h, program, item)
                or item.purpose == "oauth"
                and not item.identity
            ):
                continue
            try:
                version = target(self.gateway.auth, h, item)
            except Fault:
                continue
            for native in item.models:
                if h == "opencode" and (not native.source or not native.billing):
                    continue
                if (
                    h in ("codex", "opencode")
                    and native.program_fingerprint != program.fingerprint
                ):
                    continue
                label = selection(h, self.owner, item, native)
                if key is None or key == label:
                    yield label, Binding(item, native, version, program.fingerprint)

    def bind(self, key, remote, *, state=None):
        require(key, "MODEL_UNAVAILABLE", 503)
        match = next(
            (v for k, v in self.catalog(remote, state=state, key=key) if k == key), None
        )
        if not match:
            raise Fault("MODEL_UNAVAILABLE", 503)
        return match

    def freeze(self, role, key, version, remote, search, *, state):
        binding = self.bind(key, remote, state=state)
        c, m = binding.item, binding.native
        tools = role == "answer" and binding.verified
        require(not search or (tools and m.search_available), "SEARCH_UNAVAILABLE", 503)
        return Target(
            role,
            self.harness_id,
            key,
            *version,
            connection_id=c.connection_id,
            identity_version=c.identity_version,
            endpoint_id=c.endpoint_id,
            endpoint_revision=binding.endpoint_revision,
            connection_revision=c.execution_revision,
            program_fingerprint=binding.program_fingerprint,
            search=search,
            read=tools and m.read_available and (not search or m.read_search_available),
            vision=tools and m.vision,
        )

    def project(self, key, binding):
        c, m = binding.item, binding.native
        tools = binding.verified
        vision = tools and m.vision
        read = tools and m.read_available and self.broker.ready
        files = self.tools.model_files_capability(vision=vision)
        if not read:
            files["readable_extensions"] = []
        choices = c.effort_overrides.get(m.id, m.efforts)
        data = {
            "id": key,
            "available": True,
            "native_id": m.id,
            "label": m.label or m.id,
            "supports_effort": bool(choices),
            "efforts": [{"value": v, "label": v} for v in choices],
            "effort_disabled_reason": None if choices else "模型不支持调整",
            "connection_id": c.connection_id,
            "connection_label": c.alias,
            "source": m.source or c.kind,
            "billing": m.billing,
            "pool_id": meters.pool(self.harness_id, binding),
            "supported_usage_fields": self.meters.fields(binding),
            "files": files,
            "context_window": self.meters.window(key, binding),
            "search_available": tools and m.search_available,
            "read_search_available": read
            and m.search_available
            and m.read_search_available,
        }
        if self.harness_id == "opencode":
            data.update(
                original_efforts=m.efforts,
                effort_source=(
                    "manual"
                    if m.id in c.effort_overrides
                    else "imported"
                    if m.id in c.imported_efforts
                    else "native"
                ),
            )
        return data

    def quota_for(self, model):
        h = self.harness_id
        try:
            if model and self.gateway.tasks.enabled(self.runtime.jobs, h):
                return self.meters.snapshot(self.bind(model, self.actor()))
        except (Fault, VaultError):
            pass
        return meters.empty(h + ":pending")

    def public_usage(self, event):
        h = self.harness_id
        name = event["quota"]["pool_id"]
        try:
            if self.gateway.tasks.enabled(self.runtime.jobs, h):
                for _, binding in self.catalog(True):
                    if name == meters.pool(h, binding):
                        return dict(event, quota=self.meters.snapshot(binding))
        except (Fault, VaultError):
            pass
        return dict(event, quota=meters.empty(h + ":pending"))

    def selected(self):
        require(
            self.gateway.tasks.enabled(self.runtime.jobs, self.harness_id),
            UNAVAILABLE,
            503,
        )

    def resolve(self, model):
        self.selected()
        binding = self.bind(model, self.actor())
        return binding, self.project(model, binding)

    def model_window(self, model):
        self.selected()
        return self.meters.window(model, self.bind(model, self.actor()))

    @property
    def models(self):
        self.selected()
        return {k: self.project(k, b) for k, b in self.catalog(self.actor())}

    def capabilities(self):
        try:
            actors = self.actor()
            self.selected()
            items = list(self.catalog(actors))
        except (Fault, VaultError):
            items = []
        if not items:
            return capabilities({}, None, None, "unauthenticated", "disconnected")
        models = [self.project(k, v) for k, v in items]
        unique = len({b.id for _, b in items}) == 1
        first = items[0][1].native
        default = first.default_effort
        values = [v["value"] for v in models[0]["efforts"]]
        if default not in values:
            default = "default" if "default" in values else next(iter(values), None)
        files = self.tools.files_capability()
        if not any(m["files"]["readable_extensions"] for m in models):
            files = default_files_capability(False)
            if any(m["files"]["vision"] for m in models):
                files.update(
                    enabled=True,
                    extensions=list(
                        dict.fromkeys(
                            e
                            for m in models
                            for e in m["files"]["native_image_extensions"]
                        )
                    ),
                )
        data = capabilities(
            {},
            items[0][0] if unique else None,
            default if unique else None,
            files=files,
        )
        fields = {k: any(m["supported_usage_fields"][k] for m in models) for k in USAGE}
        data.update(
            models=models,
            search_available=any(m["search_available"] for m in models),
            supported_usage_fields=fields,
        )
        return data

    @property
    def caps(self):
        return self.capabilities()

    def validate(self, m, e):
        _, data = self.resolve(m)
        levels = [a["value"] for a in data["efforts"]]
        require(
            e in (levels or [None]) or self.harness_id == "opencode" and e is None,
            "UNSUPPORTED_EFFORT",
            422,
        )

    async def check(self, prefs):
        return self.caps

    async def open(self, search, *, mcp_servers=None):
        raise Fault("MODEL_UNAVAILABLE", 422)

    def ticket(self):
        ticket = current_ticket.get()
        if not ticket or ticket.jobs is not self.runtime.jobs:
            raise Fault(DENIED, 403)
        ticket.check()
        return ticket

    def allocate(self, model, search, mcp_servers, private=False):
        ticket = self.ticket()
        candidates = [
            t
            for t in ticket.targets
            if t.harness_id == self.harness_id and t.model == model
        ]
        if private:
            # In-turn context compression uses the current answer model with
            # all tools removed. Branch summaries and titles bind separately.
            chosen = next(
                (t for t in candidates if t.purpose in ("title", "summary")), None
            )
            if chosen is None and ticket.run:
                chosen = next((t for t in candidates if t.purpose == "answer"), None)
        else:
            chosen = next((t for t in candidates if t.purpose == "answer"), None)
        if chosen is None:
            raise Fault(DENIED, 403)
        require(not search or (chosen.search and not private), DENIED, 403)
        token = None
        if mcp_servers:
            require(not private and chosen.read, DENIED, 403)
            token = self.broker.verified_token(mcp_servers)
        sid = uid()
        self.sessions[sid] = Session(chosen, search, token, private)
        return sid

    async def open_for(self, model, search, *, mcp_servers=None):
        return self.allocate(model, search, mcp_servers)

    def valid(self, sid):
        item = self.sessions.get(sid)
        return bool(item and not item.consumed)

    def compatible(self, sid, model):
        if not self.valid(sid):
            return False
        item = self.sessions[sid]
        return (
            item.target in self.ticket().targets
            and item.target.model == model
            and not item.private
        )

    async def private_prompt(self, prompt, m, e):
        sid = self.allocate(m, False, None, True)
        result = []

        async def deny():
            return False

        try:
            await self.generate(
                sid,
                m,
                e,
                prompt,
                result.append,
                lambda *_: None,
                deny,
                replace=lambda v: result.__setitem__(slice(None), [v]),
            )
            return "".join(result)
        finally:
            await self.release(sid)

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
        ticket = self.ticket()
        entry = self.sessions.get(sid)
        if entry is None or entry.consumed:
            raise Fault("SESSION_LOST", 503)
        entry.consumed = True
        frozen = entry.target
        h = self.harness_id
        require(
            frozen in ticket.targets
            and frozen.model == model
            and (not images or frozen.vision and not entry.private),
            DENIED,
            403,
        )
        self.validate(model, effort)
        remote = ticket.grant.entry == "public"
        binding = self.bind(model, remote)
        item = binding.item
        operation = asyncio.current_task()

        def authorize():
            # Transport callbacks run in sibling tasks. A normal stop must
            # close the invocation even while its owner is unwinding ACP,
            # without revoking the ticket needed to commit "cancelled".
            row = ticket.jobs.runs.get(ticket.run) if ticket.run else None
            require(
                operation
                and not operation.done()
                and not operation.cancelling()
                and (not ticket.handle or not ticket.handle.cancelling())
                and (
                    not ticket.run
                    or row
                    and not row.get("cancelled_by_user")
                    and not row.get("output_exhausted")
                ),
                DENIED,
                403,
            )
            ticket.check()
            require(
                self.sessions.get(sid) is entry and frozen in ticket.targets,
                DENIED,
                403,
            )

        def safe(fn):
            if fn is None:
                return None

            def deliver(*args):
                ctx.authorize()
                return fn(*args)

            return deliver

        ctx = Operation(
            self.owner,
            cast(Harness, h),
            self.gateway.programs.get(h),
            item,
            item,
            remote,
            authorize,
            lambda: self.gateway.auth.domains,
        )

        def quota(data):
            if self.meters.record(binding, frozen, data, role=ticket.grant.role):
                self.on_usage()

        def context(used, size):
            if type(size) is int and 0 < size <= 100_000_000:
                self.meters.observe_window(frozen, size, ticket.grant.role)
                if type(used) is int and used >= 0:
                    usage(used, size)

        turn = Turn(
            binding.native,
            effort,
            entry.search,
            prompt,
            safe(delta),
            safe(context),
            safe(approve),
            images=images,
            activity=safe(activity),
            replace=safe(replace),
            reader=self.broker.sock_path if entry.token else None,
            token=entry.token,
            broker=self.broker if entry.token else None,
            quota=safe(quota),
        )
        try:
            authorize()
            ctx, secret = await self.gateway.connections.execution(
                self.vault, ctx, ticket.request_id
            )
            await self.gateway.driver.generate(ctx, secret, turn)
            ctx.authorize()
        except Fault:
            raise
        except Exception:  # noqa: BLE001 - redact provider and vault errors at the scheduler boundary
            raise Fault(UNAVAILABLE, 503) from None
        finally:
            self.sessions.pop(sid, None)

    async def release(self, sid):
        self.sessions.pop(sid, None)

    async def close(self):
        self.sessions.clear()
        self.meters.clear()

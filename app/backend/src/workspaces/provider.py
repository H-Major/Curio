"""Project one owner's encrypted connections into the existing scheduler API."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
from dataclasses import replace as replace_target
from typing import cast

import db
from acp_proxy.history import CannotResume
from db import Fault, require, uid
from harness_plugins import activity as clock
from harness_plugins.registry import BUILTINS
from identity.common import is_remote
from isolation.decisions import POLICY_VERSION, decide
from isolation.turn import Turn
from personal_connections import paging
from personal_connections.catalog import Observation, key_for
from personal_connections.driver import Operation
from personal_connections.policy import target
from personal_credentials import Connection, Harness, Model, VaultError
from personal_credentials.models import NativeConnection
from providers import AgentProvider, capabilities

from . import meters
from .tasks import Target, current_ticket

UNAVAILABLE = "HARNESS_UNAVAILABLE"
DENIED = "PERMISSION_DENIED"
USAGE = {"context": True, "five_hour": False, "week": False, "monthly": False}
TRANSIENT_CATALOG_ERRORS = {
    "CODEX_DNS_FAILED",
    "ENDPOINT_DNS_FAILED",
    "ENDPOINT_UNAVAILABLE",
    "DSH_UNAVAILABLE",
    "OPENCODE_CONNECT",
    "PROVIDER_LIMIT",
    "RATE_LIMITED",
    "CONNECTION_BUSY",
    "CATALOG_TRANSPORT_INTERRUPTED",
    "CATALOG_UNAVAILABLE",
    "CATALOG_RETRIES_EXHAUSTED",
    "MODEL_UNAVAILABLE",
    "CONNECTION_CATALOG_TIMEOUT",
    "CONNECTION_CHECK_TIMEOUT",
    "CONNECTION_PROGRAM_TIMEOUT",
    "CONNECTION_REFRESH_TIMEOUT",
    "NETWORK_TIMEOUT",
    "PROXY_UNAVAILABLE",
    "PROVIDER_UNAVAILABLE",
    "ANTIGRAVITY_UNAVAILABLE",
    "OPENCODE_UNAVAILABLE",
    "CODEX_UNREACHABLE",
}


def selection(h, owner, item, native):
    return BUILTINS.require(h).selection(owner, item.connection_id, native)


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


def use_personal_tools(ticket, entry, spec):
    """One admission gate for owner generation. Inspection never receives tools."""
    target = entry.target
    return bool(
        ticket.grant.role == "admin"
        and not ticket.ephemeral
        and target in ticket.targets
        and not target.demo_versions
        and target.execution
        and (spec.development or spec.native_sdk)
        and (
            target.purpose == "answer"
            and ticket.run
            or entry.private
            and target.purpose in ("title", "summary")
        )
    )


def bindings(gateway, h, owner, state, key=None, frozen=False):
    """Resolve native selectors for one credential owner, without granting access."""
    spec = BUILTINS.require(h)
    directory = gateway.connections.directory(owner)
    program = gateway.programs.get(h)
    if not program or not gateway.driver.supports(h, program):
        return
    if not state.enabled:
        return
    for item in state.connections:
        if (
            not item.enabled
            or item.needs_reauth
            or item.pending_approval
            or not gateway.driver.supports(h, program, item)
            or item.purpose == "oauth"
            and not item.identity
        ):
            continue
        try:
            version = target(gateway.auth, h, item)
        except Fault:
            continue
        for label, native in directory.selections(
            h,
            owner,
            item,
            program.fingerprint,
            version,
            spec.selection,
            key,
        ):
            if (
                getattr(gateway.connections.driver, "requires_agent", False)
                and not native.agent
            ):
                continue
            if spec.features.group_by == "provider" and (
                not native.source or not native.billing
            ):
                continue
            if (
                spec.features.catalog_requires_fingerprint
                and native.program_fingerprint != program.fingerprint
            ):
                continue
            binding = Binding(item, native, version, program.fingerprint)
            facts = directory.facts.get(
                key_for(h, item, native, program.fingerprint, version)
            )
            if frozen or not facts or not facts.rejected:
                yield label, binding


def host_default(items, *, grouped: bool):
    """Prefer host subscriptions without choosing between unrelated accounts."""
    defaults = []
    subscriptions: dict[str, str] = {}
    subscription_defaults = []
    for key, binding in items:
        source = binding.item
        if not isinstance(source, NativeConnection):
            continue
        name = binding.native.id
        if grouped:
            name = name.split("/", 1)[-1]
        if source.purpose == "oauth" and source.identity:
            subscriptions.setdefault(binding.id, key)
            if source.default_model == name:
                subscription_defaults.append(key)
        elif source.default_model == name:
            defaults.append(key)
    if subscriptions:
        if len(subscription_defaults) == 1:
            return subscription_defaults[0]
        return next(iter(subscriptions.values())) if len(subscriptions) == 1 else None
    return defaults[0] if len(defaults) == 1 else None


def equivalent_subscriptions(items):
    """Link only an unambiguous pair within a single authorized directory."""
    groups = {}
    for key, binding in items:
        c, m = binding.item, binding.native
        if (
            c.purpose != "oauth"
            or (isinstance(c, NativeConnection) and c.host_login)
            or not c.identity
            or c.pending_approval
            or c.needs_reauth
        ):
            continue
        identity = (
            c.identity,
            c.kind,
            c.provider,
            c.base_url,
            c.protocol,
            binding.endpoint_revision,
            binding.program_fingerprint,
            m.id,
            m.billing,
            m.source,
            m.agent,
        )
        groups.setdefault(identity, []).append((key, binding))
    links = {}
    for group in groups.values():
        if len(group) != 2:
            continue
        (ka, a), (kb, b) = group
        if (
            isinstance(a.item, NativeConnection) != isinstance(b.item, NativeConnection)
            and a.native == b.native
            and a.item.effort_overrides.get(a.native.id)
            == b.item.effort_overrides.get(b.native.id)
        ):
            links[ka] = kb
            links[kb] = ka
    return links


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
        self.demo = getattr(runtime, "demo", None)
        self.spec = BUILTINS.require(h)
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

    def require_actor(self):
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
            return
        who = db.current_principal.get()
        if who and who.user_id == self.owner and self.gateway.auth.live(who):
            return
        raise Fault(DENIED, 403)

    @property
    def vault(self):
        return self.gateway.tasks.execution_vault(self.runtime.jobs)

    @property
    def directory(self):
        return self.gateway.connections.directory(
            self.demo.vault.owner_id if self.demo else self.owner
        )

    def facts(self, binding):
        key = key_for(
            self.harness_id,
            binding.item,
            binding.native,
            binding.program_fingerprint,
            binding.endpoint_revision,
        )
        return key, self.directory.facts.get(key, Observation())

    def access(self, binding, *, execution=None):
        return decide(
            self.spec.resources,
            binding.item,
            reader=self.broker.ready,
            execution=getattr(self.gateway.driver, "execution_ready", False)
            if execution is None
            else execution,
        )

    def state(self):
        if self.demo:
            return self.demo.manifest(self.harness_id)
        return self.vault.list(self.harness_id)

    def catalog(self, *, state=None, key=None, frozen=False):
        h = self.harness_id
        if state is None:
            state = self.state()
        if self.demo:
            if not self.spec.demo_system:
                return
            yield from self.demo.catalog(h, state, key, frozen)
        else:
            yield from bindings(self.gateway, h, self.owner, state, key, frozen)

    def bind(self, key, *, state=None, frozen=False):
        require(key, "MODEL_UNAVAILABLE", 503)
        if self.demo:
            self.demo.versions(self.harness_id, key)
        matches = iter(self.catalog(state=state, key=key, frozen=frozen))
        match = next(matches, None)
        if match is None or next(matches, None) is not None:
            raise Fault("MODEL_UNAVAILABLE", 503)
        return match[1]

    def catalog_usable(self, binding):
        directory = self.directory
        h, cid = self.harness_id, binding.id
        status = directory.status(h, cid)
        if status == "ready":
            return True
        if status != "refreshing" and not (
            status == "stale"
            and directory.errors.get((h, cid)) in TRANSIENT_CATALOG_ERRORS
        ):
            return False
        # A missed refresh does not invalidate a matching snapshot. A detected
        # Agent change does, even while its replacement is being discovered.
        prior = directory.prior(
            h, binding.item, binding.program_fingerprint, binding.endpoint_revision
        )
        return prior is not None and not prior.stale

    def freeze(self, role, key, version, search, *, state, frozen=None):
        if role == "summary":
            require(self.spec.features.supports_summary, "SUMMARY_UNAVAILABLE", 503)
        if role == "title":
            require(self.spec.features.supports_title, "MODEL_UNAVAILABLE", 503)
        binding = self.bind(key, state=state, frozen=frozen is not None)
        c, m = binding.item, binding.native
        if not frozen:
            # Admission has not committed a question. A conflict lets the
            # composer keep its draft without treating delivery as uncertain.
            require(self.catalog_usable(binding), "CATALOG_UNAVAILABLE", 409)
        tools = role == "answer"
        native_owner = not self.demo and bool(
            self.spec.development or self.spec.native_sdk
        )
        grants = self.access(binding)
        require(not search or (tools and grants.search), "SEARCH_UNAVAILABLE", 503)
        if frozen:
            require(frozen.agent == m.agent, "AGENT_CHANGED", 409)
        return Target(
            role,
            self.harness_id,
            key,
            *version,
            demo_versions=self.demo.versions(self.harness_id, key)
            if self.demo
            else None,
            connection_id=c.connection_id,
            identity_version=c.identity_version,
            endpoint_id=c.endpoint_id,
            endpoint_revision=binding.endpoint_revision,
            connection_revision=c.execution_revision,
            program_fingerprint=binding.program_fingerprint,
            search=search,
            read=tools
            and grants.read
            and (not search or grants.read_search)
            and (not frozen or frozen.read),
            vision=tools and binding.verified and m.vision,
            agent=m.agent,
            policy_version=POLICY_VERSION,
            execution=(native_owner or tools and grants.execution)
            and (not frozen or frozen.execution),
            delegation=tools
            and grants.delegation
            and (not frozen or frozen.delegation),
        )

    def project(self, key, binding):
        c, m = binding.item, binding.native
        _, facts = self.facts(binding)
        choices = c.effort_overrides.get(m.id, m.efforts)
        data = {
            "id": key,
            "available": True,
            "catalog_state": self.directory.status(self.harness_id, c.connection_id),
            "catalog_status": "observed"
            if m.catalog_status == "unconfirmed" and facts.observed
            else m.catalog_status,
            "native_id": m.id,
            "label": m.label or m.id,
            "supports_effort": bool(choices),
            "default_effort": m.default_effort if m.default_effort in choices else None,
            "efforts": [
                {"value": v, "label": m.effort_labels.get(v, v)} for v in choices
            ],
            "effort_disabled_reason": None if choices else "模型不支持调整",
            "connection_id": c.connection_id,
            "connection_label": c.alias,
            "native": isinstance(c, NativeConnection),
            "source": m.source or c.kind,
            "billing": m.billing,
            "pool_id": meters.pool(self.harness_id, binding),
            "supported_usage_fields": self.meters.fields(binding),
            "context_window": self.meters.window(key, binding),
        }
        if self.demo:
            data.update(
                connection_id=key,
                connection_label="体验连接 " + key[:6],
                native=False,
                billing=None,
                pool_id=None,
                source=None,
                supported_usage_fields=USAGE,
            )
        elif data["catalog_state"] in ("stale", "failed"):
            data["catalog_error"] = self.directory.errors.get(
                (self.harness_id, c.connection_id)
            )
        if self.spec.features.edit_efforts:
            data.update(
                original_efforts=m.efforts,
                effort_source=(
                    "manual"
                    if m.id in c.effort_overrides
                    else m.effort_source
                    or ("imported" if m.id in c.imported_efforts else "native")
                ),
            )
        return data

    def quota_for(self, model):
        h = self.harness_id
        if self.demo:
            return meters.empty(h + ":pending")
        try:
            if model and self.gateway.tasks.enabled(self.runtime.jobs, h):
                self.require_actor()
                return self.meters.snapshot(self.bind(model))
        except (Fault, VaultError):
            pass
        return meters.empty(h + ":pending")

    def public_usage(self, event):
        h = self.harness_id
        name = event["quota"]["pool_id"]
        try:
            if self.gateway.tasks.enabled(self.runtime.jobs, h):
                for _, binding in self.catalog():
                    if name == meters.pool(h, binding):
                        return dict(event, quota=self.meters.snapshot(binding))
        except (Fault, VaultError):
            pass
        return dict(event, quota=meters.empty(h + ":pending"))

    def selected(self):
        self.require_actor()
        require(
            self.gateway.tasks.enabled(self.runtime.jobs, self.harness_id),
            UNAVAILABLE,
            503,
        )

    def resolve(self, model):
        self.selected()
        binding = self.bind(model)
        return binding, self.project(model, binding)

    def model_files(self, model_id):
        self.selected()
        binding = self.bind(model_id)
        # An explicit native image declaration only selects a transport.
        return self.tools.model_files_capability(
            vision=binding.verified and binding.native.vision
        )

    def input_copies(self, model, ticket):
        target = ticket.targets[0]
        return target.model == model and use_personal_tools(
            ticket, Session(target, False, None), self.spec
        )

    def supports_search(self, model):
        if not model:
            return False
        self.selected()
        return self.access(self.bind(model)).search

    def model_window(self, model):
        self.selected()
        return self.meters.window(model, self.bind(model))

    @property
    def models(self):
        self.selected()
        return {k: self.project(k, b) for k, b in self.catalog()}

    def alternatives(self, key, origin, state, items):
        """Verify the old selector against each candidate, including opaque IDs."""
        h = self.harness_id
        directory = self.directory
        for label, binding in items:
            if label == key:
                if directory.status(h, binding.id) not in ("stale", "failed"):
                    return set()
                origin = binding.id
                break
        if self.demo:
            row = self.gateway.auth.db.execute(
                "SELECT owner_id,selection_id,connection_id FROM demo_models WHERE grant_id=? AND harness_id=?",
                (key, h),
            ).fetchone()
            if not row:
                return set()
            return {
                label
                for label, b in items
                if b.id != row["connection_id"]
                and directory.status(h, b.id) == "ready"
                and self.spec.selection(row["owner_id"], row["connection_id"], b.native)
                == row["selection_id"]
                and (
                    b.native.catalog_status != "unconfirmed"
                    or self.facts(b)[1].observed
                )
            }
        if not origin:
            # A choice saved before its first turn may still have a catalog entry
            # even though the original connection is no longer selectable.
            for item in state.connections:
                snapshot = directory.entries.get((h, item.connection_id))
                rows = snapshot.rows if snapshot else item.models
                if any(
                    self.spec.selection(self.owner, item.connection_id, m) == key
                    for m in rows
                ):
                    origin = item.connection_id
                    break
        if not origin:
            return set()
        return {
            label
            for label, binding in items
            if binding.id != origin
            and directory.status(h, binding.id) == "ready"
            and self.spec.selection(self.owner, origin, binding.native) == key
            and (
                binding.native.catalog_status != "unconfirmed"
                or self.facts(binding)[1].observed
            )
        }

    def capabilities(self, *, query=None, selectors=None, origin=None):
        state = None
        try:
            self.selected()
            state = self.state()
            if selectors is None:
                items = list(self.catalog(state=state))
            else:
                items = [
                    row
                    for model in selectors
                    for row in self.catalog(key=model, state=state)
                ]
            counts = Counter(k for k, _ in items)
            items = [(k, v) for k, v in items if counts[k] == 1]
        except (Fault, VaultError):
            items = []
        if not items:
            return capabilities({}, None, None, "unauthenticated", "disconnected")
        automatic = [
            (k, b)
            for k, b in items
            if b.native.catalog_status != "unconfirmed" or self.facts(b)[1].observed
        ]
        pairs = {} if self.demo else equivalent_subscriptions(automatic)
        if pairs:
            candidates = dict(automatic)
            for key, peer in tuple(pairs.items()):
                if key not in pairs:
                    continue
                a, b = candidates[key], candidates[peer]
                if any(
                    self.directory.status(self.harness_id, item.id) != "ready"
                    for item in (a, b)
                ) or self.access(a) != self.access(b):
                    del pairs[key], pairs[peer]
        automatic = [
            (k, b)
            for k, b in automatic
            if k not in pairs or isinstance(b.item, NativeConnection)
        ]
        preferred = None
        if selectors is None:
            if not self.demo:
                preferred = host_default(
                    (
                        (k, b)
                        for k, b in automatic
                        if self.directory.status(self.harness_id, b.id) == "ready"
                    ),
                    grouped=self.spec.features.group_by == "provider",
                )
            if preferred is None and len(automatic) == 1:
                preferred = automatic[0][0]
        if preferred is not None:
            items.sort(key=lambda row: row[0] != preferred)
        execution = getattr(self.gateway.driver, "execution_ready", False)
        page = {}
        shown = items
        if query:
            h = self.harness_id
            scope = (
                self.owner,
                self.runtime.handle.library_id,
                h,
                "capabilities",
                self.directory.revisions.get(h, 0),
                self.demo.revision() if self.demo else None,
                execution,
                self.broker.ready,
            )

            def describe(row):
                k, b = row
                m = b.native
                return {
                    "id": k,
                    "label": m.label,
                    "native_id": m.id,
                    "source": None if self.demo else m.source or b.item.kind,
                    "connection_label": "体验连接 " + k[:6]
                    if self.demo
                    else b.item.alias,
                    "scope": (
                        b.item.revision,
                        b.endpoint_revision,
                        b.program_fingerprint,
                        getattr(b.item, "source_revision", None),
                    ),
                }

            alternatives = (
                self.alternatives(query.recover, origin, state, items)
                if query.recover and state is not None
                else None
            )
            out = paging.page(
                items, scope, query, describe=describe, alternatives=alternatives
            )
            shown = out["models"]
            page["catalog"] = out["catalog"]
        models = [self.project(k, v) for k, v in shown]
        for model in models:
            if model["id"] in pairs:
                model["equivalent_model"] = pairs[model["id"]]
        first = items[0][1].native
        default = first.default_effort
        values = items[0][1].item.effort_overrides.get(first.id, first.efforts)
        if default not in values:
            default = None
        files = self.tools.files_capability()
        if not self.broker.ready or not any(
            self.access(b, execution=execution).read for _, b in items
        ):
            # Draft uploads use the application allowlist.
            # Reading remains independently authorized when a turn is sent.
            files.update(reader_ready=False, ocr_ready=False)
        data = capabilities(
            {},
            preferred,
            default if preferred is not None else None,
            files=files,
        )
        fields = {k: any(self.meters.fields(b)[k] for _, b in items) for k in USAGE}
        data.update(
            models=models,
            search_available=any(
                self.access(b, execution=execution).search for _, b in items
            ),
            **page,
            supported_usage_fields=USAGE if self.demo else fields,
        )
        return data

    @property
    def caps(self):
        # Session bookkeeping, title and compression read this repeatedly.
        # Only the targets admitted to this ticket can be relevant here.
        ticket = current_ticket.get()
        if ticket and ticket.targets:
            selectors = dict.fromkeys(
                t.model for t in ticket.targets if t.harness_id == self.harness_id
            )
            return self.capabilities(selectors=selectors)
        return self.capabilities()

    def validate(self, m, e):
        _, data = self.resolve(m)
        levels = [a["value"] for a in data["efforts"]]
        require(
            e is None or e in levels,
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
            # In-turn compression borrows the answer selection and its existing slot.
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

    async def fork_at(self, ref, model, effort, *, state=None):
        ticket = self.ticket()
        target = ticket.targets[0]
        if state is None or target.model != model or target.development:
            return None
        binding = self.bind(model)
        ctx = Operation(
            self.owner,
            self.harness_id,
            self.gateway.programs.get(self.harness_id),
            binding.item,
            binding.item,
            is_remote(ticket.grant.entry),
            ticket.check,
        )
        return await self.gateway.driver.fork(
            ctx, binding.native, effort, ref, state, ticket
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
        require(
            ticket.grant.role == ("demo" if self.demo else "admin")
            and bool(frozen.demo_versions) == bool(self.demo),
            DENIED,
            403,
        )
        self.validate(model, effort)
        remote = is_remote(ticket.grant.entry)
        binding = self.bind(model)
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
            if not self.demo and self.meters.record(
                binding, frozen, data, role=ticket.grant.role
            ):
                self.on_usage()

        def context(used, size):
            if type(size) is int and 0 < size <= 100_000_000:
                self.meters.observe_window(frozen, size, ticket.grant.role)
                if type(used) is int and used >= 0:
                    usage(used, size)

        parent = clock.current()
        approvals = parent.resources.approvals if parent else asyncio.Lock()

        async def permission(*args):
            # Transport tasks need not inherit the caller's activity context.
            async with approvals:
                ctx.authorize()
                granted = await approve(*args)
                ctx.authorize()
                return granted

        from timeline.reducer import current

        owner_native = use_personal_tools(ticket, entry, self.spec)
        if owner_native and not entry.private:
            execution = current.get()
            require(execution and execution.ticket is ticket, DENIED, 403)
        turn = Turn(
            binding.native,
            effort,
            entry.search,
            prompt,
            safe(delta),
            safe(context),
            safe(permission),
            images=images,
            activity=safe(activity),
            replace=safe(replace),
            reader=self.broker.sock_path if entry.token else None,
            token=entry.token,
            broker=self.broker if entry.token else None,
            quota=safe(quota),
            target=replace_target(
                frozen, model=selection(h, self.owner, item, binding.native)
            )
            if self.demo
            else frozen,
            private=entry.private,
            owner_native=owner_native,
            personal=owner_native,
            approval_mode="auto"
            if owner_native
            else ticket.approval_mode
            if not entry.private and ticket.run
            else None,
            native=ticket.native if not entry.private and ticket.run else None,
        )
        order = next(self.directory.sequence)
        key, _ = self.facts(binding)
        try:
            authorize()
            if self.demo:
                ctx, secret = await self.demo.execution(ticket, frozen, ctx)
            else:
                ctx, secret = await self.gateway.connections.execution(
                    self.vault, ctx, ticket.request_id
                )
            ctx = self.directory.context(ctx, binding.endpoint_revision)
            if entry.private and owner_native:
                from timeline.runtime import auxiliary

                async with auxiliary(ticket, frozen):
                    await self.gateway.driver.generate(ctx, secret, turn)
            else:
                await self.gateway.driver.generate(ctx, secret, turn)
            ctx.authorize()
            if not self.demo and not entry.private:
                self.directory.observe(
                    key, observed=True, results=turn.results, order=order
                )
        except CannotResume:
            raise
        except Fault as exc:
            if self.demo:
                raise
            if exc.code in {"AGENT_CHANGED", "UNSUPPORTED_EFFORT"}:
                ctx.authorize()
                self.directory.agent_changed(
                    h,
                    item,
                    binding.program_fingerprint,
                    binding.endpoint_revision,
                    binding.native,
                    effort_only=exc.code == "UNSUPPORTED_EFFORT",
                )
            elif (
                not entry.private
                and turn.feedback.error
                and exc.code == turn.feedback.error
            ):
                ctx.authorize()
                self.directory.observe(
                    key,
                    rejected=turn.feedback.denied,
                    order=order,
                    results={
                        k: v for k, v in turn.results.items() if v == "unsupported"
                    },
                )
                if turn.feedback.denied and ticket.handle:
                    self.gateway.connections.refresh.after_rejection(
                        ticket, self.owner, h, binding.id, isinstance(item, NativeConnection)
                    )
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

"""Workspace-local discovery. This module has no write path to the credential vault."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import OrderedDict
from contextvars import Context
from dataclasses import dataclass, field
from itertools import count

from pydantic import TypeAdapter

from db import finish_io, require
from personal_credentials import Model
from personal_credentials.models import NativeConnection

_ROWS = TypeAdapter(list[Model])
# Resource budgets in bytes, independent of the number or spelling of models.
INDEX_BYTES = 32 * 1024**2
OBSERVATION_BYTES = 2 * 1024**2
TOOLS = ("read", "search", "read_search")


def retained(profile, models):
    """Only explicit configuration belongs to a manifest. Re-discover provider lists."""
    if profile.kind == "custom":
        return models
    return []


def scope(item, fingerprint, endpoint=None):
    return (
        item.execution_revision,
        item.identity_version,
        item.identity,
        item.endpoint_id,
        endpoint,
        item.kind,
        item.provider,
        item.purpose,
        getattr(item, "source_revision", None),
        getattr(item, "base_url", None),
        getattr(item, "protocol", None),
        getattr(item, "intranet_pin", None),
        fingerprint,
    )


def key_for(h, item, model, fingerprint, endpoint):
    # The directory instance is scoped to one owner and library generation.
    details = (
        scope(item, fingerprint, endpoint),
        model.id,
        model.source,
        model.billing,
        model.agent,
    )
    return h, item.connection_id, hashlib.sha256(json.dumps(details).encode()).digest()


@dataclass(slots=True)
class Snapshot:
    scope: tuple
    rows: list[Model] = field(repr=False)
    size: int
    stale: bool = False
    details: dict = field(default_factory=dict, repr=False)
    persisted: bytes | None = field(default=None, compare=False, repr=False)
    selectors: dict[str, list[Model]] | None = field(
        default=None, compare=False, repr=False
    )


@dataclass(slots=True)
class Observation:
    observed: bool = False
    tools: dict[str, tuple[int, str]] = field(default_factory=dict)
    rejected: bool = False
    order: int = -1

    def evidence(self, model):
        result = {}
        for name in TOOLS:
            if name in model.unavailable_tools or (
                name == "read_search" and model.unavailable_tools
            ):
                value = "unsupported"
            elif name in self.tools:
                value = self.tools[name][1]
            else:
                value = "unknown"
            result[name] = value
        return result


class Directory:
    def __init__(self, changed=lambda: None):
        self.entries: dict[tuple, Snapshot] = {}
        self.facts: dict[tuple, Observation] = {}
        self.recent: OrderedDict[tuple, None] = OrderedDict()
        self.writes: set[asyncio.Task] = set()
        self.sequence = count(1)
        self.revisions: dict[str, int] = {}
        self.cache = None
        self.epoch = 0
        self.checked = {}
        self.states = {}
        self.errors = {}
        self.changed = changed
        self.pending = False

    def notify(self, harness):
        self.revisions[harness] = next(self.sequence)
        if not self.pending:
            self.pending = True
            asyncio.get_running_loop().call_soon(self._send, context=Context())

    def _send(self):
        self.pending = False
        self.changed()

    def clear(self, h=None, cid=None):
        self.epoch += 1
        for table in (self.entries, self.facts, self.recent, self.states, self.errors):
            for key in tuple(table):
                if (h is None or key[0] == h) and (cid is None or key[1] == cid):
                    del table[key]

    def state(self, h, cid, value, error=None):
        key = h, cid
        if self.states.get(key) != value or self.errors.get(key) != error:
            self.states[key] = value
            self.errors[key] = error
            self.notify(h)

    def status(self, h, cid):
        return self.states.get((h, cid), "ready")

    def summary(self, h):
        states = {value for (name, _), value in self.states.items() if name == h}
        if states & {"refreshing", "loading"}:
            return "refreshing" if any(k[0] == h for k in self.entries) else "loading"
        if "stale" in states:
            return "stale"
        if "failed" in states and not any(
            name == h and cid and status == "ready"
            for (name, cid), status in self.states.items()
        ):
            return "failed"
        return "ready"

    def prior(self, h, item, fingerprint, endpoint):
        snapshot = self.entries.get((h, item.connection_id))
        if snapshot and snapshot.scope == scope(item, fingerprint, endpoint):
            return snapshot
        return None

    async def restore(self, h, item, fingerprint, endpoint):
        key = h, item.connection_id
        expected = scope(item, fingerprint, endpoint)
        if not self.cache or self.prior(h, item, fingerprint, endpoint):
            return
        before = self.entries.get(key)
        epoch = self.epoch
        cache = self.cache
        match = await asyncio.to_thread(cache.read, *key, expected)
        if (
            not match
            or self.cache is not cache
            or self.entries.get(key) is not before
            or epoch != self.epoch
        ):
            return
        snapshot, digest = match
        snapshot.persisted = digest
        snapshot.size = self.prepare(*key, snapshot.rows, snapshot.details)
        self.entries[key] = snapshot
        ready = self.checked.get(key) == digest
        self.state(*key, "ready" if ready else "refreshing")

    async def save(self, h, cid):
        cache = self.cache
        key = h, cid
        snapshot = self.entries.get(key)
        if not cache or not snapshot or snapshot.stale:
            return
        if snapshot.persisted:
            self.checked[key] = snapshot.persisted
            return

        async def publish():
            temp, digest = await asyncio.to_thread(cache.stage, *key, snapshot)
            try:
                if (
                    self.cache is cache
                    and self.entries.get(key) is snapshot
                    and not snapshot.stale
                ):
                    temp.replace(temp.parent / cid)
                    snapshot.persisted = digest
                    self.checked[key] = digest
            finally:
                temp.unlink(missing_ok=True)

        try:
            await finish_io(asyncio.create_task(publish(), context=Context()))
        except Exception:  # noqa: BLE001 - a cache write must never roll back a successful login
            self.checked.pop(key, None)

    def prepare(self, h, cid, rows, details=None):
        size = (
            len(_ROWS.dump_json(rows))
            + (len(json.dumps(details)) if details else 0)
            + sum(
                # Reserve one refusal record per indexed model. A cache eviction
                # must not convert an explicit rejection into permission to retry.
                1024 + len((row.agent or "").encode())
                for row in rows
            )
        )
        require(
            size
            + sum(entry.size for key, entry in self.entries.items() if key != (h, cid))
            <= INDEX_BYTES,
            "CAPACITY_EXCEEDED",
            409,
        )
        return size

    def publish(self, h, item, fingerprint, endpoint, rows, size, details=None):
        key = h, item.connection_id
        snapshot = Snapshot(
            scope(item, fingerprint, endpoint), rows, size, details=details or {}
        )
        self.state(*key, "ready")
        if self.entries.get(key) != snapshot:
            self.entries[key] = snapshot
            self.notify(h)
        for k, value in tuple(self.facts.items()):
            if k[:2] != key:
                continue
            # A new authenticated inspection allows retrying a rejected feature.
            if value.rejected:
                del self.facts[k]
                self.recent.pop(k, None)
                self.notify(h)
            elif any(status == "unsupported" for _, status in value.tools.values()):
                value.tools = {
                    name: fact
                    for name, fact in value.tools.items()
                    if fact[1] == "supported"
                }
                self._remember(k, value)
                self.notify(h)

    def agent_changed(
        self, h, item, fingerprint, endpoint, model, *, effort_only=False
    ):
        """Refresh on the next authorized read. A late failure cannot age a newer snapshot."""
        prior = self.entries.get((h, item.connection_id))
        if (
            prior
            and not prior.stale
            and prior.scope == scope(item, fingerprint, endpoint)
            and any(m is model for m in prior.rows)
        ):
            if effort_only:
                prior.details.get("models", {}).pop(model.id, None)
                prior.persisted = None
            else:
                prior.stale = True
            self.state(h, item.connection_id, "refreshing")
            self.checked.pop((h, item.connection_id), None)
            self.notify(h)

    def relabel(self, h, old, updated, previous):
        key = (h, updated.connection_id)
        same = old.model_copy(
            update={
                "alias": updated.alias,
                "revision": updated.revision,
                "rotation_base_revision": None,
            }
        )
        if same == updated and previous.scope[0] == old.execution_revision:
            self.entries[key] = Snapshot(
                (updated.execution_revision, *previous.scope[1:]),
                previous.rows,
                previous.size,
                stale=previous.stale,
                details=previous.details,
            )
            self.notify(h)

    def rows(self, h, item, fingerprint, endpoint=None):
        entry = self.entries.get((h, item.connection_id))
        if entry and entry.scope == scope(item, fingerprint, endpoint):
            return entry.rows
        return item.models

    def selections(self, h, owner, item, fingerprint, endpoint, select, key=None):
        """Reverse lookup in the exact discovery generation, including collisions."""
        entry = self.entries.get((h, item.connection_id))
        rows = self.rows(h, item, fingerprint, endpoint)
        if entry is not None and rows is entry.rows:
            if entry.selectors is None:
                selectors = {}
                for native in rows:
                    label = select(owner, item.connection_id, native)
                    selectors.setdefault(label, []).append(native)
                entry.selectors = selectors
            if key is not None:
                for model in entry.selectors.get(key, ()):
                    yield key, model
            else:
                for label, values in entry.selectors.items():
                    for model in values:
                        yield label, model
        else:
            for model in rows:
                label = select(owner, item.connection_id, model)
                if key is None or key == label:
                    yield label, model

    def context(self, ctx, endpoint):
        """Overlay only after the original ciphertext and its exact revision were checked."""
        from dataclasses import replace

        c = ctx.connection
        if not c or isinstance(c, NativeConnection):
            return ctx
        rows = self.rows(ctx.harness_id, c, ctx.program.fingerprint, endpoint)
        if rows is c.models:
            return ctx
        view = c.model_copy(update={"models": rows})
        return replace(ctx, profile=view, connection=view)

    def observe(self, key, *, observed=False, results=None, order=None, rejected=False):
        """Only definite outcomes are submitted. A timed-out check says nothing."""
        entry = self.facts.setdefault(key, Observation())
        changed = False
        if order is None:
            order = next(self.sequence)
        if order > entry.order and (observed or rejected):
            entry.order = order
            changed |= entry.observed != observed or entry.rejected != rejected
            entry.observed, entry.rejected = observed, rejected
        if results:
            for name, value in results.items():
                if name not in TOOLS or value not in {"supported", "unsupported"}:
                    continue
                last, prior = entry.tools.get(name, (-1, "unknown"))
                if order > last:
                    entry.tools[name] = (order, value)
                    changed |= value != prior
        self._remember(key, entry)
        if changed:
            self.notify(key[0])

    def _remember(self, key, entry):
        # Negative facts live with the bound directory until re-inspection.
        # Only replaceable confirmations draw on the separate observation cache.
        self.recent.pop(key, None)
        if entry.rejected or any(v == "unsupported" for _, v in entry.tools.values()):
            return
        self.recent[key] = None
        while len(self.recent) * 1024 > OBSERVATION_BYTES:
            oldest, _ = self.recent.popitem(last=False)
            del self.facts[oldest]
            self.notify(oldest[0])

    def save_later(self, h, cid):
        # The login flow must reach "complete" in the same tick as vault publication.
        task = asyncio.create_task(self.save(h, cid), context=Context())
        self.writes.add(task)
        task.add_done_callback(self.writes.discard, context=Context())

    async def close(self):
        self.changed = lambda: None
        await asyncio.gather(*self.writes, return_exceptions=True)
        self.cache = None
        self.clear()

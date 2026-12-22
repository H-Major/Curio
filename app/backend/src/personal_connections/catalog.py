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

from db import require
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
        self.loading: dict[tuple, asyncio.Task] = {}
        self.sequence = count(1)
        self.revisions: dict[str, int] = {}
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
        for table in (self.entries, self.facts, self.recent):
            for key in tuple(table):
                if (h is None or key[0] == h) and (cid is None or key[1] == cid):
                    del table[key]

    def prepare(self, h, cid, rows):
        size = len(_ROWS.dump_json(rows)) + sum(
            # Reserve one refusal record per indexed model. A cache eviction
            # must not convert an explicit rejection into permission to retry.
            1024 + len((row.agent or "").encode())
            for row in rows
        )
        require(
            size
            + sum(entry.size for key, entry in self.entries.items() if key != (h, cid))
            <= INDEX_BYTES,
            "CAPACITY_EXCEEDED",
            409,
        )
        return size

    def publish(self, h, item, fingerprint, endpoint, rows, size):
        key = h, item.connection_id
        snapshot = Snapshot(scope(item, fingerprint, endpoint), rows, size)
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

    def agent_changed(self, h, item, fingerprint, endpoint, model):
        """Refresh on the next authorized read. A late failure cannot age a newer snapshot."""
        prior = self.entries.get((h, item.connection_id))
        if (
            prior
            and not prior.stale
            and prior.scope == scope(item, fingerprint, endpoint)
            and any(m is model for m in prior.rows)
        ):
            prior.stale = True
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

    def load_once(self, key, work):
        if key in self.loading:
            return
        task = asyncio.create_task(work(), context=Context())
        self.loading[key] = task
        task.add_done_callback(lambda _: self.loading.pop(key, None), context=Context())

    async def close(self):
        self.changed = lambda: None
        tasks = tuple(self.loading.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.clear()

"""Project explicit model grants onto the shared workspace. Never lend an admin principal."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections import Counter
from dataclasses import dataclass, replace
from typing import overload
from urllib.parse import urlsplit

from fastapi import Request
from pydantic import Field

from contracts import CatalogPage, Contract
from db import require, uid
from harness_plugins.registry import BUILTINS
from identity.admin import Match
from identity.common import Revocation, audit, policy
from identity.demo import DemoGroup, DemoPolicy, account, snapshot
from identity.policy import check_version
from personal_connections import paging
from personal_connections.contracts import ModelQuery
from personal_credentials import VaultError
from personal_credentials.models import NativeConnection
from providers import FakeAgentProvider

from .provider import bindings
from .tasks import ExecutionVault


class Query(Contract):
    q: str | None = Field(default=None, max_length=1024)
    selected_only: bool = False
    cursor: str | None = Field(default=None, min_length=1, max_length=128)
    limit: int = Field(default=50, ge=1, le=200)


class Selection(Contract):
    option_id: str = Field(max_length=64)
    selected: bool
    catalog_revision: str = Field(max_length=64)


class Option(Contract):
    option_id: str
    connection_label: str
    provider: str | None
    model_label: str
    source_tags: list[str] | None
    selected: bool
    available: bool
    reason: str | None


class Options(Contract):
    revision: int
    catalog: CatalogPage
    items: list[Option]


@dataclass(frozen=True)
class Candidate:
    cid: str
    selector: str
    digest: str
    option: Option


def source_tags(item):
    if not item.base_url:
        return []
    url = urlsplit(item.base_url)
    tags = []
    host = url.hostname or ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if (
        host == "localhost"
        or host.endswith(".localhost")
        or address
        and address.is_loopback
    ):
        tags.append("local")
    elif (
        item.intranet_pin
        or address
        and not address.is_global
        or "." not in host
        or host.endswith((".local", ".lan", ".internal", ".home.arpa"))
    ):
        tags.append("intranet")
    if url.scheme == "http":
        tags.append("http")
    return tags


def fingerprint(owner, h, selector, b):
    c, m = b.item, b.native
    identity = [
        owner,
        h,
        c.connection_id,
        c.identity_version,
        c.identity,
        c.provider,
        c.purpose,
        c.endpoint_id,
        c.base_url,
        c.protocol,
        c.intranet_pin,
        getattr(c, "origin", None),
        selector,
        m.source,
        m.billing,
        m.id,
    ]
    return hashlib.sha256(
        json.dumps(identity, separators=(",", ":")).encode()
    ).hexdigest()


def option_id(digest):
    return hashlib.sha256(("demo-option-v1:" + digest).encode()).hexdigest()


def shareable(item):
    return not (isinstance(item, NativeConnection) and item.host_login)


class DemoAccess:
    def __init__(self, gateway):
        self.gateway = gateway
        self.auth = gateway.auth
        self._vault = None

    @property
    def vault(self):
        if self._vault is None:
            row = self.auth.db.execute(
                "SELECT id FROM users WHERE role='admin' AND state='active'"
            ).fetchone()
            require(row, "SERVICE_UNAVAILABLE", 503)
            self._vault = ExecutionVault(self.auth.store.root, row[0])
            self._vault.native = self.gateway.connections.native
        return self._vault

    def revision(self):
        return policy(self.auth.db)["revision"]

    async def execution(self, ticket, frozen, ctx):
        """Delegate only the credential transaction, never the turn/workspace."""
        ctx.authorize()
        require(
            ticket.grant.role == "demo"
            and shareable(ctx.connection)
            and ctx.owner == ticket.grant.user_id
            and frozen in ticket.targets
            and frozen.harness_id == ctx.harness_id
            and frozen.connection_id == ctx.connection.connection_id
            and frozen.demo_versions == self.versions(ctx.harness_id, frozen.model),
            "PERMISSION_DENIED",
            403,
        )
        # Existing reveal/refresh/native guards bind the credential owner and
        # the guard above rechecks the original ticket on every external I/O.
        source = replace(ctx, owner=self.vault.owner_id)
        bound, secret = await self.gateway.connections.execution(
            self.vault, source, ticket.request_id
        )
        bound.authorize()
        return replace(bound, owner=ctx.owner), secret

    def uses(self, owner):
        return self._vault is not None and self._vault.owner_id == owner

    def enabled(self, h):
        return bool(
            self.auth.db.execute(
                "SELECT 1 FROM demo_harnesses WHERE harness_id=? AND enabled=1", (h,)
            ).fetchone()
        )

    def grants(self, h, key=None):
        sql = """SELECT m.*,g.revision AS group_revision FROM demo_models m
               JOIN demo_harnesses g USING(harness_id) JOIN system_policy p ON p.id=1
               WHERE m.harness_id=? AND m.enabled AND g.enabled AND p.demo_enabled AND m.owner_id=?"""
        args = (h, self.vault.owner_id)
        if key is not None:
            sql += " AND m.grant_id=?"
            args += (key,)
        return self.auth.db.execute(sql, args).fetchall()

    def manifest(self, h):
        allowed = {r["connection_id"] for r in self.grants(h)}
        if not allowed:
            return None
        state = self.vault.list(h)
        return state.model_copy(
            update={
                "connections": [
                    c
                    for c in state.connections
                    if c.connection_id in allowed and shareable(c)
                ]
            }
        )

    def catalog(self, h, state, key, frozen):
        owner = self.vault.owner_id
        allowed = {row["binding_digest"]: row for row in self.grants(h, key)}
        if not allowed:
            return
        selector = next(iter(allowed.values()))["selection_id"] if key else None
        for label, b in bindings(self.gateway, h, owner, state, selector, frozen):
            row = allowed.get(fingerprint(owner, h, label, b))
            if row:
                yield row["grant_id"], b

    def versions(self, h, key):
        rows = self.grants(h, key)
        require(len(rows) == 1, "PERMISSION_DENIED", 403)
        return rows[0]["group_revision"], rows[0]["revision"]

    def _live(self, h):
        owner = self.vault.owner_id
        if not self.auth.db.execute(
            "SELECT enabled FROM harness_policy WHERE harness_id=? AND enabled", (h,)
        ).fetchone():
            return
        manifest = self.vault.list(h)
        if not manifest.enabled:
            return
        if h == "fake" and self.auth.cfg.provider == "fake":
            for m in FakeAgentProvider().caps["models"]:
                yield (
                    "fake",
                    m["id"],
                    hashlib.sha256((owner + ":fake:" + m["id"]).encode()).hexdigest(),
                    m["label"],
                    "Fake",
                    None,
                    [],
                    True,
                )
            return
        directory = self.gateway.connections.directory(owner)
        rows = list(bindings(self.gateway, h, owner, manifest))
        counts = Counter(k for k, _ in rows)
        for k, b in rows:
            if counts[k] != 1 or not shareable(b.item):
                continue
            item = b.item
            yield (
                item.connection_id,
                k,
                fingerprint(owner, h, k, b),
                b.native.label or b.native.id,
                item.alias,
                item.provider,
                source_tags(item),
                directory.status(h, item.connection_id) == "ready",
            )

    def options(self, h):
        saved = {
            r["binding_digest"]: r
            for r in self.auth.db.execute(
                "SELECT * FROM demo_models WHERE harness_id=? AND enabled", (h,)
            )
        }
        if h not in BUILTINS.ids and not (
            h == "fake" and self.auth.cfg.provider == "fake"
        ):
            require(saved, "NOT_FOUND", 404)
            live = []
        else:
            try:
                live = list(self._live(h))
            except VaultError:
                live = []
        for cid, key, d, label, alias, provider, tags, available in live:
            yield Candidate(
                cid,
                key,
                d,
                Option(
                    option_id=option_id(d),
                    connection_label=alias,
                    provider=provider,
                    model_label=label,
                    source_tags=tags,
                    selected=saved.pop(d, None) is not None,
                    available=available,
                    reason=None if available else "CATALOG_UNAVAILABLE",
                ),
            )
        for d, row in saved.items():
            yield Candidate(
                row["connection_id"],
                row["selection_id"],
                d,
                Option(
                    option_id=option_id(d),
                    connection_label="原连接已失效",
                    provider=None,
                    model_label=row["model_label"],
                    source_tags=None,
                    selected=True,
                    available=False,
                    reason="MODEL_UNAVAILABLE",
                ),
            )

    def groups(self):
        names = {s.id: s.display_name for s in BUILTINS.all()}
        if self.auth.cfg.provider == "fake":
            names["fake"] = "Fake"
        for row in self.auth.db.execute("SELECT harness_id FROM demo_harnesses"):
            names.setdefault(row[0], row[0])
        for h, name in names.items():
            enabled = self.enabled(h)
            saved = self.auth.db.execute(
                "SELECT count(*) FROM demo_models WHERE harness_id=? AND enabled", (h,)
            ).fetchone()[0]
            available = 0
            state = "ready"
            if enabled and saved:
                state = self.gateway.connections.directory(self.vault.owner_id).summary(
                    h
                )
                available = sum(
                    1
                    for c in self.options(h)
                    if c.option.selected and c.option.available
                )
                if not available and state in {"loading", "refreshing"}:
                    available = None
            yield DemoGroup(
                harness_id=h,
                display_name=name,
                enabled=enabled,
                selected_count=saved,
                available_count=available,
                catalog_state=state,
            )

    def changed(self, h, cancel, grant_id=None, connection_id=None):
        row = account(self.auth.db)
        if row:
            self.auth.on_revoke(
                Revocation(
                    "connection",
                    user_id=row["id"],
                    harness_id=h,
                    demo_grant=grant_id,
                    connection_id=connection_id,
                    cancel_work=cancel,
                )
            )


class DemoFake(FakeAgentProvider):
    """Use the same explicit per-model grants in isolated Fake deployments."""

    def __init__(self, tools, demo):
        self.demo = demo
        super().__init__(tools)

    @property
    def caps(self):
        choices = {
            row["selection_id"]: row["grant_id"] for row in self.demo.grants("fake")
        }
        models = [
            dict(m, id=choices[m["id"]])
            for m in self._full["models"]
            if m["id"] in choices
        ]
        return dict(
            self._full,
            models=models,
            default_model=choices.get(self._full["default_model"]),
            auth_status="authenticated" if models else "unauthenticated",
        )

    @caps.setter
    def caps(self, value):
        self._full = value


@overload
def choices(runtime, h, query: None) -> tuple[list[Candidate], str]: ...


@overload
def choices(runtime, h, query: Query) -> Options: ...


def choices(runtime, h, query):
    service = runtime.gateway.demo
    version = policy(service.auth.db)["revision"]
    rows = list(service.options(h))
    scope = ("demo", runtime.handle.owner, runtime.handle.library_id, h, version)

    def describe(c):
        return {
            "id": c.option.option_id,
            "label": c.option.model_label,
            "connection_label": c.option.connection_label,
            "source": c.option.provider,
            "available": c.option.available,
        }

    page = paging.page(rows, scope, None, describe=describe)
    revision = page["catalog"]["revision"]
    if query is None:
        return rows, revision
    shown = [c for c in rows if not query.selected_only or c.option.selected]
    data = paging.page(
        shown,
        (*scope, revision, query.selected_only),
        ModelQuery(
            view="capabilities", q=query.q, cursor=query.cursor, limit=query.limit
        ),
        describe=describe,
    )
    return Options(
        revision=version,
        catalog=CatalogPage(**(data["catalog"] | {"revision": revision})),
        items=[c.option for c in data["models"]],
    )


def register(router, runtime):
    @router.post("/admin/demo/harnesses/{h}/models/query", response_model=Options)
    async def models(h: str, body: Query):
        return choices(runtime, h, body)

    @router.patch("/admin/demo/harnesses/{h}/models", response_model=DemoPolicy)
    async def select(h: str, body: Selection, req: Request, match: Match = None):
        gateway = runtime.gateway
        auth = gateway.auth
        grant_id = None
        async with auth.write(req.scope) as (db, now):
            config = check_version(auth, match)
            require(gateway.demo.enabled(h), "STATE_CONFLICT")
            rows, revision = choices(runtime, h, None)
            require(revision == body.catalog_revision, "CATALOG_CHANGED")
            found = [c for c in rows if c.option.option_id == body.option_id]
            require(len(found) == 1, "NOT_FOUND", 404)
            item = found[0]
            require(not body.selected or item.option.available, "STATE_CONFLICT")
            if item.option.selected != body.selected:
                grant_id = db.execute(
                    """INSERT INTO demo_models
                      (grant_id,harness_id,owner_id,connection_id,selection_id,binding_digest,model_label,enabled,revision)
                      VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(binding_digest) DO UPDATE SET
                      enabled=excluded.enabled,revision=excluded.revision,model_label=excluded.model_label
                      RETURNING grant_id""",
                    (
                        uid(),
                        h,
                        runtime.handle.owner,
                        item.cid,
                        item.selector,
                        item.digest,
                        item.option.model_label,
                        body.selected,
                        config["revision"] + 1,
                    ),
                ).fetchone()[0]
                db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
                audit(
                    db,
                    req.scope,
                    now,
                    "demo.select" if body.selected else "demo.unselect",
                    target=grant_id,
                )
        if grant_id:
            gateway.demo.changed(h, not body.selected, grant_id)
        return snapshot(gateway)

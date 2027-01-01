"""Owner-only, in-memory projection over the current host configuration."""

import asyncio
import os
import platform
import time
from contextlib import suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from pydantic import Field, ValidationError

from contracts import Contract
from db import Fault, require, uid
from identity.common import Revocation, audit, revision
from personal_credentials.safe import VaultError, decode, read, write
from personal_credentials.vault import check_metadata

from .key_inventory import project_native
from .native_cache import NativeCache
from .native_sources import digest, helper_id, scan
from .policy import CatalogOwner, settings
from .profiles import checked_result

SLOT_VERSION = 1
TRANSIENT_DISCOVERY = {
    "NETWORK_TIMEOUT",
    "PROXY_UNAVAILABLE",
    "PROVIDER_UNAVAILABLE",
    "ANTIGRAVITY_UNAVAILABLE",
}

STARTUP_DELAYS = (0, 1, 2, 4, 8)
_RETRYABLE_READS = {
    "PROVIDER_UNAVAILABLE",
    "NETWORK_TIMEOUT",
    "CONNECTION_CATALOG_TIMEOUT",
    "CONNECTION_CHECK_TIMEOUT",
    "CATALOG_TRANSPORT_INTERRUPTED",
    "CODEX_UNREACHABLE",
}


@dataclass(frozen=True)
class Inspection:
    stamp: float
    fingerprint: str
    bindings: dict[str, str]
    revision: int
    reason: str | None


def scan_reason(entries, failed):
    """An incomplete scan can never establish absence or invalid credentials."""
    states = {entry.state for entry in entries}
    if "ready" in states:
        return None
    if failed:
        return "NATIVE_SCAN_INCOMPLETE"
    if not states:
        return "NATIVE_EMPTY"
    if states <= {"off", "disabled"}:
        return "NATIVE_DISABLED"
    active = states - {"off", "disabled"}
    if "network_exhausted" in active:
        return "NATIVE_NETWORK_UNAVAILABLE"
    if active == {"login_required"}:
        return "NATIVE_AUTH_REQUIRED"
    if active == {"no_models"}:
        return "NATIVE_NO_MODELS"
    if active == {"approval_required"}:
        return "NATIVE_APPROVAL_REQUIRED"
    return "NATIVE_UNCONFIRMED"


class Mode(Contract):
    enabled: bool = False
    revision: int = 1


class Refresh(Contract):
    origin: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    enabled: bool | None = None
    approve: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    force: bool = False


class Entry(Contract):
    api_key: bool  # Drop legacy cached listings that cannot distinguish account and key rows.
    origin: str | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    alias: str
    models: int
    state: str


class Listing(Contract):
    items: list[Entry]
    program_changed: bool
    unsupported: int
    components: list[str]
    approval: str | None


class Snapshot(Contract):
    mode: Mode
    listing: Listing | None


def host_id():
    marker = Path("/etc/machine-id")
    return digest(
        [
            platform.node(),
            marker.read_text().strip() if marker.is_file() else "",
            str(Path.home()),
        ]
    )


class Native:
    def __init__(self, service):
        self.service = service
        self.auth = service.auth
        self.mode = Mode()
        self.owner = None
        self.loaded = False
        self.grants = {}
        self.disabled: set[str] = set()
        self.catalogs = {}
        self.key_index = {}
        self.inspected: dict[str, Inspection] = {}
        self.locks = {}
        self.refreshing = {}
        self.attempts: dict[str, int] = {}
        self.stale = {}

    def load(self):
        if self.loaded:
            return
        self.path = self.auth.store.root / "native.json"
        self.listings = NativeCache(self.auth.store.root)
        if os.path.lexists(self.path):
            try:
                data = decode(read(self.path, limit=512 * 1024))
                mode = Mode.model_validate(data["mode"])
                if (
                    data["host"] == host_id()
                    and data.get("uid", os.getuid() if os.name == "posix" else None)
                    == (os.getuid() if os.name == "posix" else None)
                    and isinstance(data["grants"], dict)
                ):
                    self.disabled = set(data.get("disabled", []))
                    self.owner, self.grants = data["owner"], data["grants"]
                    # Legacy disabled hashes cannot identify renamed sources. Require
                    # explicit reactivation instead of silently enabling those accounts.
                    if self.disabled and data.get("slot_version") != SLOT_VERSION:
                        self.mode = Mode(revision=mode.revision + 1)
                        self.grants = {}
                    else:
                        self.mode = mode
                else:
                    self.mode = Mode(revision=mode.revision + 1)
            except (OSError, VaultError, ValueError, KeyError, TypeError):
                self.mode = Mode()
        self.loaded = True

    def _save(self, owner, mode, grants, disabled):
        write(
            self.path,
            {
                "slot_version": SLOT_VERSION,
                "mode": mode.model_dump(),
                "host": host_id(),
                "uid": os.getuid() if os.name == "posix" else None,
                "owner": owner,
                "grants": grants,
                "disabled": sorted(disabled),
            },
        )

    def bootstrap(self, owner):
        """Run under the system write gate, once for the original host and admin."""
        self.load()
        if (
            self.owner
            or os.path.lexists(self.path)
            or self.auth.db.execute(
                "SELECT 1 FROM audit_events WHERE event IN ('native.activation','native.automatic','site.offline_restore') LIMIT 1"
            ).fetchone()
        ):
            return
        require(
            self.auth.db.execute(
                "SELECT 1 FROM users WHERE id=? AND role='admin' AND state='active' AND NOT is_demo",
                (owner,),
            ).fetchone(),
            "PERMISSION_DENIED",
            403,
        )
        mode = Mode(enabled=True, revision=self.mode.revision + 1)
        audit(
            self.auth.db,
            {"curio.request_id": uid()},
            self.auth.clock(),
            "native.automatic",
            target=owner,
        )
        self._save(owner, mode, {}, set())
        self.owner, self.mode = owner, mode

    def active(self, owner):
        self.load()
        return self.mode.enabled and owner == self.owner

    def admin(self, who):
        if isinstance(who, CatalogOwner):
            who.check(self.service)
            require(
                who.role == "admin" and self.active(who.user_id),
                "PERMISSION_DENIED",
                403,
            )
            return self.mode
        self.auth.check_live(who)
        require(
            who.role == "admin" and "harness.manage" in who.permissions,
            "PERMISSION_DENIED",
            403,
        )
        self.load()
        require(
            not self.mode.enabled or self.owner == who.user_id, "PERMISSION_DENIED", 403
        )
        return self.mode

    def snapshot(self, actions):
        mode = self.admin(actions.who)
        listing = None
        if mode.enabled:
            cached = self.listings.read(
                actions.h, actions.who.user_id, actions.library, mode.revision
            )
            if cached:
                with suppress(ValidationError):
                    listing = Listing.model_validate_json(cached)
        return Snapshot(mode=mode, listing=listing)

    async def change(self, scope, enabled, match, *, approval=None, source=None):
        who = scope["curio.principal"]
        async with self.auth.write(scope) as (db, now):
            current = self.admin(who)
            self.auth.check_live(who, recent=True)
            require(current.revision == revision(match), "REVISION_CONFLICT")
            mode = Mode(enabled=enabled, revision=current.revision + 1)
            grants = dict(self.grants) if enabled else {}
            if approval:
                require(current.enabled and enabled, "PERMISSION_DENIED", 403)
                grants[approval[0]] = approval[1]
            disabled = self.disabled.copy()
            event = "native.components" if approval else "native.activation"
            if source:
                require(current.enabled and enabled, "PERMISSION_DENIED", 403)
                (disabled.discard if source[1] else disabled.add)(source[0])
                event = "native.source"
            audit(db, scope, now, event)
            self._save(who.user_id, mode, grants, disabled)
        self.owner, self.mode, self.grants, self.disabled = (
            who.user_id,
            mode,
            grants,
            disabled,
        )
        self.listings.discard()
        self.key_index.clear()
        if not enabled:
            for h in list(self.catalogs):
                self.publish(h, {})
            self.stale.clear()
            self.inspected.clear()
        return mode

    def publish(self, h, items):
        previous = self.catalogs.get(h, {})
        self.catalogs[h] = items
        stale = self.stale.setdefault(h, {})
        for cid in items:
            stale.pop(cid, None)
        for cid, item in previous.items():
            if cid not in items:
                stale[cid] = Entry(
                    id=cid,
                    alias=item.alias,
                    models=0,
                    state="stale",
                    api_key=item.purpose == "api_key",
                )
                self.auth.on_revoke(
                    Revocation(
                        "connection",
                        user_id=self.owner,
                        harness_id=h,
                        connection_id=cid,
                        cancel_work=True,
                    )
                )
        while len(stale) > 128:
            stale.pop(next(iter(stale)))

    def project(self, manifest):
        if manifest.owner_id != self.owner or not self.mode.enabled:
            return manifest
        extra = self.catalogs.get(manifest.harness_id)
        if not extra:
            return manifest
        return manifest.model_copy(
            update={"connections": [*manifest.connections, *extra.values()]}
        )

    async def credential(self, h, source, authorize):
        if not source.helper:
            return source.secret
        from isolation.process import Process, helper, installed

        command = source.helper
        key = await asyncio.to_thread(helper_id, command)

        def guard():
            authorize()
            require(key in self.grants.get(h, ()), "PERMISSION_DENIED", 403)

        guard()
        require(installed(), "HARNESS_UNAVAILABLE", 503)
        image = helper(command)
        result = await Process(guard).output(image, limit=8192)
        from .local_sources import valid_key

        token = result.decode().strip()
        require(valid_key(token), "LOGIN_REQUIRED", 503)
        return {"OPENAI_API_KEY": token}

    async def inspect(self, grant, source, item, guard):
        h, owner = grant.h, grant.owner

        async def inspect_candidate():
            ctx = grant.operation()

            def check():
                guard()
                grant.authorize()

            secret = await self.credential(h, source, check)
            check_metadata(item, secret)
            result = await self.service.driver.inspect(
                replace(ctx, authorize=check), secret
            )
            check()
            result = checked_result(
                result,
                item,
                login=item.purpose == "oauth" and not item.identity,
            )
            checked = source.connection(owner, h, result.identity)
            models = result.models if result.models is not None else item.models
            require(models, "MODEL_UNAVAILABLE", 503)
            checked = checked.model_copy(update={"models": models})
            check_metadata(checked, secret)
            return checked

        return await self.service.run(grant, inspect_candidate)

    async def inspect_for_catalog(
        self, actions, grant, source, item, guard, resume=None
    ):
        """Bounded startup checks. A retry never shares the failed task's grant."""
        automatic = (
            isinstance(actions.who, CatalogOwner)
            and not source.helper
            and (
                item.purpose == "api_key"
                or source.host_login
                or isinstance(source.secret, dict)
                and source.secret.get("local_access") is True
            )
        )
        delays = STARTUP_DELAYS if automatic else (0,)
        try:
            for attempt, delay in enumerate(delays, 1):
                if delay:
                    self.attempts[grant.h] = attempt
                    await asyncio.sleep(delay)
                    guard()
                    grant.timing = None
                    grant.check()
                    current, _ = await asyncio.to_thread(scan, grant.owner, grant.h)
                    guard()
                    grant.check()
                    require(
                        current.get(item.origin) == source, "LOCAL_CONNECTION_CHANGED"
                    )
                    grant = actions.grant(
                        f'"{grant.expected}"', profile=item, execute=True
                    )
                if resume:
                    grant.discovery.identify = partial(resume, grant)
                try:
                    return grant, await self.inspect(grant, source, item, guard)
                except Fault as exc:
                    if not automatic or exc.code not in _RETRYABLE_READS:
                        raise
                finally:
                    grant.discovery.identify = None
        finally:
            self.attempts.pop(grant.h, None)
        raise Fault("CATALOG_RETRIES_EXHAUSTED", 503)

    def first_use_reason(self, owner, h, program):
        result = self.inspected.get(h)
        if (
            result
            and program
            and self.active(owner)
            and result.fingerprint == program.fingerprint
            and result.revision == self.mode.revision
        ):
            return result.reason
        return None

    async def refresh(self, actions, body, scope, match):
        h = actions.h
        self.refreshing[h] = self.refreshing.get(h, 0) + 1
        try:
            if not isinstance(actions.who, CatalogOwner):
                await self.service.refresh.join(actions.who.user_id, h, None)
            async with self.locks.setdefault(h, asyncio.Lock()):
                return await self._refresh(actions, body, scope, match)
        finally:
            if self.refreshing[h] == 1:
                del self.refreshing[h]
            else:
                self.refreshing[h] -= 1

    async def _refresh(self, a, body, scope, match):
        h, owner = a.h, a.who.user_id
        mode = self.admin(a.who)
        require(mode.enabled, "PERMISSION_DENIED", 403)
        programs = self.service.programs
        program_changed = False
        if not isinstance(a.who, CatalogOwner) and hasattr(programs, "follow_native"):
            program_changed = bool(await programs.follow_native(scope, h, mode))
            if program_changed:
                # Invalidate the old program before any directory probe can use it.
                await programs.verify(h)
        sources, failed = await asyncio.to_thread(scan, owner, h)
        if body.origin is not None or body.enabled is not None:
            require(
                not isinstance(a.who, CatalogOwner)
                and body.origin in sources
                and body.enabled is not None
                and not body.approve,
                "REVISION_CONFLICT",
            )
            mode = await self.change(
                scope, True, match, source=(body.origin, body.enabled)
            )
            if not body.enabled:
                self.publish(
                    h,
                    {
                        k: v
                        for k, v in self.catalogs.get(h, {}).items()
                        if v.origin != body.origin
                    },
                )
        components = {}
        pending = set()
        for origin, source in sources.items():
            if origin in self.disabled:
                continue
            if source.helper:
                try:
                    key = await asyncio.to_thread(helper_id, source.helper)
                    components[key] = Path(source.helper[0]).name
                    if key not in self.grants.get(h, ()):
                        pending.add(source.helper)
                except Exception:  # noqa: BLE001 - unsupported host command
                    failed += 1
        approval = (
            digest([h, mode.revision, sorted(components)])
            if components.keys() - set(self.grants.get(h, ()))
            else None
        )
        if body.approve:
            require(not isinstance(a.who, CatalogOwner), "PERMISSION_DENIED", 403)
            require(approval and approval == body.approve, "REVISION_CONFLICT")
            mode = await self.change(
                scope, True, match, approval=(h, sorted(components))
            )
            approval = None
            pending.clear()

        def guard():
            require(self.admin(a.who) == mode, "REVISION_CONFLICT")

        guard()
        entries, items, failures = [], {}, {}
        program = self.service.programs.get(h)
        manifest = a.vault.list(h)
        available = (
            not program_changed
            and settings(self.auth, h)[1]
            and manifest.enabled
            and program
            and self.service.driver.supports(h, program)
        )
        inspection = self.inspected.get(h)
        previous = inspection.bindings if inspection else {}
        bindings = {}
        reuse = (
            not body.force
            and program
            and inspection
            and program.fingerprint == inspection.fingerprint
            and time.monotonic() - inspection.stamp < 60
        )
        index = self.service.directory(owner)
        for source in sources.values():
            item = source.connection(owner, h)
            state = "disabled"
            if item.origin in self.disabled:
                state = "off"
            elif source.helper in pending:
                state = "approval_required"
            elif available:
                cid = item.connection_id
                old = cached = snapshot = None
                try:
                    # Preserve the last display identity on transport failure only.
                    # A host login still requires a live CLI check on every use.
                    snapshot = digest([item.origin, source.secret]) if item.needs_reauth else None
                    cache_id = previous.get(snapshot, cid) if snapshot else cid
                    cached = self.catalogs.get(h, {}).get(cache_id)
                    if (
                        reuse
                        and not item.host_login
                        and not source.helper
                        and cached
                        and cached.source_revision == item.source_revision
                        and cached.default_model == item.default_model
                        and cached.models
                        and not getattr(
                            index.entries.get((h, cache_id)), "stale", False
                        )
                        and index.states.get((h, cache_id), "ready") == "ready"
                    ):
                        item = cached.model_copy(update={"alias": item.alias})
                    else:
                        grant = a.grant(
                            f'"{manifest.revision}"', profile=item, execute=True
                        )

                        async def resume(grant, identity=None, source=source):
                            # A host subscription may only acquire its stable ID
                            # after WHO. Publish and report errors under that ID.
                            nonlocal item, cid, old
                            if identity and item.identity:
                                require(identity == item.identity, "LOCAL_CONNECTION_CHANGED")
                            current = (
                                source.connection(owner, h, identity)
                                if identity is not None
                                else item
                            )
                            await index.restore(h, current, program.fingerprint, None)
                            guard()
                            if identity is not None:
                                grant.authorize()
                            else:
                                grant.check()
                            if current.connection_id != cid:
                                index.clear(h, cid)
                                item, cid = current, current.connection_id
                            old = index.prior(h, item, program.fingerprint, None)
                            if old:
                                if not body.force:
                                    grant.discovery.resume(old)
                                self.catalogs.setdefault(h, {})[cid] = item.model_copy(
                                    update={"models": old.rows}
                                )
                            index.state(h, cid, "refreshing" if old else "loading")

                        if item.needs_reauth:
                            index.state(h, cid, "loading")
                        else:
                            await resume(grant)
                        grant, item = await self.inspect_for_catalog(
                            a, grant, source, item, guard, resume if item.needs_reauth else None
                        )
                        guard()
                        # The inspection timer has drained. Recheck the binding at
                        # publication without extending the driver's access lease.
                        grant.timing = None
                        grant.check()
                        size = index.prepare(
                            h, item.connection_id, item.models, grant.discovery.details
                        )
                        if item.connection_id != cid:
                            index.clear(h, cid)
                        index.publish(
                            h,
                            item,
                            program.fingerprint,
                            None,
                            item.models,
                            size,
                            grant.discovery.details,
                        )
                        self.catalogs.setdefault(h, {})[item.connection_id] = item
                        await index.save(h, item.connection_id)
                        guard()
                    items[item.connection_id] = item
                    if snapshot:
                        bindings[snapshot] = item.connection_id
                    state = "ready"
                except Exception as exc:  # noqa: BLE001 - one invalid provider must not hide siblings
                    guard()
                    code = exc.code if isinstance(exc, Fault) else "CATALOG_UNAVAILABLE"
                    if (
                        code in TRANSIENT_DISCOVERY
                        and item.needs_reauth
                        and snapshot
                        and cached
                        and cached.identity
                        and (not item.identity or item.identity == cached.identity)
                        and cached.origin == item.origin
                        and cached.source_revision == item.source_revision
                        and self.service.programs.get(h) is program
                    ):
                        prior = index.prior(h, cached, program.fingerprint, None)
                        if prior:
                            index.clear(h, cid)
                            item = cached.model_copy(update={"alias": item.alias})
                            cid, old = cached.connection_id, prior
                    if (
                        old
                        and code
                        not in (
                            "LOGIN_REQUIRED",
                            "ANTIGRAVITY_AUTH",
                            "ANTIGRAVITY_CHANGED",
                            "LOCAL_CONNECTION_CHANGED",
                            "PERMISSION_DENIED",
                            "REVISION_CONFLICT",
                        )
                        and self.service.programs.get(h) is program
                    ):
                        item = item.model_copy(update={"models": old.rows})
                        items[cid] = item
                        if snapshot and item.identity and code in TRANSIENT_DISCOVERY:
                            bindings[snapshot] = cid
                        index.state(h, cid, "stale", code)
                    else:
                        failures[cid] = code
                    if code in {"LOGIN_REQUIRED", "ANTIGRAVITY_AUTH"}:
                        state = "login_required"
                    elif code in {"MODEL_UNAVAILABLE", "ANTIGRAVITY_NO_MODELS"}:
                        state = "no_models"
                    elif code == "CATALOG_RETRIES_EXHAUSTED":
                        state = "network_exhausted"
                    elif code in TRANSIENT_DISCOVERY or code in _RETRYABLE_READS:
                        state = "network_error"
                    else:
                        state = "check_failed"
            entries.append(
                Entry(
                    id=item.connection_id,
                    origin=item.origin,
                    api_key=item.purpose=="api_key",
                    alias=item.alias,
                    models=len(item.models),
                    state=state,
                )
            )
        guard()
        require(
            program is self.service.programs.get(h)
            and manifest.revision == a.vault.list(h).revision,
            "REVISION_CONFLICT",
        )
        self.key_index[h] = project_native(a, sources, mode)
        self.publish(h, items)
        # Revoking a removed source clears its directory. Report the current
        # failure after that cleanup so a rejected login stays distinguishable.
        for cid, code in failures.items():
            index.state(h, cid, "failed", code)
        if available:
            index.state(h, None, "ready")
        if program:
            self.inspected[h] = Inspection(
                inspection.stamp if reuse and inspection else time.monotonic(),
                program.fingerprint,
                bindings,
                mode.revision,
                scan_reason(entries, failed) if available else None,
            )
        listed = {entry.id for entry in entries}
        entries.extend(v for k, v in self.stale[h].items() if k not in listed)
        listing = Listing(
            items=entries,
            program_changed=program_changed,
            unsupported=failed,
            components=sorted(set(components.values())),
            approval=approval,
        )
        library = a.who.library if isinstance(a.who, CatalogOwner) else a.library
        self.listings.save(
            h,
            owner,
            library,
            mode.revision,
            listing.model_copy(update={"approval": None}).model_dump_json(),
        )
        index.notify(h)
        return listing

    async def execution(self, vault, ctx):
        item, owner, h = ctx.connection, ctx.owner, ctx.harness_id

        def guard():
            ctx.authorize()
            require(
                owner == vault.owner_id
                and self.active(owner)
                and item.origin not in self.disabled
                and ctx.profile == item
                and self.catalogs.get(h, {}).get(item.connection_id) == item,
                "PERMISSION_DENIED",
                403,
            )

        guard()
        sources, _ = await asyncio.to_thread(scan, owner, h)
        source = sources.get(item.origin)
        require(
            source
            and source.connection(owner, h).source_revision == item.source_revision,
            "LOCAL_CONNECTION_CHANGED",
        )
        assert source is not None
        current = replace(ctx, authorize=guard)
        secret = await self.credential(h, source, guard)
        guard()
        check_metadata(item, secret)
        if h == "dsh" and item.purpose == "oauth":
            from isolation.dsh import account

            await account.identity(current, secret)
        elif item.purpose == "oauth" and not source.profile.identity:
            # Opaque host grants must prove the selected identity on every use.
            # A renewed grant lives only for this operation, never in the host or vault.
            require(item.identity, "LOGIN_REQUIRED", 403)
            renewed = await self.service.driver.rotate(current, secret)
            if renewed is not None:
                secret = checked_result(renewed, item).secret
                require(secret and renewed.models is None, "LOGIN_REQUIRED", 403)
                check_metadata(item, secret)
        guard()
        return current, secret

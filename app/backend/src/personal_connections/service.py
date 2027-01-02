"""One service per instance. Leases, pending credentials and driver work never cross owners."""

from __future__ import annotations

import asyncio
import sqlite3
from collections import OrderedDict
from contextlib import nullcontext, suppress
from contextvars import Context
from weakref import WeakValueDictionary

from pydantic import ValidationError

from db import Fault, require
from harness_plugins.registry import BUILTINS
from identity.common import Revocation, audit, stamp
from identity.security import RateLimit
from opencode.models import PROVIDERS
from personal_credentials import Profile, VaultError
from personal_credentials.models import NativeConnection
from personal_credentials.vault import check_metadata

from . import contracts as dto
from . import login, paging, rotation
from .catalog import Directory, Observation, key_for, retained
from .driver import Result
from .native import Native
from .policy import CatalogOwner, Grant, pending_approval, settings, target
from .profiles import check_duplicate, checked_result, custom_name
from .refresh import RefreshQueue
from .timing import InspectionExpired, inspection


class Connections:
    def __init__(
        self,
        auth,
        programs,
        driver,
        connection_busy,
        *,
        catalog_changed=lambda owner: None,
    ):
        self.auth = auth
        self.programs = programs
        self.driver = driver
        self.connection_busy = connection_busy
        self.flows: dict[str, login.Flow] = {}
        self.active: set[Grant] = set()
        self.rotations = WeakValueDictionary()
        self.summaries = OrderedDict()
        self.closed = False
        self.publishing = None
        self.native = Native(self)
        self.refresh = RefreshQueue(self)
        self.catalog_changed = catalog_changed
        self.directories: dict[str, Directory] = {}

    def directory(self, owner):
        if owner not in self.directories:
            self.directories[owner] = Directory(lambda: self.catalog_changed(owner))
        return self.directories[owner]

    def failure(self, owner, request_id, h, event, result):
        # Async failure after an accepted HTTP request has no response in
        # which the ordinary request audit hook can observe it. No session,
        # provider, alias, upstream error or external subject is retained.
        auth = self.auth
        now = auth.clock()
        key = (event, owner, result)
        if now < auth.failures.get(key, -1):
            return
        if len(auth.failures) > 2048:
            auth.failures.clear()
        auth.failures[key] = now + 30
        with suppress(sqlite3.Error, RuntimeError), auth.store.transaction() as db:
            audit(
                db,
                {"curio.request_id": request_id},
                now,
                event,
                target=h,
                actor=owner,
                result=result,
            )

    def busy(self, h):
        return any(g.h == h for g in self.active)

    def in_use(self, owner, *, include_observers=True):
        return owner in self.refresh.draining or any(
            g.owner == owner and (include_observers or not g.observing)
            for g in self.active
        )

    def revoke(self, event: Revocation):
        for grant in tuple(self.active):
            if grant is not self.publishing and grant.matches(event):
                grant.stop()
        for flow in tuple(self.flows.values()):
            if flow.grant is not self.publishing and flow.grant.matches(event):
                flow.drop()
        # A device logout or site removal invalidates pending handshakes,
        # but the checked balance belongs to an account connection.
        if event.session_id or event.sites or event.reason in {"network", "domain"}:
            return
        self.refresh.invalidate(event)
        for key in list(self.summaries):
            if (
                (not event.user_id or key[0] == event.user_id)
                and (not event.harness_id or key[1] == event.harness_id)
                and (not event.connection_id or key[2] == event.connection_id)
                and (not event.endpoint_id or key[6] == event.endpoint_id)
            ):
                self.summaries.pop(key)

    async def close(self):
        self.closed = True
        self.revoke(Revocation("shutdown"))
        await self.refresh.close()
        await asyncio.gather(
            *(g.task for g in self.active if g.task), return_exceptions=True
        )
        self.active.clear()
        for directory in self.directories.values():
            await directory.close()
        self.directories.clear()

    def spawn(self, grant, work):
        task = asyncio.create_task(work, context=Context())
        grant.task = task
        self.active.add(grant)

        def done(_):
            self.active.discard(grant)
            grant.task = None

        task.add_done_callback(done, context=Context())
        return task

    async def execution(self, vault, ctx, request_id):
        if isinstance(ctx.connection, NativeConnection):
            return await self.native.execution(vault, ctx)
        return await rotation.execution(self, vault, ctx, request_id)

    def _active_for(self, key):
        for grant in tuple(self.active):
            if (grant.owner, grant.h, grant.cid) == key:
                yield grant

    def admission(self, key) -> asyncio.Future[None] | None:
        """Return the completion of an existing refresh without starting a check."""
        pending = None
        for grant in self._active_for(key):
            if grant.observing:
                continue
            # Interactive checks can change the binding. Keep rejecting them
            # before the caller commits the question or consumes its draft.
            require(
                isinstance(grant.who, CatalogOwner)
                and not grant.revoked
                and grant.item is not None
                and key in self.refresh.pending,
                "CONNECTION_BUSY",
            )
            if grant.existing.purpose == "oauth":
                pending = self.refresh.pending[key]
        return pending

    def occupied(self, key, *, observing=False):
        # Passive telemetry cannot force an interactive connection check or a
        # foreground token rotation to fail. Never wait for it while holding a slot.
        blocked = False
        for grant in self._active_for(key):
            if grant.observing and not observing:
                grant.stop()
            else:
                blocked = True
        return blocked

    async def run(self, grant, work, *, timeout=None, timing=None, require_idle=False):
        grant.check()
        lock = self.rotations.get((grant.owner, grant.h, grant.cid))
        if lock and lock.locked():
            raise RateLimit()
        if self.occupied((grant.owner, grant.h, grant.cid), observing=grant.observing):
            raise RateLimit()
        if require_idle:
            # Check before publishing the grant. A queued turn must never see
            # a conflicting inspection that is itself about to be rejected.
            grant.require_idle()
        try:
            if timeout is not None:
                # The explicit tools verification retains its own absolute cap.
                grant.expires = self.auth.clock() + timeout
                async with asyncio.timeout(timeout):
                    return await self.spawn(grant, work())
            online = BUILTINS.require(grant.h).oauth_check_seconds
            if timing:
                window = nullcontext(timing)
            elif online and grant.profile and grant.profile.purpose == "oauth":
                window = inspection(self.auth.clock, online=online)
            else:
                window = inspection(self.auth.clock)
            async with window as shared:
                grant.timing = shared
                grant.check()
                return await self.spawn(grant, work())
        except (TimeoutError, InspectionExpired):
            # Directory discovery can own the timer without going through Actions.check.
            code = grant.timing.timeout_code if grant.timing else "HARNESS_UNAVAILABLE"
            raise Fault(code, 503) from None
        except asyncio.CancelledError:
            if grant.revoked:
                if not isinstance(grant.who, CatalogOwner):
                    self.auth.check_live(grant.who)
                raise Fault("PERMISSION_DENIED", 403) from None
            raise
        except (Fault, VaultError):
            raise
        except Exception:  # noqa: BLE001 - sanitize unexpected driver errors
            raise Fault("HARNESS_UNAVAILABLE", 503) from None

    def remember(self, grant, item, result: Result):
        balance = None
        if (
            BUILTINS.require(grant.h).features.balance
            and item.kind == "account"
            and result.balance
        ):
            try:
                balance = dto.Balance(
                    amount=str(result.balance.get("amount")),
                    currency=str(result.balance.get("currency")),
                    checked_at=stamp(self.auth.clock()),
                )
            except (ValidationError, AttributeError):
                pass
        key = (
            grant.owner,
            grant.h,
            item.connection_id,
            item.revision,
            grant.program.fingerprint,
            grant.who.role,
            item.endpoint_id,
        )
        self.summaries[key] = (result.masked_identity, balance)
        if len(self.summaries) > 512:
            self.summaries.popitem(last=False)

    def page(
        self,
        vault,
        who,
        h,
        login_id=None,
        *,
        reader_ready: bool,
        library=None,
        query=None,
    ):
        self.auth.check_live(who)
        require(vault.owner_id == who.user_id, "NOT_FOUND", 404)
        _, global_enabled = settings(self.auth, h)
        manifest = vault.list(h)
        flow = login.find(self, who, h, login_id).status() if login_id else None
        program = self.programs.get(h)
        reason = None
        if not global_enabled or not manifest.enabled:
            reason = "PERSONAL_DISABLED"
        elif not program or not self.driver.supports(h, program):
            reason = "HARNESS_UNAVAILABLE"
        available = reason is None
        login_supported = bool(
            available
            and (
                not BUILTINS.require(h).features.local_login
                or who.site.entry == "local"
            )
            and self.driver.supports_login(h, program)
        )
        key_supported = available
        summaries = []
        for c in manifest.connections:
            if query and c.connection_id != query.connection_id:
                continue
            pending = pending_approval(self.auth, h, c)
            fp = program.fingerprint if program else None
            label, balance = self.summaries.get(
                (
                    who.user_id,
                    h,
                    c.connection_id,
                    c.revision,
                    fp,
                    who.role,
                    c.endpoint_id,
                ),
                (None, None),
            )
            error = (
                "LOGIN_REQUIRED"
                if c.needs_reauth
                else "ENDPOINT_UNAVAILABLE"
                if pending
                else "HARNESS_UNAVAILABLE"
                if available and not self.driver.supports(h, program, c)
                else None
            )
            if not available or error or not c.enabled:
                label = balance = None
            index = self.directory(who.user_id)
            endpoint = None if pending else target(self.auth, h, c)
            rows = index.rows(h, c, fp, endpoint)
            name = (
                custom_name
                if BUILTINS.require(h).routes == "provider" and c.kind == "custom"
                else lambda m: m.id
            )
            catalog = None
            if library is not None:
                batch, catalog = paging.connection_models(
                    rows, who.user_id, library, h, c, name, query, source=(fp, endpoint)
                )
                models = [dto.NativeView(**row) for row in batch]
            else:
                models = [
                    dto.NativeView(
                        id=name(m),
                        label=m.label,
                        context_window=m.context_window,
                        efforts=c.effort_overrides.get(m.id, m.efforts),
                    )
                    for m in rows
                ]
                paging.legacy(models)
            summaries.append(
                dto.Summary(
                    id=c.connection_id,
                    revision=c.revision,
                    alias=c.alias,
                    kind=c.kind,
                    provider=c.provider,
                    enabled=c.enabled,
                    needs_reauth=c.needs_reauth,
                    pending_approval=pending,
                    endpoint_id=c.endpoint_id,
                    base_url=c.base_url if c.direct_endpoint else None,
                    intranet_url=c.base_url if c.intranet_pin else None,
                    method=c.purpose,
                    protocol=c.protocol,
                    masked_identity=label,
                    balance=balance,
                    error=error,
                    verified=bool(
                        fp
                        and any(
                            (m.verified and m.program_fingerprint == fp)
                            or index.facts.get(
                                key_for(h, c, m, fp, endpoint), Observation()
                            ).observed
                            for m in rows
                        )
                    ),
                    models=models,
                    catalog=catalog,
                )
            )
        return dto.Page(
            harness_id=h,
            enabled=global_enabled and manifest.enabled,
            revision=manifest.revision,
            connections=summaries,
            global_enabled=global_enabled,
            reason=reason,
            login_supported=login_supported,
            key_supported=key_supported,
            local_supported=available
            and "host.manage" in who.permissions
            and BUILTINS.require(h).local_sources is not None,
            # Sample verification precedes model-specific file grants.
            reader_ready=available
            and BUILTINS.require(h).features.verify_tools
            and reader_ready,
            providers=PROVIDERS
            if BUILTINS.require(h).routes == "provider" and key_supported
            else {},
            login=flow,
        )

    async def install(self, grant, result, secret):
        profile = Profile.model_validate(
            {
                **grant.profile.model_dump(),
                "identity": result.identity,
                "models": result.models
                if result.models is not None
                else grant.profile.models,
            }
        )

        index = self.directory(grant.owner)
        rows = profile.models
        check_metadata(profile, secret)
        if result.secret is not None:
            check_metadata(profile, result.secret)
        size = index.prepare(grant.h, grant.cid, rows, grant.discovery.details)
        profile = profile.model_copy(update={"models": retained(profile, rows)})

        def commit():
            manifest = grant.check()
            check_duplicate(manifest, profile, grant.cid)
            if grant.cid:
                return grant.vault.replace(
                    grant.h,
                    grant.cid,
                    profile,
                    secret,
                    expected_revision=grant.expected,
                )
            require(len(manifest.connections) < 512, "CAPACITY_EXCEEDED", 409)
            return grant.vault.create(
                grant.h, profile, secret, expected_revision=grant.expected
            )

        saved = await grant.commit(
            "connection.replace" if grant.cid else "connection.create",
            commit,
            interrupt=True,
        )
        index.publish(
            grant.h,
            saved,
            grant.program.fingerprint,
            grant.endpoint_version,
            rows,
            size,
            grant.discovery.details,
        )
        index.save_later(grant.h, saved.connection_id)
        self.remember(grant, saved, result)
        return saved

    async def connect(self, grant, secret, *, recheck=None, initial_models=None):
        async def work():
            check_duplicate(grant.check(), grant.profile, grant.cid)
            if initial_models:
                models = await initial_models(grant.operation())
                grant.check()
                grant.profile = grant.profile.model_copy(update={"models": models})
            result = await self.driver.inspect(grant.operation(), secret)
            grant.check()
            first_login = (
                grant.profile.purpose == "oauth" and not grant.profile.identity
            )
            result = checked_result(result, grant.profile, login=first_login)
            if recheck:
                await recheck()
            return await self.install(grant, result, secret)

        return await self.run(grant, work)

    async def inspect(self, grant, *, alias=None, timing=None, background=False):
        async def work():
            old = grant.item
            index = self.directory(grant.owner)
            if background:
                grant.discovery.resume(
                    index.prior(
                        grant.h, old, grant.program.fingerprint, grant.endpoint_version
                    )
                )
            secret = grant.reveal(enabling=not old.enabled)
            result = await self.driver.inspect(grant.operation(), secret)
            grant.check()
            result = checked_result(result, old)
            rows = result.models
            if background:
                require(rows, "MODEL_UNAVAILABLE", 503)
            models = old.models
            size = 0
            if rows is not None:
                checked = old.model_copy(update={"models": rows})
                check_metadata(checked, secret)
                if result.secret is not None:
                    check_metadata(checked, result.secret)
                size = index.prepare(grant.h, grant.cid, rows, grant.discovery.details)
                if not background:
                    models = retained(old, rows)
            item = old
            if background and result.secret is not None:
                async with self.auth.store.gate:
                    self.publishing = grant
                    try:
                        item = rotation.publish(
                            self,
                            grant.vault,
                            grant.operation(),
                            result,
                            grant.request_id,
                        )
                    finally:
                        self.publishing = None
            elif (
                not old.enabled
                or alias
                or result.secret is not None
                or models != old.models
            ):

                def edit():
                    return grant.vault.verified_edit(
                        grant.h,
                        old,
                        models=models,
                        alias=alias,
                        identity=result.identity,
                        secret=result.secret,
                        authorize=lambda current: current == old,
                    )

                item = await grant.commit(
                    "connection.refresh" if old.enabled else "connection.enable", edit
                )
            if rows is not None:
                index.publish(
                    grant.h,
                    item,
                    grant.program.fingerprint,
                    grant.endpoint_version,
                    rows,
                    size,
                    grant.discovery.details,
                )
            self.remember(grant, item, result)
            return item

        item = await self.run(grant, work, timing=timing, require_idle=True)
        await self.directory(grant.owner).save(grant.h, item.connection_id)
        return item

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

from . import contracts as dto
from . import login, rotation
from .driver import Result
from .policy import Grant, pending_approval, settings
from .profiles import check_duplicate, checked_result, custom_name
from .timing import inspection


class Connections:
    def __init__(self, auth, programs, driver, connection_busy):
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
        return any(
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
        for key in list(self.summaries):
            if (
                (not event.user_id or key[0] == event.user_id)
                and (not event.harness_id or key[1] == event.harness_id)
                and (not event.connection_id or key[2] == event.connection_id)
                and (not event.ordinary or key[5] == "user")
                and (not event.endpoint_id or key[6] == event.endpoint_id)
            ):
                self.summaries.pop(key)

    async def close(self):
        self.closed = True
        self.revoke(Revocation("shutdown"))
        await asyncio.gather(
            *(g.task for g in self.active if g.task), return_exceptions=True
        )
        self.active.clear()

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
        return await rotation.execution(self, vault, ctx, request_id)

    def occupied(self, key, *, observing=False, admission=False):
        # Passive telemetry cannot force an interactive connection check or a
        # foreground token rotation to fail. Never wait for it while holding a slot.
        blocked = False
        for grant in tuple(self.active):
            if (grant.owner, grant.h, grant.cid) == key:
                if grant.observing and not observing:
                    if not admission:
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
            window = nullcontext(timing) if timing else inspection(self.auth.clock)
            async with window as shared:
                grant.timing = shared
                grant.check()
                return await self.spawn(grant, work())
        except asyncio.CancelledError:
            if grant.revoked:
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

    def page(self, vault, who, h, login_id=None, *, reader_ready: bool):
        self.auth.check_live(who)
        require(vault.owner_id == who.user_id, "NOT_FOUND", 404)
        _, global_enabled = settings(self.auth, h)
        manifest = vault.list(h)
        flow = login.find(self, who, h, login_id).status() if login_id else None
        program = self.programs.get(h)
        reason = None
        if not global_enabled:
            reason = "GLOBAL_DISABLED"
        elif not manifest.enabled:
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
            if c.intranet_pin and "host.manage" not in who.permissions:
                continue
            pending = pending_approval(self.auth, h, c, who)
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
            restricted = who.site.entry == "public" and not c.remote_allowed
            if restricted or not available or error or not c.enabled:
                label = balance = None
            summaries.append(
                dto.Summary(
                    id=c.connection_id,
                    revision=c.revision,
                    alias=c.alias,
                    kind=c.kind,
                    provider=c.provider,
                    enabled=c.enabled,
                    remote_allowed=c.remote_allowed,
                    needs_reauth=c.needs_reauth,
                    pending_approval=pending,
                    endpoint_id=c.endpoint_id,
                    intranet_url=c.base_url if c.intranet_pin else None,
                    method=c.purpose,
                    protocol=c.protocol,
                    masked_identity=label,
                    balance=balance,
                    error=error,
                    verified=bool(
                        fp
                        and any(
                            m.verified and m.program_fingerprint == fp for m in c.models
                        )
                    ),
                    models=[
                        dto.NativeView(
                            id=custom_name(m)
                            if BUILTINS.require(h).routes == "provider"
                            and c.kind == "custom"
                            else m.id,
                            label=m.label,
                            context_window=m.context_window,
                            efforts=c.effort_overrides.get(m.id, m.efforts),
                        )
                        for m in c.models
                    ],
                )
            )
        return dto.Page(
            harness_id=h,
            enabled=manifest.enabled,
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
        # Replacement always has a fresh ID. An old local-only grant remains restricted.
        profile = Profile.model_validate(
            {
                **grant.profile.model_dump(),
                "identity": result.identity,
                "remote_allowed": grant.profile.remote_allowed
                and (not grant.item or grant.item.remote_allowed),
                "models": result.models
                if result.models is not None
                else grant.profile.models,
            }
        )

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
        self.remember(grant, saved, result)
        return saved

    async def connect(self, grant, secret):
        async def work():
            check_duplicate(grant.check(), grant.profile, grant.cid)
            result = await self.driver.inspect(grant.operation(), secret)
            grant.check()
            first_login = (
                grant.profile.purpose == "oauth" and not grant.profile.identity
            )
            result = checked_result(result, grant.profile, login=first_login)
            return await self.install(grant, result, secret)

        return await self.run(grant, work)

    async def inspect(self, grant, *, alias=None, timing=None):
        async def work():
            old = grant.item
            secret = grant.reveal(enabling=not old.enabled)
            result = await self.driver.inspect(grant.operation(), secret)
            grant.check()
            result = checked_result(result, old)
            models = old.models if result.models is None else result.models
            # Catalog refresh alone is not a new tools test. Retain evidence
            # only for the original identity, model and executable fingerprint.
            if (
                BUILTINS.require(grant.h).features.verify_tools
                and result.models is not None
            ):
                saved = {
                    m.id: m
                    for m in old.models
                    if m.program_fingerprint == grant.program.fingerprint and m.verified
                }
                models = [
                    m.model_copy(
                        update={
                            "read_available": saved[m.id].read_available,
                            "search_available": saved[m.id].search_available,
                            "read_search_available": saved[m.id].read_search_available,
                            "verified": True,
                            "program_fingerprint": grant.program.fingerprint,
                        }
                    )
                    if m.id in saved and not m.verified
                    else m
                    for m in models
                ]
            item = old
            if (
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
                        remote=grant.remote,
                        authorize=lambda current: current == old,
                    )

                item = await grant.commit(
                    "connection.refresh" if old.enabled else "connection.enable", edit
                )
            self.remember(grant, item, result)
            return item

        return await self.run(grant, work, timing=timing, require_idle=True)

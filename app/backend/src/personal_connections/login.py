"""Short-lived personal authorizations, with one consumer and no persisted tokens."""

from __future__ import annotations

import asyncio
from contextvars import Context
from dataclasses import replace

from db import Fault, require
from harness_plugins.registry import BUILTINS
from identity.common import audit, stamp
from identity.security import RateLimit, token

from . import contracts as dto
from .policy import Grant
from .profiles import checked_result, validate_link


class Flow:
    def __init__(self, grant: Grant, *, prefer_browser=False):
        self.grant = grant
        self.browser = bool(
            prefer_browser
            and grant.who.site.entry == "local"
            and BUILTINS.require(grant.h).browser_login
        )
        self.prepared = asyncio.Event()
        self.service = grant.service
        self.id = token()
        self.expires = self.service.auth.clock() + 300
        self.state: dto.LoginState = "pending"
        self.failure_reason: dto.LoginFailure | None = None
        self.url = self.device_code = self.masked = None
        self.code = asyncio.get_running_loop().create_future()
        self.confirmed = False
        self.timer: asyncio.TimerHandle | None = None
        self.pending = True
        self.published = False

    def schedule(self):
        if self.timer:
            self.timer.cancel()
        self.grant.expires = self.expires
        self.timer = asyncio.get_running_loop().call_later(
            max(0, self.expires - self.service.auth.clock()),
            self.expire,
            context=Context(),
        )

    def status(self):
        if self.pending and self.service.auth.clock() >= self.expires:
            self.expire()
        if self.pending:
            try:
                self.grant.check()
            except Fault:
                self.drop()
                raise
        return dto.Login(
            state=self.state,
            failure_reason=self.failure_reason,
            login_id=self.id,
            url=self.url,
            device_code=self.device_code,
            masked_identity=self.masked,
            expires_at=stamp(self.expires),
        )

    def present(self, url, device_code=None, expires_in=300):
        self.grant.check()
        require(
            not self.published
            and type(expires_in) in (int, float)
            and 0 < expires_in < 86400,
            "LOGIN_REQUIRED",
            503,
        )
        validate_link(self.grant.h, url, device_code, browser=self.browser)
        self.published = True
        self.expires = min(self.expires, self.service.auth.clock() + expires_in)
        self.schedule()
        self.url, self.device_code = url, device_code
        self.prepared.set()

    async def get_code(self):
        require(
            BUILTINS.require(self.grant.h).routes == "key" and self.published,
            "LOGIN_REQUIRED",
            503,
        )
        return await self.code

    def finish(self, state: dto.LoginState):
        if state in ("expired", "failed"):
            self.service.failure(
                self.grant.owner,
                self.grant.request_id,
                self.grant.h,
                "connection.login",
                "LOGIN_EXPIRED" if state == "expired" else "LOGIN_REQUIRED",
            )
        self.pending = False
        self.state = state
        self.url = self.device_code = self.masked = None
        if not self.code.done():
            self.code.cancel()
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(
            60, self.drop, context=Context()
        )

    def expire(self):
        if self.pending:
            self.finish("expired")
            self.grant.stop()

    def drop(self):
        self.service.flows.pop(self.id, None)
        if self.timer:
            self.timer.cancel()
        self.url = self.device_code = self.masked = None
        self.pending = False
        if not self.code.done():
            self.code.cancel()
        self.grant.stop()

    async def run(self):
        try:
            grant = self.grant
            grant.check()
            result = await self.service.driver.login(
                replace(grant.operation(), prefer_browser=self.browser),
                self.present,
                self.get_code,
            )
            grant.check()
            require(self.published, "LOGIN_REQUIRED", 503)
            result = checked_result(result, grant.operation().profile, login=True)
            self.url = self.device_code = None
            if BUILTINS.require(grant.h).routes == "oauth_key":
                self.state = "ready"
                self.masked = result.masked_identity
                await self.code
            elif BUILTINS.require(grant.h).routes == "key":
                require(self.confirmed, "LOGIN_REQUIRED", 503)
            await self.service.install(grant, result, result.secret)
            self.finish("complete")
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001 - never log upstream driver details
            # Keep raw exceptions and authorization parameters out of detached task logs.
            if self.pending:
                if isinstance(error, Fault) and error.code in (
                    "UNSUPPORTED_REGION",
                    "PROXY_UNAVAILABLE",
                ):
                    self.failure_reason = error.code
                self.finish("expired" if isinstance(error, TimeoutError) else "failed")
        finally:
            self.prepared.set()
            # The only remaining fields in terminal states are non-secret status data.
            self.code = asyncio.get_running_loop().create_future()
            self.code.cancel()

    async def complete(self, code=None):
        state = self.status()
        require(
            self.pending
            and self.published
            and not self.confirmed
            and not self.code.done(),
            "STATE_CONFLICT",
        )
        if BUILTINS.require(self.grant.h).routes == "oauth_key":
            require(state.state == "ready" and code is None, "STATE_CONFLICT")
        else:
            require(
                BUILTINS.require(self.grant.h).routes == "key" and code,
                "VALIDATION_ERROR",
                422,
            )
        self.confirmed = True
        self.url = self.device_code = None
        self.code.set_result(code)
        # A slow provider must not turn an uncertain write into a second submission.
        if self.grant.task:
            await asyncio.wait({self.grant.task}, timeout=10)


def find(service, who, h, login_id):
    flow = service.flows.get(login_id)
    if not flow or flow.grant.who != who or flow.grant.h != h:
        raise Fault("NOT_FOUND", 404)
    return flow


async def begin(grant, *, prefer_browser=False):
    service = grant.service
    auth = service.auth
    async with auth.store.gate:
        grant.check()
        require(
            BUILTINS.require(grant.h).routes != "oauth_key" or not grant.remote,
            "PERMISSION_DENIED",
            403,
        )
        require(
            service.driver.supports_login(grant.h, grant.program),
            "HARNESS_UNAVAILABLE",
            503,
        )
        for entry in list(service.flows.values()):
            if entry.grant.owner == grant.owner and entry.grant.h == grant.h:
                require(not entry.pending, "LOGIN_BUSY")
                entry.drop()
        if sum(entry.pending for entry in service.flows.values()) >= 32:
            raise RateLimit()
        flow = Flow(grant, prefer_browser=prefer_browser)
        with auth.store.transaction() as db:
            audit(
                db, grant.scope, auth.clock(), "connection.login.start", target=grant.h
            )
        # The initiating password check is bound to this short, unextendible transaction.
        grant.needs_recent = False
        service.flows[flow.id] = flow
        flow.schedule()
        service.spawn(grant, flow.run())
    # A newly opened tab can put the owner in the background, suspending
    # polling. Return the first URL with start when ready, outside the DB gate.
    if flow.browser:
        try:
            await asyncio.wait_for(flow.prepared.wait(), timeout=5)
        except TimeoutError:
            pass
    return flow


async def cancel(flow):
    grant = flow.grant
    auth = grant.service.auth
    async with auth.store.gate:
        auth.check_live(grant.who)
        require(flow.pending, "STATE_CONFLICT")
        with auth.store.transaction() as db:
            audit(
                db, grant.scope, auth.clock(), "connection.login.cancel", target=grant.h
            )
        flow.drop()

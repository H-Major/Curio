"""Immutable request grants and short publication barriers. No CLI waits inside."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from db import Fault, require
from harness_plugins.registry import BUILTINS
from identity.common import Principal, Revocation, audit
from personal_credentials import Connection, Harness, Manifest, Profile, Vault
from personal_credentials.models import HARNESSES

from .driver import Operation
from .profiles import endpoint
from .timing import Timing


def lookup(manifest: Manifest, cid: str) -> Connection:
    for item in manifest.connections:
        if item.connection_id == cid:
            return item
    raise Fault("NOT_FOUND", 404)


def settings(auth, h):
    require(h in HARNESSES, "NOT_FOUND", 404)
    row = auth.db.execute(
        "SELECT revision,enabled FROM harness_policy WHERE harness_id=?", (h,)
    ).fetchone()
    if not row:
        raise Fault("NOT_FOUND", 404)
    return row[0], bool(row[1])


def target(auth, h, profile, *, owner: str, remote: bool):
    require(not profile.pending_approval, "PERMISSION_DENIED", 403)
    if profile.intranet_pin:
        require(
            not remote
            and not profile.remote_allowed
            and BUILTINS.require(h).local_intranet
            and urlsplit(profile.base_url).hostname not in auth.domains
            and auth.db.execute(
                "SELECT 1 FROM users WHERE id=? AND role='admin' AND state='active'",
                (owner,),
            ).fetchone(),
            "PERMISSION_DENIED",
            403,
        )
        return None
    if profile.endpoint_id:
        url, version = endpoint(auth, h, profile.endpoint_id)
        require(url == profile.base_url, "PERMISSION_DENIED", 403)
        return version


def pending_approval(auth, h, profile, who):
    try:
        target(auth, h, profile, owner=who.user_id, remote=who.site.entry != "local")
    except Fault:
        return True
    return False


@dataclass(eq=False, slots=True, repr=False)
class Grant:
    service: Any
    vault: Vault
    who: Principal
    request_id: str
    h: Harness
    expected: int
    item: Connection | None
    profile: Profile | None
    program: Any
    policy_version: int
    endpoint_version: int | None
    needs_recent: bool
    revoked: bool = False
    expires: float | None = None
    task: asyncio.Task | None = field(default=None)
    timing: Timing | None = None
    observing: bool = False

    @property
    def owner(self):
        return self.who.user_id

    @property
    def cid(self):
        return self.item.connection_id if self.item else None

    @property
    def existing(self) -> Connection:
        if self.item is None:
            raise Fault("NOT_FOUND", 404)
        return self.item

    @property
    def remote(self):
        return self.who.site.entry == "public"

    @property
    def scope(self):
        return {"curio.principal": self.who, "curio.request_id": self.request_id}

    def matches(self, event: Revocation):
        return (
            (event.reason not in {"domain", "network"} or self.remote)
            and (not event.user_id or event.user_id == self.owner)
            and (not event.session_id or event.session_id == self.who.session_id)
            and (not event.ordinary or self.who.role == "user")
            and (
                not event.sites
                or self.who.site.origin in event.sites
                or self.who.site.host in event.sites
            )
            and (not event.harness_id or event.harness_id == self.h)
            and (not event.connection_id or event.connection_id == self.cid)
            and (
                not event.endpoint_id
                or self.profile is not None
                and self.profile.endpoint_id == event.endpoint_id
            )
        )

    def stop(self):
        self.revoked = True
        if (
            self.task
            and self.task is not asyncio.current_task()
            and not self.task.done()
        ):
            self.task.cancel()

    def check(self):
        auth = self.service.auth
        if self.timing:
            self.timing.check()
        auth.check_live(self.who, recent=self.needs_recent)
        require(
            not self.revoked
            and not self.service.closed
            and not (self.task and self.task.cancelling())
            and self.vault.owner_id == self.owner,
            "PERMISSION_DENIED",
            403,
        )
        require(self.expires is None or auth.clock() < self.expires, "LOGIN_EXPIRED")
        manifest = self.vault.list(self.h)
        current = lookup(manifest, self.cid) if self.cid else None
        if current and current.intranet_pin:
            require("host.manage" in self.who.permissions, "PERMISSION_DENIED", 403)
        require(
            (current or manifest).revision == self.expected and self.item == current,
            "REVISION_CONFLICT",
        )
        if self.program:
            version, enabled = settings(auth, self.h)
            require(
                enabled and manifest.enabled and version == self.policy_version,
                "PERMISSION_DENIED",
                403,
            )
            selected = self.service.programs.get(self.h)
            require(
                selected and selected.fingerprint == self.program.fingerprint,
                "HARNESS_UNAVAILABLE",
                503,
            )
            require(
                self.profile
                and target(
                    auth, self.h, self.profile, owner=self.owner, remote=self.remote
                )
                == self.endpoint_version,
                "PERMISSION_DENIED",
                403,
            )
            require(
                self.service.driver.supports(self.h, selected, self.profile),
                "HARNESS_UNAVAILABLE",
                503,
            )
        return manifest

    def authorize(self):
        # A retained driver callback must not inherit the still-valid browser
        # session after its connection operation has drained.
        require(self.task and not self.task.done(), "PERMISSION_DENIED", 403)
        self.check()

    def operation(self):
        if self.profile is None:
            raise Fault("PERMISSION_DENIED", 403)
        return Operation(
            self.owner,
            self.h,
            self.program,
            self.profile,
            self.item,
            self.remote,
            self.authorize,
            lambda: self.service.auth.domains,
            self.timing,
        )

    def reveal(self, *, enabling=False):
        self.check()
        item = self.item
        if not item or self.remote and not item.remote_allowed or item.needs_reauth:
            raise Fault("PERMISSION_DENIED", 403)
        if enabling:
            return self.vault.inspect_disabled(
                self.h,
                item.connection_id,
                expected_revision=self.expected,
                remote=self.remote,
                authorize=lambda entry: entry == item,
            )
        return self.vault.reveal(
            self.h,
            item.connection_id,
            expected_revision=self.expected,
            identity_version=item.identity_version,
            remote=self.remote,
            authorize=lambda entry: entry == item,
        )

    def require_idle(self):
        if self.cid and self.service.connection_busy(self.owner, self.h, self.cid):
            raise Fault("CONNECTION_BUSY", 409)

    def publish(self, event, change, *, interrupt=False):
        """Call with auth.store.gate held. Detach affected clients before deleting old ciphertext."""
        auth = self.service.auth
        self.check()
        # Even an alias or a new device grant changes the revision frozen
        # by a ticket. Only explicit disable, remove and replace may interrupt.
        if not interrupt:
            self.require_idle()

        def detach():
            self.service.publishing = self
            try:
                auth.on_revoke(
                    Revocation(
                        "connection",
                        user_id=self.owner,
                        harness_id=self.h,
                        connection_id=cid,
                        cancel_work=bool(self.cid),
                    )
                )
            finally:
                self.service.publishing = None

        with self.vault.publication(self.h, detach), auth.store.transaction() as db:
            result = change()
            cid = self.cid or result.connection_id
            audit(db, self.scope, auth.clock(), event, target=cid)
        return result

    async def commit(self, event, change, *, interrupt=False):
        async with self.service.auth.store.gate:
            return self.publish(event, change, interrupt=interrupt)


def bind(
    service,
    vault,
    who,
    request_id,
    h,
    expected,
    cid=None,
    profile=None,
    *,
    execute=False,
    reauth=False,
):
    require(who.user_id == vault.owner_id, "NOT_FOUND", 404)
    version, enabled = settings(service.auth, h)
    manifest = vault.list(h)
    item = lookup(manifest, cid) if cid else None
    require((item or manifest).revision == expected, "REVISION_CONFLICT")
    replacing = item is not None and profile is not None
    program = destination = None
    if execute:
        require(manifest.enabled and enabled, "PERMISSION_DENIED", 403)
        program = service.programs.get(h)
        require(program, "HARNESS_UNAVAILABLE", 503)
        if profile is None:
            require(
                item
                and (who.site.entry == "local" or item.remote_allowed)
                and not item.needs_reauth,
                "PERMISSION_DENIED",
                403,
            )
            profile = item
        destination = target(
            service.auth,
            h,
            profile,
            owner=who.user_id,
            remote=who.site.entry != "local",
        )
    grant = Grant(
        service,
        vault,
        who,
        request_id,
        h,
        expected,
        item,
        profile,
        program,
        version,
        destination,
        reauth,
    )
    grant.check()
    if replacing:
        vault.check_replacement(h, item, profile)
    return grant

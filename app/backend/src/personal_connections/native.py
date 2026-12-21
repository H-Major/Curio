"""Owner-only, in-memory projection over the current host configuration."""

import asyncio
import platform
import time
from dataclasses import replace
from pathlib import Path

from pydantic import Field

from contracts import Contract
from db import require
from identity.common import Revocation, audit, revision
from personal_credentials.safe import VaultError, decode, read, write
from personal_credentials.vault import check_metadata

from .native_sources import digest, helper_id, scan
from .policy import settings
from .profiles import checked_result


class Mode(Contract):
    enabled: bool = False
    revision: int = 1


class Refresh(Contract):
    approve: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    force: bool = False


class Entry(Contract):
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
        self.catalogs = {}
        self.inspected = {}
        self.locks = {}
        self.stale = {}

    def load(self):
        if self.loaded:
            return
        self.path = self.auth.store.root / "native.json"
        if self.path.exists():
            try:
                data = decode(read(self.path, limit=65536))
                mode = Mode.model_validate(data["mode"])
                if data["host"] == host_id() and isinstance(data["grants"], dict):
                    self.owner, self.grants = data["owner"], data["grants"]
                    self.mode = mode
                else:
                    self.mode = Mode(revision=mode.revision + 1)
            except (OSError, VaultError, ValueError, KeyError, TypeError):
                self.mode = Mode()
        self.loaded = True

    def active(self, owner):
        self.load()
        return self.mode.enabled and owner == self.owner

    def admin(self, who):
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

    async def change(self, scope, enabled, match, *, approval=None):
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
            audit(
                db, scope, now, "native.components" if approval else "native.activation"
            )
            write(
                self.path,
                {
                    "mode": mode.model_dump(),
                    "host": host_id(),
                    "owner": who.user_id,
                    "grants": grants,
                },
            )
        self.owner, self.mode, self.grants = who.user_id, mode, grants
        if not enabled:
            for h in list(self.catalogs):
                self.publish(h, {})
            self.stale.clear()
        return mode

    def publish(self, h, items):
        previous = self.catalogs.get(h, {})
        self.catalogs[h] = items
        stale = self.stale.setdefault(h, {})
        for cid in items:
            stale.pop(cid, None)
        for cid, item in previous.items():
            if cid not in items:
                stale[cid] = Entry(id=cid, alias=item.alias, models=0, state="stale")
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
        from isolation.process import Image, Process, installed

        command = source.helper
        key = await asyncio.to_thread(helper_id, command)

        def guard():
            authorize()
            require(key in self.grants.get(h, ()), "PERMISSION_DENIED", 403)

        guard()
        require(installed(), "SANDBOX_REQUIRED", 503)
        image = Image(
            ["/bin/helper", *command[1:]], mounts={"/bin/helper": Path(command[0])}
        )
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

    async def refresh(self, actions, body, scope, match):
        h = actions.h
        async with self.locks.setdefault(h, asyncio.Lock()):
            return await self._refresh(actions, body, scope, match)

    async def _refresh(self, a, body, scope, match):
        h, owner = a.h, a.who.user_id
        mode = self.admin(a.who)
        require(mode.enabled, "PERMISSION_DENIED", 403)
        programs = self.service.programs
        program_changed = False
        if hasattr(programs, "follow_native"):
            program_changed = bool(await programs.follow_native(scope, h, mode))
            if program_changed:
                # Invalidate the old program before any directory probe can use it.
                await programs.verify(h)
        sources, failed = await asyncio.to_thread(scan, owner, h)
        components = {}
        pending = set()
        for source in sources.values():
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
            require(approval and approval == body.approve, "REVISION_CONFLICT")
            mode = await self.change(
                scope, True, match, approval=(h, sorted(components))
            )
            approval = None
            pending.clear()

        def guard():
            require(self.admin(a.who) == mode, "REVISION_CONFLICT")

        guard()
        entries, items = [], {}
        program = self.service.programs.get(h)
        manifest = a.vault.list(h)
        available = (
            not program_changed
            and settings(self.auth, h)[1]
            and manifest.enabled
            and program
            and self.service.driver.supports(h, program)
        )
        stamp, fingerprint = self.inspected.get(h, (0, None))
        reuse = (
            not body.force
            and program
            and program.fingerprint == fingerprint
            and time.monotonic() - stamp < 60
        )
        for source in sources.values():
            item = source.connection(owner, h)
            state = "disabled"
            if source.helper in pending:
                state = "approval_required"
            elif available:
                try:
                    cached = self.catalogs.get(h, {}).get(item.connection_id)
                    if (
                        reuse
                        and not source.helper
                        and cached
                        and cached.source_revision == item.source_revision
                        and cached.default_model == item.default_model
                        and cached.models
                    ):
                        item = cached
                    else:
                        grant = a.grant(
                            f'"{manifest.revision}"', profile=item, execute=True
                        )

                        item = await self.inspect(grant, source, item, guard)
                    items[item.connection_id] = item
                    state = "ready"
                except Exception:  # noqa: BLE001 - one invalid provider must not hide siblings
                    guard()
                    state = "check_failed"
            entries.append(
                Entry(
                    id=item.connection_id,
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
        self.publish(h, items)
        if not reuse and program:
            self.inspected[h] = time.monotonic(), program.fingerprint
        listed = {entry.id for entry in entries}
        entries.extend(v for k, v in self.stale[h].items() if k not in listed)
        return Listing(
            items=entries,
            program_changed=program_changed,
            unsupported=failed,
            components=sorted(set(components.values())),
            approval=approval,
        )

    async def execution(self, vault, ctx):
        item, owner, h = ctx.connection, ctx.owner, ctx.harness_id

        def guard():
            ctx.authorize()
            require(
                owner == vault.owner_id
                and self.active(owner)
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
        current = replace(ctx, authorize=guard)
        secret = await self.credential(h, source, guard)
        guard()
        check_metadata(item, secret)
        if h == "dsh" and item.purpose == "oauth":
            from isolation.dsh import account

            await account.identity(current, secret)
        guard()
        return current, secret

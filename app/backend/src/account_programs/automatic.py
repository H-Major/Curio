"""Background adoption of local programs. Only publish a verified, idle selection."""

import asyncio
import logging
import sqlite3
from contextlib import ExitStack, suppress
from contextvars import Context
from dataclasses import replace
from pathlib import Path

from acp_proxy import managed
from db import Fault, file_io, require, uid
from harness_plugins.registry import BUILTINS
from harness_versions import staging, storage
from harness_versions.models import Installation
from identity.common import audit
from identity.policy import store_activation
from isolation import process
from personal_connections.policy import CatalogOwner
from personal_credentials import Vault, VaultError

from . import automatic_evidence, dependency, inventory, selection
from .ledger import machine
from .models import HARNESSES, Selection

log = logging.getLogger(__name__)
TRANSIENT = {
    "VERSION_BUSY",
    "ACCEPTANCE_UNAVAILABLE",
    "INSTALL_NETWORK",
    "PROGRAM_TIMEOUT",
    "PROGRAM_CHANGED",
    "VERSION_CHANGED",
}


def candidates(programs, h, old):
    """Keep the stable launch path as well as the resolved, fingerprinted file."""
    key = selection.primary(h)
    pin = old.pins.get(key)

    def entries():
        if pin:
            entry = pin.entry(old.auto_entry)
            yield entry
            # A manually chosen path must not silently move to another install.
            # Only rediscover a missing automatic source (e.g. a Store update).
            if not old.automatic_primary:
                return
            try:
                inventory.check_path(Path(pin.location), programs.instance, key).stat()
            except FileNotFoundError:
                pass
            except inventory.IGNORED:
                return
            else:
                return
        for component, entry in inventory.locations(h):
            if component == key:
                yield entry

    seen = set()
    for entry in entries():
        with suppress(*inventory.IGNORED):
            path, sha, _, _ = inventory.resolve(
                entry, key, programs.instance, programs.catalog[h]
            )
            inventory.checked_parent(path.parent, managed=False)
            if path not in seen:
                seen.add(path)
                yield entry, path, sha
        if len(seen) >= 16:
            break


class Automatic:
    def __init__(self, gateway):
        self.gateway = gateway
        self.auth = gateway.auth
        self.programs = gateway.programs
        self.refresh = gateway.connections.refresh
        self.work = {}
        self.slots = asyncio.Semaphore(2)
        self.signing = asyncio.Lock()
        self.closed = False
        self.admin = ""
        self.batch = set()
        self.checking = set()
        self.detected: set[str] = set()

    async def start(self, registered):
        if self.auth.cfg.provider != "registered" or not machine() or self.closed:
            return
        row = self.auth.db.execute(
            "SELECT id FROM users WHERE role='admin' AND state='active' AND NOT is_demo"
        ).fetchone()
        if not row or row[0] not in registered:
            return
        owner = row[0]
        self.refresh.libraries.update(registered)
        self.admin = owner
        self.programs.automatic = self
        self.batch.update(HARNESSES)
        with suppress(Fault, VaultError, OSError, sqlite3.Error):
            async with self.auth.store.gate:
                with self.auth.store.transaction():
                    self.gateway.connections.native.bootstrap(owner)
        self.rescan()

    def state(self, h):
        return self.auth.db.execute(
            """SELECT a.*,p.enabled,p.revision FROM harness_auto a
               JOIN harness_policy p USING(harness_id) WHERE harness_id=?""",
            (h,),
        ).fetchone()

    def status(self, h):
        return "checking" if h in self.checking else self.state(h)["failure"]

    def pending(self):
        return not self.batch and bool(
            self.auth.db.execute("SELECT 1 FROM harness_auto WHERE notice=1").fetchone()
        )

    async def claim(self, scope):
        async with self.auth.write(scope) as (db, _):
            require(
                scope["curio.principal"].user_id == self.admin, "PERMISSION_DENIED", 403
            )
            if not self.pending():
                return []
            result = []
            for h in HARNESSES:
                row = self.state(h)
                if row["notice"] and self.programs.readiness(h) != "busy":
                    if (
                        row["enabled"]
                        and not row["stopped"]
                        and self.programs.readiness(h) == "ready"
                    ):
                        result.append(BUILTINS.require(h).display_name)
                    db.execute(
                        "UPDATE harness_auto SET notice=0 WHERE harness_id=?", (h,)
                    )
            return result

    def schedule(self, h):
        if not self.admin or self.closed or h in self.work:
            return
        task = asyncio.create_task(self._run(h), context=Context())
        self.work[h] = task

    def rescan(self):
        if not self.closed and self.admin:
            self.batch.update(HARNESSES)
            self.programs.project_index.prefetch()
            if not self.gateway.driver.qualified:
                self.gateway.driver.qualified = process.installed()
            for h in HARNESSES:
                self.schedule(h)

    async def close(self):
        self.closed = True
        tasks = list(self.work.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, h):
        self.detected.discard(h)
        try:
            for delay in (0, 2, 12):
                if delay:
                    await asyncio.sleep(delay)
                row = self.state(h)
                if row["stopped"] or not process.installed():
                    return
                try:
                    async with self.slots:
                        await self._check(h, row)
                    return
                except (Fault, TimeoutError, OSError) as error:
                    exc = (
                        error
                        if isinstance(error, Fault)
                        else Fault(staging.failure_code(error), 503)
                    )
                    log.debug("本机程序 %s %s", h, exc.code)
                    if exc.code in {
                        "REVISION_CONFLICT",
                        "PERMISSION_DENIED",
                        "INSTALL_CANCELLED",
                    }:
                        return
                    if exc.code in TRANSIENT and delay != 12:
                        continue
                    failure = (
                        "incompatible"
                        if exc.code == "PROGRAM_INCOMPATIBLE"
                        else "unavailable"
                    )
                    async with self.auth.store.gate:
                        with self.auth.store.transaction() as db:
                            if (
                                self.state(h)["revision"] == row["revision"]
                                and not self.state(h)["stopped"]
                            ):
                                db.execute(
                                    "UPDATE harness_auto SET failure=? WHERE harness_id=?",
                                    (failure, h),
                                )
                                audit(
                                    db,
                                    {"curio.request_id": uid()},
                                    self.auth.clock(),
                                    "program.automatic",
                                    target=h,
                                    result=exc.code,
                                )
                    return
        except Exception:  # noqa: BLE001 - never leak paths or credential errors
            log.warning("本机程序后台检查未完成 %s", h)
        finally:
            self.work.pop(h, None)
            checking = h in self.checking
            self.checking.discard(h)
            batched = h in self.batch
            self.batch.discard(h)
            if (
                not self.closed
                and self.admin
                and (
                    checking or (batched and not self.batch) or self.state(h)["notice"]
                )
            ):
                self.gateway.catalog_changed(self.admin)

    def _guard(self, h, old, row, actor):
        actor.check(self.gateway.connections)
        current = self.state(h)
        require(
            not self.closed
            and not current["stopped"]
            and self.programs.selection[h] is old
            and current["revision"] == row["revision"]
            and not self.programs.acceptance.resolver.suspended
            and not self.auth.db.execute(
                "SELECT 1 FROM hq_holds WHERE harness_id=?", (h,)
            ).fetchone(),
            "REVISION_CONFLICT",
        )

    async def _check(self, h, row):
        programs = self.programs
        owner = self.admin
        actor = CatalogOwner.current(
            self.gateway.connections, owner, self.refresh.libraries[owner]
        )
        old = programs.selection[h]

        def guard():
            self._guard(h, old, row, actor)

        guard()
        require(h not in programs.blocked, "VERSION_BUSY")
        current = programs.current.get(h)
        if current and programs.acceptance.decision(current)[2] in (
            "revoked",
            "resume_required",
            "reconciling",
        ):
            return
        if (
            current
            and programs.acceptance.allows(current)
            and (not old.pins or await file_io(self._unchanged, h, old))
        ):
            guard()
            if programs.readiness(h) != "ready":
                return
            async with self.auth.store.gate:
                guard()
                changed = self.enable_default(h, owner)
            if changed:
                self.gateway.catalog_changed(owner)
            if changed or owner not in self.refresh.boot:
                await self._offer(owner, h)
            return
        spec = BUILTINS.require(h)
        if spec.program.entry in old.history.current.files:
            # Managed primaries are never replaced by an unrelated PATH installation.
            if current and not programs.acceptance.allows(current):
                # An execution ABI change invalidates old evidence, not the
                # installed choice. Re-exercise the exact managed selection.
                self.checking.add(h)
                await self._activate(h, old.model_copy(deep=True), old, row, guard)
            elif spec.program.internal and not current:
                self.checking.add(h)
                new = Selection(source=old.source)
                primary = spec.program.entry
                file = old.history.current.files[primary]
                await storage.verify_files(
                    programs.base / h, programs.catalog[h], {primary: file}
                )
                self.detected.add(h)
                new.history.current.files[primary] = file
                await self._paired(h, new, old, row, guard)
            return
        # Resolve one at a time. A working CLI never needs a desktop scan.
        found = candidates(programs, h, old)
        last = None
        while item := await file_io(lambda: next(found, None)):
            entry, path, sha = item
            guard()
            self.detected.add(h)
            self.checking.add(h)
            try:
                await self._adopt(h, entry, path, sha, old, row, guard)
                return
            except Fault as exc:
                if exc.code not in {"PROGRAM_INCOMPATIBLE", "PROGRAM_UNQUALIFIED"}:
                    raise
                last = exc
        if last:
            raise last
        if old.pins:
            raise Fault("PROGRAM_CHANGED")

    def _unchanged(self, h, old):
        try:
            key = selection.primary(h)
            pin = old.pins.get(key)
            if not pin:
                return not old.auto_entry
            inventory.locate_primary(old, key, self.programs.instance)
            path, sha, _, _ = inventory.resolve(
                pin.entry(old.auto_entry),
                key,
                self.programs.instance,
                self.programs.catalog[h],
            )
            return str(path) == pin.location and sha == pin.digest
        except inventory.IGNORED:
            return False

    async def _adopt(self, h, entry, path, sha, old, row, guard):
        spec = BUILTINS.require(h)
        programs = self.programs
        root = programs.base / h
        catalog = programs.catalog[h]
        new = Selection(
            source=old.source,
            auto_entry=str(entry),
            automatic_primary=spec.program.desktop is not None
            and (spec.program.entry not in old.pins or old.automatic_primary),
        )
        try:
            await file_io(
                selection.capture,
                new,
                root,
                programs.instance,
                path,
                spec.program.entry,
                catalog,
                True,
            )
            pin = new.pins[spec.program.entry]
            require(pin.digest == sha, "PROGRAM_CHANGED")
            if spec.program.internal and all(
                k in old.pins for k in spec.program.internal
            ):
                # An explicit adapter selection is also a pin. Recheck the pair
                # without discarding the administrator's choice on CLI discovery.
                new.pins.update(
                    {k: old.pins[k].model_copy() for k in spec.program.internal}
                )
                await self._activate(h, new, old, row, guard)
            elif spec.program.internal:
                guard()
                # Detect the CLI independently, before spending any bandwidth.
                new.history.current = selection.plans(h, catalog, root, new).installed()
                await selection.resolve(
                    root,
                    programs.instance,
                    catalog,
                    h,
                    new,
                    probe=programs.probe,
                    install=True,
                )
                await self._paired(h, new, old, row, guard)
            else:
                await self._activate(h, new, old, row, guard)
        finally:
            if programs.selection[h] is not new:
                await file_io(selection.clean, root, new, old)

    async def _paired(self, h, new, old, row, guard):
        programs = self.programs
        catalog = programs.catalog[h]
        root = programs.base / h
        (key,) = BUILTINS.require(h).program.internal
        seen = set()
        last = None
        for previous in (old.history.current, old.history.previous):
            if (
                not previous
                or not (item := previous.files.get(key))
                or item.package.entry in seen
            ):
                continue
            try:
                await storage.verify_files(root, catalog, {key: item})
            except inventory.IGNORED:
                continue
            seen.add(item.package.entry)
            new.history.current.files[key] = item
            try:
                await self._activate(h, new, old, row, guard)
                return
            except Fault as exc:
                if exc.code != "PROGRAM_INCOMPATIBLE":
                    raise
                last = exc
        primary = selection.primary(h)
        cli = new.pins.get(primary)
        cli_digest = (
            cli.digest if cli else new.history.current.files[primary].package.entry
        )
        # Only refresh a stale/insufficient catalog once. A replacement must
        # still be authorized as a download even if an execution report exists.
        for refresh in (False, True):
            if refresh:
                await catalog.check("open")
                guard()
            choices = sorted(
                catalog.match(h), key=lambda r: r.program.entry != cli_digest
            )
            for release in choices:
                digest = release.components()[key].entry
                if digest in seen:
                    continue
                seen.add(digest)
                guard()
                try:
                    async with staging.staged(
                        root,
                        catalog,
                        release,
                        [key],
                        new.source,
                        Installation(target=key),
                        retained=lambda: programs.selection[h] is new,
                    ) as files:
                        await file_io(selection.seal, root, files)
                        new.history.current.files.update(files)
                        await self._activate(
                            h, new, old, row, guard, revision=catalog.revision
                        )
                    return
                except Fault as exc:
                    if exc.code not in ("INSTALL_MISSING", "PROGRAM_INCOMPATIBLE"):
                        raise
                    last = exc
        raise last or Fault("INSTALL_UNSUPPORTED", 503)

    async def _activate(self, h, new, old, row, guard, revision=None):
        programs = self.programs
        root = programs.base / h
        catalog = programs.catalog[h]
        ledger = programs.acceptance
        guard()
        if selection.need_node(new):
            require(
                await file_io(dependency.ensure, root, programs.instance),
                dependency.REQUIRED,
                503,
            )
            new.node = dependency.pin()
            programs.node_available[h] = True
        new.history.current = selection.plans(h, catalog, root, new).installed()
        candidate = await selection.resolve(
            root, programs.instance, catalog, h, new, probe=programs.probe, install=True
        )
        if not candidate:
            raise Fault("PROGRAM_INCOMPATIBLE", 422)

        async def verify():
            guard()
            if revision is not None:
                catalog.ensure(revision)
            require(await file_io(self._unchanged, h, new), "PROGRAM_CHANGED")
            actual = await selection.resolve(root, programs.instance, catalog, h, new)
            require(actual == candidate, "PROGRAM_CHANGED")
            guard()

        accepted = None
        if self.auth.cfg.require_harness_acceptance and not automatic_evidence.covered(
            ledger, candidate
        ):
            async with self.signing:
                accepted = await automatic_evidence.qualify(
                    ledger, self.admin, candidate, guard, verify
                )
        while programs.busy(h) or h in programs.blocked or h in programs.discovering:
            guard()
            await asyncio.sleep(0.5)
        with programs.reserve(h):
            await verify()
            async with self.auth.store.gate:
                guard()
                require(not programs.busy(h) and process.installed(), "VERSION_BUSY")
                selection.authorize(h, catalog, new)
                require(
                    automatic_evidence.covered(ledger, candidate), "PROGRAM_UNQUALIFIED"
                )
                if not ledger.allows(candidate):
                    new.range_fingerprint = candidate.fingerprint
                # Verify driver compatibility before committing even for a new
                # range-bound candidate, which has not entered current[] yet.
                frozen = replace(
                    candidate,
                    permits=lambda p: (
                        p == candidate and automatic_evidence.covered(ledger, p)
                    ),
                )
                require(
                    managed.adapter(h).supports(frozen), "PROGRAM_INCOMPATIBLE", 422
                )
                if revision is not None:
                    catalog.ensure(revision)
                scope = {"curio.request_id": uid()}
                with self.auth.store.transaction() as db:
                    programs._write(
                        db, scope, h, new, self.auth.clock(), "program.automatic"
                    )
                programs.selection[h] = new
                programs.current[h] = replace(candidate, permits=ledger.allows)
                programs.errors.pop(h, None)
                programs.candidates[h] = []
                with suppress(VaultError, sqlite3.Error):
                    self.enable_default(h, self.admin, notify=not old.fingerprint)
        programs._notify(h)
        await file_io(selection.clean, root, old, new)
        await file_io(storage.cleanup, root, old.history, new.history, catalog)
        await self._offer(self.admin, h)
        self.refresh.after_switch(h, self.admin)
        if accepted:
            await ledger.version_sync.record_local(*accepted)

    def enable_default(self, h, owner, *, notify=False):
        """Only called with a verified program and the system write gate held."""
        row = self.state(h)
        if row["stopped"]:
            return False
        vault = Vault(self.auth.store.root, owner)
        previous = vault.list(h)
        # A first-use default is not a decision to disable. Never resurrect a
        # user's explicit opt-out following an upgrade or automatic acceptance.
        enable = previous.enabled or previous.activation_revision == 1
        changed = enable and (not previous.enabled or not row["enabled"])
        if not changed and not row["failure"] and not row["personal_revision"]:
            return False
        with ExitStack() as rollback:
            with self.auth.store.transaction() as db:
                if changed:
                    store_activation(db, vault, previous, True, rollback)
                    audit(db, {"curio.request_id": uid()}, self.auth.clock(),
                          "personal.automatic", target=h, actor=owner)
                db.execute(
                    """UPDATE harness_auto SET failure=NULL, personal_revision=NULL,
                       notice=max(notice,?) WHERE harness_id=?""",
                    (changed and notify, h),
                )
            rollback.pop_all()
        return changed

    async def _offer(self, owner, h):
        with suppress(Fault, VaultError):
            actor = CatalogOwner.current(
                self.gateway.connections, owner, self.refresh.libraries[owner]
            )
            await self.refresh.load(owner, self.refresh.libraries[owner])
            actor.check(self.gateway.connections)
            self.refresh.offer(owner, h, native=True)

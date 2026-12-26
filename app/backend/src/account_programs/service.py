"""Process-wide program selections. No workspace or personal secrets."""

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_connections.native import Native

    from .automatic import Automatic
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from codex_programs.models import Paths
from codex_programs.paths import PLATFORM
from db import Fault, execution_context, file_io, finish_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions import staging, storage
from harness_versions.catalog import Catalog
from harness_versions.files import private_dir
from harness_versions.models import Action, History, Installation
from identity.common import Revocation, audit, policy

from . import dependency, helpers, inventory, maintenance, repository
from . import selection as selected
from .acceptance import Acceptance
from .execution import release_program, wheel_program
from .maintenance import can_manage
from .models import (
    HARNESSES,
    ComponentState,
    HostState,
    Program,
    Qualification,
    Selection,
    Versions,
)
from .qualification import approved, confirmation_current, requirements
from .security import Security


class AccountCatalog(Catalog):
    """Hide wheel installations and upgrades without an execution qualification."""

    acceptance: Acceptance | None = None

    def accepted_file(self, root, h, component, directory, checksum, record):
        from .deployment import identify

        return identify(self, root, h, component, directory, checksum, record)

    def match(self, harness):
        from isolation.process import machine

        return [
            r
            for r in super().match(harness)
            if not r.program.wheel
            or (
                self.acceptance.allows(wheel_program(harness, r.program))
                if self.acceptance
                else approved(wheel_program(harness, r.program), machine())
            )
        ]


class Programs:
    native: "Native"

    def __init__(self, auth, busy, probe=None, *, claims=None):
        self.auth = auth
        self.acceptance = Acceptance(self)
        self.busy = busy
        self.claims = claims or (lambda h: int(busy(h)))
        self.probe = probe
        self.current: dict[str, Program] = {}
        self.selection = {h: Selection() for h in HARNESSES}
        self.blocked: set[str] = set()
        self.tasks: dict[str, asyncio.Task] = {}
        self.request = {}
        self.progress = {h: Installation(target=selected.primary(h)) for h in HARNESSES}
        self.catalog: dict[str, Catalog] = {}
        self.candidates = {h: [] for h in HARNESSES}
        self.errors: dict[str, str] = {}
        self.security = Security(self)
        self.closed = False
        self.automatic: Automatic | None = None
        self.discovering: set[str] = set()
        self.node_available: dict[str, bool] = {}

    def _prepare(self):
        repository.bundled()
        private_dir(self.base)
        catalogs: dict[str, AccountCatalog] = {}
        for spec in BUILTINS.all():
            key = spec.release.catalog_id
            if key not in catalogs:
                catalogs[key] = AccountCatalog(self.base, release=spec.release)
            self.catalog[spec.id] = catalogs[key]
            catalogs[key].acceptance = self.acceptance
        for h, catalog in self.catalog.items():
            catalog.notify = self._revocations
            private_dir(self.base / h)
            if BUILTINS.require(h).program.paired:
                self.node_available[h] = dependency.available(self.base / h)
        self.security.prepare(self.base / "security")

    async def start(self):
        self.instance = self.auth.store.root.absolute()
        self.base = self.instance / "programs"
        await file_io(self._prepare)
        with suppress(*helpers.FAILURES):
            self.acceptance.bind()
        for h in HARNESSES:
            raw = self.auth.db.execute(
                "SELECT program_state FROM harness_policy WHERE harness_id=?", (h,)
            ).fetchone()[0]
            if raw:
                try:
                    state = Selection.model_validate_json(raw)
                    self.selection[h] = state
                    if dependency.matches(state.node):
                        self.node_available[h] = await file_io(
                            dependency.prepare, self.base / h, self.instance
                        )
                    program = await selected.resolve(
                        self.base / h, self.instance, self.catalog[h], h, state
                    )
                    if program:
                        self.current[h] = replace(
                            program, permits=self.acceptance.allows
                        )
                except inventory.IGNORED as exc:
                    self.errors[h] = (
                        exc.code if isinstance(exc, Fault) else "PROGRAM_CHANGED"
                    )

        await self.acceptance.start()

    async def close(self):
        self.closed = True
        await self.acceptance.close()
        await self.security.close()
        for h, task in self.tasks.items():
            if self.progress[h].cancellable:
                task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        await asyncio.gather(
            *(catalog.close() for catalog in set(self.catalog.values()))
        )
        self.current.clear()

    def _notify(self, h):
        self.auth.on_revoke(Revocation("program", harness_id=h, cancel_work=True))

    def _reject(self, h, code):
        self.errors[h] = code
        if BUILTINS.require(h).program.paired and code == dependency.REQUIRED:
            self.node_available[h] = False
        if self.current.pop(h, None):
            self._notify(h)
            if self.automatic and code != "VERSION_REVOKED":
                self.automatic.schedule(h)

    def _revocations(self):
        for h in list(self.current):
            try:
                selected.authorize(h, self.catalog[h], self.selection[h])
            except Fault as exc:
                self._reject(h, exc.code)

    def get(self, h: str) -> Program | None:
        if self.closed or h in self.blocked or self.security.running:
            return None
        return self.current.get(h)

    async def verify(self, h: str, *, development=False) -> Program | None:
        original = self.get(h)
        if (
            not original
            or not await self._matches(h, original)
            or self.get(h) is not original
        ):
            return None
        if (
            self.automatic
            and self.selection[h].auto_entry
            and self.selection[h].auto_entry
            != getattr(self.selection[h].pins.get(selected.primary(h)), "path", None)
            and not await file_io(self.automatic._unchanged, h, self.selection[h])
        ):
            self.automatic.schedule(h)
        if development:
            layout = BUILTINS.require(h).program
            pin = self.selection[h].pins.get(layout.entry)
            if pin and layout.development_helper:
                try:
                    await file_io(
                        inventory.prepare_development_helper,
                        self.base / h,
                        layout.entry,
                        pin,
                        layout.development_helper,
                    )
                except inventory.IGNORED:
                    # Reject this launch only. Managed clients never use the helper.
                    raise Fault("PROGRAM_CHANGED", 409) from None
        return original if self.get(h) is original else None

    async def verify_activation(self, h: str) -> Program | None:
        # Share the discovery reservation so selection changes and simultaneous
        # enable attempts cannot start a second full content check.
        if self.readiness(h) != "ready":
            return None
        self.discovering.add(h)
        try:
            return await self.verify(h)
        finally:
            self.discovering.discard(h)

    async def _matches(self, h: str, original: Program) -> bool:
        try:
            p = await selected.resolve(
                self.base / h, self.instance, self.catalog[h], h, self.selection[h]
            )
            require(p == original, "PROGRAM_CHANGED")
        except inventory.IGNORED as exc:
            if self.current.get(h) is original:
                self._reject(
                    h, exc.code if isinstance(exc, Fault) else "PROGRAM_CHANGED"
                )
            return False
        return self.current.get(h) is original

    @contextmanager
    def reserve(self, h):
        require(
            not self.closed
            and h not in self.blocked
            and h not in self.discovering
            and not self.security.running,
            "VERSION_BUSY",
        )
        self.blocked.add(h)
        try:
            require(not self.busy(h), "VERSION_BUSY")
            yield
        finally:
            self.blocked.remove(h)

    def plans(self, h):
        return selected.plans(h, self.catalog[h], self.base / h, self.selection[h])

    def host(self, scope, h):
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        require(h in HARNESSES, "NOT_FOUND", 404)
        state = self.selection[h]

        def path(key):
            return state.pins[key].path if key in state.pins else ""

        main = selected.primary(h)
        return HostState(
            desktop=bool(inventory.desktop_source(main, Path(path(main)))),
            harness_id=h,
            platform=PLATFORM,
            path=path(main),
            adapter_path=path("adapter"),
            download_source=state.source,
            candidates=self.candidates[h],
            error=self.errors.get(h),
            runtime_available=self.node_available.get(h),
        )

    async def inspect(self, scope, h):
        self.host(scope, h)
        async with self.auth.write(scope) as (db, now):
            audit(db, scope, now, "program.check", target=h)
        require(h not in self.blocked and h not in self.discovering, "VERSION_BUSY")
        self.discovering.add(h)
        try:
            await self.verify(h)
            plan = self.plans(h)
            found = await file_io(
                inventory.discover, h, self.instance, self.catalog[h], plan.identity()
            )
            if BUILTINS.require(h).program.paired:
                maintenance.check(self.auth, scope)
                self.node_available[h] = await file_io(
                    dependency.prepare, self.base / h, self.instance
                )
        finally:
            self.discovering.discard(h)
        require(self.plans(h).identity() == plan.identity(), "PROGRAM_CHANGED")
        self.candidates[h] = found
        return self.host(scope, h)

    def _write(self, db, scope, h, new, now, event):
        db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")
        db.execute(
            "UPDATE harness_policy SET program_state=?,revision=(SELECT revision FROM system_policy WHERE id=1) WHERE harness_id=?",
            (new.model_dump_json(), h),
        )
        if event in {
            "program.uninstall",
            "program.select",
            "program.install",
            "program.update",
            "program.rollback",
        }:
            stopped = event == "program.uninstall" or (
                event == "program.select"
                and bool(self.selection[h].pins.keys() - new.pins.keys())
            )
            db.execute(
                "UPDATE harness_auto SET stopped=?,notice=0,failure=NULL,personal_revision=NULL WHERE harness_id=?",
                (stopped, h),
            )
        audit(db, scope, now, event, target=h)

    async def source(self, scope, h, source):
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        with self.reserve(h):
            new = self.selection[h].model_copy(update={"source": source})
            async with self.auth.write(scope) as (db, now):
                self._write(db, scope, h, new, now, "program.source")
            self.selection[h] = new
            self.candidates[h] = []
            return self.host(scope, h)

    async def follow_native(self, scope, h, mode):
        """Auto-adopt only an exact, newer release found at the confirmed path."""
        if self.automatic:
            self.automatic.schedule(h)
            return False
        old = self.selection[h]
        key = selected.primary(h)
        pin = old.pins.get(key)
        if not (
            pin
            and old.native_fingerprint
            and old.fingerprint == old.native_fingerprint
            and confirmation_current(old, h)
            and pin.version
        ):
            return
        try:
            path, value, _, _ = await file_io(
                inventory.resolve, Path(pin.path), key, self.instance, self.catalog[h]
            )
        except inventory.IGNORED:
            return True
        if value == pin.digest or self.selection[h] is not old:
            return False
        if str(path) != pin.path:
            return True
        newer = next(
            (
                r
                for r in self.catalog[h].match(h)
                if r.program.entry == value
                and md.program_version(r.program.version)
                > md.program_version(pin.version)
            ),
            None,
        )
        if (
            not newer
            or self.busy(h)
            or self.native.admin(scope["curio.principal"]) != mode
        ):
            return True
        maintenance.check(self.auth, scope)
        with self.reserve(h):
            new = old.model_copy(deep=True)
            await file_io(
                selected.capture,
                new,
                self.base / h,
                self.instance,
                path,
                key,
                self.catalog[h],
            )
            if new.pins[key].digest != value:
                await file_io(selected.clean, self.base / h, new, old)
                raise Fault("PROGRAM_CHANGED")
            new.pins[key].version = newer.program.version
            await self.publish(
                scope,
                h,
                new,
                "program.select",
                revision=self.catalog[h].revision,
                native_mode=mode,
            )

    async def select(self, scope, h, body):
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        with self.reserve(h):
            async with self.auth.write(scope) as (db, now):
                audit(db, scope, now, "program.select.start", target=h)
            state = self.selection[h]
            new = state.model_copy(deep=True)
            token = getattr(body, "candidate_id", None)
            changed: dict[md.Component, str]
            if isinstance(body, Paths):
                changed = {
                    ("cli" if k == "codex_path" else "adapter"): getattr(body, k)
                    for k in body.model_fields_set
                }
            elif token:
                candidate = next(
                    (c for c in self.candidates[h] if c.candidate_id == token), None
                )
                require(candidate is not None, "PROGRAM_CHANGED")
                assert candidate is not None
                changed = {candidate.component: candidate.path}
            else:
                changed = {selected.primary(h): body.path}
            try:
                for key, entry in changed.items():
                    require(key not in state.history.current.files, "VERSION_BUSY")
                    if not entry:
                        new.pins.pop(key, None)
                        continue
                    await file_io(
                        selected.capture,
                        new,
                        self.base / h,
                        self.instance,
                        Path(entry),
                        key,
                        self.catalog[h],
                        True,
                    )
                    pin = new.pins[key]
                    if key == selected.primary(h):
                        new.auto_entry = str(entry)
                        new.automatic_primary = False
                    if key == "adapter" or BUILTINS.require(h).program.script:
                        # Explicitly reselecting the script also recaptures
                        # its runtime. A stale Node pin cannot repair itself.
                        new.node = None
                    require(
                        not token
                        or token
                        == inventory.candidate_id(
                            self.plans(h).identity(),
                            key,
                            pin.path,
                            pin.digest,
                            pin.development_digest,
                        ),
                        "PROGRAM_CHANGED",
                    )
                new.history = History(
                    current=selected.plans(
                        h, self.catalog[h], self.base / h, new
                    ).installed()
                )
                await self.publish(scope, h, new, "program.select")
            except asyncio.CancelledError:
                if self.selection[h] is not new:

                    async def abandoned():
                        await file_io(
                            selected.clean, self.base / h, new, self.selection[h]
                        )
                        await maintenance.record(
                            self.auth, scope, "program.select", "cancelled", h
                        )

                    await finish_io(
                        asyncio.create_task(abandoned(), context=execution_context())
                    )
                raise
            except inventory.IGNORED + (TimeoutError,) as exc:
                await file_io(selected.clean, self.base / h, new, self.selection[h])
                await maintenance.record(
                    self.auth, scope, "program.select", staging.failure_code(exc), h
                )
                if isinstance(exc, Fault):
                    raise
                raise Fault("PROGRAM_INCOMPATIBLE", 422) from None
            return self.host(scope, h)

    async def publish(
        self,
        scope,
        h,
        new,
        event,
        revision=None,
        progress=None,
        stack=None,
        native_mode=None,
        repair=False,
    ):
        old = self.selection[h]
        root = self.base / h
        catalog = self.catalog[h]
        original = self.current.get(h)
        reversible = self.acceptance.allows(original)
        require_qualified = (
            repair
            or event == "program.rollback"
            or (event == "program.update" and reversible)
        )

        async def probe(program):
            maintenance.check(self.auth, scope)
            require(not self.closed and h in self.blocked, "VERSION_BUSY")
            if require_qualified:
                require(self.acceptance.allows(program), "PROGRAM_UNQUALIFIED", 503)
            require(
                policy(self.auth.db)["sandbox_mode"] == "auto", "SANDBOX_REQUIRED", 503
            )
            require(self.probe is not None, "PROGRAM_INCOMPATIBLE", 503)
            assert self.probe is not None
            return await self.probe(program)

        try:
            maintenance.check(self.auth, scope)
            detaching = selected.detach(h, old, new, event)
            p = None
            if not detaching:
                # Only retain a still valid, qualified source for rollback.
                if new.history.previous and not (
                    original and reversible and await self._matches(h, original)
                ):
                    new.history.previous = None
                await file_io(
                    selected.runtime,
                    new,
                    root,
                    self.instance,
                    catalog,
                    can_manage(scope),
                )
                if BUILTINS.require(h).program.paired and dependency.matches(new.node):
                    self.node_available[h] = True
                p = await selected.resolve(
                    root, self.instance, catalog, h, new, probe=probe, install=True
                )
                new.range_fingerprint = None
                if selected.primary(h) not in new.pins:
                    new.auto_entry = None
                    new.automatic_primary = False
                new.native_fingerprint = None
                new.native_abi = None
                # Only an explicit administrator selection, after the offline
                # probe and a second byte check. Reading personal host settings
                # is a separate opt-in and never grants program trust.
                if event == "program.select" and p and p.source == "host":
                    new.native_fingerprint = p.fingerprint
                    new.native_abi = list(requirements(h))
            if progress:
                progress.stage = "switching"
            async with maintenance.commit(self.auth, scope) as (db, now):
                require(
                    not self.closed and h in self.blocked and not self.busy(h),
                    "VERSION_BUSY",
                )
                if native_mode is not None:
                    require(
                        self.native.admin(scope["curio.principal"]) == native_mode,
                        "REVISION_CONFLICT",
                    )
                if revision is not None:
                    catalog.ensure(revision)
                if not detaching:
                    selected.authorize(h, catalog, new)
                    if require_qualified:
                        require(self.acceptance.allows(p), "PROGRAM_UNQUALIFIED", 503)
                if (
                    not p
                    or self.acceptance.decision(original)[0]
                    != self.acceptance.decision(p)[0]
                ):
                    db.execute("DELETE FROM hq_holds WHERE harness_id=?", (h,))
                restore = (
                    repair and self.automatic and self.automatic.state(h)["failure"]
                )
                self._write(db, scope, h, new, now, event)
                if restore and self.automatic and self.automatic.admin:
                    from personal_credentials import Vault

                    manifest = Vault(self.instance, self.automatic.admin).list(h)
                    db.execute(
                        "UPDATE harness_policy SET enabled=1 WHERE harness_id=?", (h,)
                    )
                    if not manifest.enabled and manifest.activation_revision == 1:
                        db.execute(
                            "UPDATE harness_auto SET personal_revision=? WHERE harness_id=?",
                            (manifest.revision, h),
                        )
        except BaseException as exc:
            if (
                BUILTINS.require(h).program.paired
                and isinstance(exc, Fault)
                and exc.code == dependency.REQUIRED
            ):
                self.node_available[h] = False
            await file_io(selected.clean, root, new, old)
            raise
        self.selection[h] = new
        self.current.pop(h, None)
        if p:
            self.current[h] = replace(p, permits=self.acceptance.allows)
        self.errors.pop(h, None)
        self.candidates[h] = []
        if stack:
            await stack.aclose()
        try:
            self._notify(h)
            if self.automatic:
                self.automatic.schedule(h)
            await file_io(selected.clean, root, old, new)
            await file_io(storage.cleanup, root, old.history, new.history, catalog)
        except Exception:  # noqa: BLE001 - the committed files must never be rolled back here
            self.errors[h] = "INSTALL_REFRESH"
            if progress:
                progress.error = "INSTALL_REFRESH"
            await maintenance.record(self.auth, scope, event, "INSTALL_REFRESH", h)

    def readiness(self, h):
        if h in self.blocked or h in self.discovering or self.security.running:
            return "busy"
        if policy(self.auth.db)["sandbox_mode"] != "auto":
            return "sandbox_off"
        p = self.get(h)
        if not p:
            return "not_selected"
        if not self.acceptance.allows(p):
            return "unqualified"
        return "ready" if self.auth.can_enable(h) else "unavailable"

    def components(self, scope, h, snapshot):
        spec = BUILTINS.require(h)
        state = self.selection[h]
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        result = []
        for c in spec.components:
            if c.bundled:
                item = snapshot.current.get(c.id)
                version = item.version if item else None
                source = (
                    "missing" if not item else "managed" if item.managed else "host"
                )
            else:
                # An independent bundled runtime needs no separate host selection.
                if not spec.program.paired and not state.node:
                    continue
                pin = state.node or (
                    dependency.approved() if self.node_available.get(h) else None
                )
                version = pin.version if pin else None
                source = (
                    "missing"
                    if not pin
                    else "managed"
                    if dependency.matches(pin)
                    else "host"
                )
            label = {"node": "Node.js", "adapter": "ACP"}.get(c.id, spec.display_name)
            result.append(
                ComponentState(
                    id=c.id,
                    label=label,
                    source=source,
                    version=version or None,
                )
            )
        return result

    def recovery(self, plans):
        """Prepare a clean managed replacement, bound to the original selection."""
        h = plans.harness
        recovering = self.automatic and self.automatic.status(h) in (
            "unavailable",
            "incompatible",
        )
        if not recovering and (
            not selected.bundled(h) <= plans.active.keys()
            or not (
                h in self.errors
                or self.selection[h].pins
                or not self.acceptance.allows(self.current.get(h))
            )
        ):
            return None
        # Keep the original selection digest in the action ID. Never reuse
        # a damaged component, or detach it as a separate first operation.
        fresh = replace(plans, active={}, history=History())
        for choice in fresh.candidates(selected.primary(h)):
            if choice.release and self.acceptance.allows(
                release_program(choice.release)
            ):
                return fresh, choice
        return None

    def versions(self, scope, h, *, completing=False):
        plans = self.plans(h)
        snapshot = plans.snapshot(self.progress[h])
        if not self.acceptance.allows(self.current.get(h)):
            for action in (snapshot.update, snapshot.rollback):
                if action:
                    action.reversible = False
        choices = plans.candidates(plans.install_target())
        managed: dict[md.Component, str] = {
            k: v.version for k, v in snapshot.current.items() if v.managed
        }
        uninstall = None
        if managed:
            uninstall = Action(
                action_id=md.digest(
                    [
                        plans.catalog.nonce,
                        plans.identity(),
                        plans.catalog.revision,
                        "uninstall",
                    ]
                ),
                versions=managed,
                download_size=0,
                reversible=False,
            )
        install = plans.describe(choices[0]) if choices else None
        components = self.components(scope, h, snapshot)
        busy = (
            (h in self.blocked and not completing)
            or h in self.discovering
            or self.busy(h)
            or self.security.running
        )
        reason = None
        if busy:
            reason = "busy"
        elif snapshot.unavailable == "VERSION_UNSUPPORTED":
            reason = "no_approved_package"
        elif (
            snapshot.unavailable
            or not install
            and not selected.bundled(h) <= plans.active.keys()
        ):
            reason = "unavailable"
        recovery = None if busy else self.recovery(plans)
        return Versions(
            **snapshot.model_dump(),
            automatic=self.automatic.status(h) if self.automatic else None,
            repair=recovery[0].describe(recovery[1]) if recovery else None,
            components=components,
            install_reason=reason,
            busy=busy,
            runtime_required=False,
            readiness=self.readiness(h),
            qualification=Qualification.model_validate(self.acceptance.summary(h)),
            install=None if busy else install,
            uninstall=uninstall,
        )

    async def refresh(self, scope, h, trigger):
        async with self.auth.write(scope) as (db, now):
            audit(db, scope, now, "program.versions", target=h)
        await asyncio.gather(
            self.catalog[h].check(trigger), self.acceptance.refresh_project(trigger)
        )
        return self.versions(scope, h)

    async def run(self, scope, h, operation, argument):
        require(not self.closed, "VERSION_BUSY")
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        if h in self.blocked:
            task = self.tasks.get(h)
            require(
                task and not task.done() and self.request[h] == (operation, argument),
                "VERSION_BUSY",
            )
            return self.versions(scope, h)
        with self.reserve(h):
            plans = self.plans(h)
            repair = False
            if operation == "install":
                choices = plans.candidates(argument)
                require(
                    choices, plans.catalog.unavailable or "INSTALL_UNSUPPORTED", 503
                )
            elif operation == "uninstall":
                target = self.versions(scope, h).uninstall
                require(target and target.action_id == argument, "VERSION_CHANGED")
                new = self.selection[h].model_copy(deep=True)
                new.history = History()
                new.history.current.external = plans.installed().external
                await self.publish(
                    scope,
                    h,
                    new,
                    "program.uninstall",
                    plans.catalog.revision if not plans.catalog.unavailable else None,
                )
                self.progress[h] = Installation(target=selected.primary(h))
                return self.versions(scope, h, completing=True).model_copy(
                    update={"readiness": "not_selected"}
                )
            else:
                update, _, rollback, _ = plans.switches()
                choice = update if operation == "update" else rollback
                action = plans.describe(choice)
                if operation == "update" and (
                    not action or action.action_id != argument
                ):
                    replacement = self.recovery(plans)
                    if replacement:
                        plans, choice = replacement
                        action = plans.describe(choice)
                        repair = True
                require(action and action.action_id == argument, "VERSION_CHANGED")
                choices = [choice]
            revision = plans.catalog.revision
            async with self.auth.write(scope) as (db, now):
                plans.catalog.ensure(revision)
                audit(db, scope, now, "program." + operation + ".start", target=h)
            self.request[h] = (operation, argument)
            self.progress[h] = Installation(
                task_id=uuid4().hex,
                operation=operation,
                target=argument if operation == "install" else selected.primary(h),
                stage="preparing",
            )
            self.tasks[h] = asyncio.create_task(
                maintenance.execute(
                    self,
                    maintenance.actor(scope),
                    plans,
                    choices,
                    self.progress[h],
                    revision,
                    repair=repair,
                ),
                context=execution_context(),
            )
        self.blocked.add(h)
        return self.versions(scope, h)

    async def cancel(self, scope, h, task_id):
        require(can_manage(scope), "PERMISSION_DENIED", 403)
        progress = self.progress[h]
        async with self.auth.write(scope) as (db, now):
            require(
                h in self.blocked
                and progress.task_id == task_id
                and progress.cancellable,
                "VERSION_BUSY",
            )
            audit(db, scope, now, "program.cancel", target=h)
        progress.cancellable = False
        self.tasks[h].cancel()
        return self.versions(scope, h)

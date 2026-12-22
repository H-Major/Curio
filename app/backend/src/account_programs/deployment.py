"""Stage a report's exact programs, then switch the batch with its instance grant."""

import shutil
from contextlib import ExitStack, suppress
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx

from db import Fault, file_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import files, staging, storage
from harness_versions import metadata as md
from harness_versions.models import File, History, Installation
from identity.common import policy
from private_files import write_private

from . import dependency, helpers, inventory, maintenance, selection
from .execution import combo
from .ledger import machine
from .models import Selection
from .receipts import evidence

BAD = "INSTALL_INTEGRITY"


def components(data):
    return {c["name"]: c for c in data["components"] if c["role"] in ("cli", "adapter")}


def describe(programs, h, data):
    active = programs.plans(h).active
    state = programs.selection[h]
    needed = []
    for key, part in components(data).items():
        current = active.get(key)
        if current and current.version == part["version"]:
            digest = (
                current.managed.package.entry
                if current.managed
                else state.pins[key].digest
            )
            if digest == part["sha256"]:
                continue
        needed.append(key)
    return {
        "selection": md.digest(state.model_dump()),
        "replace": needed,
        "labels": {k: t.label for k, t in BUILTINS.require(h).program.targets.items()},
    }


def accepted_file(directory, package, release):
    if release:
        return storage.stored(directory, release, package)
    return File(
        directory=directory,
        package=package,
        data_format=1,
        app_from="0.0.0",
        app_until="1.0.0",
    )


def identify(catalog, root, h, key, directory, checksum, record):
    """An instance receipt proves installed bytes only. It never authorizes a download."""
    try:
        trust = catalog.acceptance.trust if catalog.acceptance else None
        if not trust:
            return None
        raw = record["acceptance"]
        # Report freshness is enforced at publication. Reopening the selected
        # files relies on their signed hashes, with grant expiry checked separately.
        report = evidence(raw, trust.runner, machine(), raw["signed"]["created_at"])
        part = components(report.combo.model_dump())[key]
        pkg = md.Package.model_validate(record["package"])
        if (
            report.combo.harness_id != h
            or pkg.version != part["version"]
            or pkg.entry != part["sha256"]
            or checksum != pkg.entry
        ):
            return None
        if report.release:
            if report.release.components()[key] != pkg:
                return None
        elif pkg.origin != "npm" or key not in BUILTINS.require(h).program.targets:
            return None
        if pkg.wheel:
            folder = storage.entry(root, key, directory).parent
            for name, digest in pkg.wheel.helpers.items():
                if storage.checked_digest(root, folder / name) != digest:
                    return None
        return accepted_file(directory, pkg, report.release)
    except helpers.FAILURES:
        return None


class Deployment:
    def __init__(self, programs, actor, change, receipt):
        self.programs = programs
        self.actor = actor
        self.h = change["harness_id"]
        self.change = change
        self.root = programs.base / self.h
        self.catalog = programs.catalog[self.h]
        self.receipt = receipt
        self.old = programs.selection[self.h]
        self.new = Selection(source=self.old.source)
        self.folders = []
        self.program = None

    def check(self):
        maintenance.check(self.programs.auth, self.actor)
        require(
            self.programs.selection[self.h] is self.old
            and md.digest(self.old.model_dump()) == self.change["selection"],
            "REVISION_CONFLICT",
        )
        require(
            policy(self.programs.auth.db)["sandbox_mode"] == "auto",
            "SANDBOX_REQUIRED",
            503,
        )

    async def install(self, key, part):
        raw = self.receipt["signed"]["release"]
        release = md.Release.model_validate(raw) if raw else None
        if release:
            pkg = release.components()[key]
        else:
            source = BUILTINS.require(self.h).program.targets.get(key)
            if not source or not source.install_package:
                raise Fault("INSTALL_MISSING", 409)
            pkg = await source.install_package(
                self.catalog.platform, part["version"], part["sha256"]
            )
        require(pkg.entry == part["sha256"] and pkg.version == part["version"], BAD)
        item = files.Artifact(key, pkg, self.catalog.platform)
        folder = self.root / "releases" / uuid4().hex
        files.private_dir(folder.parent)
        self.folders.append(folder)
        self.check()
        with ExitStack() as stack:
            async with httpx.AsyncClient(trust_env=False, timeout=30) as client:
                _, stream = await staging.receive(
                    self.root,
                    item,
                    [],
                    client,
                    stack,
                    self.new.source,
                    Installation(target=key, total=item.size),
                    0,
                )
            self.check()
            await file_io(staging.unpack, stream, folder, item)
        await file_io(
            write_private,
            folder / "receipt.json",
            {
                "acceptance": self.receipt,
                "package": pkg.model_dump(),
            },
        )
        installed = accepted_file(folder.name, pkg, release)
        await file_io(selection.seal, self.root, {key: installed})
        self.new.history.current.files[key] = installed

    async def prepare(self):
        self.check()
        data = self.change["combo"]
        current = self.programs.current.get(self.h)
        if combo(current, machine()) == data:
            self.new = self.old
            self.program = current
            return
        candidates = None
        for key, part in components(data).items():
            require(
                (key, part["version"]) not in self.catalog.denied,
                "VERSION_REVOKED",
                503,
            )
            if key not in self.change["replace"]:
                if key in self.old.pins:
                    self.new.pins[key] = self.old.pins[key]
                else:
                    self.new.history.current.files[key] = (
                        self.old.history.current.files[key]
                    )
                continue
            if data["layout"] != "wheel":
                if candidates is None:
                    candidates = await file_io(
                        inventory.discover,
                        self.h,
                        self.programs.instance,
                        self.catalog,
                        "acceptance",
                    )
                for entry in candidates:
                    if entry.component != key:
                        continue
                    with suppress(*inventory.IGNORED):
                        pin = await file_io(
                            inventory.capture,
                            self.root,
                            self.programs.instance,
                            Path(entry.path),
                            key,
                            self.catalog,
                            part["sha256"],
                        )
                        pin.version = part["version"]
                        self.new.pins[key] = pin
                        break
                if key in self.new.pins:
                    continue
            await self.install(key, part)
        self.check()
        self.new.history = History(
            current=selection.plans(
                self.h, self.catalog, self.root, self.new
            ).installed()
        )
        if (
            self.new.history.current.external == self.old.history.current.external
            and self.old.history.current.files
        ):
            self.new.history.previous = self.old.history.current
        if (
            selection.need_node(self.new)
            and self.old.node
            and self.old.node.digest == dependency.APPROVED.digest
        ):
            self.new.node = self.old.node
        await file_io(
            selection.runtime,
            self.new,
            self.root,
            self.programs.instance,
            self.catalog,
            True,
        )
        program = await file_io(
            selection.assemble,
            self.root,
            self.programs.instance,
            self.catalog,
            self.h,
            self.new,
        )
        if program is None or combo(program, machine()) != data:
            raise Fault(BAD)
        self.new.fingerprint = program.fingerprint
        self.program = program

    async def verify(self):
        self.check()
        program = await selection.resolve(
            self.root, self.programs.instance, self.catalog, self.h, self.new
        )
        require(
            program
            and program == self.program
            and combo(program, machine()) == self.change["combo"],
            BAD,
        )

    def persist(self, db, now):
        self.check()
        require(
            self.h in self.programs.blocked and not self.programs.busy(self.h),
            "VERSION_BUSY",
        )
        selection.authorize(self.h, self.catalog, self.new)
        if self.old is not self.new:
            self.programs._write(
                db, self.actor, self.h, self.new, now, "program.update"
            )
            db.execute(
                "DELETE FROM hq_holds WHERE harness_id=? AND execution_id<>?",
                (self.h, self.change["execution_id"]),
            )

    def activate(self):
        if self.old is self.new:
            return
        if self.program is None:
            raise Fault(BAD)
        self.programs.selection[self.h] = self.new
        self.programs.current[self.h] = replace(
            self.program, permits=self.programs.acceptance.allows
        )
        self.programs.errors.pop(self.h, None)
        self.programs.candidates[self.h] = []
        if self.new.node == dependency.APPROVED:
            self.programs.node_available[self.h] = True

    def cleanup(self, committed):
        if self.old is self.new:
            return
        if committed:
            selection.clean(self.root, self.old, self.new)
            storage.cleanup(self.root, self.old.history, self.new.history, self.catalog)
        else:
            selection.clean(self.root, self.new, self.old)
            for folder in self.folders:
                shutil.rmtree(folder, ignore_errors=True)


def failure(exc):
    reason = staging.failure_code(exc)
    if reason == "VERSION_BUSY":
        return "program_busy"
    if reason in ("INSTALL_MISSING", "INSTALL_NETWORK"):
        return "source_unavailable"
    if reason == "SANDBOX_REQUIRED":
        return "sandbox_off"
    if reason in ("SESSION_INVALID", "PERMISSION_DENIED"):
        return "session_lost"
    if reason == "INSTALL_SPACE":
        return "disk_full"
    if reason == "REVISION_CONFLICT":
        return "conflict"
    return "file_mismatch"

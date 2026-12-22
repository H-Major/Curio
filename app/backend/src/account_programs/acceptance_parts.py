"""Independent component discovery. Only a complete combination may be tested."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from db import file_io, require
from harness_plugins.registry import BUILTINS
from harness_versions import storage
from identity.common import policy

from . import helpers, inventory, maintenance
from .compatibility import component_intervals, evidence_points
from .execution import combo
from .ledger import machine


@dataclass(frozen=True)
class Local:
    version: str
    path: Path
    digest: str
    selected: bool = False


def configured(programs, spec):
    state = programs.selection[spec.id]
    versions = {k: f.package.version for k, f in state.history.current.files.items()}
    versions.update({k: p.version for k, p in state.pins.items() if p.version})
    selected = combo(programs.current.get(spec.id), machine())
    if selected:
        versions.update({c["name"]: c["version"] for c in selected["components"]})
    return versions


def summary(ledger, spec):
    if not spec.program.targets:
        return []
    current = configured(ledger.programs, spec)
    ranges = component_intervals(ledger, spec, machine())
    return [
        {
            "id": k,
            "label": target.label,
            "current_version": current.get(k),
            "min_version": ranges[k][0],
            "max_version": ranges[k][1],
        }
        for k, target in spec.program.targets.items()
    ]


async def selected(programs, h, key):
    state = programs.selection[h]
    base, catalog = programs.base / h, programs.catalog[h]
    if pin := state.pins.get(key):
        path = await file_io(
            inventory.validate_pin, base, programs.instance, key, pin, catalog
        )
        return Local(pin.version, path, pin.digest, selected=True)
    if file := state.history.current.files.get(key):
        await storage.verify_files(base, catalog, {key: file})
        path = storage.entry(base, key, file.directory)
        return Local(file.package.version, path, file.package.entry, selected=True)
    return None


def locations(programs, spec, key):
    paths = {}
    pin = programs.selection[spec.id].pins.get(key)
    entries = ([Path(pin.path)] if pin else []) + list(
        spec.program.targets[key].locations()
    )
    for entry in entries:
        try:
            path = inventory.check_path(entry, programs.instance, key)
            inventory.regular(path)
        except inventory.IGNORED:
            continue
        paths[path] = None
        if len(paths) == 16:
            break
    return list(paths)


async def find(programs, spec, key, wanted=None, *, scan=False):
    h = spec.id
    source = spec.program.targets[key]
    catalog = programs.catalog[h]
    current = configured(programs, spec).get(key)
    if not scan and current and (not wanted or current == wanted):
        item = await selected(programs, h, key)
        if item:
            return item
    for path in await file_io(locations, programs, spec, key):
        try:
            info = inventory.stamp(inventory.regular(path))
            async with asyncio.timeout(40):
                version = source.normalize(await source.observe(path, catalog))
            if (wanted and version != wanted) or (key, version) in catalog.denied:
                continue
            digest = await file_io(inventory.digest, path)
            require(inventory.stamp(inventory.regular(path)) == info, "PROGRAM_CHANGED")
            return Local(version, path, digest)
        except (KeyError, TypeError, *inventory.IGNORED):
            continue
    return await selected(programs, h, key) if scan and current else None


async def latest(ledger, spec, key):
    data = await ledger.workers.call(
        "runner", "latest", harness=spec.id, component_id=key
    )
    if data.get("component_id") != key:
        raise helpers.Rejected("source_unavailable")
    return spec.program.targets[key].normalize(data["version"])


async def check(ledger, scope, h, key):
    spec = BUILTINS.require(h)
    target = spec.program.targets.get(key)
    require(target, "VALIDATION_ERROR", 422)
    assert target
    maintenance.check(ledger.auth, scope)
    errors = []
    found = None
    if policy(ledger.db)["sandbox_mode"] != "auto":
        errors.append("sandbox_off")
    else:
        try:
            local = await find(ledger.programs, spec, key, scan=True)
            found = local.version if local else None
        except helpers.FAILURES:
            errors.append("file_mismatch")
    maintenance.check(ledger.auth, scope)
    newest = None
    try:
        await ledger.ensure_identity()
        newest = await latest(ledger, spec, key)
    except helpers.FAILURES:
        errors.append("source_unavailable")
    maintenance.check(ledger.auth, scope)
    a, b = target.order(found), target.order(newest)
    return {
        "local_version": found,
        "latest_version": newest,
        "update_available": a < b if a is not None and b is not None else None,
        "errors": errors,
    }


@dataclass(frozen=True)
class Plan:
    versions: dict[str, str]
    local: dict[str, Local]

    @property
    def missing(self):
        return [k for k in self.versions if k not in self.local]

    @property
    def hashes(self):
        return {k: f.digest for k, f in self.local.items()}

    def choice(self, spec):
        return {
            "download": True,
            "cli_version": self.versions[spec.program.entry],
            "components": [
                {
                    "name": k,
                    "label": target.label,
                    "version": self.versions[k],
                    "download": k in self.missing,
                }
                for k, target in spec.program.targets.items()
            ],
        }

    def permits_download(self, previous):
        return bool(
            previous
            and self.versions == previous.versions
            and set(self.missing) <= set(previous.missing)
            and previous.hashes.items() <= self.hashes.items()
        )

    async def tested(self, ledger, spec):
        # Independent ranges are not evidence for a new pairing.
        host = machine()
        if self.missing or not host or ledger.resolver.suspended:
            return False
        points, disabled = evidence_points(ledger, spec.id, host)
        for key, point in points.items():
            if (
                key in disabled
                or point["harness_id"] != spec.id
                or point["machine"] != host
                or point["layout"] != spec.release.profile
                or any(
                    (c["name"], c["version"]) in ledger.programs.catalog[spec.id].denied
                    for c in point["components"]
                )
            ):
                continue
            by_name = {c["name"]: c for c in point["components"]}
            if all(
                k in by_name
                and (by_name[k]["version"], by_name[k]["sha256"])
                == (item.version, item.digest)
                for k, item in self.local.items()
            ):
                # The assembler obtains the runtime separately from the CLI and
                # adapter. Its bytes must still match before skipping the run.
                if runtime := by_name.get("node"):
                    try:
                        digest = await file_io(
                            lambda: inventory.digest(inventory.node())
                        )
                    except inventory.IGNORED:
                        return False
                    return digest == runtime["sha256"]
                return True
        return False

    def matches(self, report):
        values = {c.name: c for c in report.combo.components}
        return (
            set(report.downloaded) == set(self.missing)
            and all(
                k in values and values[k].version == v for k, v in self.versions.items()
            )
            and all(values[k].sha256 == value for k, value in self.hashes.items())
        )

    async def verify(self, programs, h):
        for key, part in self.local.items():
            if part.selected:
                require(await selected(programs, h, key) == part, "PROGRAM_CHANGED")
            else:
                require(
                    await file_io(inventory.digest, part.path) == part.digest,
                    "PROGRAM_CHANGED",
                )
            require(
                (key, part.version) not in programs.catalog[h].denied,
                "VERSION_REVOKED",
                503,
            )


async def plan(ledger, actor, spec, requested):
    """None means latest for every component. An omitted sibling prefers local."""
    versions = {}
    local = {}
    for k in spec.program.targets:
        maintenance.check(ledger.auth, actor)
        wanted = (
            await latest(ledger, spec, k) if requested is None else requested.get(k)
        )
        item = await find(ledger.programs, spec, k, wanted)
        if item:
            local[k] = item
            versions[k] = item.version
        else:
            versions[k] = wanted or await latest(ledger, spec, k)
        require(
            (k, versions[k]) not in ledger.programs.catalog[spec.id].denied,
            "VERSION_REVOKED",
            503,
        )
    return Plan(versions, local)

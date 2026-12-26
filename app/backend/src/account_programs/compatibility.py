"""Bounded compatibility between proven releases of the same execution family."""

from dataclasses import dataclass
from functools import lru_cache

from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions.catalog import Catalog
from isolation.platforms.catalog import runtime as platform_runtime

from . import repository
from .execution import combo, identity, release_program
from .qualification import BUILTIN_ABI, QUALIFIED, WheelPin, requirements


@lru_cache
def baselines(h, host):
    spec = BUILTINS.require(h)
    result = []
    for table in QUALIFIED.get(host, ()):
        pin = table.get(h)
        if not pin:
            continue
        parts = []
        layout = spec.release.profile
        if isinstance(pin, WheelPin):
            version, entry = pin.version, pin.entry
            parts.append(("archive", "wheel", pin.archive_version, pin.archive))
            parts.extend(("helper", name, None, sha) for name, sha in pin.helpers)
        else:
            version, entry, runtime, adapter, digest = pin
            if spec.program.script:
                layout = "npm_tree"
            if runtime:
                node = platform_runtime(host)
                if not node or runtime != node.digest:
                    continue
                parts.append(("runtime", "node", node.version, runtime))
            if adapter:
                parts.append(("adapter", "adapter", adapter, digest))
        parts.append(("cli", spec.program.entry, version, entry))
        data = identity(h, host, layout, version, parts)
        result.append((md.digest(data), data))
    return tuple(result)


def dependency(data):
    return [c for c in data["components"] if c["role"] in ("runtime", "adapter")]


@dataclass(frozen=True)
class Interval:
    lower: str
    upper: str
    covered: bool


def evidence_points(ledger, h, host):
    now = ledger.now
    disabled = {
        d.execution_id
        for s in ledger.resolver.snapshots
        for d in s.decisions
        if d.action == "disable"
    }
    abi = requirements(h)
    points = dict(baselines(h, host)) if abi == BUILTIN_ABI else {}
    points.update((k, record.model_dump()) for k, record in repository.current(host, h))
    points.update(
        {
            k: data
            for k, data in ledger.tested.items()
            if data["harness_id"] == h
            and (data["driver_abi"], data["sandbox_abi"]) == abi
        }
    )
    for snapshot in ledger.resolver.snapshots:
        for grant in snapshot.grants:
            if snapshot.issued_at <= now and grant.combo.current:
                points[grant.execution_id] = grant.combo.model_dump()

    return points, disabled


def component_intervals(ledger, spec, host):
    """Project verified combinations onto each version axis, never grant their product."""
    targets = spec.program.targets
    versions = {k: {} for k in targets}
    if host and not ledger.resolver.suspended:
        points, disabled = evidence_points(ledger, spec.id, host)
        catalog = ledger.programs.catalog[spec.id]
        for key, point in points.items():
            if (
                key in disabled
                or point["harness_id"] != spec.id
                or point["machine"] != host
                or point["layout"] != spec.release.profile
                or any(
                    (c["name"], c["version"]) in catalog.denied
                    for c in point["components"]
                )
            ):
                continue
            for c in point["components"]:
                k = c["name"]
                if (
                    k in targets
                    and (order := targets[k].order(c["version"])) is not None
                ):
                    versions[k][order] = c["version"]
    return {
        k: (v[min(v)], v[max(v)]) if v else (None, None) for k, v in versions.items()
    }


def interval(ledger, h, host, program=None, *, confirmed=False, adapter=None):
    spec = BUILTINS.require(h)
    plugin = spec.release.acceptance
    data = combo(program, host)
    if not plugin or not host or ledger.resolver.suspended:
        return None
    # The desktop runtime and its native libraries must pass together.
    if data and data["layout"] == "electron":
        return None
    layout = data["layout"] if data else spec.release.profile
    catalog = ledger.programs.catalog[h]
    points, disabled = evidence_points(ledger, h, host)

    def eligible(point):
        return (
            point["harness_id"] == h
            and point["machine"] == host
            and point["layout"] == layout
            and not any(
                (c["name"], c["version"]) in catalog.denied for c in point["components"]
            )
            and (
                not adapter
                or any(
                    c["role"] == "adapter" and c["version"] == adapter
                    for c in dependency(point)
                )
            )
            and (not data or dependency(point) == dependency(data))
        )

    node = platform_runtime(host)
    if data and (
        not eligible(data)
        or any(
            c["role"] == "runtime" and (not node or c["sha256"] != node.digest)
            for c in dependency(data)
        )
    ):
        return None
    versions = {}
    current = plugin.order(data["cli_version"]) if data else None
    collision = False
    for key, point in points.items():
        if not eligible(point):
            continue
        name = point["cli_version"]
        ordered = plugin.order(name)
        if ordered is None:
            continue
        if ordered == current and data != point:
            collision = True
        if key not in disabled:
            versions[ordered] = name
    if not versions:
        return None
    lower, upper = min(versions), max(versions)
    low, high = versions[lower], versions[upper]
    if not data or collision:
        return Interval(low, high, False)
    # An administrator may resolve an unfamiliar name for this exact selection.
    # A changed file, dependency, platform or endpoint invalidates that comparison.
    key = md.digest(data)
    inside = (
        lower <= current < upper
        if current is not None
        else ledger.comparisons.get(h) == (key, low, high, True)
    )
    # Trust comes from the release manifest or an already confirmed native copy.
    covered = inside and (
        confirmed
        or any(
            combo(release_program(release), host) == data
            for release in Catalog.match(catalog, h)
        )
    )
    return Interval(low, high, covered)

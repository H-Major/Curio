"""Portable, data-only version records distributed with the Curio source tree."""

import json
import logging
from collections.abc import Iterable
from functools import cache

from db import ROOT
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation.platforms.catalog import Machine

from .execution import Combo

PATH = ROOT / "src/harness_versions/accepted.json"
LINUX: tuple[Machine, ...] = ("linux", "wsl2")


def machines(record: Combo) -> tuple[Machine, ...]:
    if record.arch == "x86_64" and record.machine in LINUX:
        return LINUX
    return (record.machine,)


def manifest(combinations: Iterable[Combo]) -> dict:
    """Ranges are a readable projection. Never infer new tuples from their product."""
    points = {}
    groups = {}
    for combo in combinations:
        data = combo.model_dump()
        key = md.digest(data)
        spec = BUILTINS.require(combo.harness_id)
        group = (
            combo.harness_id,
            machines(combo),
            combo.arch,
            combo.layout,
            combo.driver_abi,
            combo.sandbox_abi,
        )
        points[(*group, combo.cli_version, key)] = data
        versions = groups.setdefault(group, {})
        for part in combo.components:
            if part.role not in ("cli", "adapter"):
                continue
            target = spec.program.targets.get(part.name) or spec.release.acceptance
            order = target.order(part.version) if target and part.version else None
            if order is None:
                raise ValueError("unsupported public version")
            versions.setdefault(part.name, {})[order] = part.version

    ranges = []
    for group, axes in sorted(groups.items()):
        harness, hosts, arch, layout, driver, sandbox = group
        ranges.append(
            {
                "harness_id": harness,
                "machines": list(hosts),
                "arch": arch,
                "layout": layout,
                "driver_abi": driver,
                "sandbox_abi": sandbox,
                "components": {
                    name: {
                        "min_version": values[min(values)],
                        "max_version": values[max(values)],
                    }
                    for name, values in sorted(axes.items())
                },
            }
        )
    return {
        "format": 2,
        "ranges": ranges,
        "combinations": [points[k] for k in sorted(points)],
    }


def encode(combinations: Iterable[Combo]) -> bytes:
    result = (
        json.dumps(manifest(combinations), indent=2, ensure_ascii=False) + "\n"
    ).encode()
    if len(result) > md.MAX_SIZE:
        raise ValueError("oversized version manifest")
    return result


def decode(raw: bytes) -> dict[str, Combo]:
    data = md.strict_json(raw)
    records = [Combo.model_validate(entry) for entry in data["combinations"]]
    if md.canonical(data) != md.canonical(manifest(records)):
        raise ValueError("inconsistent version manifest")
    return {md.digest(c.model_dump()): c for c in records}


def project(records: Iterable[Combo]) -> dict[str, Combo]:
    """Build host-specific keys for local revocation. Keep original evidence intact."""
    result = {}
    for record in records:
        for host in machines(record):
            local = record.model_copy(update={"machine": host})
            result[md.digest(local.model_dump())] = local
    return result


@cache
def bundled() -> dict[str, Combo]:
    try:
        if not PATH.is_symlink():
            with PATH.open("rb") as stream:
                return project(decode(stream.read(md.MAX_SIZE + 1)).values())
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        pass
    logging.getLogger(__name__).warning(
        "Harness 版本清单不可用，保留原内置基线和本机记录。"
    )
    return {}


def current(machine: str | None, harness: str):
    for key, record in bundled().items():
        if (
            record.machine == machine
            and record.harness_id == harness
            and record.current
        ):
            yield key, record

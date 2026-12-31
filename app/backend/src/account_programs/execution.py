"""Portable execution identity and signed, scope-separated permission snapshots."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field, model_validator

from contracts import Contract
from harness_plugins import versions as observed_versions
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from isolation.platforms.catalog import BUILDS, NODE, Architecture, Machine, runtime

from .models import Program
from .qualification import builtin, managed_wheel, requirements


def combo(p: Program | None, machine: str | None):
    if not p or machine not in BUILDS or not p.version or not p.artifact_digest:
        return None
    spec = BUILTINS.get(p.harness_id)
    if not spec:
        return None
    parts = []

    def part(role, name, version, sha256):
        parts.append((role, name, version, sha256))

    part("cli", spec.program.entry, p.version, p.artifact_digest)
    layout = spec.release.profile
    if p.electron:
        from . import dsh_electron

        if machine != "windows" or not dsh_electron.valid(p):
            return None
        layout = "electron"
    elif p.wheel_package:
        pkg = p.wheel_package
        if layout != "wheel" or not managed_wheel(p) or not pkg.wheel:
            return None
        part("archive", "wheel", pkg.wheel.version, pkg.key)
        for name, sha in pkg.wheel.helpers.items():
            part("helper", name, None, sha)
    else:
        if bool(p.acp) != spec.program.paired or bool(p.script) != spec.program.script:
            return None
        if bool(p.node) != (spec.program.paired or spec.program.script):
            return None
        if (
            bool(p.node) != bool(p.runtime_digest)
            or bool(p.acp) != bool(p.adapter_digest)
            or bool(p.acp) != bool(p.acp_version)
        ):
            return None
        if p.script and not spec.program.sdk:
            layout = "npm_tree"
        if p.node:
            node = runtime(machine)
            part(
                "runtime",
                "node",
                node.version if node and p.runtime_digest == node.digest else None,
                p.runtime_digest,
            )
        if p.acp:
            part("adapter", "adapter", p.acp_version, p.adapter_digest)
    return identity(p.harness_id, machine, layout, p.version, parts)


def identity(h, machine, layout, version, parts):
    driver, sandbox = requirements(h)
    return {
        "v": 1,
        "harness_id": h,
        "machine": machine,
        "arch": BUILDS[machine].arch,
        "layout": layout,
        "cli_version": version,
        "components": [
            {"role": r, "name": n, "version": v, "sha256": s}
            for r, n, v, s in sorted(parts)
        ],
        "driver_abi": driver,
        "sandbox_abi": sandbox,
    }


def wheel_program(h, package):
    return Program(
        h,
        Path("cli"),
        version=package.version,
        artifact_digest=package.entry,
        dependencies=tuple(Path(name) for name in package.wheel.helpers),
        source="managed",
        wheel_package=package,
    )


def release_program(release):
    """Expected identity for planning only. Recheck actual files before switching."""
    pkg, adapter = release.program, release.adapter
    node = NODE.get(release.platform) if adapter else None
    if pkg.wheel:
        return wheel_program(release.harness, pkg)
    return Program(
        release.harness,
        Path("cli"),
        source="managed",
        version=pkg.version,
        artifact_digest=pkg.entry,
        acp=Path("adapter") if adapter else None,
        acp_version=adapter.version if adapter else None,
        adapter_digest=adapter.entry if adapter else None,
        node=Path(node.filename) if node else None,
        runtime_digest=node.digest if node else None,
    )


class Component(Contract):
    role: Literal["cli", "adapter", "runtime", "helper", "archive"]
    name: str = Field(pattern=r"^[a-z0-9_-]{1,128}$")
    version: observed_versions.ObservedVersion | None
    sha256: md.Digest


class Combo(Contract):
    v: Literal[1]
    harness_id: md.Harness
    machine: Machine
    arch: Architecture
    layout: Literal[
        "npm_pair",
        "google_cli",
        "github_cli",
        "wheel",
        "npm_tree",
        "electron",
        "desktop_sdk",
    ]
    cli_version: observed_versions.ObservedVersion
    components: list[Component] = Field(min_length=1, max_length=32)
    driver_abi: md.Number
    sandbox_abi: md.Number

    @property
    def current(self) -> bool:
        node = runtime(self.machine)
        return (self.driver_abi, self.sandbox_abi) == requirements(
            self.harness_id
        ) and all(
            node is not None and c.sha256 == node.digest and c.version == node.version
            for c in self.components
            if c.role == "runtime"
        )

    def matches_files(self, data) -> bool:
        return bool(
            data
            and self.model_dump()
            == dict(data, driver_abi=self.driver_abi, sandbox_abi=self.sandbox_abi)
        )

    @model_validator(mode="after")
    def validate_layout(self) -> Self:
        if self.arch != BUILDS[self.machine].arch:
            raise ValueError("invalid architecture")
        spec = BUILTINS.require(self.harness_id)
        keys = [(x.role, x.name) for x in self.components]
        roles = [x.role for x in self.components]
        cli = [x for x in self.components if x.role == "cli"]
        expected = ["cli"]
        if self.layout == "npm_pair":
            expected += ["adapter", "runtime"]
        if self.layout in ("npm_tree", "desktop_sdk"):
            expected += ["runtime"]
        if self.layout == "wheel":
            expected += ["archive"] + ["helper"] * max(1, roles.count("helper"))
        if (
            (
                self.layout == "electron"
                and (self.machine != "windows" or self.harness_id != "dsh")
            )
            or spec.release.profile
            != ("wheel" if self.layout in ("npm_tree", "electron") else self.layout)
            or keys != sorted(set(keys))
            or sorted(expected) != roles
            or not cli
            or cli[0].name != spec.program.entry
            or cli[0].version != self.cli_version
            or any(c.role == "runtime" and c.name != "node" for c in self.components)
        ):
            raise ValueError("invalid components")
        return self


class Grant(Contract):
    execution_id: md.Digest
    evidence_id: md.Digest
    combo: Combo
    # Preserve format 1 bytes for signed history and previous_digest.
    valid_until: md.Number | None = Field(default=None, exclude_if=lambda v: v is None)


class Decision(Contract):
    execution_id: md.Digest
    action: Literal["disable", "reinstate"]
    revision: md.Number
    reason: Literal["security", "incompatible", "withdrawn", "retested"]
    decided_at: md.Number | None = Field(default=None, exclude_if=lambda v: v is None)


class Snapshot(Contract):
    purpose: Literal["curio.execution"]
    format: Literal[1, 2]
    scope: Literal["instance", "project"]
    instance_id: str | None
    issuer: md.Digest
    generation: md.Number
    revision: md.Number
    previous_digest: md.Digest | None
    issued_at: md.Number
    expires_at: md.Number | None = Field(default=None, exclude_if=lambda v: v is None)
    grants: list[Grant]
    decisions: list[Decision]

    def disabled_since(self, key):
        for decision in self.decisions:
            if decision.execution_id == key and decision.action == "disable":
                return decision.decided_at or self.issued_at
        return None

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (
            (self.format == 1) != (self.expires_at is not None)
            or (self.expires_at is not None and self.expires_at <= self.issued_at)
            or (self.revision == 1) != (self.previous_digest is None)
            or any(
                md.digest(g.combo.model_dump()) != g.execution_id
                or (self.format == 1) != (g.valid_until is not None)
                or (
                    g.valid_until is not None
                    and self.expires_at is not None
                    and not self.issued_at < g.valid_until <= self.expires_at
                )
                for g in self.grants
            )
            or any(
                d.revision > self.revision or (d.decided_at or 0) > self.issued_at
                for d in self.decisions
            )
        ):
            raise ValueError("invalid snapshot")
        for group in (self.grants, self.decisions):
            ids = [x.execution_id for x in group]
            if ids != sorted(set(ids)):
                raise ValueError("invalid order")
        return self


def verify(key, payload, signature):
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(signature), md.canonical(payload)
    )


def checked(envelope, public, instance, now, previous=None):
    if set(envelope) != {"signed", "signature"}:
        raise ValueError("envelope")
    value = envelope["signed"]
    verify(public, value, envelope["signature"])
    result = Snapshot.model_validate(value)
    if (
        result.instance_id != instance
        or result.scope != ("instance" if instance else "project")
        or result.issuer != md.digest(public)
        or result.issued_at > now
    ):
        raise ValueError("scope")
    if previous:
        newer = {d.execution_id: d for d in result.decisions}
        if (
            result.revision <= previous.revision
            or result.generation < previous.generation
            or (
                result.revision == previous.revision + 1
                and result.previous_digest != md.digest(previous.model_dump())
            )
            or any(
                d.execution_id not in newer
                or (
                    newer[d.execution_id] != d
                    and newer[d.execution_id].revision <= previous.revision
                )
                for d in previous.decisions
            )
        ):
            raise ValueError("rollback")
    return result


@dataclass(frozen=True)
class Resolver:
    snapshots: tuple[Snapshot, ...] = ()
    suspended: bool = False

    def resolve(self, p, machine, now):
        from .repository import bundled

        data = combo(p, machine)
        key = md.digest(data) if data else None
        if self.suspended:
            return key, [], "reconciling"
        sources = ["builtin"] if builtin(p, machine) else []
        if key and not sources and (record := bundled().get(key)) and record.current:
            sources.append("repository")
        reason = "unqualified"
        for s in self.snapshots:
            if s.disabled_since(key):
                return key, [], "revoked"
            for g in s.grants:
                if g.execution_id == key and g.combo.current and s.issued_at <= now:
                    sources.append(s.scope)
                elif not g.combo.current and g.combo.matches_files(data):
                    reason = "retest_required"
        return key, sources, "qualified" if sources else reason

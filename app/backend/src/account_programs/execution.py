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

from .models import Program
from .qualification import NODE_22_22_2, approved, managed_wheel

LIFETIME = 180 * 86400


def combo(p: Program | None, machine: str | None):
    if not p or not machine or not p.version or not p.artifact_digest:
        return None
    spec = BUILTINS.get(p.harness_id)
    if not spec:
        return None
    parts = []

    def part(role, name, version, sha256):
        parts.append((role, name, version, sha256))

    part("cli", spec.program.entry, p.version, p.artifact_digest)
    layout = spec.release.profile
    if p.wheel_package:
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
        if p.script:
            layout = "npm_tree"
        if p.node:
            part(
                "runtime",
                "node",
                "22.22.2" if p.runtime_digest == NODE_22_22_2 else None,
                p.runtime_digest,
            )
        if p.acp:
            part("adapter", "adapter", p.acp_version, p.adapter_digest)
    return identity(p.harness_id, machine, layout, p.version, parts)


def identity(h, machine, layout, version, parts):
    return {
        "v": 1,
        "harness_id": h,
        "machine": machine,
        "arch": "x86_64",
        "layout": layout,
        "cli_version": version,
        "components": [
            {"role": r, "name": n, "version": v, "sha256": s}
            for r, n, v, s in sorted(parts)
        ],
        "driver_abi": 1,
        "sandbox_abi": 1,
    }


def wheel_program(h, package):
    return Program(
        h,
        Path("/bin/dsh"),
        version=package.version,
        artifact_digest=package.entry,
        dependencies=tuple(Path("/bin") / name for name in package.wheel.helpers),
        source="managed",
        wheel_package=package,
    )


def release_program(release):
    """Expected identity for planning only. Recheck actual files before switching."""
    pkg, adapter = release.program, release.adapter
    if pkg.wheel:
        return wheel_program(release.harness, pkg)
    return Program(
        release.harness,
        Path("/bin/cli"),
        source="managed",
        version=pkg.version,
        artifact_digest=pkg.entry,
        acp=Path("/bin/adapter") if adapter else None,
        acp_version=adapter.version if adapter else None,
        adapter_digest=adapter.entry if adapter else None,
        node=Path("/bin/node") if adapter else None,
        runtime_digest=NODE_22_22_2 if adapter else None,
    )


class Component(Contract):
    role: Literal["cli", "adapter", "runtime", "helper", "archive"]
    name: str = Field(pattern=r"^[a-z0-9_-]{1,128}$")
    version: observed_versions.ObservedVersion | None
    sha256: md.Digest


class Combo(Contract):
    v: Literal[1]
    harness_id: md.Harness
    machine: Literal["linux", "wsl2"]
    arch: Literal["x86_64"]
    layout: Literal["npm_pair", "google_cli", "github_cli", "wheel", "npm_tree"]
    cli_version: observed_versions.ObservedVersion
    components: list[Component] = Field(min_length=1, max_length=32)
    driver_abi: Literal[1]
    sandbox_abi: Literal[1]

    @model_validator(mode="after")
    def validate_layout(self) -> Self:
        spec = BUILTINS.require(self.harness_id)
        keys = [(x.role, x.name) for x in self.components]
        roles = [x.role for x in self.components]
        cli = [x for x in self.components if x.role == "cli"]
        expected = ["cli"]
        if self.layout == "npm_pair":
            expected += ["adapter", "runtime"]
        if self.layout == "npm_tree":
            expected += ["runtime"]
        if self.layout == "wheel":
            expected += ["archive"] + ["helper"] * max(1, roles.count("helper"))
        if (
            spec.release.profile
            != ("wheel" if self.layout == "npm_tree" else self.layout)
            or keys != sorted(set(keys))
            or sorted(expected) != roles
            or not cli
            or cli[0].name != spec.program.entry
            or cli[0].version != self.cli_version
            or any(
                c.role == "runtime"
                and (
                    c.name != "node"
                    or c.sha256 != NODE_22_22_2
                    or c.version != "22.22.2"
                )
                for c in self.components
            )
        ):
            raise ValueError("invalid components")
        return self


class Grant(Contract):
    execution_id: md.Digest
    evidence_id: md.Digest
    combo: Combo
    valid_until: md.Number


class Decision(Contract):
    execution_id: md.Digest
    action: Literal["disable", "reinstate"]
    revision: md.Number
    reason: Literal["security", "incompatible", "withdrawn", "retested"]


class Snapshot(Contract):
    purpose: Literal["curio.execution"]
    format: Literal[1]
    scope: Literal["instance", "project"]
    instance_id: str | None
    issuer: md.Digest
    generation: md.Number
    revision: md.Number
    previous_digest: md.Digest | None
    issued_at: md.Number
    expires_at: md.Number
    grants: list[Grant]
    decisions: list[Decision]

    @model_validator(mode="after")
    def valid(self) -> Self:
        if (
            not 0 < self.expires_at - self.issued_at <= LIFETIME
            or (self.revision == 1) != (self.previous_digest is None)
            or any(
                md.digest(g.combo.model_dump()) != g.execution_id
                or not self.issued_at < g.valid_until <= self.expires_at
                for g in self.grants
            )
            or any(d.revision > self.revision for d in self.decisions)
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
        data = combo(p, machine)
        key = md.digest(data) if data else None
        if self.suspended:
            return key, [], "reconciling"
        sources = ["builtin"] if approved(p, machine) else []
        reason = "unqualified"
        for s in self.snapshots:
            if any(
                d.execution_id == key and d.action == "disable" for d in s.decisions
            ):
                return key, [], "revoked"
            for g in s.grants:
                if g.execution_id == key:
                    if s.issued_at <= now < g.valid_until:
                        sources.append(s.scope)
                    else:
                        reason = "expired"
        return key, sources, "qualified" if sources else reason

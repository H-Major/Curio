"""Only the independent runner can attest these results. No logs or local paths."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from contracts import Contract
from harness_versions import metadata as md

from .execution import LIFETIME, Combo, Snapshot, combo, verify, wheel_program
from .models import Program
from .qualification import NODE_22_22_2

SUITE = "hq-1"
CASES = [f"HQ-{i:02d}" for i in range(1, 7)]
REPORT_TTL = 14 * 86400
Action = Literal["grant", "renew", "disable", "reinstate", "submit"]


def expected(release, machine):
    pkg = release.program
    adapter = release.adapter
    if pkg.wheel:
        program = wheel_program(release.harness, pkg)
    else:
        program = Program(
            release.harness,
            Path("/bin/cli"),
            version=pkg.version,
            artifact_digest=pkg.entry,
            acp=Path("/bin/adapter") if adapter else None,
            acp_version=adapter.version if adapter else None,
            adapter_digest=adapter.entry if adapter else None,
            node=Path("/bin/node") if adapter else None,
            runtime_digest=NODE_22_22_2 if adapter else None,
        )
    return combo(program, machine)


class Check(Contract):
    id: str
    state: Literal["passed"]
    duration_ms: int = Field(ge=0, le=3600000)


class Evidence(Contract):
    suite: Literal["hq-1"]
    nonce: md.Digest
    task: str
    combo: Combo
    release: md.Release
    checks: list[Check]
    cleaned: Literal[True]
    created_at: md.Number


def evidence(envelope, key, machine, now):
    if set(envelope) != {"signed", "signature"}:
        raise ValueError("envelope")
    data = envelope["signed"]
    verify(key, data, envelope["signature"])
    report = Evidence.model_validate(data)
    if (
        not report.created_at <= now < report.created_at + REPORT_TTL
        or report.release.platform != "linux-x64"
        or not report.release.supports(md.application())
        or report.combo.model_dump() != expected(report.release, machine)
        or [x.id for x in report.checks] != CASES
    ):
        raise ValueError("incomplete evidence")
    return report


def proposal(previous, instance, issuer, action, changes, runner_key, machine, now):
    """Rebuilt independently by both the instance and the signer."""
    now = int(now)
    rev = previous.revision + 1 if previous else 1
    grants = (
        {x.execution_id: x.model_dump() for x in previous.grants if x.valid_until > now}
        if previous
        else {}
    )
    decisions = (
        {x.execution_id: x.model_dump() for x in previous.decisions} if previous else {}
    )
    if not changes or action not in ("disable", "grant", "renew", "reinstate"):
        raise ValueError("invalid decision")
    seen = set()
    for change in changes:
        key = change["execution_id"]
        if key in seen:
            raise ValueError("duplicate decision")
        seen.add(key)
        disabled = decisions.get(key, {}).get("action") == "disable"
        if action == "disable":
            if disabled or change["reason"] not in (
                "security",
                "incompatible",
                "withdrawn",
            ):
                raise ValueError("already disabled")
            grants.pop(key, None)
        else:
            report = evidence(change["receipt"], runner_key, machine, now)
            identity = report.combo.model_dump()
            if (
                key != md.digest(identity)
                or disabled != (action == "reinstate")
                or (action == "renew") != (key in grants)
                or (disabled and report.created_at <= previous.issued_at)
            ):
                raise ValueError("invalid grant")
            grants[key] = {
                "execution_id": key,
                "combo": identity,
                "evidence_id": md.digest(change["receipt"]["signed"]),
                "valid_until": now + LIFETIME,
            }
        if action in ("disable", "reinstate"):
            decisions[key] = {
                "execution_id": key,
                "revision": rev,
                "action": action,
                "reason": "retested" if action == "reinstate" else change["reason"],
            }
    return Snapshot(
        purpose="curio.execution",
        format=1,
        scope="instance" if instance else "project",
        instance_id=instance,
        issuer=md.digest(issuer),
        generation=1,
        revision=rev,
        previous_digest=md.digest(previous.model_dump()) if previous else None,
        issued_at=now,
        expires_at=now + LIFETIME,
        grants=[grants[k] for k in sorted(grants)],
        decisions=[decisions[k] for k in sorted(decisions)],
    )

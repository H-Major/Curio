"""Only the independent runner can attest these results. No logs or local paths."""

from typing import Literal

from pydantic import Field

from contracts import Contract
from harness_versions import metadata as md
from isolation.platforms.catalog import BUILDS

from .execution import Combo, Snapshot, combo, release_program, verify

SUITE = "hq-1"
CASES = [f"HQ-{i:02d}" for i in range(1, 7)]
Action = Literal["grant", "disable", "reinstate", "submit"]


def expected(release, machine):
    return combo(release_program(release), machine)


class Check(Contract):
    id: str
    state: Literal["passed"]
    duration_ms: int = Field(ge=0, le=3600000)


class Evidence(Contract):
    suite: Literal["hq-1"]
    nonce: md.Digest
    task: str
    combo: Combo
    release: md.Release | None
    downloaded: list[str] = Field(default_factory=list)
    checks: list[Check]
    cleaned: Literal[True]
    created_at: md.Number

    def validate_evidence(self, machine, now):
        if (
            self.created_at > now
            or not self.combo.current
            or self.combo.machine != machine
            or (
                self.downloaded
                and (
                    self.release is not None
                    or len(self.downloaded) != len(set(self.downloaded))
                    or not set(self.downloaded)
                    <= {c.name for c in self.combo.components}
                )
            )
            or (
                self.release is not None
                and (
                    self.release.platform != BUILDS[self.combo.machine].package
                    or self.combo.model_dump() != expected(self.release, machine)
                )
            )
            or [x.id for x in self.checks] != CASES
        ):
            raise ValueError("incomplete evidence")


def signed_report(envelope, key):
    """Read signed history even when it no longer qualifies the installed bytes."""
    if set(envelope) != {"signed", "signature"}:
        raise ValueError("envelope")
    data = envelope["signed"]
    verify(key, data, envelope["signature"])
    return Evidence.model_validate(data)


def evidence(envelope, key, machine, now):
    report = signed_report(envelope, key)
    report.validate_evidence(machine, now)
    return report


def proposal(previous, instance, issuer, action, changes, runner_key, machine, now):
    """Rebuilt independently by both the instance and the signer."""
    now = int(now)
    rev = previous.revision + 1 if previous else 1
    grants = (
        {x.execution_id: x.model_dump(exclude={"valid_until"}) for x in previous.grants}
        if previous
        else {}
    )
    decisions = (
        {x.execution_id: x.model_dump() for x in previous.decisions} if previous else {}
    )
    if not changes or action not in ("disable", "grant", "reinstate"):
        raise ValueError("invalid decision")
    seen = set()
    for change in changes:
        key = change["execution_id"]
        if key in seen:
            raise ValueError("duplicate decision")
        seen.add(key)
        disabled_at = previous.disabled_since(key) if previous else None
        if action == "disable":
            if disabled_at or change["reason"] not in (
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
                or bool(disabled_at) != (action == "reinstate")
                or (disabled_at and report.created_at <= disabled_at)
            ):
                raise ValueError("invalid grant")
            grants[key] = {
                "execution_id": key,
                "combo": identity,
                "evidence_id": md.digest(change["receipt"]["signed"]),
            }
        if action in ("disable", "reinstate"):
            decisions[key] = {
                "execution_id": key,
                "revision": rev,
                "decided_at": now,
                "action": action,
                "reason": "retested" if action == "reinstate" else change["reason"],
            }
    return Snapshot(
        purpose="curio.execution",
        format=2,
        scope="instance" if instance else "project",
        instance_id=instance,
        issuer=md.digest(issuer),
        generation=1,
        revision=rev,
        previous_digest=md.digest(previous.model_dump()) if previous else None,
        issued_at=now,
        grants=[grants[k] for k in sorted(grants)],
        decisions=[decisions[k] for k in sorted(decisions)],
    )

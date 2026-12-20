"""Bind native adapter evidence to the exact same tuple as a live workspace."""

import hashlib
from pathlib import Path

from account_programs import Program, approved
from account_programs.qualification import known_version
from isolation.process import machine


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reviewed(harness: str, entry: Path, *, node=None, acp=None) -> Program:
    fingerprint = digest(entry)
    version = known_version(harness, fingerprint)
    assert version, "Unreviewed test binary"
    candidate = Program(
        harness,
        entry,
        node=node,
        acp=acp,
        fingerprint=fingerprint,
        version=version,
        acp_version="2.14.1" if acp else None,
        artifact_digest=fingerprint,
        runtime_digest=digest(node) if node else None,
        adapter_digest=digest(acp) if acp else None,
    )
    assert approved(candidate, machine()), "Unqualified test combination"
    return candidate

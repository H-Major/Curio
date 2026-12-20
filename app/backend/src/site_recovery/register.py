"""One authoritative, append-only register held apart from data and keys.

Odd entries seal the source. Exactly one of resume or restore can claim the
next (even) slot using exclusive file creation. Only the chosen copy may
lose its startup interlock. A completed choice is never overwritten.
"""

import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from db import canonical_id, uid
from personal_credentials import safe
from personal_credentials.safe import check

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Proof(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    sha256: Digest
    length: int = Field(gt=0, lt=2**63)


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    v: Literal[1] = 1
    sequence: int = Field(gt=0)
    site: Digest
    previous: Digest
    action: Literal["witness", "resume", "restore"]
    proof: Proof

    def digest(self):
        return hashlib.sha256(safe.encode(self.model_dump())).hexdigest()

    @classmethod
    def read(cls, path: Path):
        raw = safe.read(path, limit=4096)
        record = cls.model_validate(safe.decode(raw))
        check(raw == safe.encode(record.model_dump()))
        return record

    def next(self, action: Literal["resume", "restore"], proof: Proof):
        check(self.action == "witness")
        return Record(
            sequence=self.sequence + 1,
            site=self.site,
            previous=self.digest(),
            action=action,
            proof=proof,
        )

    def append(self, ledger: Path):
        safe.write(ledger / f"{self.sequence:016d}.json", self.model_dump(), new=True)
        check(head(ledger) == self)


def anchor(ledger: Path, site: str, *, initialize=False):
    # A new, empty register cannot re-issue a sealed or consumed generation.
    path = ledger / ".authority.json"
    if initialize and not any(safe.directory(ledger).iterdir()):
        safe.write(path, {"v": 1, "site": site, "id": uid()}, new=True)
    raw = safe.read(path, limit=4096)
    data = safe.decode(raw)
    check(data == {"v": 1, "site": site, "id": data["id"]} and canonical_id(data["id"]))
    return hashlib.sha256(raw).hexdigest()


def head(ledger: Path):
    last = None
    records = (
        p for p in safe.directory(ledger).iterdir() if p.name != ".authority.json"
    )
    for n, path in enumerate(sorted(records), 1):
        check(path.name == f"{n:016d}.json")
        item = Record.read(path)
        check(item.sequence == n and (item.action == "witness") == bool(n % 2))
        check(item.previous == (last.digest() if last else anchor(ledger, item.site)))
        if last:
            check(item.site == last.site)
            if item.action == "resume":
                check(item.proof == last.proof)
        last = item
    return last


def current(ledger: Path, generation: int, *, finishing=False):
    last = head(ledger)
    if last is None:
        raise safe.VaultError()
    check(generation > 0 and last.sequence == generation + int(finishing))
    check(last.action == ("restore" if finishing else "witness"))
    return last

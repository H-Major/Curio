"""Per-instance worker identities, separate from the database and its backups."""

import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from contracts import Contract
from harness_versions import metadata as md
from private_files import write_private

from ..host_files import protect_key

ROLES = ("runner", "signer")
DIRECTORY = ".curio-hq"


class Trust(Contract):
    instance: str
    runner: md.Digest
    signer: md.Digest


def read(root: Path, instance: str) -> Trust:
    trust = Trust.model_validate(md.strict_json((root / "public.json").read_bytes()))
    if trust.instance != instance or trust.runner == trust.signer:
        raise ValueError("worker identity")
    return trust


def load(root: Path, instance: str) -> Trust | None:
    if os.path.lexists(root):
        return read(root, instance)
    return None


def create(root: Path, instance: str) -> Trust:
    """Create both identities and the signer journal together, never reset one."""
    if trust := load(root, instance):
        return trust
    keys = {role: Ed25519PrivateKey.generate() for role in ROLES}
    trust = Trust(
        instance=instance,
        runner=public(keys["runner"]),
        signer=public(keys["signer"]),
    )
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".curio-hq-") as tmp:
        staged = Path(tmp) / DIRECTORY
        staged.mkdir(mode=0o700)
        for role in ROLES:
            folder = staged / role
            folder.mkdir(mode=0o700)
            with (folder / "key").open("xb") as out:
                protect_key(out.fileno(), folder / "key")
                out.write(keys[role].private_bytes_raw())
                out.flush()
                os.fsync(out.fileno())
        write_private(staged / "signer/state.json", {"head": None, "pending": None})
        write_private(staged / "public.json", trust.model_dump())
        staged.rename(root)
    return trust


def public(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes_raw().hex()

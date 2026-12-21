"""Create and verify a staged workspace, preserving a service-chosen owner."""

import re
from pathlib import Path

from .models import HARNESSES, Manifest
from .safe import check, decode, directory, protected, read, write
from .vault import Vault

_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_INDEX = ".connection-manifests.json"


class StoredVault(Vault):
    """Offline checks and key rotation include retired IDs, never execution."""

    def _manifest(self, harness_id, *, create=False):
        check(_ID.fullmatch(harness_id))
        directory(self.home)
        root = directory(self.home / "connections", create=create)
        return directory(root / harness_id, create=create) / "connections.json"

    def recorded(self):
        index = self.home / _INDEX
        if index.exists():
            data = decode(read(index))
            check(data["owner_id"] == self.owner_id and isinstance(data["ids"], list))
            result = set(data["ids"])
        else:
            # Old accounts already have an installation inventory. It is
            # evidence of which files may not be silently replaced.
            data = decode(read(self.home / ".provision.json"))
            check(
                data["owner"] == self.owner_id and isinstance(data["installed"], dict)
            )
            # If the new index was present at installation, losing it cannot
            # safely be treated as an old account.
            check(_INDEX not in data["installed"])
            result = {
                name.split("/")[1]
                for name in data["installed"]
                if name.startswith("connections/")
                and name.endswith("/connections.json")
            }
            check(result)
        check(all(_ID.fullmatch(name) for name in result))
        return result - {"fake"}

    def installed(self):
        root = self.home / "connections"
        present = (
            {p.name for p in directory(root).iterdir()} if root.exists() else set()
        )
        check(all(_ID.fullmatch(name) for name in present))
        return sorted(self.recorded() | (present - {"fake"}))


def _remember(vault: StoredVault, ids):
    write(vault.home / _INDEX, {"owner_id": vault.owner_id, "ids": sorted(ids)})


@protected
def add_registered(home: Path, owner_id: str, instance: Path):
    """During exclusive startup, create only never-provisioned, disabled manifests."""
    vault = StoredVault._stage(instance, owner_id, home)
    prior = vault.recorded()
    for h in HARNESSES:
        if h not in prior:
            path = vault._manifest(h, create=True)
            if not path.exists():
                write(
                    path,
                    Manifest(owner_id=owner_id, harness_id=h).model_dump(),
                    new=True,
                )
            vault.list(h)
    current = set(vault.installed())
    if prior != current or not (home / _INDEX).exists():
        _remember(vault, current)


@protected
def verify_connections(home: Path, owner_id: str, instance: Path) -> dict:
    vault = StoredVault._stage(instance, owner_id, home)
    report = {
        "connections": 0,
        "encrypted": 0,
        "host_paused": 0,
        "endpoint_pending": 0,
        "remote_pending": 0,
    }
    for h in vault.installed():
        manifest = vault.list(h)
        for item in manifest.connections:
            report["connections"] += 1
            report["host_paused"] += int(item.purpose == "host")
            report["endpoint_pending"] += int(item.pending_approval)
            report["remote_pending"] += int(h == "opencode" and not item.remote_allowed)
            if item.credential_ref:
                vault._read(h, item)
                report["encrypted"] += 1
    return report


@protected
def initialize_connections(
    home: Path, owner_id: str, instance: Path, *, enabled: set[str] | None = None
) -> dict:
    vault = StoredVault._stage(instance, owner_id, home)
    for h in HARNESSES:
        path = vault._manifest(h, create=True)
        manifest = Manifest(
            owner_id=owner_id, harness_id=h, enabled=h in (enabled or set())
        )
        if path.exists():
            check(vault.list(h) == manifest)
        else:
            write(path, manifest.model_dump(), new=True)
    _remember(vault, HARNESSES)
    if enabled is not None:
        ensure_fake(home, owner_id, instance, enabled="fake" in enabled)
    return verify_connections(home, owner_id, instance)


@protected
def ensure_fake(home: Path, owner_id: str, instance: Path, *, enabled: bool = False):
    """The test-only provider has no credentials and never authorizes real programs."""
    vault = Vault._stage(instance, owner_id, home)
    path = vault._manifest("fake", create=True)
    if not path.exists():
        write(
            path,
            Manifest(
                owner_id=owner_id, harness_id="fake", enabled=enabled
            ).model_dump(),
            new=True,
        )
    check(not vault.list("fake").connections)

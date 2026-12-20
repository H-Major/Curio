"""Create and verify a staged workspace, preserving a service-chosen owner."""

from pathlib import Path

from .models import HARNESSES, Manifest
from .safe import check, protected, write
from .vault import Vault


@protected
def verify_connections(home: Path, owner_id: str, instance: Path) -> dict:
    vault = Vault._stage(instance, owner_id, home)
    report = {
        "connections": 0,
        "encrypted": 0,
        "host_paused": 0,
        "endpoint_pending": 0,
        "remote_pending": 0,
    }
    for h in HARNESSES:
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
    vault = Vault._stage(instance, owner_id, home)
    for h in HARNESSES:
        path = vault._manifest(h, create=True)
        manifest = Manifest(
            owner_id=owner_id, harness_id=h, enabled=h in (enabled or set())
        )
        if path.exists():
            check(vault.list(h) == manifest)
        else:
            write(path, manifest.model_dump(), new=True)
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

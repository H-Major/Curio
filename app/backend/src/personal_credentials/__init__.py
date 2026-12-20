"""Public, owner-bound credentials interface."""

from pathlib import Path

from .models import Connection, Harness, Manifest, Model, Profile
from .safe import VaultError
from .setup import ensure_fake, initialize_connections, verify_connections
from .vault import Vault


def migrate_connections(
    source: Path, home: Path, owner_id: str, instance: Path
) -> dict:
    from .legacy import migrate

    return migrate(source, home, owner_id, instance)


__all__ = [
    "Connection",
    "Harness",
    "Manifest",
    "Model",
    "Profile",
    "Vault",
    "VaultError",
    "ensure_fake",
    "initialize_connections",
    "migrate_connections",
    "verify_connections",
]

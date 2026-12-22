"""Disposable encrypted directory snapshots outside users/, credentials and backups."""

import hashlib
import hmac
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import TypeAdapter

from personal_credentials import Model, safe

from .catalog import INDEX_BYTES, Snapshot

_ROWS = TypeAdapter(list[Model])
_FORMAT = "curio/model-catalog/v1"


class Cache:
    def __init__(self, store, owner, library):
        self.root = store.root / "model-cache"
        self.owner = owner
        self.library = library
        self.key = hmac.digest(
            store.secret, safe.encode([_FORMAT, owner, library]), "sha256"
        )

    def binding(self, h, cid, scope_key):
        from isolation.decisions import POLICY_VERSION

        return safe.encode([_FORMAT, POLICY_VERSION, h, cid, scope_key])

    def folder(self, h, create=False):
        try:
            root = safe.directory(self.root, create=create)
        except FileExistsError:  # distinct owners raced to create the shared parent
            root = safe.directory(self.root)
        home = safe.directory(root / safe.owner(self.owner), create=create)
        return safe.directory(home / h, create=create)

    def read(self, h, cid, scope_key):
        try:
            raw = safe.read(self.folder(h) / cid, limit=INDEX_BYTES + 28)
            data = AESGCM(self.key).decrypt(
                raw[:12], raw[12:], self.binding(h, cid, scope_key)
            )
            values = safe.decode(data)
            rows = _ROWS.validate_json(safe.encode(values["rows"]))
            if rows and all(m.catalog_status != "observed" for m in rows):
                return Snapshot(
                    scope_key, rows, 0, details=values["details"]
                ), hashlib.sha256(data).digest()
        except Exception:  # noqa: BLE001 - a missing, corrupt or out-of-scope cache is a miss
            return None
        return None

    def stage(self, h, cid, snapshot):
        # Explicitly include excluded discovery fields. The vault codec intentionally
        # drops those fields, which would promote an unconfirmed model to listed.
        rows = [
            dict(
                m.model_dump(),
                agent=m.agent,
                catalog_status=m.catalog_status,
                function_tools=m.function_tools,
                unavailable_tools=m.unavailable_tools,
            )
            for m in snapshot.rows
        ]
        data = safe.encode({"rows": rows, "details": snapshot.details})
        safe.check(len(data) <= INDEX_BYTES)
        iv = os.urandom(12)
        content = iv + AESGCM(self.key).encrypt(
            iv, data, self.binding(h, cid, snapshot.scope)
        )
        folder = self.folder(h, create=True)
        fd, name = tempfile.mkstemp(dir=folder)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(fd)
            return Path(name), hashlib.sha256(data).digest()
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise


def discard(root, owner=None, harness=None, cid=None):
    """Revoke persisted metadata, including any owner outside the workspace LRU."""
    tree = root / "model-cache"
    if not tree.exists():
        return
    try:
        safe.directory(tree)
        homes = [tree / safe.owner(owner)] if owner else tree.iterdir()
        for home in homes:
            if not home.exists():
                continue
            safe.directory(home)
            for folder in [home / harness] if harness else list(home.iterdir()):
                if not folder.exists():
                    continue
                safe.directory(folder)
                for path in [folder / cid] if cid else list(folder.iterdir()):
                    if path.exists():
                        safe.regular(path)
                        path.unlink()
                if not cid:
                    folder.rmdir()
            if not harness:
                home.rmdir()
    except (OSError, safe.VaultError, ValueError):
        # Data is still bound to owner, library, execution revision and program.
        return

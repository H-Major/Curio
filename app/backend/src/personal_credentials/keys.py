"""Outside-data keyring, key identity pinning and durable AES-GCM nonce reservations."""

import base64
import os
import secrets
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from platformdirs import user_config_path

from db import ROOT

from .safe import (
    VaultError,
    check,
    check_path,
    decode,
    directory,
    encode,
    read,
    regular,
    sync,
    write,
)

ENV = "CURIOTREE_VAULT_KEY_FILE"


def key_path(instance: Path) -> Path:
    if ENV in os.environ:
        path = Path(os.environ[ENV])
    else:
        slot = sha256(os.fsencode(instance)).hexdigest()[:32]
        path = (
            user_config_path("CurioTree", appauthor=False)
            / "vault"
            / slot
            / "master.json"
        )
    return external(path, instance)


def external(path: Path, instance: Path):
    check_path(path)
    check(
        not path.is_relative_to(instance) and not path.is_relative_to(ROOT.parents[1])
    )
    return path


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def unb64(value: str):
    raw = base64.b64decode(value, validate=True)
    check(b64(raw) == value)
    return raw


def key_id(raw: bytes):
    check(len(raw) == 32)
    return sha256(raw).hexdigest()[:32]


def read_ring(path: Path) -> dict[str, bytes]:
    directory(path.parent)
    ring = decode(read(path, limit=4096))
    check(set(ring) == {"format_version", "keys"} and ring["format_version"] == 1)
    keys = {k: unb64(v) for k, v in ring["keys"].items()}
    check(1 <= len(keys) <= 2 and all(key_id(v) == k for k, v in keys.items()))
    return keys


def save_ring(path: Path, keys: dict[str, bytes], *, new=False):
    write(
        path,
        {"format_version": 1, "keys": {k: b64(v) for k, v in keys.items()}},
        new=new,
    )
    check(read_ring(path) == keys)


def _extend(keys: dict[str, bytes]):
    value = AESGCM.generate_key(bit_length=256)
    kid = key_id(value)
    check(kid not in keys)
    keys[kid] = value
    return kid


def _has_credentials(instance: Path, home: Path) -> bool:
    users = instance / "users"
    check_path(users)
    homes = [home]
    if users.exists():
        homes.extend(directory(users, private=False).iterdir())
    for folder in homes:
        directory(folder, private=False)
        vault = folder / "vault"
        check_path(vault)
        if vault.exists() and any(directory(vault).iterdir()):
            return True
        connections = folder / "connections"
        check_path(connections)
        if connections.exists():
            for sub in directory(connections).iterdir():
                manifest = directory(sub) / "connections.json"
                if manifest.exists() and any(
                    p["credential_ref"] for p in decode(read(manifest))["connections"]
                ):
                    return True
    return False


class Keyring:
    def __init__(
        self,
        instance: Path,
        home: Path,
        *,
        initialize=False,
        offline=False,
        candidate: Path | None = None,
    ):
        self.path = key_path(instance)
        self.root = directory(instance / "credential-system", create=initialize)
        self.marker = self.root / "key.json"
        self.ledger = self.root / "nonce.sqlite3"
        check_path(self.marker)
        if not self.marker.exists():
            check(
                initialize and not _has_credentials(instance, home), "VAULT_KEY_MISSING"
            )
            self._initialize()
        marker = decode(read(self.marker, limit=4096))
        check(
            set(marker) == {"format_version", "key_id", "rotating_to"}
            and marker["format_version"] == 1
        )
        self.keys = read_ring(
            external(candidate, instance) if candidate is not None else self.path
        )
        self.current: str = marker["key_id"]
        self.pending: str | None = marker["rotating_to"]
        check(self.current in self.keys, "VAULT_KEY_MISMATCH")
        if self.pending is not None:
            check(
                offline and self.pending in self.keys and self.pending != self.current,
                "VAULT_ROTATION_INCOMPLETE",
            )
        regular(self.ledger)

    def _initialize(self):
        check_path(self.ledger)
        pending = self.root / "key-init.json"
        check_path(pending)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory(self.path.parent)
        # Resume interrupted initialization only if this instance recorded the
        # same key ID before publishing that ring. Never adopt another site's key.
        if self.path.exists():
            keys = read_ring(self.path)
            check(pending.exists() and len(keys) == 1, "VAULT_KEY_MISMATCH")
            kid = decode(read(pending, limit=4096))["key_id"]
            check(kid in keys, "VAULT_KEY_MISMATCH")
        else:
            check(not self.ledger.exists(), "VAULT_KEY_MISSING")
            keys = {}
            kid = _extend(keys)
            write(pending, {"key_id": kid})
            save_ring(self.path, keys, new=True)
        if not self.ledger.exists():
            fd = os.open(self.ledger, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        with closing(self._db()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS nonce(key_id TEXT NOT NULL, iv BLOB NOT NULL, PRIMARY KEY(key_id,iv)) WITHOUT ROWID"
            )
        sync(self.root)
        self._mark(kid, None, new=True)
        pending.unlink()
        sync(self.root)

    def _mark(self, kid, target, *, new=False):
        write(
            self.marker,
            {"format_version": 1, "key_id": kid, "rotating_to": target},
            new=new,
        )

    def _db(self):
        regular(self.ledger)
        journal = self.ledger.with_name(self.ledger.name + "-journal")
        check_path(journal)
        if journal.exists():
            regular(journal)
        for suffix in ("-wal", "-shm"):
            side = self.ledger.with_name(self.ledger.name + suffix)
            check_path(side)
            check(not side.exists())
        db = sqlite3.connect(self.ledger.as_uri() + "?mode=rw", uri=True)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def _reserve(self, kid):
        # Keep reservations even after a failed write or a retired credential.
        with closing(self._db()) as db, db:
            for _ in range(8):
                nonce = secrets.token_bytes(12)
                if (
                    db.execute(
                        "INSERT OR IGNORE INTO nonce VALUES (?,?)", (kid, nonce)
                    ).rowcount
                    == 1
                ):
                    return nonce
        raise VaultError()

    def seal(self, payload, binding: list):
        kid = self.pending or self.current
        nonce = self._reserve(kid)
        ciphertext = AESGCM(self.keys[kid]).encrypt(
            nonce, encode(payload), encode(binding)
        )
        return {
            "format_version": 1,
            "key_id": kid,
            "nonce": b64(nonce),
            "ciphertext": b64(ciphertext),
        }

    def open(self, path: Path, binding: list):
        blob = decode(read(path))
        check(
            set(blob) == {"format_version", "key_id", "nonce", "ciphertext"}
            and blob["format_version"] == 1
        )
        kid = blob["key_id"]
        if (
            not isinstance(kid, str)
            or kid not in (self.current, self.pending)
            or kid not in self.keys
        ):
            raise VaultError("VAULT_KEY_MISMATCH")
        nonce = unb64(blob["nonce"])
        check(len(nonce) == 12)
        raw = AESGCM(self.keys[kid]).decrypt(
            nonce, unb64(blob["ciphertext"]), encode(binding)
        )
        return kid, decode(raw)

    def start_rotation(self):
        if self.pending is None:
            if len(self.keys) == 1:
                target = _extend(self.keys)
                save_ring(self.path, self.keys)
            else:
                # A second key with no pending marker is ambiguous. The operator
                # must verify and prune unused key material before rotating again.
                raise VaultError("VAULT_RETIRE_REQUIRED")
            self._mark(self.current, target)
            self.pending = target

    def finish_rotation(self):
        if self.pending is None:
            raise VaultError()
        self._mark(self.pending, None)
        self.current = self.pending
        self.pending = None

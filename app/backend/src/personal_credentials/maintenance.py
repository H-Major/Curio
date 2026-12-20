"""Service-account-only, exclusive maintenance for the external keyring."""

import time
from pathlib import Path
from uuid import uuid4

from identity.storage import SystemStore

from .keys import Keyring, external, read_ring, save_ring
from .models import HARNESSES
from .safe import check, directory, protected, regular
from .vault import Vault, changed

ACTIONS = ("init", "verify", "backup", "rotate", "retire", "recover")


def _walk(vaults: list[Vault], ring: Keyring, *, rotate=False):
    counts = 0
    for vault in vaults:
        for h in HARNESSES:
            manifest = vault.list(h)
            for item in manifest.connections:
                if not item.credential_ref:
                    continue
                kid, secret = vault._read(h, item, ring)
                counts += 1
                if rotate and kid != ring.pending:
                    updated = changed(item, credential_ref=uuid4().hex)
                    vault._seal(h, updated, secret, ring=ring)
                    vault._replace(manifest, item, updated)
                    manifest = vault.list(h)
    return counts


def _work(root: Path, vaults: list[Vault], action: str, backup: Path | None):
    if backup is not None:
        external(backup, root)
    ring = Keyring(
        root,
        root,
        initialize=action == "init",
        offline=True,
        candidate=backup if action == "recover" else None,
    )
    count = _walk(vaults, ring)
    if action in ("init", "verify"):
        check(backup is None and ring.pending is None, "VAULT_ROTATION_INCOMPLETE")
        return count
    if backup is None:
        raise ValueError("offline copy required")
    check(backup != ring.path)
    if action == "recover":
        # Verify the candidate against every live reference before installing.
        check(not ring.path.exists())
        ring.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory(ring.path.parent)
        save_ring(ring.path, ring.keys, new=True)
    elif action == "backup":
        save_ring(backup, ring.keys, new=True)
    elif action == "retire":
        check(ring.pending is None and len(ring.keys) == 2)
        check(read_ring(backup) == ring.keys)
        save_ring(ring.path, {ring.current: ring.keys[ring.current]})
    elif action == "rotate":
        directory(backup.parent)
        if ring.pending is None:
            check(not backup.exists())
            ring.start_rotation()
        if not backup.exists():
            save_ring(backup, ring.keys, new=True)
        check(read_ring(backup) == ring.keys)
        # Do not publish a reference until BOTH keys have a verified backup.
        check(_walk(vaults, ring, rotate=True) == count)
        check(_walk(vaults, ring) == count)
        ring.finish_rotation()
        check(_walk(vaults, ring) == count)
    return count


@protected
def maintain(root: Path, action: str, backup: Path | None = None):
    check(action in ACTIONS)
    directory(root, private=False)
    for name in (".identity.lock", ".identity.secret", "system.sqlite3"):
        check(regular(root / name).st_size > 0)
    store = SystemStore(root).open()
    try:
        users = store.db.execute("SELECT id,state FROM users").fetchall()
        if action in ("rotate", "retire"):
            check(all(row["state"] not in ("provisioning", "purging") for row in users))
            homes = root / "users"
            if homes.exists():
                check(
                    {p.name for p in directory(homes, private=False).iterdir()}
                    == {u["id"] for u in users}
                )
        vaults = [
            Vault(root, row["id"])
            for row in users
            if row["state"] not in ("provisioning", "purging")
        ]
        request_id = str(uuid4())

        def audit(result):
            with store.transaction() as db:
                db.execute(
                    """INSERT INTO audit_events(id,created_at,event,result,request_id)
                    VALUES(?,?,?,?,?)""",
                    (str(uuid4()), time.time(), "vault." + action, result, request_id),
                )

        audit("started")
        ok = False
        try:
            count = _work(root, vaults, action, backup)
            ok = True
            return count
        finally:
            audit("ok" if ok else "failed")
    finally:
        store.close()

"""Encrypted site snapshots, kept apart from the independently trusted register."""

import os
import tempfile
from itertools import combinations
from pathlib import Path

from app_paths import app_root
from identity.storage import RECOVERY_HOLD, SOURCE_HOLD
from personal_credentials import safe
from personal_credentials.keys import ENV
from personal_credentials.safe import check
from workspaces import paths

from . import archive
from .register import Proof, Record, anchor, current, head
from .state import frozen, quarantine


def _locations(root: Path, *external: Path):
    """The archive, its private identity, register and vault are separate."""
    locations = [root, *external]
    if ENV in os.environ:
        master = Path(os.environ[ENV])
        safe.check_path(master)
        locations.append(master.parent)
    for folder in locations:
        safe.check_path(folder)
        check(not folder.is_relative_to(app_root()))
        check(not any(os.path.lexists(p / ".identity.lock") for p in folder.parents))
        if folder != root:
            safe.directory(folder)
            check(not os.path.lexists(folder / ".identity.lock"))
    for a, b in combinations(locations, 2):
        check(not a.is_relative_to(b) and not b.is_relative_to(a))


@safe.protected
def witness(instance: Path, ledger: Path) -> int:
    """Seal the stopped source before issuing a transferable recovery right."""
    _locations(instance, ledger)
    with frozen(instance) as (site, seal):
        last = head(ledger)
        hold = instance / SOURCE_HOLD
        proof = Proof.model_validate(archive.pack(instance, seal=seal))
        if last and last.action == "witness":
            check(
                Record.read(hold) == last and last.site == site and last.proof == proof
            )
            return last.sequence
        check(last is None or last.site == site)
        record = Record(
            sequence=last.sequence + 1 if last else 1,
            site=site,
            previous=last.digest()
            if last
            else anchor(ledger, site, initialize=not os.path.lexists(hold)),
            action="witness",
            proof=proof,
        )
        if os.path.lexists(hold):
            check(Record.read(hold) == record)
        else:
            safe.write(hold, record.model_dump(), new=True)
        record.append(ledger)
        return record.sequence


@safe.protected
def resume(instance: Path, ledger: Path, generation: int):
    """Invalidate the archive before the original service can write again."""
    _locations(instance, ledger)
    with frozen(instance) as (site, seal):
        hold = instance / SOURCE_HOLD
        entry = Record.read(hold)
        check(entry.site == site and entry.sequence == generation)
        check(entry.proof.model_dump() == archive.pack(instance, seal=seal))
        release = entry.next("resume", entry.proof)
        last = head(ledger)
        if last == entry:
            release.append(ledger)
        else:
            check(last == release)
        hold.unlink()
        paths.sync(instance)


def _authenticate(source, identity, expected):
    # Check every authenticated byte against the register before parsing tar
    # or opening a database. No plaintext temporary archive.
    total = archive.Summary(limit=expected["length"])
    archive.age.decrypt_io(source, total, [identity])
    check(total.result() == expected)


@safe.protected
def capture(instance: Path, bundle: Path, key: Path):
    _locations(instance, bundle.parent, key.parent)
    for path in (bundle, key):
        safe.check_path(path)
        check(not os.path.lexists(path))
    with frozen(instance) as (site, seal):
        identity = archive.age.x25519.Identity.generate()
        # Publish neither a usable key nor a success result for a partial write.
        with tempfile.NamedTemporaryFile(dir=bundle.parent, delete=False) as target:
            temp = Path(target.name)
            try:
                safe.regular(temp)
                proof = archive.encrypt(instance, target, identity.to_public(), seal)
                target.flush()
                os.fsync(target.fileno())
                target.close()
                with paths.reader(temp) as source:
                    _authenticate(source, identity, proof)
                digest = paths.checksum(temp)
                size = temp.stat().st_size
                os.link(temp, bundle)
            finally:
                target.close()
                temp.unlink(missing_ok=True)
        paths.sync(bundle.parent)
        safe.write(
            key,
            {
                "v": 1,
                "key": str(identity),
                "site": site,
                "snapshot": proof,
                "sha256": digest,
                "length": size,
            },
            new=True,
        )


def _extract(bundle, key, site, proof, stage):
    data = safe.decode(safe.read(key, limit=8192))
    check(set(data) == {"v", "key", "site", "snapshot", "sha256", "length"})
    check(data["v"] == 1 and data["site"] == site and data["snapshot"] == proof)
    check(safe.regular(bundle).st_size == data["length"])
    check(paths.checksum(bundle) == data["sha256"])
    identity = archive.age.x25519.Identity.from_str(data["key"])
    with paths.reader(bundle) as source:
        _authenticate(source, identity, proof)
        source.seek(0)
        archive.decrypt(source, stage, identity, proof["length"])
    check(archive.pack(stage) == proof)


@safe.protected
def restore(
    bundle: Path,
    key: Path,
    ledger: Path,
    generation: int,
    target: Path,
    *,
    verify_only=False,
):
    """Never replace a live directory. Publish only a quarantined copy."""
    _locations(target, bundle.parent, key.parent, ledger)
    safe.directory(target.parent)
    check(not os.path.lexists(target))
    entry = current(ledger, generation)
    site, proof = entry.site, entry.proof.model_dump()
    # Cleanup must reach the deepest backed-up object. Keep normal names
    # for database URIs and the public restore path, even on Windows.
    with tempfile.TemporaryDirectory(
        dir=paths.tree_io(target.parent),
        prefix="" if os.name == "nt" else ".curio-recovery-",
    ) as tmp:
        stage = (
            target.parent / Path(tmp).name / ("i" if os.name == "nt" else "instance")
        )
        stage.mkdir(mode=0o700)
        hold = stage / RECOVERY_HOLD
        safe.write(hold, {"v": 1}, new=True)
        _extract(bundle, key, site, proof, stage)
        with frozen(stage, pending=True) as (observed, _):
            check(observed == site)
        quarantine(stage)
        with frozen(stage, pending=True) as (observed, _):
            check(observed == site)
        check(head(ledger) == entry)
        if verify_only:
            return
        # An exclusively created wrapper prevents replacing even an empty
        # target on POSIX. A crash before the final unlink leaves a locked copy.
        target.mkdir(mode=0o700)
        safe.directory(target)
        # The wrapper is deliberately not a second, claimable data root.
        safe.write(target / RECOVERY_HOLD, {"instance": "instance"}, new=True)
        # Another process may have started initializing this path just
        # after mkdir. Never publish alongside an independent installation.
        check({item.name for item in target.iterdir()} == {RECOVERY_HOLD})
        paths.sync(target.parent)
        published = target / "instance"
        stage.rename(published)
        paths.sync(target)
        with frozen(published, pending=True) as (observed, seal):
            check(observed == entry.site)
            release = entry.next(
                "restore", Proof.model_validate(archive.pack(published, seal=seal))
            )
            release.append(ledger)
            (published / RECOVERY_HOLD).unlink()
            paths.sync(published)


@safe.protected
def finish(target: Path, ledger: Path, generation: int):
    """Retry only an interrupted release of the exact chosen, still-held copy."""
    _locations(target, ledger)
    safe.directory(target)
    published = target / "instance"
    with frozen(published, pending=True) as (site, seal):
        release = current(ledger, generation, finishing=True)
        check(
            release.site == site
            and release.proof.model_dump() == archive.pack(published, seal=seal)
        )
        (published / RECOVERY_HOLD).unlink()
        paths.sync(published)

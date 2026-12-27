"""AC-50. Retire old accounts under the exclusive system lock, before serving."""

import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import owned_library
from db import uid
from identity.common import audit

from . import paths
from .provision import REPORT, SOURCE, Install, checked_json

if TYPE_CHECKING:
    from identity.storage import SystemStore


def _stamp(path: Path):
    """Record the exact directory checked before a possibly interrupted removal."""
    # Absence is allowed. Inaccessible paths and untrusted parent directories
    # must never be treated as already erased.
    try:
        paths.directory(path.parent)
        paths.directory(path)
    except FileNotFoundError:
        return None
    paths.check_tree(path)
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino]


@dataclass(frozen=True)
class Retirement:
    root: Path
    owner: str
    stage: str
    source: str | None
    receipt: str | None

    @property
    def home(self):
        return self.root / "users" / self.owner

    @property
    def retired(self):
        return self.root / ".curio-purge" / self.owner

    @property
    def scratch(self):
        return self.root / ".curio-preparation" / self.owner

    @property
    def positions(self):
        return self.root / "acp-positions" / self.owner

    @property
    def cache(self):
        return self.root / "model-cache" / self.owner

    def inspect(self):
        paths.identity(self.owner)
        paths.validate(self.stage in {"draining", "detached"})
        live, retired = _stamp(self.home), _stamp(self.retired)
        paths.validate(not (live and retired))
        scratch, positions = _stamp(self.scratch), _stamp(self.positions)
        original = self.home if live else self.retired
        stamps = [live or retired, scratch, positions, _stamp(self.cache)]
        if self.stage == "detached":
            paths.validate(not live)
            # A previous release could have detached a home without recording
            # its file id. In that case require a valid library or no residue.
            if self.receipt:
                saved = json.loads(self.receipt)
                for current, prior in zip(stamps, saved, strict=True):
                    paths.validate(current is None or current == prior)
                if retired and os.path.lexists(self.retired / SOURCE):
                    owned_library.verify_owner(
                        self.retired / SOURCE, self.owner, allow_legacy=True
                    )
                return stamps
            paths.validate(not scratch)
            if not retired:
                return stamps
        if live or retired:
            owned_library.verify_owner(original / SOURCE, self.owner, allow_legacy=True)
        if self.source is None:
            paths.validate((live or retired) and not scratch)
        else:
            paths.validate(
                self.source
                in {
                    "provision:snapshot",
                    "provision:stage",
                    "provision:verified",
                    "provision:installed",
                }
            )
            if scratch:
                install = Install(self.root, self.owner, 0)
                if any(self.scratch.iterdir()):
                    install.scratch()
                container = self.scratch / "install"
                if os.path.lexists(container):
                    paths.directory(container)
                    paths.validate(
                        all(child.name == self.owner for child in container.iterdir())
                    )
                dest = container / self.owner
                if os.path.lexists(dest):
                    paths.validate(not (live or retired))
                    paths.validate(
                        self.source in {"provision:stage", "provision:verified"}
                    )
                    paths.directory(dest)
                    if self.source == "provision:verified":
                        install.verify(dest, self.receipt or "")
                    elif os.path.lexists(dest / SOURCE):
                        owned_library.verify_owner(
                            dest / SOURCE, self.owner, allow_legacy=True
                        )
                elif self.source == "provision:verified":
                    paths.validate(live or retired)
            if live or retired:
                paths.validate(
                    self.source in {"provision:verified", "provision:installed"}
                )
                report = checked_json(original / REPORT, self.receipt or "")
                paths.validate(
                    report["owner"] == self.owner and report["kind"] == "provision"
                )
            else:
                paths.validate(self.source != "provision:installed")
                paths.validate(scratch or self.source == "provision:snapshot")
        return stamps

    def detach(self):
        stamps = self.inspect()
        if stamps[0] and not os.path.lexists(self.retired):
            paths.directory(self.retired.parent, create=True)
            self.home.rename(self.retired)
            paths.sync(self.home.parent)
            paths.sync(self.retired.parent)
        return json.dumps(stamps)

    def erase(self):
        self.inspect()
        for folder in (self.positions, self.cache, self.scratch, self.retired):
            paths.remove_tree(folder)
        paths.validate(
            not any(
                _stamp(p)
                for p in (
                    self.home,
                    self.positions,
                    self.cache,
                    self.scratch,
                    self.retired,
                )
            )
        )


def _jobs(db: sqlite3.Connection, root: Path, *, upgrading=False):
    rows = db.execute("""
        SELECT u.id,u.state,j.kind,j.stage,j.source_version,j.manifest_ref
        FROM users u LEFT JOIN maintenance_jobs j ON j.user_id=u.id
        WHERE u.role='user' AND u.is_demo=0 ORDER BY u.id
    """)
    jobs = []
    for owner, state, kind, stage, source, receipt in rows:
        if upgrading and state in {"active", "disabled", "pending_delete"}:
            paths.validate(kind is None)
            stage = "draining"
        elif upgrading and state == "provisioning":
            paths.validate(kind == "provision")
            source, stage = f"provision:{stage}", "draining"
        else:
            paths.validate(state == "purging" and kind == "purge")
        jobs.append(Retirement(root, owner, stage, source, receipt))
    return jobs


def _survivors(db: sqlite3.Connection, root: Path):
    kept = {}
    for owner, state in db.execute(
        "SELECT id,state FROM users WHERE role='admin' OR is_demo=1"
    ):
        folder = root / "users" / paths.identity(owner)
        if state == "provisioning" and not os.path.lexists(folder):
            continue
        home = paths.home(root, owner)
        kept[owner] = owned_library.verify_owner(
            home / SOURCE, owner, allow_legacy=True
        )
    paths.validate(len(kept) == len(set(kept.values())))
    return kept


def preflight(db: sqlite3.Connection, root: Path, *, upgrading=False):
    """Validate the full plan before committing the migration or resuming a job."""
    paths.validate(
        not db.execute("""
        SELECT 1 FROM maintenance_jobs JOIN users ON users.id=user_id
        WHERE kind='purge' AND (role='admin' OR is_demo=1) LIMIT 1
    """).fetchone()
    )
    jobs = _jobs(db, root, upgrading=upgrading)
    kept = _survivors(db, root) if jobs else {}
    for job in jobs:
        job.inspect()
    return kept, jobs


def finish_retirements(store: "SystemStore"):
    """No server, workspace, reader or background discovery is running yet."""
    db, root = store.db, store.root
    kept, jobs = preflight(db, root)
    if not jobs:
        return
    for job in jobs:
        if job.stage == "draining":
            receipt = job.detach()
            with store.transaction() as db:
                changed = db.execute(
                    """
                    UPDATE maintenance_jobs SET stage='detached',manifest_ref=?
                    WHERE user_id=? AND kind='purge' AND stage='draining' AND EXISTS (
                        SELECT 1 FROM users WHERE users.id=user_id AND role='user'
                        AND is_demo=0 AND state='purging'
                    )""",
                    (receipt, job.owner),
                )
                paths.validate(changed.rowcount == 1)
            job = Retirement(root, job.owner, "detached", job.source, receipt)
        job.erase()
        with store.transaction() as db:
            changed = db.execute(
                """
                DELETE FROM users WHERE id=? AND role='user' AND is_demo=0
                AND state='purging' AND EXISTS (
                    SELECT 1 FROM maintenance_jobs
                    WHERE user_id=users.id AND kind='purge' AND stage='detached'
                )""",
                (job.owner,),
            )
            paths.validate(changed.rowcount == 1)
            now = time.time()
            db.execute("INSERT INTO deleted_users VALUES(?,?)", (job.owner, now))
            audit(
                db, {"curio.request_id": uid()}, now, "purge.erased", target=job.owner
            )
    paths.validate(not _jobs(db, root) and kept == _survivors(db, root))

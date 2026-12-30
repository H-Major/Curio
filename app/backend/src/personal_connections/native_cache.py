"""Rebuildable SQLite cache for the administrator's Harness settings."""

import os
import sqlite3
from contextlib import closing, contextmanager, suppress

from identity.storage import StorageError
from personal_credentials import safe

_CACHE_ERRORS = (OSError, StorageError, safe.VaultError, sqlite3.Error)


class NativeCache:
    def __init__(self, root):
        self.path = root / "native-listings.sqlite3"
        self._saved = {}

    @contextmanager
    def connect(self, *, create=False):
        safe.check_path(self.path)
        if create and not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        safe.regular(self.path)
        mode = "rw" if create else "ro"
        uri = self.path.as_uri() + f"?mode={mode}"
        with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db, db:
            yield db

    def read(self, harness, owner, library, revision):
        with suppress(*_CACHE_ERRORS), self.connect() as db:
            row = db.execute(
                """SELECT listing FROM native_listings
                   WHERE harness=? AND owner=? AND library=? AND revision=?""",
                (harness, owner, library, revision),
            ).fetchone()
            if row:
                return row[0]
        return None

    def save(self, harness, owner, library, revision, listing):
        with suppress(*_CACHE_ERRORS), self.connect(create=True) as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS native_listings (
                       harness TEXT PRIMARY KEY,
                       owner TEXT NOT NULL,
                       library TEXT NOT NULL,
                       revision INTEGER NOT NULL,
                       listing TEXT NOT NULL
                   )"""
            )
            db.execute(
                """INSERT INTO native_listings VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(harness) DO UPDATE SET
                       owner=excluded.owner, library=excluded.library,
                       revision=excluded.revision, listing=excluded.listing
                   WHERE (owner, library, revision, listing) IS NOT
                         (excluded.owner, excluded.library, excluded.revision, excluded.listing)""",
                (harness, owner, library, revision, listing),
            )

    def preview(self, harness, owner, library, binding):
        with suppress(*_CACHE_ERRORS), self.connect() as db:
            row = db.execute(
                """SELECT preview FROM harness_previews
                   WHERE harness=? AND owner=? AND library=? AND binding=?""",
                (harness, owner, library, binding),
            ).fetchone()
            if row:
                return row[0]
        return None

    def save_preview(self, harness, owner, library, binding, preview):
        values = (harness, owner, library, binding, preview)
        if self._saved.get(harness) == values:
            return
        with suppress(*_CACHE_ERRORS):
            with self.connect(create=True) as db:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS harness_previews (
                           harness TEXT PRIMARY KEY,
                           owner TEXT NOT NULL,
                           library TEXT NOT NULL,
                           binding TEXT NOT NULL,
                           preview TEXT NOT NULL
                       )"""
                )
                db.execute(
                    """INSERT INTO harness_previews VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(harness) DO UPDATE SET
                           owner=excluded.owner, library=excluded.library,
                           binding=excluded.binding, preview=excluded.preview
                       WHERE (owner, library, binding, preview) IS NOT
                             (excluded.owner, excluded.library, excluded.binding, excluded.preview)""",
                    values,
                )
            self._saved[harness] = values

    def discard(self, harness=None):
        if harness is None:
            self._saved.clear()
        else:
            self._saved.pop(harness, None)
        with suppress(*_CACHE_ERRORS):
            if not self.path.exists():
                return
            with self.connect(create=True) as db:
                for table in ("native_listings", "harness_previews"):
                    if not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,),
                    ).fetchone():
                        continue
                    if harness is None:
                        db.execute(f"DELETE FROM {table}")
                    else:
                        db.execute(f"DELETE FROM {table} WHERE harness=?", (harness,))

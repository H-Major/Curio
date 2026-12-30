"""Exclusive access to the site DB, including offline maintenance.

One process and one short synchronous transaction at a time. Callers acquire
gate before entering a write path and never await inside transaction().
"""

import asyncio
import hmac
import os
import secrets
import sqlite3
import stat
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from db import MIGRATION_LOCK, ROOT, guard, setup
from private_files import is_link

_RECOVERY = "身份实例不完整或损坏，请停服并核对一致的离线副本。"
_PERMISSIONS = "身份目录和文件须由服务账号独占，请检查所有权和访问权限。"
# Frozen on-disk seal prefixes for existing identity stores.
_FIRST = b"CurioTree:s0001:"
_PROGRAMS = b"CurioTree:s0002:"
_CURRENT = b"CurioTree:s0008:"
_SEALS = {
    "s0001": _FIRST,
    "s0002": _PROGRAMS,
    "s0003": b"CurioTree:s0003:",
    "s0004": b"CurioTree:s0004:",
    "s0005": b"CurioTree:s0005:",
    "s0006": b"CurioTree:s0006:",
    "s0007": b"CurioTree:s0007:",
    "s0008": _CURRENT,
}
_LEN = len(_CURRENT) + 32
_COMMITTED = b"!"
RECOVERY_HOLD = ".curio-recovery-pending"
SOURCE_HOLD = ".curio-source-frozen"


class StorageError(RuntimeError):
    """Safe to surface during startup. Never include file names or DB details."""


def require_owned(path: Path) -> None:
    if is_link(path):
        raise StorageError(_PERMISSIONS)
    if sys.platform != "win32":
        if path.lstat().st_uid != os.geteuid():
            raise StorageError(_PERMISSIONS)
        return
    # pywin32 is a Windows-only dependency. Reject null DACLs, callback or
    # object-specific grants, and access by other local or network accounts.
    security = import_module("win32security")
    try:
        info = security.GetNamedSecurityInfo(
            str(path),
            security.SE_FILE_OBJECT,
            security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION,
        )
    except security.error as exc:
        # Like lstat(), surface a missing file or parent as an absent path.
        if exc.winerror in (2, 3):
            raise FileNotFoundError(path) from None
        raise StorageError(_PERMISSIONS) from exc
    if windows_readers(info):
        raise StorageError(_PERMISSIONS)


def windows_readers(info) -> list:
    """Verify owner and ACE types. Return all grants outside the private ACL."""
    security = import_module("win32security")
    api = import_module("win32api")
    token = security.OpenProcessToken(
        api.GetCurrentProcess(), import_module("win32con").TOKEN_QUERY
    )
    try:
        current = security.GetTokenInformation(token, security.TokenUser)[0]
    finally:
        token.Close()
    acl = info.GetSecurityDescriptorDacl()
    if info.GetSecurityDescriptorOwner() != current or acl is None:
        raise StorageError(_PERMISSIONS)
    # Python 3.12.4+ uses OWNER RIGHTS for directories created with 0700.
    # It represents the owner checked above, never an arbitrary third party.
    allowed = (
        current,
        security.ConvertStringSidToSid("S-1-3-4"),
        security.CreateWellKnownSid(security.WinLocalSystemSid),
        security.CreateWellKnownSid(security.WinBuiltinAdministratorsSid),
    )
    other = []
    for i in range(acl.GetAceCount()):
        ace = acl.GetAce(i)
        if ace[0][0] == security.ACCESS_DENIED_ACE_TYPE:
            continue
        if ace[0][0] != security.ACCESS_ALLOWED_ACE_TYPE:
            raise StorageError(_PERMISSIONS)
        if ace[2] not in allowed:
            other.append(ace)
    return other


def _file(path: Path, *, private: bool = True) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise StorageError(_PERMISSIONS)
    require_owned(path)
    if os.name != "nt" and info.st_mode & (0o077 if private else 0o022):
        raise StorageError(_PERMISSIONS)
    return True


def _acquire(path: Path) -> int:
    exists = _file(path)
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if not exists:
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not _file(path) or not os.path.samestat(os.fstat(fd), path.lstat()):
            raise StorageError(_PERMISSIONS)
        return fd
    except OSError:
        os.close(fd)
        raise StorageError("已有服务或维护进程占用身份目录。") from None
    except BaseException:
        os.close(fd)
        raise


def _sync_directory(root: Path):
    if os.name != "nt":
        fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _read_marker(fd: int) -> bytes:
    # One seal per version, intervening commit bytes and at most one claim.
    limit = len(_SEALS) * (_LEN + 1) - 1 + 32
    marker = b""
    while chunk := os.read(fd, limit + 1 - len(marker)):
        marker += chunk
        if len(marker) > limit:
            raise StorageError(_RECOVERY)
    return marker


def _append_marker(fd: int, data: bytes):
    os.lseek(fd, 0, os.SEEK_END)
    if os.write(fd, data) != len(data):
        raise StorageError(_RECOVERY)
    os.fsync(fd)


def _check_schema(db: sqlite3.Connection, secret: bytes) -> bytes:
    version = db.execute(
        "SELECT group_concat(version_num) FROM alembic_version"
    ).fetchone()[0]
    if (
        db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
        or version not in _SEALS
        or not db.execute("SELECT 1 FROM system_policy WHERE id=1").fetchone()
    ):
        raise StorageError(_RECOVERY)
    instance = db.execute("SELECT secret_digest FROM instance WHERE id=1").fetchone()
    if not instance or not hmac.compare_digest(instance[0], sha256(secret).digest()):
        raise StorageError(_RECOVERY)
    # Bind the external marker to this particular DB and the installed schema,
    # including indices and triggers. Missing constraints are not a fresh DB.
    digest = sha256(instance[0])
    for row in db.execute(
        "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type,name"
    ):
        digest.update(row[0].encode() + b"\x00")
    return _SEALS[version] + digest.digest()


def _config(path: Path):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option(
        "script_location", str(ROOT / "system_migrations").replace("%", "%%")
    )
    cfg.attributes["system_path"] = path
    return cfg


def sync_harnesses(db: sqlite3.Connection, registered: tuple[str, ...]):
    """Seed only missing programs. A removed program loses its activation."""
    added = db.executemany(
        "INSERT INTO harness_policy(harness_id) VALUES(?) ON CONFLICT DO NOTHING",
        [(h,) for h in registered],
    ).rowcount
    # The test-only provider is never activated by the production catalog.
    inactive = [
        (h,)
        for (h,) in db.execute("SELECT harness_id FROM harness_policy WHERE enabled")
        if h not in registered and h != "fake"
    ]
    db.executemany(
        "UPDATE harness_policy SET enabled=0,revision=revision+1 WHERE harness_id=?",
        inactive,
    )
    db.execute(
        "INSERT OR IGNORE INTO harness_auto(harness_id) SELECT harness_id FROM harness_policy"
    )
    db.executemany(
        "UPDATE harness_auto SET stopped=1,notice=0 WHERE harness_id=?", inactive
    )
    if added or inactive:
        db.execute("UPDATE system_policy SET revision=revision+1 WHERE id=1")


class SystemStore:
    db: sqlite3.Connection
    secret: bytes

    def __init__(self, root: Path):
        self.root = root.absolute()
        self.path = self.root / "system.sqlite3"
        self.secret_path = self.root / ".identity.secret"
        self.staging = self.root / ".curio-identity-init"
        self.gate = asyncio.Lock()
        self._lock: int | None = None
        self._claimed = False

    def open(self):
        return self._open(sealed=False, pending=False)

    @contextmanager
    def snapshot(self, *, pending=False):
        """Offline inspection must not initialize, repair or migrate a source."""
        with closing(self._open(sealed=True, pending=pending)) as store:
            if not self._claimed:
                raise StorageError(_RECOVERY)
            yield store

    @contextmanager
    def maintenance(self):
        """Audit offline operations without upgrading or reseeding the instance."""
        with closing(self._open(sealed=True, pending=False)) as store:
            if os.path.lexists(self.root / SOURCE_HOLD):
                raise StorageError(_RECOVERY)
            yield store

    def upgrade_restored_copy(self):
        """Upgrade only a validated, unpublished recovery clone under its hold."""
        if not _file(self.root / RECOVERY_HOLD) or not _file(self.path):
            raise StorageError(_RECOVERY)
        self._open(sealed=False, pending=True)
        self.close()

    def _open(self, *, sealed: bool, pending: bool):
        if self._lock is not None:
            raise StorageError("身份目录已经打开。")
        try:
            guard()
            if os.name == "nt":
                from windows_files import local

                if not local(self.root):
                    raise StorageError(_PERMISSIONS)
            if ".." in self.root.parts or any(
                is_link(p) for p in (self.root, *self.root.parents)
            ):
                raise StorageError(_PERMISSIONS)
            if os.path.lexists(self.root / RECOVERY_HOLD) != pending:
                raise StorageError(_RECOVERY)
            if sealed:
                if not _file(self.root / ".identity.lock") or os.path.lexists(
                    self.staging
                ):
                    raise StorageError(_RECOVERY)
            else:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            require_owned(self.root)
            if os.name != "nt" and self.root.stat().st_mode & 0o777 != 0o700:
                raise StorageError(
                    "数据根目录权限须为 0700。请停服并核对服务账号、目录和离线副本后收紧权限。"
                )
            self._lock = _acquire(self.root / ".identity.lock")
            # A pending restore may have been renamed into place between
            # preflight and acquiring this particular directory's lock.
            if os.path.lexists(self.root / RECOVERY_HOLD) != pending:
                raise StorageError(_RECOVERY)
            if not sealed and os.path.lexists(self.root / SOURCE_HOLD):
                raise StorageError(
                    "实例已登记停服状态，请先按离线恢复流程核对最新记录和复服选择。"
                )
            marker = _read_marker(self._lock)
            if sealed:
                if not marker:
                    raise StorageError(_RECOVERY)
                self._connect(marker, sealed=True)
                self.seal = marker
                return self
            if not marker:
                self._initialize()
            if os.path.lexists(self.staging):
                marker = self._publish_initial(marker)
            self._connect(marker)
            from harness_plugins.registry import BUILTINS
            from workspaces.retirement import finish_retirements

            finish_retirements(self)
            if pending:
                # Restore must keep the captured program list until normal startup.
                return self

            with self.transaction() as db:
                sync_harnesses(db, BUILTINS.ids)
            return self
        except BaseException as exc:
            self.close()
            if isinstance(exc, StorageError) or not isinstance(exc, Exception):
                raise
            raise StorageError(_RECOVERY) from None

    def _initialize(self):
        from alembic import command

        assert self._lock is not None
        for name in (
            "system.sqlite3",
            "system.sqlite3-wal",
            "system.sqlite3-shm",
            "system.sqlite3-journal",
            ".identity.secret",
            "users",
            ".curio-preparation",
            ".curio-purge",
            "credential-system",
        ):
            if os.path.lexists(self.root / name):
                raise StorageError(_RECOVERY)
        if os.path.lexists(self.root / "learning.sqlite3"):
            raise StorageError("此目录是单用户库。请保留原数据，另选空目录初始化账号。")
        if any(
            os.path.lexists(self.root / p)
            for p in (
                "learning.sqlite3-wal",
                "learning.sqlite3-shm",
                "learning.rollback",
                "learning.sqlite3.pre-migration",
                ".restore-journal.json",
                "attachments",
                "backups",
            )
        ):
            raise StorageError(_RECOVERY)
        if os.path.lexists(self.staging):
            return
        with tempfile.TemporaryDirectory(
            dir=self.root, prefix=".curio-identity-"
        ) as tmp:
            pending = Path(tmp) / "new"
            pending.mkdir(mode=0o700)
            staged = pending / self.path.name
            staged.touch(mode=0o600)
            secret = secrets.token_bytes(32)
            cfg = _config(staged)
            cfg.attributes.update(
                secret_digest=sha256(secret).digest(),
                legacy=False,
                sandbox_preferences=("auto", "domestic_first"),  # s0001 only
            )
            with MIGRATION_LOCK:
                command.upgrade(cfg, "head")
            secret_file = pending / self.secret_path.name
            secret_file.touch(mode=0o600)
            with secret_file.open("wb") as out:
                out.write(secret)
                out.flush()
                os.fsync(out)
            _sync_directory(pending)
            pending.rename(self.staging)
            _sync_directory(self.root)

    def _publish_initial(self, marker: bytes) -> bytes:
        """Resume a crash between publication of the two initial files.

        Only an empty, unclaimed DB is eligible. Never replace existing files,
        and never use a staged copy to repair an established site.
        """
        assert self._lock is not None
        require_owned(self.staging)
        if os.name != "nt" and self.staging.stat().st_mode & 0o077:
            raise StorageError(_PERMISSIONS)
        targets = (self.secret_path, self.path)
        if any(p.name not in {t.name for t in targets} for p in self.staging.iterdir()):
            raise StorageError(_RECOVERY)
        sources = []
        for target in targets:
            staged = self.staging / target.name
            if _file(target) == _file(staged):
                raise StorageError(_RECOVERY)
            sources.append(staged if staged.exists() else target)
        key, path = sources
        if key.stat().st_size != 32 or os.path.lexists(self.root / "users"):
            raise StorageError(_RECOVERY)
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            expected = _check_schema(db, key.read_bytes())
            if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise StorageError(_RECOVERY)
        if marker:
            if not hmac.compare_digest(marker, expected):
                raise StorageError(_RECOVERY)
        else:
            _append_marker(self._lock, expected)
        for source, target in zip(sources, targets, strict=True):
            if source != target:
                source.rename(target)
        _sync_directory(self.root)
        self.staging.rmdir()
        _sync_directory(self.root)
        return expected

    def _connect(self, marker: bytes, *, sealed=False):
        if (
            not _file(self.path)
            or not _file(self.secret_path)
            or self.secret_path.stat().st_size != 32
        ):
            raise StorageError(_RECOVERY)
        for suffix in ("-journal", "-wal", "-shm"):
            _file(self.path.with_name(self.path.name + suffix))
        self.secret = self.secret_path.read_bytes()
        self.db = sqlite3.connect(
            self.path.as_uri() + "?mode=rw",
            uri=True,
            check_same_thread=False,
            isolation_level=None,
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA trusted_schema=OFF")
        self.db.execute("PRAGMA recursive_triggers=ON")
        self.db.execute("PRAGMA secure_delete=ON")
        if sealed:
            self.db.execute("PRAGMA foreign_keys=ON")
            if self.db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                raise StorageError(_RECOVERY)
        else:
            setup(self.db)
        expected = _check_schema(self.db, self.secret)
        self._verify_marker(marker, expected, sealed=sealed)

    def _verify_marker(self, marker: bytes, expected: bytes, *, sealed: bool):
        """Validate the installed schema and every preceding seal as a single chain.

        A newly created DB starts with a direct seal. Each migration binds its
        schema to all prior bytes, with one optional admin claim in the chain.
        A seal without its commit byte may be resumed only on normal startup.
        """
        assert self._lock is not None
        chain = list(_SEALS.items())
        start = next(
            (i for i, (_, p) in enumerate(chain) if marker.startswith(p)), None
        )
        if start is None:
            raise StorageError(_RECOVERY)
        offset = 0
        claimed = b""
        for i in range(start, len(chain)):
            _, prefix = chain[i]
            record = marker[offset : offset + _LEN]
            if len(record) != _LEN or not record.startswith(prefix):
                raise StorageError(_RECOVERY)
            installed = expected.startswith(prefix)
            if installed:
                seal = (
                    expected
                    if not offset
                    else prefix + sha256(marker[:offset] + expected).digest()
                )
                if not hmac.compare_digest(record, seal):
                    raise StorageError(_RECOVERY)
            offset += _LEN
            if i > start:
                if offset == len(marker) and installed and not sealed:
                    if claimed:
                        self._check_claim(claimed)
                    _append_marker(self._lock, _COMMITTED)
                    marker += _COMMITTED
                if marker[offset : offset + 1] != _COMMITTED:
                    raise StorageError(_RECOVERY)
                offset += 1
            tail = marker[offset:]
            if tail and not tail.startswith(tuple(_SEALS.values())):
                if claimed or len(tail) < 32:
                    raise StorageError(_RECOVERY)
                claimed = tail[:32]
                self._check_claim(claimed)
                offset += 32
                tail = marker[offset:]
            if not installed:
                continue
            if sealed or prefix == _CURRENT:
                if tail:
                    raise StorageError(_RECOVERY)
                self._check_claim(claimed, sealed=sealed)
                return
            version, following = chain[i + 1]
            if tail and (len(tail) != _LEN or not tail.startswith(following)):
                raise StorageError(_RECOVERY)
            self._advance(version, marker[:offset], tail)
            os.lseek(self._lock, 0, os.SEEK_SET)
            updated = _read_marker(self._lock)
            current = _check_schema(self.db, self.secret)
            if not current.startswith(following):
                raise StorageError(_RECOVERY)
            return self._verify_marker(updated, current, sealed=False)
        raise StorageError(_RECOVERY)

    def _advance(self, version: str, prior: bytes, pending: bytes):
        from alembic import command

        if version == "s0007":
            from workspaces.retirement import preflight

            # Check even the retained homes before revoking old grants. Keep
            # all filesystem work outside the short system DB transaction.
            preflight(self.db, self.root, upgrading=True)

        def seal(db):
            schema = _check_schema(db, self.secret)
            prefix = _SEALS[version]
            if not schema.startswith(prefix):
                raise StorageError(_RECOVERY)
            change = prefix + sha256(prior + schema).digest()
            if pending:
                if not hmac.compare_digest(change, pending):
                    raise StorageError(_RECOVERY)
            else:
                assert self._lock is not None
                _append_marker(self._lock, change)

        cfg = _config(self.path)
        cfg.attributes["seal"] = seal
        with MIGRATION_LOCK:
            command.upgrade(cfg, version)

    def _check_claim(self, claimed: bytes = b"", *, sealed=False):
        assert self._lock is not None
        result = self.db.execute("SELECT id FROM users WHERE role='admin'").fetchone()
        if not result:
            if (
                claimed
                or os.path.lexists(self.root / "users")
                or self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            ):
                raise StorageError(_RECOVERY)
            return
        if sealed and not claimed:
            raise StorageError(_RECOVERY)
        identity = sha256(result[0].encode()).digest()
        if claimed:
            if not hmac.compare_digest(claimed, identity):
                raise StorageError(_RECOVERY)
        else:
            # Also covers a crash after the initial administrator transaction.
            _append_marker(self._lock, identity)
        self._claimed = True

    def close(self):
        try:
            if hasattr(self, "db"):
                self.db.close()
        finally:
            self.secret = b""
            self._claimed = False
            if self._lock is not None:
                os.close(self._lock)
                self._lock = None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        if not self._claimed:
            self._check_claim()

    def prune(self, now: float):
        """Call under gate. Preserve unexpired spent refreshes."""
        with self.transaction() as db:
            db.execute(
                """UPDATE hq_previews SET payload='{}' WHERE expires_at<=? AND payload!='{}'
                AND NOT EXISTS(SELECT 1 FROM hq_publications p WHERE p.preview_id=hq_previews.id
                AND p.state IN ('pending','signing','committed','reconciling'))""",
                (now,),
            )
            db.execute("DELETE FROM spent_refresh WHERE expires_at<=?", (now,))
            db.execute("DELETE FROM web_sessions WHERE absolute_expires_at<=?", (now,))
            db.execute(
                "DELETE FROM audit_events WHERE created_at<=?", (now - 90 * 86400,)
            )

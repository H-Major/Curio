"""One set of limits per server. Reservations last through the final ASGI send."""

from __future__ import annotations

import asyncio
import json
import shutil
import threading
import weakref
from collections import Counter
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from starlette.datastructures import Headers
from starlette.types import Scope

from db import Fault, canonical_id, require
from identity.security import RateLimit

from . import paths

if TYPE_CHECKING:
    from pathlib import Path

    from db import Settings
    from identity.core import Identity

    from .registry import Workspace

Kind = Literal["upload", "archive", "ocr"]
JSON_LIMIT = 2 * 1024**2
# Leave room for small SQLite row/index changes in addition to the body.
SQL_MARGIN = 128 * 1024


@dataclass(frozen=True)
class Upload:
    owner: str
    draft: str
    upload: str
    size: int
    created_at: str


current_upload: ContextVar[Upload | None] = ContextVar("upload", default=None)
export_budget: ContextVar[Callable[[int], None] | None] = ContextVar(
    "export_budget", default=None
)


@dataclass
class Usage:
    total: int = 0
    db: int = 0
    objects: int = 0
    count: int = 0


def usage(home: Path, prepaid: frozenset[Path] = frozenset()) -> Usage:
    """Charge logical file sizes including partial files, quarantine and backups."""
    # A concurrently completed upload or GC may remove a directory entry
    # between enumeration and stat. Retry the whole scan instead of undercounting.
    home = paths.tree_io(home)
    if prepaid:
        prepaid = frozenset(paths.tree_io(item) for item in prepaid)
    for attempt in range(3):
        try:
            result = Usage()
            for item in paths.contents(home):
                if item in prepaid:
                    continue
                size = item.stat().st_size
                result.total += size
                if item.parent == home and item.name in (
                    "learning.sqlite3",
                    "learning.sqlite3-wal",
                ):
                    result.db += size
                elif item.parent == home / "attachments" / "objects":
                    result.objects += size
                    result.count += 1
            return result
        except FileNotFoundError:
            if attempt == 2:
                raise Fault("SERVICE_UNAVAILABLE", 503) from None
    raise AssertionError


@dataclass
class Ledger:
    """Kept only by overlapping requests and their still-running tasks."""

    measured: Usage | None = None
    baseline: int = 0
    completed: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def measure(self, workspace: Workspace) -> Usage:
        # Concurrent requests from the same owner share a fresh measurement.
        # Different users never wait for that owner's directory traversal.
        previous = self.measured
        async with self.lock:
            if self.measured is previous:
                completed = self.completed
                prepaid = workspace.store.active_temporaries()
                self.measured = await asyncio.to_thread(
                    usage, workspace.cfg.data, prepaid
                )
                # A reservation released mid-scan may have become a durable
                # file after its directory was counted. Keep it until a rescan.
                self.baseline = self.measured.total + self.completed - completed
            assert self.measured is not None
            return self.measured

    def release(self, amount: int):
        self.completed += amount
        self.baseline += amount


class OutputBudget:
    """A ticket holds this reservation until terminal persistence or revocation."""

    def __init__(self, capacity: Capacity, ledger: Ledger, home: Path, owner: str):
        self.capacity, self.ledger = capacity, ledger
        self.home, self.owner = home, owner
        self.size = self.amount = 0
        self.closed = False

        self.file_bytes = 0

    def reserve_file(self, size: int):
        self.capacity._reserve(self.home, self.owner, size, self.ledger)
        self.file_bytes += size

    def consume(self, text: str, *, replace: bool = False):
        require(not self.closed, "PERMISSION_DENIED", 403)
        size = (0 if replace else self.size) + len(text.encode("utf-8"))
        # Final raw and normalized answers, run fragment and SQLite WAL.
        # Charge a high-water mark so replacement cannot release dirty pages.
        needed = (6 * size + SQL_MARGIN - 1) // SQL_MARGIN * SQL_MARGIN
        if needed > self.amount:
            self.capacity._reserve(
                self.home, self.owner, needed - self.amount, self.ledger
            )
            self.amount = needed
        self.size = size

    def close(self):
        if not self.closed:
            self.closed = True
            if self.amount or self.file_bytes:
                self.capacity._release(
                    self.owner, self.amount + self.file_bytes, self.ledger
                )


def restore_cost(home: Path, owner: str, identifier: str) -> int:
    """Verify both owner declarations before checking free space or blocking jobs."""
    from owned_library import verify_owner

    require(canonical_id(identifier), "NOT_FOUND", 404)
    try:
        folder = paths.directory(home / "backups") / identifier
        paths.directory(folder, private=False)
        with paths.reader(folder / "manifest.json") as file:
            manifest = json.load(file)
        require(
            isinstance(manifest, dict) and manifest.get("owner_id") == owner,
            "NOT_FOUND",
            404,
        )
        database = folder / "learning.sqlite3"
        verify_owner(database, owner)
    except (OSError, RuntimeError, ValueError, Fault):
        raise Fault("NOT_FOUND", 404) from None
    # Candidate plus a rollback journal for its SQLite cleanup transaction.
    return usage(folder).total + database.stat().st_size


def _declared(d, draft, upload):
    row = d.one(
        """select u.size_bytes,u.state,u.created_at from draft_uploads u
        join drafts q on q.id=u.draft_id join branches b on b.id=q.branch_id
        join trees t on t.id=b.tree_id join projects p on p.id=t.project_id
        where u.id=? and q.id=?""",
        upload,
        draft,
    )
    require(row["state"] == "reserved", "UPLOAD_CONFLICT")
    return Upload(d.owner_id, draft, upload, row["size_bytes"], row["created_at"])


def _length(scope: Scope) -> int | None:
    values = Headers(scope=scope).getlist("content-length")
    if not values:
        return None
    require(
        len(values) == 1
        and len(values[0]) <= 20
        and values[0].isascii()
        and values[0].isdecimal(),
        "VALIDATION_ERROR",
        422,
    )
    return int(values[0])


class Capacity:
    def __init__(self, auth: Identity):
        self.cfg = auth.cfg
        self.active: dict[Kind, Counter[str]] = {
            "upload": Counter(),
            "archive": Counter(),
            "ocr": Counter(),
        }
        self.reserved: Counter[str] = Counter()
        self._transfers: set[tuple[str, str]] = set()
        self._ledgers: weakref.WeakValueDictionary[str, Ledger] = (
            weakref.WeakValueDictionary()
        )
        self._accounting = threading.Lock()  # export runs in a worker thread

    @contextmanager
    def slot(self, owner: str, kind: Kind, transfer: Upload | None = None):
        """Counters belong to the event loop. Never queue unbounded work."""
        counts = self.active[kind]
        if counts[owner] >= getattr(
            self.cfg, kind + "_per_user"
        ) or counts.total() >= getattr(self.cfg, kind + "_total"):
            raise RateLimit()
        if transfer is not None:
            require((owner, transfer.upload) not in self._transfers, "UPLOAD_CONFLICT")
            self._transfers.add((owner, transfer.upload))
        counts[owner] += 1
        try:
            yield
        finally:
            if transfer is not None:
                self._transfers.remove((owner, transfer.upload))
            counts[owner] -= 1
            if not counts[owner]:
                del counts[owner]

    @asynccontextmanager
    async def message(self, workspace: Workspace):
        """Background delivery may run without any overlapping device request."""
        owner = workspace.owner
        ledger = self._ledgers.setdefault(owner, Ledger())
        await ledger.measure(workspace)
        amount = JSON_LIMIT + SQL_MARGIN
        self._reserve(workspace.cfg.data, owner, amount, ledger)
        try:
            yield
        finally:
            self._release(owner, amount, ledger)

    def output(self, cfg: Settings) -> OutputBudget:
        owner = cfg.owner_id
        if owner is None or cfg.data.name != owner:
            raise Fault("WORKSPACE_UNAVAILABLE", 503)
        ledger = self._ledgers.get(owner)
        if ledger is None or ledger.measured is None:
            raise Fault("STORAGE_LIMIT", 507)
        return OutputBudget(self, ledger, cfg.data, owner)

    def _reserve(
        self, home: Path, owner: str, amount: int, ledger: Ledger | None = None
    ):
        with self._accounting:
            if ledger is not None:
                require(
                    ledger.baseline + self.reserved[owner] + amount
                    <= self.cfg.user_storage_bytes,
                    "STORAGE_LIMIT",
                    507,
                )
            require(
                shutil.disk_usage(home).free - self.reserved.total() - amount
                >= self.cfg.disk_reserve_bytes,
                "STORAGE_LIMIT",
                507,
            )
            self.reserved[owner] += amount

    def _release(self, owner: str, amount: int, ledger: Ledger | None):
        with self._accounting:
            self.reserved[owner] -= amount
            if not self.reserved[owner]:
                del self.reserved[owner]
            if ledger is not None:
                ledger.release(amount)

    @asynccontextmanager
    async def request(self, scope: Scope, workspace: Workspace):
        method = scope["method"]
        parts = scope["path"].removeprefix("/api/v1/").split("/")
        owner, home = workspace.owner, workspace.cfg.data
        require(
            owner == workspace.cfg.owner_id == workspace.db.owner_id
            and owner == home.name
            and canonical_id(owner),
            "WORKSPACE_UNAVAILABLE",
            503,
        )
        exporting = (
            method == "GET" and parts[0] == "projects" and parts[2:] == ["export"]
        )
        backup = method == "POST" and parts == ["backups"]
        restoring = (
            method == "POST" and parts[0] == "backups" and parts[2:] == ["restore"]
        )
        uploading = (
            method == "PUT"
            and parts[0] in ("drafts", "side-chats")
            and len(parts) == 5
            and parts[2] == "uploads"
            and parts[-1] == "content"
        )
        control = (
            method == "POST"
            and (
                parts[0] in ("development", "executions")
                or parts
                == ["usage", "quota"]  # read-only, with the selection in the body
                or (parts[0] in ("requests", "runs") and parts[2:] == ["cancel"])
                or (parts[0] == "approvals" and parts[2:] == ["reply"])
            )
        )
        if (
            method == "POST"
            and parts[0] == "catalog-operations"
            and parts[2:] == ["undo"]
        ):
            # Undo restores existing rows once per open operation. The gateway
            # still bounds the streamed body and the catalog checks ownership.
            length = _length(scope)
            require(length is None or length <= JSON_LIMIT, "PAYLOAD_TOO_LARGE", 413)
            control = True
        if (
            method in ("GET", "HEAD", "OPTIONS", "DELETE") and not exporting
        ) or control:
            yield
            return

        kind: Kind | None = (
            "archive"
            if exporting or restoring or backup
            else "upload"
            if uploading
            else None
        )
        declared = None
        if uploading:
            from side_chat.files import declared as side_declared

            lookup = side_declared if parts[0] == "side-chats" else _declared
            declared = await workspace.db.read(lookup, parts[1], parts[3])
            require(_length(scope) in (None, declared.size), "SIZE_MISMATCH", 422)
        if exporting:
            await workspace.db.read(
                lambda d: d.one("select id from projects where id=?", parts[1])
            )
        candidate = (
            await asyncio.to_thread(restore_cost, home, owner, parts[1])
            if restoring
            else 0
        )
        with self.slot(owner, kind, declared) if kind else nullcontext():
            amount = 0
            ledger = None

            def grow_export(size: int):
                nonlocal amount
                if size > amount:
                    extra = max(size - amount, SQL_MARGIN)
                    self._reserve(home, owner, extra)
                    amount += extra

            if not exporting:
                ledger = self._ledgers.setdefault(owner, Ledger())
                used = await ledger.measure(workspace)
                if backup:
                    # Snapshot, SQLite cleanup journal, blobs and manifest.
                    cost = 2 * used.db + used.objects + 256 * used.count
                elif restoring:
                    cost = candidate + used.db
                elif declared is not None:
                    cost = declared.size
                else:
                    length = _length(scope)
                    cost = JSON_LIMIT if length is None else length
                    require(cost <= JSON_LIMIT, "PAYLOAD_TOO_LARGE", 413)
                amount = cost + SQL_MARGIN
                self._reserve(home, owner, amount, ledger)
            # Exports remain possible for over-quota owners. Charge actual UTF-8
            # bytes incrementally against free disk before writing each block.
            stream = export_budget.set(grow_export if exporting else None)
            upload = current_upload.set(declared)
            try:
                yield
            finally:
                current_upload.reset(upload)
                export_budget.reset(stream)
                if amount:
                    self._release(owner, amount, ledger)

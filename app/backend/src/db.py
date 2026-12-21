import asyncio
import sqlite3
import threading
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from ipaddress import IPv4Address
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from platformdirs import user_data_path
from pydantic import Field, PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from identity.common import Principal

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = "('queued','running','cancelling')"
harness_v2 = ContextVar("harness_v2", default=False)
MIGRATION_LOCK = threading.Lock()  # Alembic uses process-global context proxies.


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CURIOTREE_")
    data: Path = user_data_path("CurioTree")
    owner_id: str | None = Field(default=None, exclude=True)
    upgrade_legacy: bool = False
    workspace_capacity: PositiveInt = 16
    queue_user_waiting: PositiveInt = 8
    queue_total_waiting: PositiveInt = 64
    upload_per_user: PositiveInt = 2
    upload_total: PositiveInt = 8
    archive_per_user: PositiveInt = 1
    archive_total: PositiveInt = 2
    ocr_per_user: PositiveInt = 1
    ocr_total: PositiveInt = 2
    disk_reserve_bytes: PositiveInt = 2 * 1024**3
    user_storage_bytes: PositiveInt = 10 * 1024**3
    provider: Literal["fake", "codex", "registered"] = "registered"
    concurrency: PositiveInt = 3
    harness_concurrency: dict[str, PositiveInt] = {}
    flush_interval: PositiveFloat = 0.2
    approval_timeout: PositiveFloat = 30
    budget: PositiveInt = 200000
    port: int = 8000
    frontend_port: int = 5173
    lan_addresses: list[IPv4Address] = Field(default_factory=list)
    tools_dir: Path | None = None
    tessdata_dir: Path | None = None
    upload_timeout: PositiveFloat = 300.0
    reader_timeout: PositiveFloat = 30.0

    def __init__(self, *, owner_id: str | None = None, **kwargs: Any):
        # Explicit None also takes precedence over CURIOTREE_OWNER_ID.
        super().__init__(owner_id=owner_id, **kwargs)

    @property
    def path(self):
        return self.data / "learning.sqlite3"

    @property
    def codex_home(self) -> Path:
        return self.data.absolute() / "codex-login"

    @property
    def attachments_dir(self):
        return self.data / "attachments"


def uid():
    return str(uuid4())


def now():
    return datetime.now(UTC).isoformat()


class Fault(Exception):
    def __init__(self, code, status=409):
        self.code, self.status = code, status


def require(ok, code="HISTORICAL_VERSION_READ_ONLY", status=409):
    if not ok:
        raise Fault(code, status)


def guard(v=None):
    v = v or sqlite3.sqlite_version_info
    if v < (3, 51, 3) and v not in [(3, 44, 6), (3, 50, 7)]:
        raise RuntimeError("Upgrade SQLite to >=3.51.3 for safe WAL")


def setup(conn, *args):
    guard()
    cur = conn.cursor()
    cur.execute("pragma busy_timeout=5000")
    cur.execute("pragma foreign_keys=on")
    cur.execute("pragma journal_mode=wal")
    if cur.fetchone()[0] != "wal":
        raise RuntimeError("WAL unavailable")
    cur.close()


def canonical_id(value: object) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def migrate(
    path: Path,
    owner_id: str | None = None,
    *,
    staged: bool = False,
    directories: dict[str, list[str]] | None = None,
    legacy_id: str = "codex",
    expected_conversion: dict | None = None,
):
    """Only the unowned compatibility path stops at the legacy revision."""
    from alembic import command
    from alembic.config import Config

    guard()
    if owner_id is not None and not canonical_id(owner_id):
        raise RuntimeError("Invalid workspace owner")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(
        path=path,
        owner_id=owner_id,
        staged=staged,
        directories=directories,
        legacy_id=legacy_id,
        expected_conversion=expected_conversion,
    )
    with MIGRATION_LOCK:
        command.upgrade(cfg, "head" if owner_id else "0012")


# Per HTTP request. Background jobs get a fresh context and check their own run IDs.
access_check: ContextVar[Callable | None] = ContextVar("access_check", default=None)
resource_check: ContextVar[Callable | None] = ContextVar("resource_check", default=None)
reading: ContextVar[bool] = ContextVar("reading", default=False)
current_principal: ContextVar["Principal | None"] = ContextVar(
    "current_principal", default=None
)
task_check: ContextVar[Callable[[], None] | None] = ContextVar(
    "task_check", default=None
)
remote_request: ContextVar[bool] = ContextVar("remote_request", default=False)


def execution_context():
    """Background work inherits only the actual originating device, not DB guards."""
    from contextvars import Context

    ctx = Context()
    ctx.run(remote_request.set, remote_request.get())
    return ctx


async def finish_io[T](task: asyncio.Task[T]) -> T:
    """Keep leases until uncancellable I/O and the associated cleanup have ended."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


async def file_io[T](fn: Callable[..., T], *args) -> T:
    """Wait for a filesystem worker before closing its file or lease."""
    return await finish_io(asyncio.create_task(asyncio.to_thread(fn, *args)))


class Query:
    owner_id: str | None = None

    def __init__(self, session):
        self.conn = session.connection()
        self.events = []

    def catalog_changed(self, projects=(), trees=()):
        if not self.events:
            self.execute("update catalog_state set catalog_revision=catalog_revision+1")
            self.events.append(
                dict(
                    type="catalog.changed",
                    **self.one("select library_id,catalog_revision from catalog_state"),
                    project_ids=[],
                    tree_ids=[],
                )
            )
        event_data = self.events[0]
        for key, ids in (("project_ids", projects), ("tree_ids", trees)):
            event_data[key] = list(dict.fromkeys([*event_data[key], *ids]))

    def execute(self, sql, *args):
        return self.conn.exec_driver_sql(sql, args)

    def rows(self, sql, *args) -> list[dict[str, Any]]:
        return [dict(r) for r in self.execute(sql, *args).mappings()]

    def one(self, sql, *args) -> dict[str, Any]:
        r = self.execute(sql, *args).mappings().first()
        if r is None:
            raise Fault("NOT_FOUND", 404)
        return dict(r)

    def get(self, table, id):
        return self.one(f"select * from {table} where id=?", id)

    def value(self, sql, *args) -> Any:
        return self.execute(sql, *args).scalar()

    def insert(self, table, **fields):
        self.execute(
            f"insert into {table} ({','.join(fields)}) values ({','.join('?' for _ in fields)})",
            *fields.values(),
        )

    def update(self, table, id, **fields):
        self.execute(
            f"update {table} set {','.join(k + '=?' for k in fields)} where id=?",
            *fields.values(),
            id,
        )

    def protected(self, q):
        return bool(
            self.value(
                """with recursive successors(id) as (
        select ? union all select v.id from successors s join messages m on m.predecessor_version_id=s.id
        join message_versions v on v.message_id=m.id)
        select 1 from successors join anchors on message_version_id=successors.id limit 1""",
                q,
            )
        )


class Database:
    def __init__(self, cfg):
        # An offline identity operation never opens the learning database.
        from sqlalchemy import URL, event
        from sqlalchemy.ext.asyncio import create_async_engine

        self.cfg = cfg
        self.owner_id = cfg.owner_id
        self.lock = asyncio.Lock()
        self.publish: Callable | None = None
        location = URL.create("sqlite+aiosqlite", database=str(cfg.path))
        if self.owner_id is not None:
            require(
                canonical_id(self.owner_id) and cfg.data.name == self.owner_id,
                "INVALID_BACKUP",
                422,
            )
            location = URL.create(
                "sqlite+aiosqlite",
                database=cfg.path.absolute().as_uri(),
                query={"uri": "true", "mode": "rw"},
            )
        self.engine = create_async_engine(
            location,
            pool_size=3,
            hide_parameters=True,
        )
        if self.owner_id is not None:
            from owned_library import check_files

            event.listen(
                self.engine.sync_engine, "do_connect", lambda *_: check_files(cfg.path)
            )
        event.listen(self.engine.sync_engine, "connect", self._check_database)
        event.listen(self.engine.sync_engine, "connect", setup)

    def _check_database(self, conn, *_):
        cur = conn.cursor()
        try:
            cur.execute("pragma trusted_schema=off")
            cur.execute("select version_num from alembic_version")
            versions = cur.fetchall()
            if self.owner_id is None:
                require(versions == [("0012",)], "INVALID_BACKUP", 422)
            else:
                from owned_library import VERSION, check_catalog

                require(versions == [(VERSION,)], "INVALID_BACKUP", 422)
                check_catalog(cur, self.owner_id)
        finally:
            cur.close()

    async def transact(self, fn, *args, write=True):
        from sqlalchemy.ext.asyncio import AsyncSession

        async with AsyncSession(self.engine) as session, session.begin():

            def run(s):
                db = Query(s)
                db.owner_id = self.owner_id
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if check := task_check.get():
                    check()
                if self.owner_id is not None:
                    require(
                        db.value("select owner_id from catalog_state where id=1")
                        == self.owner_id,
                        "INVALID_BACKUP",
                        422,
                    )
                if guard_request := access_check.get():
                    guard_request(db)
                if guard_resource := resource_check.get():
                    guard_resource(db)
                result = fn(db, *args)
                if write and guard_request and self.owner_id is not None:
                    # Time can expire inside a transaction even though no other
                    # policy writer can enter it. The target may now be deleted.
                    guard_request(db)
                if check:
                    check()
                return result, db.events

            result, events = await session.run_sync(run)
        if self.publish:
            for change in events:
                self.publish(change)
        return result

    async def call(self, fn, *args):
        async with self.lock:
            return await self.transact(fn, *args)

    async def read(self, fn, *args):
        token = reading.set(True)
        try:
            async with self.lock:
                return await self.transact(fn, *args, write=False)
        finally:
            reading.reset(token)

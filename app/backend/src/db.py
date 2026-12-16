import asyncio
import sqlite3
from datetime import UTC, datetime
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from alembic import command
from alembic.config import Config
from platformdirs import user_data_path
from pydantic import Field, PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, event
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = "('queued','running','cancelling')"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CURIOTREE_")
    data: Path = user_data_path("CurioTree")
    provider: Literal["fake", "codex"] = "fake"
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


def migrate(path):
    guard()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["path"] = path
    command.upgrade(cfg, "head")


class Query:
    def __init__(self, session):
        self.conn = session.connection()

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
        self.cfg = cfg
        self.lock = asyncio.Lock()
        self.engine = create_async_engine(
            URL.create("sqlite+aiosqlite", database=str(cfg.path)),
            pool_size=3,
            hide_parameters=True,
        )
        event.listen(self.engine.sync_engine, "connect", setup)

    async def transact(self, fn, *args, write=True):
        async with AsyncSession(self.engine) as session, session.begin():

            def run(s):
                db = Query(s)
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                return fn(db, *args)

            return await session.run_sync(run)

    async def call(self, fn, *args):
        async with self.lock:
            return await self.transact(fn, *args)

    async def read(self, fn, *args):
        async with self.lock:
            return await self.transact(fn, *args, write=False)

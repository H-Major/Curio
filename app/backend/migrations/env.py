import sqlite3
from contextlib import closing

from alembic import context
from sqlalchemy import URL, create_engine, event

from db import Settings, canonical_id, guard, setup, uid


def snapshot(path, version):
    temp = path.with_name(f".migration-{uid()}")
    try:
        temp.touch(mode=0o600, exist_ok=False)
        with (
            closing(sqlite3.connect(path)) as src,
            closing(sqlite3.connect(temp)) as dst,
        ):
            src.backup(dst)
            dst.execute("pragma journal_mode=delete")
            if (
                dst.execute("select version_num from alembic_version").fetchone()
                != (version,)
                or dst.execute("pragma integrity_check").fetchone() != ("ok",)
                or dst.execute("pragma foreign_key_check").fetchone()
            ):
                raise RuntimeError("Invalid migration backup")
        temp.replace(path.with_name(path.name + ".pre-migration"))
    finally:
        temp.unlink(missing_ok=True)


def run(conn, path, owner, target):
    context.configure(connection=conn, transactional_ddl=True)
    current = context.get_context().get_current_revision()
    if current in ("0013", "0014"):
        if (
            current == "0013"
            and target != current
            and not context.config.attributes.get("staged")
        ):
            raise RuntimeError("Upgrade requires a private staged copy")
        if (
            not owner
            or conn.exec_driver_sql("SELECT owner_id FROM catalog_state").scalar_one()
            != owner
        ):
            raise RuntimeError("Workspace owner mismatch")
    elif conn.exec_driver_sql(
        "select count(*) from sqlite_master where type='table'"
    ).scalar():
        if current not in {f"{i:04}" for i in range(1, 13)}:
            raise RuntimeError("Unknown learning database version")
        # A forged revision must never rewrite an existing account marker.
        if any(
            r[1] == "owner_id"
            for r in conn.exec_driver_sql("pragma table_info(catalog_state)")
        ):
            raise RuntimeError("Unexpected ownership column")
        if current != target and not context.config.attributes.get("staged"):
            snapshot(path, current)
    # Replacing drafts with FK actions enabled would cascade into uploads.
    # This connection is private to Alembic. Check all links before commit.
    rebuilding = (current or "") < "0010" <= target
    if rebuilding:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    conn.commit()
    with context.begin_transaction():
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()
        if conn.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("Invalid references after migration")


guard()
owner = context.config.attributes.get("owner_id")
target = context.get_revision_argument() or ""
if not isinstance(target, str):
    raise TypeError("A single workspace revision is required")
if target >= "0013" and not canonical_id(owner):
    raise RuntimeError("A server-provided owner is required")
path = context.config.attributes.get("path") or Settings().path
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
engine = create_engine(URL.create("sqlite", database=str(path)))
event.listen(engine, "connect", setup)
try:
    with engine.connect() as conn:
        run(conn, path, owner, target)
finally:
    engine.dispose()

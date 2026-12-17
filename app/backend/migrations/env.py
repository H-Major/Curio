import sqlite3
from contextlib import closing

from alembic import context
from sqlalchemy import URL, create_engine, event

from db import Settings, guard, setup, uid

guard()
path = context.config.attributes.get("path") or Settings().path
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
engine = create_engine(URL.create("sqlite", database=str(path)))
event.listen(engine, "connect", setup)
with engine.connect() as conn:
    context.configure(connection=conn, transactional_ddl=True)
    if (
        context.get_context().get_current_revision() != context.get_head_revision()
        and conn.exec_driver_sql(
            "select count(*) from sqlite_master where type='table'"
        ).scalar()
    ):
        version = context.get_context().get_current_revision()
        if version not in {f"{i:04}" for i in range(1, 10)}:
            raise RuntimeError("Unknown learning database version")
        temp = path.with_name(f".migration-{uid()}")
        try:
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
    # Replacing drafts with FK actions enabled would cascade into uploads.
    # This connection is private to Alembic. Check all links before commit.
    current = context.get_context().get_current_revision()
    rebuilding = (current or "") < "0010" <= (context.get_revision_argument() or "")
    if rebuilding:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    conn.commit()
    with context.begin_transaction():
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()
        if rebuilding and conn.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("Invalid references after migration")
    if rebuilding:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
engine.dispose()

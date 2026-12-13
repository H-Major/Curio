import sqlite3
from contextlib import closing

from alembic import context
from sqlalchemy import URL, create_engine, event

from db import Settings, guard, setup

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
        with (
            closing(sqlite3.connect(path)) as src,
            closing(
                sqlite3.connect(path.with_name(path.name + ".pre-migration"))
            ) as dst,
        ):
            src.backup(dst)
    conn.commit()
    with context.begin_transaction():
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()
engine.dispose()

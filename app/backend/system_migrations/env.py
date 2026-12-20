"""Only SystemStore may select a system DB. Never fall back to Settings.path."""

from alembic import context
from sqlalchemy import URL, create_engine, event

from db import setup

path = context.config.attributes["system_path"]
engine = create_engine(URL.create("sqlite", database=str(path)))
event.listen(engine, "connect", setup)
try:
    with engine.connect() as conn:
        context.configure(connection=conn, transactional_ddl=True)
        with context.begin_transaction():
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            context.run_migrations()
            if conn.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("Invalid system references")
            if seal := context.config.attributes.get("seal"):
                seal(conn.connection.driver_connection)
finally:
    engine.dispose()

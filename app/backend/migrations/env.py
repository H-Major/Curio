
from alembic import context
from sqlalchemy import URL, create_engine, event

from db import canonical_id, guard, setup


def run(conn, owner, target):
    context.configure(connection=conn, transactional_ddl=True)
    current = context.get_context().get_current_revision()
    if current in ("0013", "0014", "0015", "0016", "0017", "0018"):
        if (
            current in ("0013", "0014", "0015", "0016", "0017")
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
        raise RuntimeError("Only account libraries can be upgraded")
    # Replacing drafts with FK actions enabled would cascade into uploads.
    # This connection is private to Alembic. Check all links before commit.
    if current is None:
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
if target not in ("0013", "0014", "0015", "0016", "0017", "0018") or not canonical_id(owner):
    raise RuntimeError("A server-provided owner is required")
path = context.config.attributes["path"]
path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
engine = create_engine(URL.create("sqlite", database=str(path)))
event.listen(engine, "connect", setup)
try:
    with engine.connect() as conn:
        run(conn, owner, target)
finally:
    engine.dispose()

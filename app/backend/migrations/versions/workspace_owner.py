"""One existing library, one permanent owner. Only the generation may change."""

from alembic import context, op

from db import canonical_id, uid

revision = "0013"
down_revision = "0012"


def upgrade():
    owner = context.config.attributes.get("owner_id")
    if not canonical_id(owner):
        raise RuntimeError("A server-provided owner is required")
    sql = op.get_bind().exec_driver_sql
    rows = sql("SELECT id,library_id,catalog_revision FROM catalog_state").fetchall()
    if len(rows) != 1 or rows[0][0] != 1 or not canonical_id(rows[0][1]):
        raise RuntimeError("Invalid catalog")
    sql("""CREATE TABLE catalog_state_new(
           id INTEGER PRIMARY KEY CHECK(id=1),
           library_id TEXT NOT NULL CHECK(length(library_id)=36),
           catalog_revision INTEGER NOT NULL CHECK(catalog_revision>=1),
           owner_id TEXT NOT NULL CHECK(length(owner_id)=36)
       ) STRICT""")
    sql("INSERT INTO catalog_state_new VALUES(1,?,?,?)", (uid(), rows[0][2], owner))
    sql("DROP TABLE catalog_state")
    sql("ALTER TABLE catalog_state_new RENAME TO catalog_state")
    # REPLACE may otherwise bypass a DELETE trigger when recursive_triggers=off.
    for name, operation in (
        ("fixed_owner", "UPDATE OF owner_id,id"),
        ("keep_catalog", "DELETE"),
        ("no_catalog_replace", "INSERT"),
    ):
        sql(f"""CREATE TRIGGER {name} BEFORE {operation} ON catalog_state
                 BEGIN SELECT raise(abort,'immutable owner'); END""")


def downgrade():
    raise RuntimeError("Restore an authorized backup instead of discarding ownership")

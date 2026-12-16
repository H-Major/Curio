"""Immutable branch ownership and independent model preferences."""

from alembic import op

revision = "0007"
down_revision = "0006"

columns = {
    "branches": (
        "harness_id TEXT",
        "next_model TEXT",
        "next_effort TEXT",
        "preference_revision INTEGER NOT NULL DEFAULT 1",
    ),
    "runs": ("harness_id TEXT",),
    "sessions": ("harness_id TEXT",),
    "requests": ("execution_json TEXT",),
    "drafts": ("harness_id TEXT",),
}


def upgrade():
    for table, fields in columns.items():
        for field in fields:
            if field.split()[0] in {
                r[1]
                for r in op.get_bind().exec_driver_sql(f"pragma table_info({table})")
            }:
                continue
            op.execute(f"ALTER TABLE {table} ADD COLUMN {field}")
    op.execute("""UPDATE branches SET harness_id='codex',
        next_model=(SELECT json_extract(value_json,'$.model') FROM settings WHERE key='global'),
        next_effort=(SELECT json_extract(value_json,'$.effort') FROM settings WHERE key='global')
        WHERE harness_id IS NULL""")
    op.execute("""CREATE TRIGGER IF NOT EXISTS immutable_harness BEFORE UPDATE OF harness_id ON branches
        WHEN OLD.harness_id IS NOT NEW.harness_id BEGIN SELECT RAISE(ABORT,'immutable harness'); END""")
    op.execute("""CREATE TRIGGER IF NOT EXISTS required_harness BEFORE INSERT ON branches
        WHEN coalesce(NEW.harness_id,'')='' BEGIN SELECT RAISE(ABORT,'missing harness'); END""")
    op.execute(
        "CREATE TABLE IF NOT EXISTS root_keys (key TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, tree_id TEXT NOT NULL)"
    )


def downgrade():
    op.execute("DROP TABLE root_keys")
    op.execute("DROP TRIGGER immutable_harness")
    op.execute("DROP TRIGGER required_harness")
    for table, fields in columns.items():
        for field in fields:
            op.drop_column(table, field.split()[0])

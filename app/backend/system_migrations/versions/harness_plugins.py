"""Allow endpoint approvals for any registered program with a reviewed protocol."""

from alembic import op

revision = "s0003"
down_revision = "s0002"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql("""CREATE TABLE approved_endpoints(
        endpoint_id TEXT PRIMARY KEY,
        harness_id TEXT NOT NULL REFERENCES harness_policy(harness_id),
        base_url TEXT NOT NULL CHECK(base_url GLOB 'https://?*'
            AND base_url NOT GLOB '*[@?#]*'),
        enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
        UNIQUE(harness_id,base_url)
    ) STRICT""")
    sql("""INSERT INTO approved_endpoints
           SELECT endpoint_id,harness_id,base_url,enabled,revision FROM allowed_endpoints""")
    sql("DROP TABLE allowed_endpoints")
    sql("ALTER TABLE approved_endpoints RENAME TO allowed_endpoints")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

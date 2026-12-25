"""Distinguish composer switches from manual answer branches."""

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade():
    op.execute("""ALTER TABLE anchors ADD COLUMN is_harness_switch INTEGER
        NOT NULL DEFAULT 0 CHECK(is_harness_switch IN (0,1)
        AND (is_harness_switch=0 OR anchor_kind='answer'))""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

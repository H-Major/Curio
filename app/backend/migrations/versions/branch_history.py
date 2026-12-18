"""Distinguish legacy backgrounds from a summarized prefix and a verbatim suffix."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    # NULL keeps existing nodes on their saved background, including empty ones.
    op.execute("""ALTER TABLE branches ADD COLUMN summary_turns INTEGER
        CHECK(summary_turns IS NULL OR (
            parent_id IS NOT NULL AND typeof(summary_turns) = 'integer' AND summary_turns >= 0 AND
            (summary_turns = 0) = (summary = '')
        ))""")


def downgrade():
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT 1 FROM branches WHERE summary_turns IS NOT NULL LIMIT 1"
        )
        .first()
    ):
        raise RuntimeError("Cannot discard saved branch history boundaries")
    op.execute("ALTER TABLE branches DROP COLUMN summary_turns")

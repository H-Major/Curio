"""Record the answer text offset where each accepted guidance belongs."""

from alembic import op

revision = "0018"
down_revision = "0017"


def upgrade():
    op.execute(
        "ALTER TABLE run_guidance ADD COLUMN answer_offset INTEGER NOT NULL DEFAULT 0 CHECK(answer_offset >= 0)"
    )


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

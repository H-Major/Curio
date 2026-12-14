"""Retain the last measured context percentage of a completed session turn."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute(
        "ALTER TABLE sessions ADD COLUMN last_remaining_percent INTEGER CHECK(last_remaining_percent BETWEEN 0 AND 100)"
    )


def downgrade():
    op.drop_column("sessions", "last_remaining_percent")

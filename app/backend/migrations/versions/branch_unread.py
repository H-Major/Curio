"""Track per-branch unread terminal runs and read cursors."""

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade():
    op.execute(
        "ALTER TABLE branches ADD COLUMN event_version INTEGER NOT NULL DEFAULT 0 CHECK(event_version >= 0)"
    )
    op.execute(
        "ALTER TABLE branches ADD COLUMN read_version INTEGER NOT NULL DEFAULT 0 CHECK(read_version >= 0 AND read_version <= event_version)"
    )
    op.execute(
        "ALTER TABLE branches ADD COLUMN unread_kind TEXT CHECK((read_version = event_version AND unread_kind IS NULL) OR (read_version < event_version AND unread_kind IN ('completed', 'danger')))"
    )


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

"""Keep presentation ranges with immutable questions and their drafts."""

from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade():
    for table in ("message_versions", "drafts", "queue_items"):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN path_spans TEXT NOT NULL DEFAULT '[]'"
        )

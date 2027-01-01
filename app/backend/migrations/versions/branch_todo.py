"""Store sidebar to-do markers with their conversations."""

from alembic import op

revision = "0023"
down_revision = "0022"


def upgrade():
    op.execute(
        "ALTER TABLE branches ADD COLUMN todo INTEGER NOT NULL DEFAULT 0 CHECK (todo IN (0,1))"
    )

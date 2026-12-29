"""Allow a run to omit the response length instruction."""

from alembic import op

revision = "0019"
down_revision = "0018"


def upgrade():
    # Replace only the constrained column so references to runs stay intact.
    op.execute("ALTER TABLE runs RENAME COLUMN response_verbosity TO old_verbosity")
    op.execute(
        "ALTER TABLE runs ADD COLUMN response_verbosity TEXT NOT NULL DEFAULT 'default' "
        "CHECK(response_verbosity IN ('default','concise','balanced','detailed'))"
    )
    op.execute("UPDATE runs SET response_verbosity=old_verbosity")
    op.execute("ALTER TABLE runs DROP COLUMN old_verbosity")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

"""Program selection belongs to the site and never contains a user's credentials."""

from alembic import op

revision = "s0002"
down_revision = "s0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE harness_policy ADD COLUMN program_state TEXT
            CHECK(program_state IS NULL OR length(program_state) BETWEEN 2 AND 262144)
    """)


def downgrade():
    raise RuntimeError("Only a verified offline site backup can be used for rollback.")

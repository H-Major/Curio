"""Retire owner login names without changing the workspace or password hash."""

from alembic import op

revision = "s0008"
down_revision = "s0007"


def upgrade():
    # Keep the historical columns for the separate internal demo identity.
    # The new seal also prevents old code from treating a cleared login name
    # as permission to claim an instance whose password is already set.
    op.get_bind().exec_driver_sql(
        "UPDATE users SET email='',email_key='' WHERE role='admin'"
    )


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

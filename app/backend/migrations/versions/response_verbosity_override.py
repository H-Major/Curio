"""Add per-run response_verbosity column on runs."""

from alembic import op

revision = "0005"
down_revision = "0004"


def _run_columns() -> set[str]:
    conn = op.get_bind()
    return {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(runs)")}


def upgrade():
    if "response_verbosity" not in _run_columns():
        op.execute(
            "ALTER TABLE runs ADD COLUMN response_verbosity TEXT NOT NULL DEFAULT 'balanced' "
            "CHECK(response_verbosity IN ('concise','balanced','detailed'))"
        )


def downgrade():
    if "response_verbosity" in _run_columns():
        op.drop_column("runs", "response_verbosity")

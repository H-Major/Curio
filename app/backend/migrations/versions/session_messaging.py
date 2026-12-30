"""Branch-scoped references and durable, individually deduplicated deliveries."""

from alembic import op

revision = "0021"
down_revision = "0020"


def upgrade():
    op.execute("""CREATE TABLE session_refs(
        id TEXT PRIMARY KEY NOT NULL, holder TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
        address TEXT NOT NULL, metadata TEXT NOT NULL, acquired TEXT NOT NULL,
        UNIQUE(holder,address))""")
    op.execute("""CREATE TABLE session_mail(
        id TEXT PRIMARY KEY NOT NULL, branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
        peer TEXT NOT NULL, envelope TEXT NOT NULL, created_at TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('shared','outbox','sent','failed','inbox','notice','started','steering','guided')),
        run_id TEXT REFERENCES runs ON DELETE SET NULL, question_id TEXT REFERENCES message_versions ON DELETE SET NULL,
        task_epoch INTEGER NOT NULL, entry TEXT NOT NULL, wake REAL, attempt TEXT)""")
    op.execute("CREATE INDEX session_pending ON session_mail(state,created_at)")
    op.execute("CREATE INDEX session_wakes ON session_mail(branch_id,peer,wake)")
    op.execute("CREATE INDEX session_sent ON session_mail(run_id)")
    op.execute("CREATE INDEX session_received ON session_mail(question_id)")
    # Keep the decision even if the destination is subsequently deleted.
    op.execute("""CREATE TABLE session_receipts(
        source TEXT NOT NULL, id TEXT NOT NULL, target TEXT NOT NULL, decision TEXT NOT NULL,
        PRIMARY KEY(source,id))""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

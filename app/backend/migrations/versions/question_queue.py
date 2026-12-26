"""Persist submitted follow-ups separately from the single active answer."""

from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade():
    op.execute(
        "ALTER TABLE branches ADD COLUMN queue_revision INTEGER NOT NULL DEFAULT 0 CHECK(queue_revision >= 0)"
    )
    op.execute("ALTER TABLE branches ADD COLUMN queue_paused_reason TEXT")
    op.execute("ALTER TABLE branches ADD COLUMN queue_after_run_id TEXT")
    op.execute("ALTER TABLE branches ADD COLUMN queue_tip_id TEXT")
    op.execute("""CREATE TABLE queue_items(
        id TEXT PRIMARY KEY NOT NULL, branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
        position INTEGER NOT NULL CHECK(position>0),
        state TEXT NOT NULL CHECK(state IN ('waiting','preparing','steering','uncertain','withdrawn','guided')),
        question TEXT NOT NULL, choice_json TEXT NOT NULL,
        source_tip_id TEXT, target_run_id TEXT REFERENCES runs ON DELETE CASCADE,
        preparation_request_id TEXT UNIQUE REFERENCES requests ON DELETE SET NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    op.execute("""CREATE UNIQUE INDEX queue_order ON queue_items(branch_id,position)
        WHERE state NOT IN ('guided','withdrawn')""")
    op.execute("CREATE INDEX queue_state ON queue_items(branch_id,state,position)")
    op.execute("""CREATE TABLE queue_files(
        item_id TEXT NOT NULL REFERENCES queue_items ON DELETE CASCADE,
        attachment_id TEXT NOT NULL REFERENCES attachments, position INTEGER CHECK(position BETWEEN 0 AND 9),
        focused INTEGER NOT NULL CHECK(focused IN (0,1)), CHECK(position IS NOT NULL OR focused=1),
        PRIMARY KEY(item_id,attachment_id), UNIQUE(item_id,position))""")
    op.execute(
        "CREATE UNIQUE INDEX queue_new_file ON queue_files(attachment_id) WHERE position IS NOT NULL"
    )
    op.execute("CREATE INDEX queue_file_refs ON queue_files(attachment_id)")
    op.execute("""CREATE TABLE run_guidance(
        run_id TEXT NOT NULL REFERENCES runs ON DELETE CASCADE,
        ordinal INTEGER NOT NULL CHECK(ordinal>0),
        item_id TEXT NOT NULL REFERENCES queue_items ON DELETE CASCADE,
        delivery TEXT NOT NULL CHECK(delivery IN ('accepted','observed')),
        accepted_at TEXT NOT NULL, PRIMARY KEY(run_id,ordinal), UNIQUE(run_id,item_id))""")
    op.execute("""CREATE TABLE queue_receipts(
        request_id TEXT PRIMARY KEY NOT NULL REFERENCES requests ON DELETE CASCADE,
        item_id TEXT, receipt_json TEXT NOT NULL, outcome TEXT NOT NULL,
        execution_request_id TEXT, result_run_id TEXT, updated_at TEXT NOT NULL)""")
    op.execute("CREATE INDEX queue_receipts_item ON queue_receipts(item_id)")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

"""Durable, execution-scoped native timeline. No fabricated legacy history."""

from alembic import op

revision = "0022"
down_revision = "0021"


def upgrade():
    op.execute("""CREATE TABLE timeline_workspaces (
    id TEXT PRIMARY KEY NOT NULL,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('auto','bound')),
    binding_id TEXT,
    directory_identity TEXT,
    generation INTEGER NOT NULL CHECK (generation >= 1),
    is_current INTEGER NOT NULL CHECK (is_current IN (0,1)),
    created_at TEXT NOT NULL,
    UNIQUE (branch_id, generation),
    UNIQUE (branch_id, id),
    CHECK ((origin='auto' AND binding_id IS NULL) OR
           (origin='bound' AND binding_id IS NOT NULL))
)""")
    op.execute("""CREATE UNIQUE INDEX timeline_workspace_current
    ON timeline_workspaces(branch_id) WHERE is_current=1""")
    op.execute("""CREATE TABLE timeline_executions (
    id TEXT PRIMARY KEY NOT NULL,
    request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    workspace_id TEXT NOT NULL,
    run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
    parent_execution_id TEXT REFERENCES timeline_executions(id) ON DELETE SET NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('answer','title','summary','compression')),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    harness_id TEXT NOT NULL,
    epoch TEXT NOT NULL,
    cursor INTEGER NOT NULL DEFAULT 0 CHECK (cursor >= 0),
    replay_floor INTEGER NOT NULL DEFAULT 0 CHECK (replay_floor BETWEEN 0 AND cursor),
    run_seq INTEGER CHECK (run_seq >= 0),
    status TEXT NOT NULL CHECK (status IN
        ('queued','running','cancelling','completed','failed','cancelled','interrupted')),
    phase TEXT NOT NULL CHECK (phase IN
        ('queued','starting','active','waiting_user','settling','collecting','cancelling','ended')),
    reason_code TEXT,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    ticking INTEGER NOT NULL DEFAULT 0 CHECK (ticking IN (0,1)),
    last_progress_at TEXT,
    deadline_at TEXT,
    summary_json TEXT NOT NULL,
    UNIQUE (request_id, purpose, attempt),
    FOREIGN KEY (branch_id, workspace_id)
        REFERENCES timeline_workspaces(branch_id, id) ON DELETE CASCADE,
    CHECK ((purpose='answer' AND run_id IS NOT NULL AND run_seq IS NOT NULL) OR
           (purpose<>'answer' AND run_id IS NULL AND run_seq IS NULL)),
    CHECK ((phase='ended') = (status IN ('completed','failed','cancelled','interrupted'))),
    CHECK (phase<>'ended' OR (finished_at IS NOT NULL AND ticking=0))
)""")
    op.execute(
        """CREATE INDEX timeline_branch ON timeline_executions(branch_id, updated_at, id)"""
    )
    op.execute(
        """CREATE INDEX timeline_open ON timeline_executions(phase, deadline_at) WHERE phase<>'ended'"""
    )
    op.execute(
        """CREATE INDEX timeline_parent ON timeline_executions(parent_execution_id)"""
    )
    op.execute(
        """CREATE INDEX timeline_workspace_use ON timeline_executions(branch_id, workspace_id)"""
    )
    op.execute("""CREATE TABLE timeline_items (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 1),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    kind TEXT NOT NULL CHECK (kind IN
        ('text','tool','plan','agent','background','image','interaction','guidance','notice')),
    parent_item_id TEXT,
    agent_id TEXT,
    start_cp INTEGER,
    end_cp INTEGER,
    body_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (execution_id, item_id),
    UNIQUE (execution_id, position),
    FOREIGN KEY (execution_id, parent_item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE,
    CHECK (parent_item_id IS NULL OR parent_item_id<>item_id),
    CHECK ((start_cp IS NULL AND end_cp IS NULL) OR
           (kind='text' AND start_cp IS NOT NULL AND end_cp IS NOT NULL
            AND start_cp>=0 AND end_cp>=start_cp))
)""")
    op.execute(
        """CREATE INDEX timeline_children ON timeline_items(execution_id, parent_item_id, position)"""
    )
    op.execute("""CREATE TABLE timeline_jobs (
    job_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    owner_generation INTEGER NOT NULL CHECK (owner_generation >= 1),
    source_key TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('required','independent','checking')),
    previous_role TEXT CHECK (previous_role IN ('required','independent')),
    state TEXT NOT NULL CHECK (state IN
        ('running','waiting_user','stopping','completed','failed','cancelled','interrupted','unconfirmed')),
    reason_code TEXT,
    last_progress_at TEXT,
    check_until TEXT,
    deadline_at TEXT,
    ended_at TEXT,
    UNIQUE (execution_id, item_id),
    UNIQUE (execution_id, owner_generation, source_key),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE
)""")
    op.execute(
        """CREATE INDEX timeline_job_state ON timeline_jobs(execution_id, role, state)"""
    )
    op.execute("""CREATE INDEX timeline_job_due ON timeline_jobs(state, deadline_at)""")
    op.execute("""CREATE TABLE timeline_interactions (
    interaction_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('permission','question','form','plan')),
    state TEXT NOT NULL CHECK (state IN ('open','answered','denied','expired','withdrawn')),
    expires_at TEXT NOT NULL,
    resolved_at TEXT,
    UNIQUE (execution_id, item_id),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE
)""")
    op.execute(
        """CREATE INDEX timeline_requests_due ON timeline_interactions(state, expires_at)"""
    )
    op.execute("""CREATE TABLE timeline_batches (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    epoch TEXT NOT NULL,
    cursor INTEGER NOT NULL CHECK (cursor >= 1),
    committed_at TEXT NOT NULL,
    payload_json TEXT,
    byte_count INTEGER NOT NULL CHECK (byte_count BETWEEN 0 AND 16384),
    PRIMARY KEY (execution_id, epoch, cursor),
    CHECK ((payload_json IS NULL) = (byte_count=0))
)""")
    op.execute("""CREATE INDEX timeline_batch_age ON timeline_batches(committed_at)""")
    op.execute("""CREATE TABLE timeline_receipts (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    scope TEXT NOT NULL CHECK (scope IN ('input','source','reply','stop','cancel','finish')),
    operation_key TEXT NOT NULL,
    target_id TEXT,
    state TEXT NOT NULL CHECK (state IN ('claimed','confirmed','unknown')),
    result_code TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (execution_id, scope, operation_key)
)""")
    op.execute("""CREATE UNIQUE INDEX timeline_one_decision ON timeline_receipts(execution_id, target_id)
    WHERE scope='reply'""")
    op.execute("""CREATE UNIQUE INDEX timeline_one_finish ON timeline_receipts(execution_id)
    WHERE scope='finish'""")
    op.execute("""CREATE TABLE timeline_media (
    media_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('tool','assistant','generated')),
    slot INTEGER NOT NULL CHECK (slot >= 0),
    state TEXT NOT NULL CHECK (state IN ('pending','available','missing','expired','rejected')),
    original_id TEXT REFERENCES attachments(id),
    thumb_id TEXT REFERENCES attachments(id),
    width INTEGER CHECK (width > 0),
    height INTEGER CHECK (height > 0),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    UNIQUE (execution_id, item_id),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE,
    CHECK (state<>'available' OR (original_id IS NOT NULL AND width IS NOT NULL AND height IS NOT NULL)),
    CHECK (state NOT IN ('expired','rejected') OR (original_id IS NULL AND thumb_id IS NULL))
)""")
    op.execute(
        """CREATE INDEX timeline_media_gc ON timeline_media(state, expires_at)"""
    )
    op.execute(
        """CREATE INDEX timeline_media_original ON timeline_media(original_id)"""
    )
    op.execute("""CREATE INDEX timeline_media_thumb ON timeline_media(thumb_id)""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

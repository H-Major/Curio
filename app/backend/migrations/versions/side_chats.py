"""Device tabs point to standalone side conversations, never branch nodes."""

from alembic import op

revision = "0024"
down_revision = "0023"


def upgrade():
    op.execute("""CREATE TABLE side_chats(
        id TEXT PRIMARY KEY NOT NULL,
        branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
        revision INTEGER NOT NULL DEFAULT 0,
        draft TEXT NOT NULL DEFAULT '{}',
        snapshot TEXT,
        origin TEXT
    )""")
    op.execute("CREATE INDEX side_source ON side_chats(branch_id)")
    op.execute("""CREATE TABLE side_turns(
        id TEXT PRIMARY KEY NOT NULL,
        chat_id TEXT NOT NULL REFERENCES side_chats ON DELETE CASCADE,
        operation TEXT NOT NULL,
        input TEXT NOT NULL,
        answer TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK(status IN ('running','completed','failed','cancelled','interrupted')),
        error TEXT,
        steps TEXT NOT NULL DEFAULT '[]',
        UNIQUE(chat_id,operation)
    )""")
    op.execute(
        "CREATE UNIQUE INDEX side_active ON side_turns(chat_id) WHERE status='running'"
    )
    op.execute("""CREATE TABLE side_files(
        id TEXT PRIMARY KEY NOT NULL,
        chat_id TEXT NOT NULL REFERENCES side_chats ON DELETE CASCADE,
        turn_id TEXT REFERENCES side_turns ON DELETE CASCADE,
        attachment_id TEXT UNIQUE REFERENCES attachments ON DELETE CASCADE,
        name TEXT NOT NULL, size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL
    )""")
    op.execute("CREATE INDEX side_uploads ON side_files(chat_id,turn_id)")

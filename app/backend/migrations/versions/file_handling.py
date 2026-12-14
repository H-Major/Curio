"""Add file handling tables: blobs, drafts, uploads, attachments, and bindings."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    for statement in [
        """CREATE TABLE attachment_blobs(
            id TEXT PRIMARY KEY NOT NULL,
            sha256 TEXT NOT NULL UNIQUE,
            size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 104857600),
            state TEXT NOT NULL CHECK(state IN ('available','missing','pending_delete')),
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE drafts(
            id TEXT PRIMARY KEY NOT NULL,
            branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('question','child')),
            anchor_version_id TEXT REFERENCES message_versions ON DELETE CASCADE,
            start_offset INTEGER,
            end_offset INTEGER,
            exact_text TEXT,
            prefix TEXT,
            suffix TEXT,
            normalization_version INTEGER,
            question TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            model TEXT,
            effort TEXT,
            draft_revision INTEGER NOT NULL DEFAULT 1 CHECK(draft_revision >= 1),
            updated_at TEXT NOT NULL,
            preparing_request_id TEXT UNIQUE REFERENCES requests ON DELETE SET NULL,
            CHECK(
                (kind='question'
                    AND anchor_version_id IS NULL
                    AND start_offset IS NULL
                    AND end_offset IS NULL
                    AND exact_text IS NULL
                    AND prefix IS NULL
                    AND suffix IS NULL
                    AND normalization_version IS NULL
                    AND title='')
                OR
                (kind='child'
                    AND anchor_version_id IS NOT NULL
                    AND start_offset IS NOT NULL
                    AND end_offset IS NOT NULL
                    AND exact_text IS NOT NULL
                    AND prefix IS NOT NULL
                    AND suffix IS NOT NULL
                    AND normalization_version=1
                    AND start_offset>=0
                    AND end_offset>start_offset)
            )
        )""",
        "CREATE UNIQUE INDEX draft_question_unique ON drafts(branch_id) WHERE kind='question'",
        """CREATE UNIQUE INDEX draft_child_unique
            ON drafts(branch_id,anchor_version_id,start_offset,end_offset,normalization_version)
            WHERE kind='child'""",
        "CREATE INDEX drafts_branch ON drafts(branch_id,updated_at)",
        """CREATE TABLE draft_uploads(
            id TEXT PRIMARY KEY NOT NULL,
            draft_id TEXT NOT NULL REFERENCES drafts ON DELETE CASCADE,
            name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 104857600),
            state TEXT NOT NULL CHECK(state IN ('reserved','uploading','ready','failed')),
            error_code TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        "CREATE INDEX draft_uploads_state ON draft_uploads(draft_id,state)",
        """CREATE TABLE attachments(
            id TEXT PRIMARY KEY NOT NULL,
            blob_id TEXT NOT NULL REFERENCES attachment_blobs,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            media_type TEXT NOT NULL,
            preview_kind TEXT NOT NULL CHECK(preview_kind IN ('image','text','pdf','none')),
            created_at TEXT NOT NULL,
            upload_id TEXT UNIQUE REFERENCES draft_uploads ON DELETE SET NULL
        )""",
        "CREATE INDEX attachments_blob ON attachments(blob_id)",
        """CREATE TABLE draft_focus(
            draft_id TEXT NOT NULL REFERENCES drafts ON DELETE CASCADE,
            attachment_id TEXT NOT NULL REFERENCES attachments ON DELETE CASCADE,
            PRIMARY KEY(draft_id,attachment_id)
        )""",
        "CREATE INDEX draft_focus_attachment ON draft_focus(attachment_id)",
        """CREATE TABLE question_attachments(
            question_version_id TEXT NOT NULL REFERENCES message_versions ON DELETE CASCADE,
            attachment_id TEXT NOT NULL UNIQUE REFERENCES attachments,
            position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 9),
            PRIMARY KEY(question_version_id,attachment_id),
            UNIQUE(question_version_id,position)
        )""",
        """CREATE TABLE question_focus(
            question_version_id TEXT NOT NULL REFERENCES message_versions ON DELETE CASCADE,
            attachment_id TEXT NOT NULL REFERENCES attachments,
            PRIMARY KEY(question_version_id,attachment_id)
        )""",
        "CREATE INDEX question_focus_attachment ON question_focus(attachment_id)",
        """CREATE TRIGGER question_attachments_user_only BEFORE INSERT ON question_attachments
            WHEN NOT EXISTS (
                SELECT 1 FROM message_versions v JOIN messages m ON m.id=v.message_id
                WHERE v.id=NEW.question_version_id AND m.role='user'
            )
            BEGIN SELECT RAISE(ABORT,'question_attachments requires user version'); END""",
        """CREATE TRIGGER question_focus_user_only BEFORE INSERT ON question_focus
            WHEN NOT EXISTS (
                SELECT 1 FROM message_versions v JOIN messages m ON m.id=v.message_id
                WHERE v.id=NEW.question_version_id AND m.role='user'
            )
            BEGIN SELECT RAISE(ABORT,'question_focus requires user version'); END""",
        """CREATE TRIGGER immutable_question_attachments BEFORE UPDATE ON question_attachments
            BEGIN SELECT RAISE(ABORT,'question_attachments is immutable'); END""",
        """CREATE TRIGGER immutable_question_focus BEFORE UPDATE ON question_focus
            BEGIN SELECT RAISE(ABORT,'question_focus is immutable'); END""",
        "UPDATE sessions SET state='stale'",
    ]:
        op.execute(statement)

    conn = op.get_bind()
    if conn.exec_driver_sql("PRAGMA integrity_check").scalar() != "ok":
        raise RuntimeError("integrity_check failed after 0004 upgrade")
    if conn.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("foreign_key_check failed after 0004 upgrade")


def downgrade():
    conn = op.get_bind()
    for table in (
        "question_attachments",
        "question_focus",
        "draft_focus",
        "attachments",
        "draft_uploads",
        "drafts",
        "attachment_blobs",
    ):
        if conn.exec_driver_sql(f"SELECT 1 FROM {table} LIMIT 1").first() is not None:
            raise RuntimeError(
                f"Refusing destructive downgrade while {table} contains data"
            )
    for table in (
        "question_focus",
        "question_attachments",
        "draft_focus",
        "attachments",
        "draft_uploads",
        "drafts",
        "attachment_blobs",
    ):
        op.drop_table(table)

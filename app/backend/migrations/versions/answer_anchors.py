"""Keep the source answer for every child, with an optional text selection."""

from alembic import op

revision = "0010"
down_revision = "0009"

FIELDS = """start_offset INTEGER, end_offset INTEGER, exact_text TEXT,
    prefix TEXT, suffix TEXT, normalization_version INTEGER"""
EMPTY = """start_offset IS NULL AND end_offset IS NULL AND exact_text IS NULL
    AND prefix IS NULL AND suffix IS NULL AND normalization_version IS NULL"""
VALID = f"""(anchor_kind='answer' AND {EMPTY}) OR (
    anchor_kind='selection' AND start_offset IS NOT NULL AND start_offset>=0
    AND end_offset IS NOT NULL AND end_offset>start_offset
    AND exact_text IS NOT NULL AND length(exact_text)>0
    AND prefix IS NOT NULL AND suffix IS NOT NULL
    AND normalization_version IS NOT NULL AND normalization_version=1)"""


def upgrade():
    sql = op.get_bind().exec_driver_sql
    if sql("PRAGMA foreign_keys").scalar():
        raise RuntimeError("0010 requires the isolated migration connection")

    def counts():
        return [
            sql(f"SELECT count(*) FROM {table}").scalar()
            for table in (
                "anchors",
                "drafts",
                "draft_uploads",
                "draft_focus",
                "attachments",
            )
        ]

    before = counts()
    sql(f"""CREATE TABLE anchors_new(
        child_branch_id TEXT PRIMARY KEY NOT NULL REFERENCES branches ON DELETE CASCADE,
        id TEXT NOT NULL UNIQUE,
        message_version_id TEXT NOT NULL REFERENCES message_versions DEFERRABLE INITIALLY DEFERRED,
        {FIELDS}, created_at TEXT NOT NULL, anchor_kind TEXT NOT NULL,
        CHECK({VALID})
    )""")
    sql(f"""CREATE TABLE drafts_new(
        id TEXT PRIMARY KEY NOT NULL,
        branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('question','child')),
        anchor_version_id TEXT REFERENCES message_versions ON DELETE CASCADE,
        {FIELDS},
        question TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
        model TEXT, effort TEXT,
        draft_revision INTEGER NOT NULL DEFAULT 1 CHECK(draft_revision>=1),
        updated_at TEXT NOT NULL,
        preparing_request_id TEXT UNIQUE REFERENCES requests ON DELETE SET NULL,
        harness_id TEXT, anchor_kind TEXT,
        CHECK((kind='question' AND anchor_version_id IS NULL AND anchor_kind IS NULL
               AND {EMPTY} AND title='')
           OR (kind='child' AND anchor_version_id IS NOT NULL AND anchor_kind IS NOT NULL
               AND ({VALID})))
    )""")
    for table, default_kind in (
        ("anchors", "'selection'"),
        ("drafts", "CASE WHEN kind='child' THEN 'selection' END"),
    ):
        # Copy by name, keeping row order even for snapshots with backported columns.
        columns = [row[1] for row in sql(f"PRAGMA table_info({table}_new)")]
        if not any(
            row[1] == "anchor_kind" for row in sql(f"PRAGMA table_info({table})")
        ):
            columns[-1] = default_kind
        sql(
            f"INSERT INTO {table}_new SELECT {','.join(columns)} FROM {table} ORDER BY rowid"
        )
        sql(f"DROP TABLE {table}")
        sql(f"ALTER TABLE {table}_new RENAME TO {table}")

    sql("CREATE INDEX refs ON anchors(message_version_id)")
    sql("""CREATE TRIGGER valid_anchor BEFORE INSERT ON anchors WHEN NOT EXISTS (
        SELECT 1 FROM branches b JOIN messages m ON m.branch_id=b.parent_id
        JOIN message_versions v ON v.message_id=m.id
        WHERE b.id=NEW.child_branch_id AND v.id=NEW.message_version_id AND m.role='assistant'
        AND (NEW.anchor_kind='answer' OR (
            v.normalization_version=NEW.normalization_version
            AND NEW.end_offset<=length(v.normalized_text)
            AND substr(v.normalized_text,NEW.start_offset+1,NEW.end_offset-NEW.start_offset)=NEW.exact_text)))
        BEGIN SELECT RAISE(ABORT,'invalid anchor'); END""")
    sql(
        "CREATE UNIQUE INDEX draft_question_unique ON drafts(branch_id) WHERE kind='question'"
    )
    sql("""CREATE UNIQUE INDEX draft_child_unique
        ON drafts(branch_id,anchor_version_id,start_offset,end_offset,normalization_version)
        WHERE anchor_kind='selection'""")
    sql("""CREATE UNIQUE INDEX draft_answer_unique ON drafts(branch_id,anchor_version_id)
        WHERE anchor_kind='answer'""")
    sql("CREATE INDEX drafts_branch ON drafts(branch_id,updated_at)")
    if counts() != before or sql("PRAGMA integrity_check").scalar() != "ok":
        raise RuntimeError("Invalid anchor or draft migration")


def downgrade():
    raise RuntimeError("Restore a verified pre-migration backup instead.")

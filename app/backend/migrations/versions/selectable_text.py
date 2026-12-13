"""Refresh only the derived text cache. Existing anchors already use DOM offsets."""

from alembic import op

from selectable import normalize

revision = "0002"
down_revision = "0001"


def upgrade():
    conn = op.get_bind()
    trigger = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='immutable_message_versions'"
    ).scalar_one()
    op.execute("DROP TRIGGER immutable_message_versions")
    rows = conn.exec_driver_sql(
        "SELECT id,body,normalized_text FROM message_versions WHERE normalization_version=1"
    )
    for batch in rows.partitions(64):
        changes = [
            (text, i) for i, body, old in batch if (text := normalize(body)) != old
        ]
        if changes:
            conn.exec_driver_sql(
                "UPDATE message_versions SET normalized_text=? WHERE id=?", changes
            )
    conn.exec_driver_sql(trigger)


def downgrade():
    # The schema and v1 code point convention are unchanged. Keep corrected text.
    pass

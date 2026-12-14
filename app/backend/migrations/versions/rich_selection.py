"""Extend v1 text with source regions without moving existing anchors."""

from alembic import op

from selectable import selectable

revision = "0006"
down_revision = "0005"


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
        changes = []
        for key, body, old in batch:
            text = selectable(body)[0]
            if text != old:
                changes.append((text, key))
        if changes:
            conn.exec_driver_sql(
                "UPDATE message_versions SET normalized_text=? WHERE id=?", changes
            )
    conn.exec_driver_sql(trigger)


def downgrade():
    # Removing the suffix could invalidate rich anchors and child drafts.
    pass

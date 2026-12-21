"""Uniform account preferences and inert root branches awaiting a selection."""

import json

from alembic import context, op

revision = "0014"
down_revision = "0013"


def upgrade():
    from owned_library import convert_preferences

    sql = op.get_bind().exec_driver_sql
    args = context.config.attributes
    raw = sql("SELECT value_json FROM settings WHERE key='global'").scalar_one_or_none()
    preferences, report = convert_preferences(
        raw, args.get("directories"), legacy_id=args.get("legacy_id", "codex")
    )
    expected = args.get("expected_conversion")
    if expected is not None and report != expected:
        raise RuntimeError("The source settings or conversion count changed")
    sql("DELETE FROM settings")
    sql(
        "INSERT INTO settings(key,value_json) VALUES('global',?)",
        (json.dumps(preferences),),
    )

    sql("DROP TRIGGER required_harness")
    sql("DROP TRIGGER immutable_harness")
    sql("""CREATE TRIGGER required_harness BEFORE INSERT ON branches
        WHEN trim(NEW.harness_id)='' OR
            (NEW.harness_id IS NULL AND (NEW.parent_id IS NOT NULL
             OR NEW.next_model IS NOT NULL OR NEW.next_effort IS NOT NULL))
            OR EXISTS (SELECT 1 FROM branches b WHERE b.id=NEW.id
                       OR (NEW.parent_id IS NULL AND b.tree_id=NEW.tree_id AND b.parent_id IS NULL))
            OR EXISTS (SELECT 1 FROM branches b WHERE b.id=NEW.parent_id AND b.harness_id IS NULL)
        BEGIN SELECT RAISE(ABORT,'missing harness'); END""")
    sql("""CREATE TRIGGER immutable_harness BEFORE UPDATE OF harness_id,next_model,next_effort ON branches
        WHEN trim(NEW.harness_id)='' OR
            (NEW.harness_id IS NULL AND (OLD.harness_id IS NOT NULL OR NEW.parent_id IS NOT NULL
             OR NEW.next_model IS NOT NULL OR NEW.next_effort IS NOT NULL))
            OR (OLD.harness_id IS NOT NEW.harness_id AND (
                OLD.parent_id IS NOT NULL OR EXISTS (SELECT 1 FROM messages WHERE branch_id=OLD.id)))
        BEGIN SELECT RAISE(ABORT,'immutable harness'); END""")
    for suffix, action in (("insert", "INSERT"), ("move", "UPDATE OF branch_id")):
        sql(f"""CREATE TRIGGER message_harness_{suffix} BEFORE {action} ON messages
            WHEN NOT EXISTS (SELECT 1 FROM branches b WHERE b.id=NEW.branch_id AND b.harness_id IS NOT NULL)
            BEGIN SELECT RAISE(ABORT,'missing harness'); END""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

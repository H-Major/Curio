"""Allow selecting the root Harness until the first question is recorded."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("DROP TRIGGER immutable_harness")
    op.execute("""CREATE TRIGGER immutable_harness BEFORE UPDATE OF harness_id ON branches
        WHEN OLD.harness_id IS NOT NEW.harness_id AND (
            coalesce(NEW.harness_id,'')='' OR OLD.parent_id IS NOT NULL
            OR EXISTS (SELECT 1 FROM messages WHERE branch_id=OLD.id)
        ) BEGIN SELECT RAISE(ABORT,'immutable harness'); END""")


def downgrade():
    op.execute("DROP TRIGGER immutable_harness")
    op.execute("""CREATE TRIGGER immutable_harness BEFORE UPDATE OF harness_id ON branches
        WHEN OLD.harness_id IS NOT NEW.harness_id
        BEGIN SELECT RAISE(ABORT,'immutable harness'); END""")

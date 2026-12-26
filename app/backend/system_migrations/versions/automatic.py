"""Keep automatic adoption separate from manual selection and explicit opt-outs."""

from alembic import op

revision = "s0006"
down_revision = "s0005"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql("""CREATE TABLE harness_auto(
        harness_id TEXT PRIMARY KEY REFERENCES harness_policy,
        stopped INTEGER NOT NULL DEFAULT 0 CHECK(stopped IN (0,1)),
        notice INTEGER NOT NULL DEFAULT 0 CHECK(notice IN (0,1)),
        failure TEXT,
        personal_revision INTEGER
    ) STRICT""")
    # Prior explicit disable, uninstall and detach operations survive an upgrade.
    sql("""INSERT INTO harness_auto(harness_id,stopped)
           SELECT p.harness_id,
             EXISTS (SELECT 1 FROM audit_events WHERE event='site.offline_restore')
             OR (NOT p.enabled AND p.revision>1 AND (
                 p.program_state IS NULL OR NOT json_valid(p.program_state)
                 OR json_extract(p.program_state,'$.pins.cli.path') IS NULL
                 OR EXISTS (SELECT 1 FROM audit_events WHERE target_id=p.harness_id
                     AND event IN ('harness.disable','program.uninstall') AND result='ok')
             ))
           FROM harness_policy p""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

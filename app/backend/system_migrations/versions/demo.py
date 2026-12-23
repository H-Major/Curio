"""Independent experience access, no initial login or model authorizations."""

from alembic import op

revision = "s0005"
down_revision = "s0004"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql("""ALTER TABLE users ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0
           CHECK(is_demo=0 OR (is_demo=1 AND role='user' AND state IN ('provisioning','active')))""")
    sql("CREATE UNIQUE INDEX only_demo ON users(is_demo) WHERE is_demo=1")
    sql("""CREATE TRIGGER fixed_demo BEFORE UPDATE OF is_demo ON users
           WHEN NEW.is_demo!=OLD.is_demo BEGIN SELECT raise(abort,'immutable identity'); END""")
    sql("""CREATE TRIGGER keep_demo BEFORE DELETE ON users WHEN OLD.is_demo=1
           BEGIN SELECT raise(abort,'shared workspace required'); END""")
    sql("""ALTER TABLE system_policy ADD COLUMN demo_link_nonce BLOB
           CHECK(demo_link_nonce IS NULL OR length(demo_link_nonce)=32)""")
    sql(
        "ALTER TABLE system_policy ADD COLUMN demo_epoch INTEGER NOT NULL DEFAULT 1 CHECK(demo_epoch>=1)"
    )
    sql("""ALTER TABLE system_policy ADD COLUMN demo_enabled INTEGER NOT NULL DEFAULT 0
           CHECK(demo_enabled=0 OR (demo_enabled=1 AND demo_link_nonce IS NOT NULL
           AND sandbox_mode='auto' AND ever_multi_user=1))""")
    sql("""CREATE TABLE demo_harnesses(
           harness_id TEXT PRIMARY KEY REFERENCES harness_policy(harness_id),
           enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
           revision INTEGER NOT NULL CHECK(revision>=1)) STRICT""")
    sql("""CREATE TABLE demo_models(
           grant_id TEXT PRIMARY KEY,
           harness_id TEXT NOT NULL REFERENCES demo_harnesses(harness_id),
           owner_id TEXT NOT NULL REFERENCES users(id),
           connection_id TEXT NOT NULL, selection_id TEXT NOT NULL,
           binding_digest TEXT NOT NULL UNIQUE, model_label TEXT NOT NULL,
           enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
           revision INTEGER NOT NULL CHECK(revision>=1)) STRICT""")
    sql("CREATE INDEX demo_selected ON demo_models(harness_id,enabled)")
    sql("CREATE INDEX demo_source ON demo_models(owner_id,harness_id,connection_id)")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

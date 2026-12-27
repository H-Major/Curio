"""Keep the administrator and demo identities. Journal obsolete homes for cleanup."""

from alembic import op

revision = "s0007"
down_revision = "s0006"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    # Keep the policy revision monotone and reject links issued before native
    # execution. The policy row is also created during fresh, pre-claim setup.
    sql("""CREATE TABLE personal_policy(
        id INTEGER PRIMARY KEY CHECK(id=1),
        domains_digest BLOB CHECK(domains_digest IS NULL OR length(domains_digest)=32),
        public_access_enabled INTEGER NOT NULL DEFAULT 0 CHECK(public_access_enabled IN (0,1)),
        access_epoch INTEGER NOT NULL DEFAULT 1 CHECK(access_epoch>=1),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
        demo_link_nonce BLOB CHECK(demo_link_nonce IS NULL OR length(demo_link_nonce)=32),
        demo_epoch INTEGER NOT NULL DEFAULT 1 CHECK(demo_epoch>=1),
        demo_enabled INTEGER NOT NULL DEFAULT 0 CHECK(demo_enabled=0 OR
            (demo_enabled=1 AND demo_link_nonce IS NOT NULL))
    ) STRICT""")
    sql("""INSERT INTO personal_policy(
        id,domains_digest,public_access_enabled,access_epoch,revision,demo_epoch)
        SELECT id,domains_digest,public_access_enabled,access_epoch,
               revision + EXISTS(SELECT 1 FROM users),
               demo_epoch + EXISTS(SELECT 1 FROM users WHERE is_demo=1)
        FROM system_policy""")
    sql("DROP TABLE system_policy")
    sql("ALTER TABLE personal_policy RENAME TO system_policy")
    sql("""CREATE TRIGGER keep_policy BEFORE DELETE ON system_policy
        BEGIN SELECT raise(abort,'policy required'); END""")
    sql("""CREATE TRIGGER require_demo BEFORE UPDATE OF demo_enabled ON system_policy
        WHEN NEW.demo_enabled=1 AND NOT EXISTS(SELECT 1 FROM users WHERE is_demo=1)
        BEGIN SELECT raise(abort,'missing demo'); END""")
    sql("DROP TABLE invitations")
    sql("DROP TABLE recovery_codes")
    sql(
        "DELETE FROM web_sessions WHERE user_id IN (SELECT id FROM users WHERE role='user')"
    )
    sql("""CREATE TRIGGER personal_only BEFORE INSERT ON users
        WHEN NEW.role='user' AND NEW.is_demo=0
        BEGIN SELECT raise(abort,'ordinary accounts retired'); END""")
    # A published account always owns a library. A pending installation might
    # only have a private scratch tree, or may already have been published.
    # Retain its stage and receipt until the offline cleanup has checked both.
    sql("""UPDATE maintenance_jobs SET kind='purge', source_version='provision:'||stage,
              stage='draining'
        WHERE kind='provision' AND user_id IN (
        SELECT id FROM users WHERE role='user' AND is_demo=0 AND state='provisioning')""")
    sql("""INSERT INTO maintenance_jobs(user_id,kind,stage)
        SELECT id,'purge','draining' FROM users WHERE role='user' AND is_demo=0
        AND state IN ('active','disabled','pending_delete')""")
    sql("""UPDATE users SET state='purging',delete_after=0,
        auth_epoch=auth_epoch+1,task_epoch=task_epoch+1,revision=revision+1
        WHERE role='user' AND is_demo=0 AND state!='purging'""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")

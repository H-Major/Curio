"""Site-level users, credentials and policy. All times are UTC epoch seconds."""

from alembic import context, op

revision = "s0001"
down_revision = None


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql("""CREATE TABLE instance(
        id INTEGER PRIMARY KEY CHECK(id=1),
        secret_digest BLOB NOT NULL CHECK(length(secret_digest)=32),
        legacy INTEGER NOT NULL CHECK(legacy IN (0,1))
    ) STRICT""")
    sql("""CREATE TABLE system_policy(
        id INTEGER PRIMARY KEY CHECK(id=1),
        user_access_enabled INTEGER NOT NULL DEFAULT 0 CHECK(user_access_enabled IN (0,1)),
        domains_digest BLOB CHECK(domains_digest IS NULL OR length(domains_digest)=32),
        public_access_enabled INTEGER NOT NULL DEFAULT 0 CHECK(public_access_enabled IN (0,1)),
        ever_multi_user INTEGER NOT NULL DEFAULT 0 CHECK(ever_multi_user IN (0,1)),
        sandbox_mode TEXT NOT NULL DEFAULT 'auto' CHECK(sandbox_mode IN ('auto','off')),
        download_source TEXT NOT NULL DEFAULT 'domestic_first' CHECK(download_source IN ('domestic_first','official')),
        access_epoch INTEGER NOT NULL DEFAULT 1 CHECK(access_epoch>=1),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
        CHECK(user_access_enabled=0 OR (sandbox_mode='auto' AND ever_multi_user=1))
    ) STRICT""")
    sql("""CREATE TRIGGER irreversible_isolation BEFORE UPDATE OF ever_multi_user
        ON system_policy WHEN NEW.ever_multi_user < OLD.ever_multi_user
        BEGIN SELECT raise(abort,'isolation required'); END""")
    sql("""CREATE TRIGGER keep_policy BEFORE DELETE ON system_policy
        BEGIN SELECT raise(abort,'policy required'); END""")
    sql("""CREATE TABLE deleted_users(
        user_id TEXT PRIMARY KEY, deleted_at REAL NOT NULL
    ) STRICT""")
    sql("""CREATE TABLE users(
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL,
        email_key TEXT NOT NULL UNIQUE CHECK(email_key=lower(email)),
        password_hash TEXT NOT NULL CHECK(length(password_hash)>0),
        role TEXT NOT NULL CHECK(role IN ('admin','user')),
        state TEXT NOT NULL CHECK(state IN ('provisioning','active','disabled','pending_delete','purging')),
        auth_epoch INTEGER NOT NULL DEFAULT 1 CHECK(auth_epoch>=1),
        task_epoch INTEGER NOT NULL DEFAULT 1 CHECK(task_epoch>=1),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
        created_at REAL NOT NULL,
        password_changed_at REAL NOT NULL,
        delete_after REAL,
        CHECK((state IN ('pending_delete','purging'))=(delete_after IS NOT NULL)),
        CHECK(role!='admin' OR state IN ('provisioning','active'))
    ) STRICT""")
    sql("CREATE UNIQUE INDEX only_admin ON users(role) WHERE role='admin'")
    sql("CREATE INDEX users_due ON users(state,delete_after)")
    sql("CREATE INDEX users_page ON users(created_at,id)")
    sql("""CREATE TRIGGER fixed_user BEFORE UPDATE OF id,role ON users
        WHEN OLD.id!=NEW.id OR OLD.role!=NEW.role
        BEGIN SELECT raise(abort,'immutable identity'); END""")
    sql("""CREATE TRIGGER keep_admin BEFORE DELETE ON users WHEN OLD.role='admin'
        BEGIN SELECT raise(abort,'administrator required'); END""")
    sql("""CREATE TRIGGER reject_deleted_user BEFORE INSERT ON users
        WHEN EXISTS(SELECT 1 FROM deleted_users WHERE user_id=NEW.id)
        BEGIN SELECT raise(abort,'deleted identity'); END""")
    sql("""CREATE TABLE web_sessions(
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        access_digest BLOB UNIQUE NOT NULL CHECK(length(access_digest)=32),
        refresh_digest BLOB UNIQUE NOT NULL CHECK(length(refresh_digest)=32),
        generation INTEGER NOT NULL DEFAULT 1 CHECK(generation>=1),
        auth_epoch INTEGER NOT NULL CHECK(auth_epoch>=1),
        access_epoch INTEGER NOT NULL CHECK(access_epoch>=1),
        remember INTEGER NOT NULL CHECK(remember IN (0,1)),
        entry TEXT NOT NULL CHECK(entry IN ('local','public')),
        site TEXT NOT NULL,
        device TEXT NOT NULL,
        created_at REAL NOT NULL,
        last_active_at REAL NOT NULL,
        reauth_at REAL NOT NULL,
        access_expires_at REAL NOT NULL,
        idle_expires_at REAL NOT NULL,
        absolute_expires_at REAL NOT NULL,
        revoked_at REAL,
        revoke_reason TEXT
    ) STRICT""")
    sql("CREATE INDEX user_devices ON web_sessions(user_id,revoked_at)")
    sql("CREATE INDEX session_expiry ON web_sessions(absolute_expires_at)")
    sql("""CREATE TABLE spent_refresh(
        digest BLOB PRIMARY KEY CHECK(length(digest)=32),
        session_id TEXT NOT NULL REFERENCES web_sessions(id) ON DELETE CASCADE,
        generation INTEGER NOT NULL CHECK(generation>=1),
        rotated_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        UNIQUE(session_id,generation)
    ) STRICT""")
    sql("CREATE INDEX spent_expiry ON spent_refresh(expires_at)")
    sql("""CREATE TABLE invitations(
        id TEXT PRIMARY KEY,
        digest BLOB UNIQUE NOT NULL CHECK(length(digest)=32),
        issuer_id TEXT NOT NULL REFERENCES users(id),
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL CHECK(expires_at>created_at),
        access_epoch INTEGER NOT NULL CHECK(access_epoch>=1),
        used_at REAL,
        used_by TEXT REFERENCES users(id) ON DELETE SET NULL,
        revoked_at REAL,
        CHECK(used_at IS NULL OR revoked_at IS NULL),
        CHECK(used_at IS NOT NULL OR used_by IS NULL)
    ) STRICT""")
    sql("CREATE INDEX invitation_page ON invitations(created_at,id)")
    sql("""CREATE INDEX unused_invitations ON invitations(expires_at)
        WHERE used_at IS NULL AND revoked_at IS NULL""")
    sql("""CREATE TABLE recovery_codes(
        id TEXT PRIMARY KEY,
        digest BLOB UNIQUE NOT NULL CHECK(length(digest)=32),
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        issuer_id TEXT NOT NULL REFERENCES users(id),
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL CHECK(expires_at>created_at),
        auth_epoch INTEGER NOT NULL CHECK(auth_epoch>=1),
        access_epoch INTEGER NOT NULL CHECK(access_epoch>=1),
        used_at REAL,
        revoked_at REAL,
        CHECK(issuer_id!=user_id),
        CHECK(used_at IS NULL OR revoked_at IS NULL)
    ) STRICT""")
    for table in ("invitations", "recovery_codes"):
        sql(f"""CREATE TRIGGER {table}_issuer BEFORE INSERT ON {table}
            WHEN NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.issuer_id AND role='admin')
            BEGIN SELECT raise(abort,'invalid issuer'); END""")
    sql("""CREATE UNIQUE INDEX one_recovery ON recovery_codes(user_id)
        WHERE used_at IS NULL AND revoked_at IS NULL""")
    sql("CREATE INDEX recovery_expiry ON recovery_codes(expires_at)")
    sql("""CREATE TABLE harness_policy(
        harness_id TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1)
    ) STRICT""")
    sql("""CREATE TABLE allowed_endpoints(
        endpoint_id TEXT PRIMARY KEY,
        harness_id TEXT NOT NULL REFERENCES harness_policy(harness_id)
            CHECK(harness_id IN ('opencode','dsh')),
        base_url TEXT NOT NULL CHECK(base_url GLOB 'https://?*'
            AND base_url NOT GLOB '*[@?#]*'),
        enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
        UNIQUE(harness_id,base_url)
    ) STRICT""")
    sql("""CREATE TABLE audit_events(
        id TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        event TEXT NOT NULL,
        result TEXT NOT NULL,
        actor_id TEXT,
        target_id TEXT,
        request_id TEXT NOT NULL
    ) STRICT""")
    sql("CREATE INDEX audit_page ON audit_events(created_at,id)")
    sql("CREATE INDEX audit_actor ON audit_events(actor_id,created_at)")
    sql("""CREATE TABLE maintenance_jobs(
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('provision','upgrade','restore','purge')),
        stage TEXT NOT NULL CHECK(length(stage)>0),
        source_version TEXT,
        manifest_ref TEXT,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
        next_retry_at REAL,
        error_code TEXT,
        PRIMARY KEY(user_id,kind)
    ) STRICT""")
    sql("CREATE INDEX job_retry ON maintenance_jobs(next_retry_at)")

    initial = context.config.attributes
    sql(
        "INSERT INTO instance VALUES(1,?,?)",
        (initial["secret_digest"], initial["legacy"]),
    )
    sql(
        "INSERT INTO system_policy(id,sandbox_mode,download_source) VALUES(1,?,?)",
        initial["sandbox_preferences"],
    )
    sql(
        "INSERT INTO harness_policy(harness_id) VALUES(?)",
        [(h,) for h in ("codex", "opencode", "antigravity", "dsh")],
    )


def downgrade():
    raise RuntimeError("Restore an authorized, consistent offline backup")

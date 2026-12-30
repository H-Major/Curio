CREATE TABLE site(id INTEGER PRIMARY KEY CHECK(id=1),site_id TEXT NOT NULL UNIQUE,
    origin TEXT NOT NULL,schema_version INTEGER NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,applied_at INTEGER NOT NULL);
CREATE TABLE plans(id TEXT PRIMARY KEY,relay_slots INTEGER NOT NULL CHECK(relay_slots>0),
    monthly_bytes INTEGER NOT NULL CHECK(monthly_bytes>0),
    overage_bytes_per_second INTEGER NOT NULL CHECK(overage_bytes_per_second>0),
    revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE invites(id TEXT PRIMARY KEY,digest BLOB NOT NULL UNIQUE,batch TEXT NOT NULL,
    note TEXT,plan_id TEXT NOT NULL REFERENCES plans(id),max_uses INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK(used BETWEEN 0 AND max_uses),
    expires_at INTEGER,revoked_at INTEGER,created_at INTEGER NOT NULL);
CREATE INDEX invite_batch ON invites(batch,revoked_at);
CREATE TABLE accounts(id TEXT PRIMARY KEY,discovery_tag TEXT NOT NULL UNIQUE,
    plan_id TEXT NOT NULL REFERENCES plans(id),
    status TEXT NOT NULL CHECK(status IN ('active','relay_paused','banned')),
    revision INTEGER NOT NULL DEFAULT 1,revocation_revision INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL);
CREATE TABLE enrollments(enrollment_id TEXT PRIMARY KEY,invite_id TEXT REFERENCES invites(id),
    account_id TEXT NOT NULL UNIQUE REFERENCES accounts(id),request_digest BLOB NOT NULL,
    created_at INTEGER NOT NULL);
CREATE INDEX enrollment_invite ON enrollments(invite_id,account_id);
CREATE TABLE credentials(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL CHECK(kind IN ('pass','recovery')),digest BLOB NOT NULL UNIQUE,
    created_at INTEGER NOT NULL,revoked_at INTEGER);
CREATE INDEX account_credentials ON credentials(account_id,kind);
CREATE TABLE logins(id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES accounts(id),
    token_digest BLOB NOT NULL UNIQUE,client TEXT NOT NULL CHECK(client IN ('web','node')),
    context_id TEXT UNIQUE,credential_id TEXT REFERENCES credentials(id),created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,revoked_at INTEGER);
CREATE INDEX account_logins ON logins(account_id,revoked_at);
CREATE INDEX login_expiry ON logins(expires_at);
CREATE TABLE browser_codes(digest BLOB PRIMARY KEY,login_id TEXT NOT NULL REFERENCES logins(id),
    target_machine_id TEXT,expires_at INTEGER NOT NULL,consumed_at INTEGER);
CREATE INDEX code_expiry ON browser_codes(expires_at);
CREATE TABLE usage_month(account_id TEXT NOT NULL REFERENCES accounts(id),month TEXT NOT NULL,
    up_bytes INTEGER NOT NULL CHECK(up_bytes>=0),down_bytes INTEGER NOT NULL CHECK(down_bytes>=0),
    revision INTEGER NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(account_id,month));
CREATE TABLE usage_cursor(writer_id TEXT PRIMARY KEY,last_batch INTEGER NOT NULL,updated_at INTEGER NOT NULL);

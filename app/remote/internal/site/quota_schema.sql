ALTER TABLE plans ADD COLUMN daily_bytes INTEGER NOT NULL DEFAULT 0 CHECK(daily_bytes>=0);
ALTER TABLE plans ADD COLUMN normal_bytes_per_second INTEGER NOT NULL DEFAULT 0 CHECK(normal_bytes_per_second>=0);
CREATE TABLE usage_day(account_id TEXT NOT NULL REFERENCES accounts(id),day TEXT NOT NULL,
    up_bytes INTEGER NOT NULL CHECK(up_bytes>=0),down_bytes INTEGER NOT NULL CHECK(down_bytes>=0),
    revision INTEGER NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(account_id,day));

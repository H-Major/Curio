-- r0003 has no mapping from an anonymous pass to a named user. Preserve
-- invitation counters, shared plans, the operator and the station identity.
DELETE FROM browser_codes;
DELETE FROM logins;
DELETE FROM credentials;
DELETE FROM enrollments;
DELETE FROM usage_month;
DELETE FROM usage_cursor;
DELETE FROM accounts;
-- Only per-user overrides have UUID names (shared plan IDs have <=32 bytes).
DELETE FROM plans WHERE length(id)=36;

ALTER TABLE logins DROP COLUMN credential_id;
DROP TABLE credentials;
ALTER TABLE accounts ADD COLUMN username TEXT COLLATE NOCASE NOT NULL;
ALTER TABLE accounts ADD COLUMN password_hash BLOB NOT NULL;
CREATE UNIQUE INDEX account_username ON accounts(username);

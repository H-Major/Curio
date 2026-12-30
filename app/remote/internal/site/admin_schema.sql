CREATE TABLE administrator (
  id INTEGER PRIMARY KEY CHECK(id=1),
  username TEXT NOT NULL DEFAULT '',
  password BLOB,
  bootstrap BLOB,
  expires INTEGER NOT NULL,
  claimed INTEGER NOT NULL CHECK(claimed IN (0,1)),
  CHECK ((username='' AND password IS NULL AND bootstrap IS NOT NULL AND length(bootstrap)=32 AND expires>0)
      OR (username<>'' AND password IS NOT NULL AND bootstrap IS NULL AND expires=0 AND claimed=1))
);
CREATE TABLE admin_events (
  id INTEGER PRIMARY KEY, at INTEGER NOT NULL, source TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT NOT NULL, summary TEXT NOT NULL, result TEXT NOT NULL
);

CREATE TABLE issue_threads (
  repo TEXT NOT NULL,
  issue_number INTEGER NOT NULL,
  thread_id TEXT NOT NULL UNIQUE,
  last_synced_message_id TEXT,
  status TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (repo, issue_number)
);

CREATE TABLE processed_events (
  event_key TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE cron_leases (
  lease_name TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);

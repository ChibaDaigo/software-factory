CREATE TABLE ai_daily_usage (
  day_utc TEXT PRIMARY KEY,
  neurons_used INTEGER NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

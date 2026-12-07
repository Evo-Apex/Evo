-- 给已有的 evo-community 加选手设置表。可重复执行，和 schema.sql 保持一致。
CREATE TABLE IF NOT EXISTS player_settings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id TEXT NOT NULL,
  player_id TEXT NOT NULL,
  input TEXT NOT NULL CHECK (input IN ('mnk', 'controller')),
  values_json TEXT NOT NULL CHECK (json_valid(values_json) AND json_type(values_json) = 'object'),
  source_url TEXT NOT NULL,
  source_date TEXT NOT NULL,
  source_time TEXT NOT NULL DEFAULT '',
  review TEXT NOT NULL DEFAULT 'pending' CHECK (review IN ('pending', 'approved', 'rejected', 'hidden')),
  review_reason TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS player_settings_account ON player_settings (account_id, id);
CREATE INDEX IF NOT EXISTS player_settings_pending ON player_settings (account_id) WHERE review = 'pending';
CREATE INDEX IF NOT EXISTS player_settings_review ON player_settings (review, id);
CREATE INDEX IF NOT EXISTS player_settings_public ON player_settings (player_id, input, source_date DESC, id DESC)
  WHERE review = 'approved';
CREATE UNIQUE INDEX IF NOT EXISTS player_settings_evidence
  ON player_settings (account_id, player_id, input, values_json, source_url, source_date, source_time)
  WHERE review IN ('pending', 'approved');

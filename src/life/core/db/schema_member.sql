-- members/<id>.db: one family member's own data (DESIGN 4 "가족", docs/impl/10-core.md 2.1).
-- Opened with me.db (the family's database) attached as `family`; a table of the same name must
-- never exist in both files, except kv (this one holds the member's settings).
-- item_id columns refer to policy.db items.id. The shapes are those of me.db version 5.

-- One row per known personal profile field. A missing row means "unknown". The household fields
-- (life.core.profile.fields.HOUSEHOLD_KEYS) live in the family's `household` table.
CREATE TABLE IF NOT EXISTS profile (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user','question','chat','app')),
  updated_at TEXT NOT NULL
);

-- Questions the bot asks when a verdict needs a missing profile value.
CREATE TABLE IF NOT EXISTS questions (
  id          INTEGER PRIMARY KEY,
  field_key   TEXT,
  text        TEXT NOT NULL,
  why         TEXT,
  item_id     INTEGER,
  status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','dismissed')),
  answer_json TEXT,
  created_at  TEXT NOT NULL,
  answered_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_questions_status ON questions(status);

-- LLM-internal watch notes ("POINT"), one per profile state.
CREATE TABLE IF NOT EXISTS points (
  id           INTEGER PRIMARY KEY,
  profile_hash TEXT NOT NULL UNIQUE,
  content_md   TEXT NOT NULL,
  created_at   TEXT NOT NULL
);

-- Verdict for one item version (see schema_me.sql and docs/impl/32-apps-benefits-pipeline.md, match).
CREATE TABLE IF NOT EXISTS matches (
  id           INTEGER PRIMARY KEY,
  item_id      INTEGER NOT NULL,
  item_version INTEGER NOT NULL,
  profile_hash TEXT NOT NULL,
  deps_json    TEXT NOT NULL DEFAULT '{}',
  verdict      TEXT NOT NULL CHECK (verdict IN ('해당','불확실','정보부족','비해당')),
  stage        TEXT NOT NULL CHECK (stage IN ('prefilter','triage','llm')),
  headline     TEXT,
  why          TEXT NOT NULL,
  todo_json    TEXT NOT NULL DEFAULT '[]',
  missing_json TEXT NOT NULL DEFAULT '[]',
  importance   INTEGER NOT NULL DEFAULT 2 CHECK (importance IN (1,2,3)),
  unverified   INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  tags_json    TEXT,
  UNIQUE (item_id, item_version)
);
CREATE INDEX IF NOT EXISTS idx_matches_verdict ON matches(verdict, created_at);

-- First pass over catalog items with the fast model: keep (judge it) or drop.
CREATE TABLE IF NOT EXISTS triage (
  id           INTEGER PRIMARY KEY,
  item_id      INTEGER NOT NULL,
  item_version INTEGER NOT NULL,
  keep         INTEGER NOT NULL,
  why          TEXT NOT NULL,
  deps_json    TEXT NOT NULL DEFAULT '{}',
  created_at   TEXT NOT NULL,
  UNIQUE (item_id, item_version)
);

-- What the member did with an item.
CREATE TABLE IF NOT EXISTS item_states (
  item_id      INTEGER PRIMARY KEY,
  state        TEXT NOT NULL CHECK (state IN ('done','ignored','later','using')),
  snooze_until TEXT,
  until_day    TEXT,
  updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS briefings (
  id          INTEGER PRIMARY KEY,
  day         TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'daily' CHECK (kind IN ('daily','weekly')),
  title       TEXT NOT NULL,
  body_json   TEXT NOT NULL,
  entry_count INTEGER NOT NULL,
  notify_count INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  pushed_at   TEXT,
  UNIQUE (day, kind)
);

-- Questions the member asks the bot.
CREATE TABLE IF NOT EXISTS asks (
  id          INTEGER PRIMARY KEY,
  question    TEXT NOT NULL,
  item_id     INTEGER,
  status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','error')),
  answer_json TEXT,
  error       TEXT,
  created_at  TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_asks_status ON asks(status);

-- The member's settings (theme, first screen, hidden kinds, the day of the last morning push).
CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);

-- 먼저 말 거는 비서 (life/assistant/suggest/nudge.py, docs/APP_CONTAINER.md 7): one row per message the
-- assistant sent first (an intro, or a bundle of 1-3 items), the items with the member's reaction,
-- and the topics the member cares about (each with their own words as its quote).
CREATE TABLE IF NOT EXISTS nudges (
  id          INTEGER PRIMARY KEY,
  day         TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'bundle' CHECK (kind IN ('intro','bundle')),
  intro       TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  pushed      INTEGER NOT NULL DEFAULT 0,
  seen_at     TEXT,
  answered_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_nudges_day ON nudges(day);
CREATE TABLE IF NOT EXISTS nudge_items (
  id         INTEGER PRIMARY KEY,
  nudge_id   INTEGER NOT NULL REFERENCES nudges(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL,
  topic      TEXT NOT NULL,
  title      TEXT NOT NULL,
  body       TEXT NOT NULL,
  why        TEXT NOT NULL DEFAULT '',
  say        TEXT,
  url        TEXT,
  score      REAL NOT NULL,
  reaction   TEXT CHECK (reaction IN ('acted','liked','dismissed')),
  reacted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_nudge_items_topic ON nudge_items(topic);
CREATE TABLE IF NOT EXISTS member_interests (
  topic      TEXT PRIMARY KEY,
  strength   REAL NOT NULL,
  quote      TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

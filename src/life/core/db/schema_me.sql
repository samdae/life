-- me.db: personal data of the single user. Never copy rows from here into policy.db.
-- item_id columns refer to policy.db items.id. There are no cross-database foreign keys.
-- The schema version is tracked with PRAGMA user_version (managed by life/core/db/conn.py).

-- One row per known profile field. A missing row means "unknown".
CREATE TABLE IF NOT EXISTS profile (
  key        TEXT PRIMARY KEY,                      -- a key from life.core.profile.fields
  value_json TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user','question')),
  updated_at TEXT NOT NULL
);

-- Questions the bot asks when a verdict needs a missing profile value.
CREATE TABLE IF NOT EXISTS questions (
  id          INTEGER PRIMARY KEY,
  field_key   TEXT,                                 -- profile field to fill, when it maps to the dictionary
  text        TEXT NOT NULL,
  why         TEXT,                                 -- which item needs it, in Korean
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

-- Verdict for one item version. A row stays valid while the profile values in deps_json are
-- unchanged, so a profile change re-judges only the items that depended on the changed fields.
CREATE TABLE IF NOT EXISTS matches (
  id           INTEGER PRIMARY KEY,
  item_id      INTEGER NOT NULL,
  item_version INTEGER NOT NULL,
  profile_hash TEXT NOT NULL,                       -- profile state when the verdict was made (informational)
  deps_json    TEXT NOT NULL DEFAULT '{}',          -- {profile key: value the verdict rested on, null = unknown}
  verdict      TEXT NOT NULL CHECK (verdict IN ('해당','불확실','정보부족','비해당')),
  stage        TEXT NOT NULL CHECK (stage IN ('prefilter','llm')),
  headline     TEXT,                                -- one line shown in the briefing
  why          TEXT NOT NULL,
  todo_json    TEXT NOT NULL DEFAULT '[]',          -- [{text, due, documents:[...], unverified}]
  missing_json TEXT NOT NULL DEFAULT '[]',          -- [{field, question}]
  importance   INTEGER NOT NULL DEFAULT 2 CHECK (importance IN (1,2,3)),
  unverified   INTEGER NOT NULL DEFAULT 0,          -- 1 when a quoted claim could not be verified
  created_at   TEXT NOT NULL,
  UNIQUE (item_id, item_version)
);
CREATE INDEX IF NOT EXISTS idx_matches_verdict ON matches(verdict, created_at);

-- What the user did with an item.
CREATE TABLE IF NOT EXISTS item_states (
  item_id      INTEGER PRIMARY KEY,
  state        TEXT NOT NULL CHECK (state IN ('done','ignored','later')),
  snooze_until TEXT,                                -- YYYY-MM-DD, only for 'later'
  updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS briefings (
  id          INTEGER PRIMARY KEY,
  day         TEXT NOT NULL,                        -- local date YYYY-MM-DD (Asia/Seoul)
  kind        TEXT NOT NULL DEFAULT 'daily' CHECK (kind IN ('daily','weekly')),
  title       TEXT NOT NULL,
  body_json   TEXT NOT NULL,
  entry_count INTEGER NOT NULL,
  notify_count INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  pushed_at   TEXT,
  UNIQUE (day, kind)
);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  id         INTEGER PRIMARY KEY,
  endpoint   TEXT NOT NULL UNIQUE,
  p256dh     TEXT NOT NULL,
  auth       TEXT NOT NULL,
  user_agent TEXT,
  created_at TEXT NOT NULL,
  last_ok_at TEXT,
  fail_count INTEGER NOT NULL DEFAULT 0
);

-- Questions the user asks the bot.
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

CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY,
  job         TEXT NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('running','ok','partial','error')),
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  stats_json  TEXT NOT NULL DEFAULT '{}',
  error       TEXT
);

-- Small app state: password hash, flags.
CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);

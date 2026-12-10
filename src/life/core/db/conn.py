"""SQLite connections for policy.db and me.db. See docs/impl/10-core.md section 2.1."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from life.core import config

_SCHEMA_DIR = Path(__file__).parent

# Migrations: {database: {target_version: sql script}}. Version 1 is the base schema in the
# schema_*.sql files; a new database is created at version 1 and then migrated like an old one.
_POLICY_2 = """
-- Catalog sources (정부24 공공서비스): one row per listed service, kept up to date every day.
-- An item is made from an entry only when the entry may concern the owner (pipeline/catalog.py).
CREATE TABLE IF NOT EXISTS catalog_entries (
  id            INTEGER PRIMARY KEY,
  source_id     INTEGER NOT NULL REFERENCES sources(id),
  ext_id        TEXT NOT NULL,                      -- the service id at the source
  title         TEXT NOT NULL,
  agency        TEXT,
  agency_type   TEXT,                               -- 중앙행정기관, 시군구, 광역시도, 교육청, ...
  agency_code   TEXT,
  user_kinds    TEXT,                               -- as received, e.g. '개인||가구'
  views         INTEGER NOT NULL DEFAULT 0,
  fields_json   TEXT NOT NULL,                      -- the service as received
  conds_json    TEXT NOT NULL DEFAULT '{}',         -- support condition codes as received
  content_hash  TEXT NOT NULL,                      -- over the fields that matter (not views, not times)
  first_seen_at TEXT NOT NULL,
  last_seen_at  TEXT NOT NULL,
  changed_at    TEXT NOT NULL,
  gone_at       TEXT,                               -- set when the service is no longer listed
  item_id       INTEGER REFERENCES items(id),
  item_hash     TEXT,                               -- content_hash the item was last made from
  UNIQUE (source_id, ext_id)
);
CREATE INDEX IF NOT EXISTS idx_catalog_item ON catalog_entries(item_id);

-- Lines the extraction has already read (sha256 of the normalized line). A section whose new
-- lines are all here is not read again.
CREATE TABLE IF NOT EXISTS seen_lines (
  hash       TEXT PRIMARY KEY,
  section_id INTEGER
);
"""

_ME_2 = """
CREATE TABLE matches_v2 (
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
  UNIQUE (item_id, item_version)
);
INSERT INTO matches_v2 SELECT * FROM matches;
DROP TABLE matches;
ALTER TABLE matches_v2 RENAME TO matches;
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
"""

_ME_3 = """
BEGIN;
-- Profile values may now come from the chat or from an app's profile link (confirmed by the owner).
CREATE TABLE profile_v3 (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user','question','chat','app')),
  updated_at TEXT NOT NULL
);
INSERT INTO profile_v3 (key, value_json, source, updated_at)
  SELECT key, value_json, source, updated_at FROM profile;
DROP TABLE profile;
ALTER TABLE profile_v3 RENAME TO profile;

-- 'using': a benefit the owner keeps using or receiving. until_day: for 'using' the last day it
-- can be used, for 'done' the day the item comes back (a yearly step). snooze_until is for 'later'.
CREATE TABLE item_states_v3 (
  item_id      INTEGER PRIMARY KEY,
  state        TEXT NOT NULL CHECK (state IN ('done','ignored','later','using')),
  snooze_until TEXT,
  until_day    TEXT,
  updated_at   TEXT NOT NULL
);
INSERT INTO item_states_v3 (item_id, state, snooze_until, updated_at)
  SELECT item_id, state, snooze_until, updated_at FROM item_states;
DROP TABLE item_states;
ALTER TABLE item_states_v3 RENAME TO item_states;

-- Grade facts and use pattern of a shown verdict (pipeline/classify.py).
ALTER TABLE matches ADD COLUMN tags_json TEXT;

-- The home chat: one row per message the owner sends.
CREATE TABLE IF NOT EXISTS chat_turns (
  id           INTEGER PRIMARY KEY,
  message      TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','error')),
  reply_json   TEXT,
  applied_json TEXT,
  error        TEXT,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_chat_status ON chat_turns(status);

-- The owner's own apps: a spec drawn by common components, and its records.
CREATE TABLE IF NOT EXISTS apps (
  id             INTEGER PRIMARY KEY,
  name           TEXT NOT NULL,
  icon           TEXT NOT NULL DEFAULT '',
  spec_json      TEXT NOT NULL,
  prev_spec_json TEXT,
  status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_records (
  id          INTEGER PRIMARY KEY,
  app_id      INTEGER NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
  values_json TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_app_records_app ON app_records(app_id);
PRAGMA user_version=3;
COMMIT;
"""

_ME_4 = """
BEGIN;
-- An app's own screen (HTML written by the model, run in a sandboxed frame) and the one before it.
ALTER TABLE apps ADD COLUMN screen_html TEXT;
ALTER TABLE apps ADD COLUMN prev_screen_html TEXT;
-- An app keeps several kinds of records (collections); the records of a v3 app are its 'main' ones.
ALTER TABLE app_records ADD COLUMN collection TEXT NOT NULL DEFAULT 'main';
CREATE INDEX IF NOT EXISTS idx_app_records_collection ON app_records(app_id, collection);
-- What a running chat turn is doing now (an app build takes minutes).
ALTER TABLE chat_turns ADD COLUMN progress TEXT;
PRAGMA user_version=4;
COMMIT;
"""

_ME_5 = """
BEGIN;
-- An app is a project that can end: when the owner finishes it, the summary written then is kept
-- and the app is archived (it can still be read and asked about). remind: 0 turns off the
-- reminders of its coming dates (life/assistant/briefing/remind.py).
ALTER TABLE apps ADD COLUMN finished_at TEXT;
ALTER TABLE apps ADD COLUMN summary_json TEXT;
ALTER TABLE apps ADD COLUMN remind INTEGER NOT NULL DEFAULT 1;
PRAGMA user_version=5;
COMMIT;
"""

OWNER_ID = 1  # the first member: the person who set life up, the family's admin

# Version 6: the family (DESIGN 4 "가족", docs/impl/10-core.md 2.1). The personal tables move to the first
# member's own file; me.db keeps what the family shares.
PERSONAL_TABLES = ("profile", "questions", "points", "matches", "triage", "item_states", "briefings",
                   "asks")
_FAMILY_6 = """
CREATE TABLE members (
  id             INTEGER PRIMARY KEY,
  name           TEXT NOT NULL,
  role           TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin','member')),
  status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','removed')),
  password_hash  TEXT,
  password_short INTEGER NOT NULL DEFAULT 0,
  session_epoch  INTEGER NOT NULL DEFAULT 0,
  created_at     TEXT NOT NULL,
  last_login_at  TEXT
);
-- Invitation links. Only a hash of the token is kept, the token itself is in the link alone.
CREATE TABLE invites (
  id          INTEGER PRIMARY KEY,
  token_hash  TEXT NOT NULL UNIQUE,
  name        TEXT NOT NULL,
  created_by  INTEGER NOT NULL,
  created_at  TEXT NOT NULL,
  expires_at  TEXT NOT NULL,
  used_at     TEXT,
  canceled_at TEXT,
  member_id   INTEGER
);
-- The profile fields the whole household shares (life.core.profile.fields.HOUSEHOLD_KEYS).
CREATE TABLE household (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'user' CHECK (source IN ('user','question','chat','app')),
  updated_at TEXT NOT NULL,
  updated_by INTEGER
);
-- 'done' / 'using' marks of each member, so the others see that a benefit is taken care of.
CREATE TABLE item_marks (
  member_id  INTEGER NOT NULL,
  item_id    INTEGER NOT NULL,
  state      TEXT NOT NULL CHECK (state IN ('done','using')),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (member_id, item_id)
);
ALTER TABLE apps ADD COLUMN owner_id INTEGER NOT NULL DEFAULT 1;
ALTER TABLE apps ADD COLUMN shared INTEGER NOT NULL DEFAULT 0;
ALTER TABLE app_records ADD COLUMN member_id INTEGER;
UPDATE app_records SET member_id = 1 WHERE member_id IS NULL;
ALTER TABLE chat_turns ADD COLUMN member_id INTEGER NOT NULL DEFAULT 1;
ALTER TABLE push_subscriptions ADD COLUMN member_id INTEGER NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS idx_chat_member ON chat_turns(member_id, id);
CREATE INDEX IF NOT EXISTS idx_push_member ON push_subscriptions(member_id);
"""
_PASSWORD_KV = ("password", "password_short")


def _columns(conn, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _remove_file(path: Path) -> None:
    for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm"), Path(str(path) + "-journal")):
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def _write_owner_file(family: sqlite3.Connection) -> None:
    """The owner's member file from the personal rows of a version 5 me.db, written under a
    temporary name and then put in place (a failed earlier attempt is replaced)."""
    from life.core.profile.fields import HOUSEHOLD_KEYS

    target = config.member_db_path(OWNER_ID)
    tmp = target.with_name(target.name + ".tmp")
    _remove_file(tmp)
    member = sqlite3.connect(str(tmp))
    try:
        member.executescript((_SCHEMA_DIR / "schema_member.sql").read_text(encoding="utf-8"))
        member.execute("PRAGMA user_version=1")
        for table in (*PERSONAL_TABLES, "kv"):
            cols = [c for c in _columns(family, table) if c in set(_columns(member, table))]
            rows = family.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
            if table == "profile":
                rows = [r for r in rows if r[cols.index("key")] not in HOUSEHOLD_KEYS]
            elif table == "kv":
                rows = [r for r in rows if r[cols.index("k")] not in _PASSWORD_KV]
            if rows:
                marks = ", ".join("?" for _ in cols)
                member.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({marks})",
                                   [tuple(r) for r in rows])
        member.commit()
    finally:
        member.close()
    _remove_file(target)
    tmp.replace(target)


def _me_6(family: sqlite3.Connection) -> None:
    from datetime import datetime, timezone

    from life.core.profile.fields import HOUSEHOLD_KEYS

    family.commit()
    family.execute("BEGIN IMMEDIATE")
    try:
        if family.execute("PRAGMA user_version").fetchone()[0] >= 6:  # another connection did it
            family.rollback()
            return
        _write_owner_file(family)
        kv = {r[0]: r[1] for r in family.execute("SELECT k, v FROM kv WHERE k IN (?, ?)", _PASSWORD_KV)}
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for statement in _FAMILY_6.split(";"):  # (no ';' in its comments)
            if statement.strip():
                family.execute(statement)
        family.execute("INSERT INTO members (id, name, role, password_hash, password_short, created_at) "
                       "VALUES (?, '나', 'admin', ?, ?, ?)",
                       (OWNER_ID, kv.get("password"), 1 if kv.get("password_short") == "1" else 0, now))
        keys = sorted(HOUSEHOLD_KEYS)
        family.execute(f"INSERT INTO household (key, value_json, source, updated_at, updated_by) "
                       f"SELECT key, value_json, source, updated_at, {OWNER_ID} FROM profile "
                       f"WHERE key IN ({', '.join('?' for _ in keys)})", keys)
        for table in PERSONAL_TABLES:
            family.execute(f"DROP TABLE {table}")
        family.execute("DELETE FROM kv")  # every row went to the owner's file or to members
        family.execute("PRAGMA user_version=6")
        family.commit()
    except BaseException:
        family.rollback()
        raise


_ME_7 = """
BEGIN;
-- Photos and documents sent with a chat message (life/assistant/chat/attach.py): a JSON list of
-- {n, kind, format, name, size, file, text_file, chars}; the files live under data/uploads.
ALTER TABLE chat_turns ADD COLUMN attachments_json TEXT;
PRAGMA user_version=7;
COMMIT;
"""

_ME_8 = """
BEGIN;
-- Deleting an app hides it (from the home, the archive and its pages) but keeps its records,
-- which the chat can still look up; settings lists the deleted apps to restore or purge them.
-- A deleted app stays 'archived' with deleted_at set.
ALTER TABLE apps ADD COLUMN deleted_at TEXT;
PRAGMA user_version=8;
COMMIT;
"""

_ME_9 = """
BEGIN;
-- 주식칼럼 app (life/apps/stocks/repo.py): a ticker searched by a member, its SNS, news and columns
-- (sources_json) and the trend summary written from them (result_json).
CREATE TABLE IF NOT EXISTS stock_trends (
  id           INTEGER PRIMARY KEY,
  member_id    INTEGER NOT NULL,
  query        TEXT NOT NULL,
  symbol       TEXT,
  name         TEXT,
  status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','error')),
  progress     TEXT,
  sources_json TEXT,
  result_json  TEXT,
  error        TEXT,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_stock_trends_member ON stock_trends(member_id, id);
PRAGMA user_version=9;
COMMIT;
"""

_ME_10 = """
BEGIN;
-- The chat's 멈추기, its 지금 보내기 and its build progress (life/assistant/chat/chat.py): a stopped turn is
-- 'error' with stopped_at set; skip_wait 1 answers a turn without waiting for the member's earlier
-- unfinished turns; progress_at is when progress last changed (the build progress bar).
ALTER TABLE chat_turns ADD COLUMN stopped_at TEXT;
ALTER TABLE chat_turns ADD COLUMN skip_wait INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chat_turns ADD COLUMN progress_at TEXT;
PRAGMA user_version=10;
COMMIT;
"""

_ME_11 = """
BEGIN;
-- App server code (docs/APP_CONTAINER.md 4.3): each run of an app's job or action, by whom.
CREATE TABLE IF NOT EXISTS job_runs (
  id          INTEGER PRIMARY KEY,
  app_id      INTEGER NOT NULL,
  job_key     TEXT NOT NULL,
  member_id   INTEGER NOT NULL,
  manual      INTEGER NOT NULL DEFAULT 0,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  ok          INTEGER,
  error       TEXT,
  log_tail    TEXT,
  result_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_runs_app ON job_runs(app_id, job_key, id);
-- 만들기 after the 기획서 card (life/assistant/chat/chat.py): the turn whose plan this turn builds.
ALTER TABLE chat_turns ADD COLUMN plan_turn INTEGER;
PRAGMA user_version=11;
COMMIT;
"""

_ME_12 = """
BEGIN;
-- 브라우저로 해 주기 (life/assistant/browse): a task a member gave the assistant to do in a headless
-- browser, the steps it took (steps_json) and what it found (result_json).
CREATE TABLE IF NOT EXISTS browse_tasks (
  id          INTEGER PRIMARY KEY,
  member_id   INTEGER NOT NULL,
  goal        TEXT NOT NULL,
  start_url   TEXT,
  status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','error','stopped')),
  progress    TEXT,
  steps_json  TEXT,
  result_json TEXT,
  error       TEXT,
  created_at  TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_browse_tasks_member ON browse_tasks(member_id, id);
PRAGMA user_version=12;
COMMIT;
"""

_MEMBER_2 = """
BEGIN;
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
PRAGMA user_version=2;
COMMIT;
"""

MIGRATIONS: dict[str, dict[int, Any]] = {"policy": {2: _POLICY_2},
                                         "me": {2: _ME_2, 3: _ME_3, 4: _ME_4, 5: _ME_5, 6: _me_6, 7: _ME_7,
                                                8: _ME_8, 9: _ME_9, 10: _ME_10, 11: _ME_11,
                                                12: _ME_12},
                                         "member": {2: _MEMBER_2}}


class LifeConnection(sqlite3.Connection):
    """A connection that knows whose it is: member_id is set by connect_member (docs/impl/10-core.md 2.2
    says how the repos use it: core/db/util.py member_of) and None on a family connection."""

    member_id: int | None = None


def _open(path: Path, schema_file: str, name: str) -> LifeConnection:
    conn = sqlite3.connect(str(path), check_same_thread=False, factory=LifeConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        script = (_SCHEMA_DIR / schema_file).read_text(encoding="utf-8")
        conn.executescript(script)
        conn.execute("PRAGMA user_version=1")
        version = 1
    for target in sorted(MIGRATIONS.get(name, {})):
        if target > version:
            step = MIGRATIONS[name][target]
            if callable(step):
                step(conn)
            else:
                conn.executescript(step)
                conn.execute(f"PRAGMA user_version={int(target)}")
            version = target
    conn.commit()
    return conn


def connect_policy() -> sqlite3.Connection:
    return _open(config.policy_db_path(), "schema_policy.sql", "policy")


def connect_family() -> LifeConnection:
    """me.db alone: what the family shares (docs/impl/10-core.md 2.1)."""
    return _open(config.me_db_path(), "schema_me.sql", "me")


def connect_member(member_id: int) -> LifeConnection:
    """One member's own file with the family's database attached as `family`."""
    family_path = config.me_db_path()
    # Brought up to date first: version 6 writes the owner's member file, which must not be open.
    connect_family().close()
    conn = _open(config.member_db_path(member_id), "schema_member.sql", "member")
    try:
        conn.execute("ATTACH DATABASE ? AS family", (str(family_path),))
    except BaseException:
        conn.close()
        raise
    conn.member_id = int(member_id)
    return conn


def connect_me() -> LifeConnection:
    """The first member's connection: what a caller that does not name a member means."""
    return connect_member(OWNER_ID)


def init_all() -> None:
    """Create the data folders and the databases (idempotent)."""
    config.raw_dir()
    config.text_dir()
    connect_policy().close()
    connect_family().close()
    connect_member(OWNER_ID).close()

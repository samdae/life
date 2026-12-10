-- policy.db: public policy data only. Never store personal data in this database.
-- The schema version is tracked with PRAGMA user_version (managed by life/core/db/conn.py).
-- Timestamps are UTC ISO-8601 strings with a trailing "Z". Dates are "YYYY-MM-DD".

CREATE TABLE IF NOT EXISTS sources (
  id              INTEGER PRIMARY KEY,
  key             TEXT NOT NULL UNIQUE,          -- e.g. 'nts.press'
  name            TEXT NOT NULL,                 -- Korean display name
  domain          TEXT NOT NULL CHECK (domain IN ('tax','benefit','realestate','business')),
  kind            TEXT NOT NULL CHECK (kind IN ('page','file','board')),
  url             TEXT NOT NULL,
  config_json     TEXT NOT NULL DEFAULT '{}',    -- adapter name and adapter-specific options
  enabled         INTEGER NOT NULL DEFAULT 1,
  last_checked_at TEXT,
  last_error      TEXT
);

-- One row per fetched version of a document. The same URL with new content is a new row,
-- and the older row gets superseded_by set.
CREATE TABLE IF NOT EXISTS documents (
  id            INTEGER PRIMARY KEY,
  source_id     INTEGER NOT NULL REFERENCES sources(id),
  parent_id     INTEGER REFERENCES documents(id),   -- set for attachments of a post or page
  url           TEXT NOT NULL,                      -- canonical URL used for de-duplication
  title         TEXT NOT NULL,
  publisher     TEXT,                               -- issuing body, e.g. '국세청'
  published_at  TEXT,                               -- YYYY-MM-DD when known
  fetched_at    TEXT NOT NULL,
  content_hash  TEXT NOT NULL,                      -- sha256 hex of the raw bytes
  format        TEXT NOT NULL CHECK (format IN ('html','pdf','hwpx','hwp','txt')),
  raw_path      TEXT NOT NULL,                      -- relative to data_dir()
  text_path     TEXT,                               -- relative to data_dir(); UTF-8 plain text
  text_chars    INTEGER,
  meta_json     TEXT NOT NULL DEFAULT '{}',         -- tax_year, basis ('current'|'previous_year'), as_of ...
  status        TEXT NOT NULL DEFAULT 'fetched'
                CHECK (status IN ('fetched','parsed','extracted','skipped','error')),
  status_detail TEXT,
  superseded_by INTEGER REFERENCES documents(id),
  UNIQUE (url, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_url ON documents(url);
CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_id);

-- A document split into extraction units.
CREATE TABLE IF NOT EXISTS sections (
  id            INTEGER PRIMARY KEY,
  document_id   INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  seq           INTEGER NOT NULL,                   -- 1-based order inside the document
  heading       TEXT,
  text_path     TEXT NOT NULL,                      -- relative to data_dir()
  text_chars    INTEGER NOT NULL,
  status        TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','extracted','skipped','error')),
  status_detail TEXT,
  UNIQUE (document_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_sections_status ON sections(status);

-- One policy entity: a rule, benefit, procedure, deadline or change.
CREATE TABLE IF NOT EXISTS items (
  id               INTEGER PRIMARY KEY,
  key              TEXT NOT NULL UNIQUE,            -- stable slug, e.g. 'tax.월세액-세액공제'
  domain           TEXT NOT NULL CHECK (domain IN ('tax','benefit','realestate','business')),
  kind             TEXT NOT NULL CHECK (kind IN ('rule','benefit','procedure','deadline','change')),
  title            TEXT NOT NULL,
  aliases_json     TEXT NOT NULL DEFAULT '[]',
  summary          TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('시행중','시행예정','예고','종료')),
  confirmed        INTEGER NOT NULL DEFAULT 1,      -- 0 = not final yet (government proposal, pre-announcement)
  effective_from   TEXT,
  effective_to     TEXT,
  tax_year         INTEGER,                         -- 귀속연도 for tax items
  basis_note       TEXT,                            -- shown when the item rests on last year's material
  as_of            TEXT,                            -- precedence date of the source behind the current version
  body_json        TEXT NOT NULL,                   -- audience, conditions, benefit, actions, changes, source_note
  current_version  INTEGER NOT NULL DEFAULT 1,
  first_seen_at    TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  last_verified_at TEXT NOT NULL,                   -- last time any source confirmed this item
  ended_at         TEXT,
  ended_reason     TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_domain_status ON items(domain, status);

CREATE TABLE IF NOT EXISTS item_versions (
  id             INTEGER PRIMARY KEY,
  item_id        INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  version        INTEGER NOT NULL,
  snapshot_json  TEXT NOT NULL,                     -- the full item (columns + body) at this version
  change_summary TEXT,                              -- Korean, what changed versus the previous version
  document_id    INTEGER REFERENCES documents(id),
  created_at     TEXT NOT NULL,
  UNIQUE (item_id, version)
);

CREATE TABLE IF NOT EXISTS item_sources (
  id          INTEGER PRIMARY KEY,
  item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  document_id INTEGER NOT NULL REFERENCES documents(id),
  section_id  INTEGER REFERENCES sections(id),
  stale       INTEGER NOT NULL DEFAULT 0,           -- 1 = older than the item's current basis
  added_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_item_sources_unique
  ON item_sources(item_id, document_id, COALESCE(section_id, 0));

-- Verbatim quotes backing amounts, deadlines and conditions.
CREATE TABLE IF NOT EXISTS item_evidence (
  id          INTEGER PRIMARY KEY,
  item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  version     INTEGER NOT NULL,
  field       TEXT NOT NULL,                        -- e.g. 'conditions[0]', 'benefit', 'actions[1]', 'changes[0]'
  claim       TEXT NOT NULL,                        -- the claim in words
  quote       TEXT NOT NULL,                        -- verbatim text from the source
  document_id INTEGER NOT NULL REFERENCES documents(id),
  section_id  INTEGER REFERENCES sections(id),
  verified    INTEGER NOT NULL                      -- 1 when the quote was found in the source text
);
CREATE INDEX IF NOT EXISTS idx_item_evidence_item ON item_evidence(item_id, version);

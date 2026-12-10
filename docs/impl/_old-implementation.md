> **Old text, being moved.** This is the single implementation file from before the refactor (2026-12-10).
> Its sections are being moved into the chapter files beside it ([index](../IMPLEMENTATION.md)); module and
> file names in it are the old ones. Do not add to it. It is deleted when every chapter is filled.

# Implementation spec (v1)

Read [DESIGN.md](DESIGN.md) first for the why. This file is the contract between modules.
Several people implement different packages at the same time against these signatures, so
follow names, argument names and return shapes exactly. If a signature here is wrong or
insufficient, implement the closest working thing and say so in your report. Do not silently
invent a different interface.

## 0. Ground rules

- Python 3.12, type hints, stdlib `sqlite3` (no ORM), `pathlib`.
- The runtime is Windows 11. The repository path contains spaces and Korean characters.
  Never build shell command strings. Always pass argument lists to `subprocess`.
- UTF-8 everywhere: pass `encoding="utf-8"` on every text `open`, `read_text`, `write_text`
  and `subprocess` call.
- Runtime data never goes inside the repository. Everything lives under `LIFE_HOME`
  (default `%USERPROFILE%\.life`). Tests point `LIFE_HOME` at a temp directory.
- Tests make no network requests and no real LLM calls. Use `FakeProvider` and saved fixtures.
- Timestamps are UTC ISO-8601 strings with a trailing `Z` (`life.config.now_iso()`).
  Dates are `YYYY-MM-DD`. "Today" is the local date in Asia/Seoul (`life.config.today_local()`).
- Paths stored in the databases (`raw_path`, `text_path`) are relative to `data_dir()` and use
  forward slashes. Resolve them with `life.config.data_path(rel)`.
- User-facing text is Korean. Identifiers, comments, logs and commit-style notes are English.
- Dependencies are exactly those in `requirements.txt`. If you need another one, do not add it;
  say so in your report.
- Do not edit files owned by another work package (section 12). Designer-owned files
  (`docs/*`, `src/life/db/schema_*.sql`, `src/life/profile/fields.py`, `src/life/llm/schemas/*`,
  `src/life/llm/prompts/*`) may be changed only to fix a defect that blocks you, minimally,
  and every such change must be listed in your report.
- Never register scheduled tasks, touch the Cloudflare tunnel, install global software,
  create git commits, or write to the real `%USERPROFILE%\.life\data`.

## 1. Layout

```
requirements.txt  requirements-dev.txt  pyproject.toml  README.md  .gitignore
docs/             DESIGN.md  IMPLEMENTATION.md
scripts/          setup.ps1  life.ps1  test.ps1  start-server.ps1  run-daily.ps1  register-tasks.ps1
deploy/           README.md  tunnel-ingress.example.yml
src/life/
  __init__.py  __main__.py  config.py  cli.py
  db/        conn.py  policy_repo.py  me_repo.py  schema_policy.sql  schema_me.sql
  profile/   fields.py  eval.py
  llm/       provider.py  codex_cli.py  claude_api.py  fake.py  usage.py  schemas/*.json  prompts/*.md
  collect/   http.py  adapters.py  sources.py  parse.py  run.py  cli.py
  pipeline/  evidence.py  extract.py  upsert.py  lifecycle.py  point.py  match.py  brief.py  daily.py  ask.py  cli.py
             gate.py  catalog.py  triage.py  classify.py  chat.py  arrange.py  remind.py
  apps/      spec.py  store.py  views.py  project.py  screen.py  frame_bridge.js  frame_base.css
  web/       app.py  auth.py  push.py  cli.py  templates/  static/
tests/       conftest.py  test_*.py  collect/  pipeline/  web/  fixtures/
```

## 2. Running things

The package is **not installed**. Wrappers set `PYTHONPATH` to `src` and run the venv Python
with `-X utf8`. This avoids `.pth` files that break on the Korean path with Python 3.12.

- `scripts\setup.ps1`: creates `%USERPROFILE%\.life\venv` with `uv venv --python 3.12` and
  installs `requirements-dev.txt` with `uv pip install --python <venv python> -r ...`.
- `scripts\life.ps1 <args>`: runs `python -X utf8 -m life <args>` with `PYTHONPATH=<repo>\src`
  and `PYTHONDONTWRITEBYTECODE=1`. Exits with the Python exit code.
- `scripts\test.ps1 <pytest args>`: same environment, runs `python -X utf8 -m pytest <args>`.

`pyproject.toml` holds only tool config:

```toml
[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
addopts = "-p no:cacheprovider -q --import-mode=importlib"
```

`requirements.txt`:

```
fastapi>=0.115
uvicorn>=0.30
jinja2>=3.1
python-multipart>=0.0.9
httpx>=0.27
beautifulsoup4>=4.12
pypdf>=5.0
pywebpush>=2.0
jsonschema>=4.22
tzdata>=2024.1
olefile>=0.47
```

`requirements-dev.txt`: `-r requirements.txt` and `pytest>=8`.

`--import-mode=importlib` lets test files in different folders share a base name. Test modules
cannot import each other, so shared helpers go in a `conftest.py`.

## 3. `life.config`

```python
TZ = ZoneInfo("Asia/Seoul")
def home() -> Path            # $LIFE_HOME, else ~/.life (%USERPROFILE%\.life; never AppData, see 11)
def data_dir() -> Path        # home()/data          (all dir helpers create the directory)
def raw_dir() -> Path         # data_dir()/raw
def text_dir() -> Path        # data_dir()/text
def work_dir() -> Path        # home()/work
def logs_dir() -> Path        # home()/logs
def secrets_dir() -> Path     # home()/secrets
def policy_db_path() -> Path  # data_dir()/policy.db
def me_db_path() -> Path      # data_dir()/me.db
def data_path(rel: str) -> Path   # data_dir()/rel; resolves raw_path and text_path values
def now_iso() -> str          # '2026-12-03T01:02:03Z'
def today_local() -> date
def setup_logging(name: str = "life") -> None   # stderr + rotating file logs_dir()/life.log, idempotent

@dataclass(frozen=True)
class Settings:
    port: int = 8054
    public_url: str | None = None          # e.g. 'https://life.example.com'
    behind_access: int = 0                 # 1 = the tunnel passes only Cloudflare Access requests (9.2)
    llm_provider: str = "codex"            # 'codex' | 'claude' | 'fake'
    claude_tasks: str = ""                 # tasks sent to the Claude API while llm_provider is codex,
                                           # e.g. "build,build_screen" (6.1); a TOML list works too
    codex_exe: str | None = None
    model_fast: str = "gpt-6-luna";     effort_fast: str = "low"      # Codex models
    model_mid: str = "gpt-6.1-terra";   effort_mid: str = "medium"
    model_smart: str = "gpt-6.2-sol";   effort_smart: str = "medium"
    claude_api_key: str | None = None      # else secrets_dir()/anthropic.key, else the SDK's own lookup
    claude_model_fast: str = "claude-haiku-5-5";   claude_effort_fast: str = "low"    # Claude API (6.5)
    claude_model_mid: str = "claude-sonnet-5-5";   claude_effort_mid: str = "high"
    claude_model_smart: str = "claude-opus-5-5";   claude_effort_smart: str = "high"
    max_llm_calls_per_run: int = 40
    max_llm_tokens_per_day: int = 400000   # input + output of all model runs in a local day; 0 = no cap
    codex_lean: int = 1                    # 1 = Codex without its agent instructions and tools (6.2)
    section_chars: int = 24000
    judge_batch: int = 12                  # items per judge call at most
    judge_batch_chars: int = 30000         # source text and item JSON per judge call at most
    triage_batch: int = 40                 # catalog items per triage call
    judge_source_chars: int = 4000         # source text per item in a judge call
    extract_min_score: int = 2             # news posts with fewer owner words wait (8.2)
    data_go_kr_key: str | None = None      # 공공데이터포털 key; otherwise secrets_dir()/data_go_kr.key
    max_open_questions: int = 7            # questions waiting for an answer at one time
    catalog_question_min: int = 10         # a value this many catalog services wait on is asked first
    ask_items: int = 8                     # items given to an ask call besides the focus item
    ask_source_chars: int = 3000           # source text per item in an ask call
    classify_batch: int = 25               # items per classify call (8.13)
    chat_context_turns: int = 6            # earlier chat turns given to a chat call (8.14)
    wallet_notice_days: int = 7            # a benefit in use that ends within this many days is announced
    remind_hour: int = 8                   # app date reminders go out once a day from this hour until 22:00 (8.18)
    weekly_weekday: int = 0                # the day of the weekly look at the projects, 0 = Monday (8.18)
    fetch_delay_sec: float = 2.0
    urgent_days: int = 14
    gant_url: str = "http://127.0.0.1:8035"   # GANT v4's viewer on this PC, for 주식칼럼 (8.19)
    last30days_script: str | None = None   # else ~/.codex/skills/last30days/scripts/last30days.py (8.19)
    stock_trend_seconds: int = 240         # how long the last30days run of one trend may take

def settings() -> Settings
```

`settings()` merges, lowest to highest priority: defaults, `home()/life.toml` (flat keys with
the same names, read with `tomllib`), environment variables `LIFE_<UPPERCASE_NAME>`.
It re-reads on every call (cheap), so tests can change the environment freely.

## 4. `life.db`

### 4.1 `conn.py`

```python
OWNER_ID = 1                      # the first member, the admin (DESIGN 4 "가족")

class LifeConnection(sqlite3.Connection):
    member_id: int | None         # set by connect_member; None on a family or policy connection

def connect_policy() -> sqlite3.Connection
def connect_family() -> LifeConnection
    # me.db alone: the family's tables (members, apps, records, chat turns, push subscriptions,
    # runs, household, family kv). member_id None: list_apps etc. see every app.
def connect_member(member_id: int) -> LifeConnection
    # config.member_db_path(member_id) (data/members/<id>.db, created with schema_member.sql and
    # migrated like the others under the name "member") as main, with me.db ATTACHed as `family`.
    # SQLite looks an unqualified table name up in main, then in the attached database, so the
    # personal tables (profile, questions, points, matches, triage, item_states, briefings, asks,
    # kv) are the member's and every other table is the family's, with no change to the queries.
    # me.db is opened (and migrated) through connect_family first.
def connect_me() -> LifeConnection    # connect_member(OWNER_ID); what a single-person caller means
def init_all() -> None                # also creates the members folder and the owner's member file
```

The two files never hold a table of the same name, except `kv`: the family one keeps family
state, the member one (which wins on a member connection) keeps that member's settings. A
transaction that writes both files is atomic per file only; no code depends on more.

Each connect: `row_factory = sqlite3.Row`, `PRAGMA foreign_keys=ON`, `journal_mode=WAL`,
`busy_timeout=5000`, `check_same_thread=False`. On connect, if `PRAGMA user_version` is 0,
run the matching `schema_*.sql` with `executescript` and set `user_version` to 1. Then every
script in `MIGRATIONS[name]` (`{"policy": {2: ...}, "me": {2: ...}}`) above the current version
runs in order and sets `user_version` to its key. A new database goes through the same steps.

Version 2:

- policy: `catalog_entries` (one row per listed 정부24 service: `source_id, ext_id` unique,
  `title, agency, agency_type, agency_code, user_kinds, views, fields_json, conds_json,
  content_hash, first_seen_at, last_seen_at, changed_at, gone_at, item_id, item_hash`) and
  `seen_lines(hash PRIMARY KEY, section_id)`.
- me: `matches.stage` also allows `'triage'` (the table is rebuilt and its rows copied), and
  `triage(item_id, item_version unique, keep, why, deps_json, created_at)`.

Version 3 (me only, one transaction):

- `profile.source` also allows `'chat'` (values the owner confirmed from the chat) and `'app'`
  (a sum from an app's profile link, 8.15). The table is rebuilt and its rows copied.
- `item_states.state` also allows `'using'` (a benefit the owner keeps using or receiving), and
  a new column `until_day` (YYYY-MM-DD): for `using` the last day it can be used (null =
  unknown), for `done` the day the item comes back (null = never). `snooze_until` stays for
  `later`. The table is rebuilt and its rows copied.
- `matches.tags_json` (nullable): the facts the grade is computed from and the use pattern,
  set by `pipeline/classify.py` (8.13).
- `chat_turns(id, message, status 'queued'|'running'|'done'|'error', reply_json, applied_json,
  error, created_at, finished_at)`, index on `status`: one row per chat message (8.14).
- `apps(id, name, icon, spec_json, prev_spec_json, status 'active'|'archived', created_at,
  updated_at)` and `app_records(id, app_id → apps ON DELETE CASCADE, values_json, created_at,
  updated_at)`, index on `app_records(app_id)`: the owner's own apps (8.15).

Version 4 (me only, one transaction; columns added, nothing rebuilt):

- `apps.screen_html` and `apps.prev_screen_html` (nullable): the app's own screen and the one
  before it, for one undo (8.17).
- `app_records.collection TEXT NOT NULL DEFAULT 'main'`, index on `(app_id, collection)`: which
  record collection of the spec a record belongs to. Records made before collections existed are
  `'main'`, the one collection an old spec is upgraded to.
- `chat_turns.progress` (nullable): what a running turn is doing ("앱 화면을 짜는 중이에요."), shown
  in the waiting bubble.

Version 5 (me only, one transaction; columns added, nothing rebuilt). An app is a project that
ends (8.18):

- `apps.finished_at` (nullable): when the owner finished the project from the chat (8.14). A
  finished app is also `archived`; an app archived by hand has no `finished_at`.
- `apps.summary_json` (nullable): the summary written at the finish, `{title, summary,
  highlights[], facts[[label, text]], written_on}`. Read as `summary`.
- `apps.remind INTEGER NOT NULL DEFAULT 1`: whether the app's dates are in the reminder push
  (8.18). Read as a bool.

Version 6 (me only): the family (DESIGN 4 "가족"). A Python step (`_me_6`), not a script, because
it writes a second file:

1. `data/members/1.db` is written under a temporary name with `schema_member.sql` and the rows of
   me.db's `profile` (except `fields.HOUSEHOLD_KEYS`), `questions`, `points`, `matches`, `triage`,
   `item_states`, `briefings`, `asks` and `kv` (except `password`, `password_short`), then renamed
   over any file a failed earlier attempt left.
2. In one transaction on me.db: `members`, `invites`, `household`, `item_marks` are created (4.5);
   member 1 is inserted (name '나', role 'admin', the password hash and short flag from kv);
   the household keys of `profile` go to `household` (updated_by 1); `apps.owner_id INTEGER NOT
   NULL DEFAULT 1`, `apps.shared INTEGER NOT NULL DEFAULT 0`, `app_records.member_id` (nullable,
   who wrote it; null before the family), `chat_turns.member_id INTEGER NOT NULL DEFAULT 1`,
   `push_subscriptions.member_id INTEGER NOT NULL DEFAULT 1` are added; the moved tables are
   dropped and the moved kv rows deleted; `user_version` becomes 6.

A new me.db goes through the same step (with nothing to move), so it always has member 1. The
member database has its own `user_version` (1 = `schema_member.sql`, the shapes of version 5).
Version 6 also sets `app_records.member_id = 1` where it is null: before the family only the
owner could write.

Version 7 (2026-12-08) adds `chat_turns.attachments_json` (nullable): the photos and documents
sent with the message (8.14 "Attachments").

Version 8 (2026-12-08) adds `apps.deleted_at TEXT` (nullable). A deleted app is an archived app
with `deleted_at` set; its records stay for chat lookups (8.14 "Lookup") until it is purged. A
column rather than a third status, so the `status` CHECK constraint is not rebuilt.

Version 9 (2026-12-09) adds `stock_trends(id, member_id, query, symbol, name, status
'queued'|'running'|'done'|'error', progress, sources_json, result_json, error, created_at,
finished_at)`, index on `(member_id, id)`: one row per ticker a member looked into in 주식칼럼
(8.19). In me.db, so the trend worker reads it from a family connection and a member connection
finds it by its unqualified name.

Version 10 (2026-12-09) adds three `chat_turns` columns for the chat's 멈추기, 지금 보내기 and build
progress bar (8.14 "Stop, send now, progress"): `stopped_at TEXT` (nullable; a stopped turn is
`'error'` with `stopped_at` set and `error` null, so the `status` CHECK is not rebuilt),
`skip_wait INTEGER NOT NULL DEFAULT 0` (1: answered without waiting for the member's earlier
unfinished turns) and `progress_at TEXT` (nullable; when `progress` last changed).

### 4.2 Row conventions for both repos

- Every function takes the connection first and returns plain `dict`s (or `None`).
- Columns ending in `_json` are decoded and exposed without the suffix:
  `body_json` → `body`, `aliases_json` → `aliases`, `config_json` → `config`,
  `meta_json` → `meta`, `todo_json` → `todo`, `missing_json` → `missing`,
  `value_json` → `value`, `answer_json` → `answer`, `stats_json` → `stats`,
  `snapshot_json` → `snapshot`, `deps_json` → `deps`, `tags_json` → `tags`, `reply_json` → `reply`,
  `applied_json` → `applied`, `spec_json` → `spec`, `prev_spec_json` → `prev_spec`,
  `values_json` → `values`.
- Integer flags are returned as `bool`: `enabled`, `confirmed`, `verified`, `stale`, `unverified`.
- JSON is written with `ensure_ascii=False`.
- Functions that write commit before returning.

### 4.3 `policy_repo.py`

```python
CURRENT_STATUSES = ("시행중", "시행예정", "예고")

# sources
def upsert_source(conn, *, key: str, name: str, domain: str, kind: str, url: str,
                  config: dict | None = None, enabled: bool = True) -> int
def list_sources(conn, *, enabled_only: bool = True) -> list[dict]
def get_source(conn, source_id: int) -> dict | None
def mark_source_checked(conn, source_id: int, *, error: str | None = None) -> None
def disable_sources_except(conn, keys: Sequence[str]) -> int
    # disables every source whose key is not in `keys` (rows and documents stay);
    # returns how many were newly disabled

# documents
def find_document(conn, url: str, content_hash: str) -> dict | None
def latest_document_for_url(conn, url: str) -> dict | None      # row with superseded_by IS NULL
def url_is_known(conn, url: str) -> bool
def insert_document(conn, *, source_id: int, url: str, title: str, format: str,
                    content_hash: str, raw_path: str, publisher: str | None = None,
                    published_at: str | None = None, parent_id: int | None = None,
                    meta: dict | None = None) -> int
    # also sets superseded_by on the previous non-superseded row with the same url
def get_document(conn, document_id: int) -> dict | None
def list_documents(conn, *, status: str | None = None, source_id: int | None = None,
                   limit: int | None = None) -> list[dict]
def set_document_text(conn, document_id: int, *, text_path: str, text_chars: int) -> None  # status -> 'parsed'
def set_document_status(conn, document_id: int, status: str, detail: str | None = None) -> None
def set_document_meta(conn, document_id: int, meta: dict) -> None   # replaces the whole meta

# sections
def replace_sections(conn, document_id: int, sections: list[dict]) -> list[int]
    # each dict: seq, heading, text_path, text_chars. Deletes existing sections of the document first.
def get_section(conn, section_id: int) -> dict | None
def list_sections(conn, *, document_id: int | None = None, status: str | None = None,
                  limit: int | None = None) -> list[dict]       # ordered by document_id, seq
def set_section_status(conn, section_id: int, status: str, detail: str | None = None) -> None
def refresh_document_extraction_status(conn, document_id: int) -> None
    # sets the document to 'extracted' when none of its sections is 'pending'

# items
def get_item(conn, item_id: int) -> dict | None
def get_item_by_key(conn, key: str) -> dict | None
def list_items(conn, *, domain: str | None = None,
               statuses: Sequence[str] | None = CURRENT_STATUSES,
               limit: int | None = None) -> list[dict]
def search_items(conn, query: str, *, domain: str | None = None, limit: int = 5,
                 statuses: Sequence[str] | None = None) -> list[tuple[dict, float]]
def unique_item_key(conn, domain: str, title: str) -> str
def insert_item(conn, *, key: str, domain: str, kind: str, title: str, aliases: list[str],
                summary: str, status: str, confirmed: bool, effective_from: str | None,
                effective_to: str | None, tax_year: int | None, basis_note: str | None,
                as_of: str | None, body: dict, document_id: int,
                section_id: int | None) -> int
    # version 1, a row in item_versions (change_summary None) and a row in item_sources
def update_item(conn, item_id: int, *, title: str, aliases: list[str], summary: str, kind: str,
                status: str, confirmed: bool, effective_from: str | None, effective_to: str | None,
                tax_year: int | None, basis_note: str | None, as_of: str | None, body: dict,
                document_id: int, section_id: int | None, change_summary: str | None) -> int
    # bumps current_version, writes item_versions and item_sources, returns the new version;
    # clears ended_at / ended_reason unless the new status is '종료'
def touch_item_verified(conn, item_id: int, *, document_id: int, section_id: int | None,
                        stale: bool = False) -> None
    # adds the item_sources row (ignore if present); updates last_verified_at unless stale
def end_item(conn, item_id: int, *, ended_at: str, reason: str) -> None   # status -> '종료'
def add_evidence(conn, item_id: int, version: int, rows: list[dict]) -> None
    # each dict: field, claim, quote, document_id, section_id, verified
def list_evidence(conn, item_id: int, *, version: int | None = None) -> list[dict]  # default current version
def list_item_sources(conn, item_id: int) -> list[dict]
    # joined: document_id, section_id, stale, doc_title, doc_url, doc_publisher,
    # doc_published_at, doc_format, section_heading, section_text_path
def list_versions(conn, item_id: int) -> list[dict]                       # newest first

# catalog entries (fields_json -> fields, conds_json -> conds)
def sync_catalog_entries(conn, source_id: int, rows: list[dict]) -> dict
    # one full listing. Each row: ext_id, title, agency, agency_type, agency_code, user_kinds,
    # views, fields, conds, content_hash. New ids are inserted; known ids refreshed (changed_at
    # moves only when content_hash changes; gone_at is cleared); active ids missing from rows get
    # gone_at. Returns {"new", "changed", "unchanged", "gone"}
def count_catalog_entries(conn, source_id: int | None = None, *, active_only: bool = True) -> int
def list_catalog_entries(conn, *, active_only: bool = True, with_item: bool | None = None) -> list[dict]
def gone_catalog_entries_with_items(conn) -> list[dict]
def get_catalog_entry_for_item(conn, item_id: int) -> dict | None
def link_catalog_item(conn, entry_id: int, item_id: int, item_hash: str) -> None

# lines already read
def seen_line_hashes(conn, hashes: Sequence[str]) -> set[str]   # the given hashes that are stored
def add_seen_lines(conn, section_id: int | None, hashes: Sequence[str]) -> None   # insert or ignore
```

`unique_item_key`: slug = title with whitespace runs → `-`, characters other than Hangul,
ASCII letters, digits and `-` removed, lowercased, cut to 60 characters. Key is
`f"{domain}.{slug}"`; if taken, append `-2`, `-3`, ...

`search_items` is pure Python over the candidate rows (the table is small):

- `norm(s)`: NFKC, lowercase, remove everything except Hangul, ASCII letters and digits.
- For each item, `name_score` is the best over its title and aliases of:
  `1.0` if `norm(query) == norm(name)`; `0.8` if one contains the other (both at least 2
  characters); otherwise the Jaccard similarity of their character-bigram sets.
- `term_bonus` = 0.1 × (share of whitespace-separated query terms, normalized and at least
  2 characters long, that occur in `norm(summary)`).
- `score = min(1.0, name_score + term_bonus)`. Return rows with `score >= 0.15`, best first.

### 4.4 `me_repo.py`

The functions take a member connection or a family connection (4.1). On a member connection
(`conn.member_id` set) the family tables are seen **as that member sees them**:

- `list_apps` / `get_app`: only the shared apps and the member's own (`shared = 1 OR owner_id =
  member_id`); an app of another member's reads as missing (None), so every route 404s on it.
  `create_app` makes the member the owner. The rows carry `owner_id` and `shared` (bool).
- `add_record` stamps `member_id`; `get_record` / `list_records` return it as `member_id`.
- `create_chat_turn` stamps `member_id`; `get_chat_turn` / `list_chat_turns` show only the
  member's turns. `claim_next_chat_turn` takes the oldest queued turn of anyone (the worker opens
  that member's connection for it, 8.14).
- `upsert_subscription` stamps `member_id` (an endpoint that moves to another member is moved);
  `list_subscriptions` lists only the member's.
- `set_item_state` also keeps the family's `item_marks` row of the member (4.5).

On a family connection (`member_id` None) nothing is filtered (the reminder worker and the
migrations use it); the personal tables do not exist there, so a family-wide caller cannot read
a member's profile or verdicts by mistake.

```python
# profile
def get_profile(conn) -> dict[str, Any]
    # the member's own values merged with the family's household values (fields.HOUSEHOLD_KEYS)
def set_profile_values(conn, values: dict[str, Any], *, source: str = "user") -> str
    # household keys are written to the family's `household` table (updated_by = the member),
    # the others to the member's `profile`
    # a value of None deletes the key; values are already validated; returns the new hash.
    # source is 'user', 'question', 'chat' or 'app'. Every open question whose field_key gets a
    # non-None value here is closed as answered with that value (the form or the chat
    # answered it), in the same transaction.
def profile_hash(conn) -> str
    # sha256 hex of json.dumps(get_profile(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))

# questions
def open_question(conn, *, text: str, field_key: str | None = None, why: str | None = None,
                  item_id: int | None = None) -> int | None
    # returns None without inserting when:
    #   field_key is set and (the profile already has that key, or an open or dismissed
    #     question has the same field_key);
    #   field_key is None and (a question in any status has the same text, or a dismissed
    #     question with a null field_key exists for the same non-null item_id)
def list_questions(conn, *, status: str | None = "open") -> list[dict]   # newest first
def get_question(conn, question_id: int) -> dict | None
def answer_question(conn, question_id: int, answer: Any) -> None
    # stores the answer; when field_key is set also writes the profile value with
    # source='question'; when field_key is None and item_id is set, deletes the matches of
    # that item so that it is judged again with the answer
def dismiss_question(conn, question_id: int) -> None
def delete_question(conn, question_id: int) -> None   # only an open one; used when nothing asks it any more

# points
def get_point(conn, profile_hash: str) -> str | None
def save_point(conn, profile_hash: str, content_md: str) -> None

# matches: one row per item version. `deps` holds the profile values the verdict rested on
# ({key: value, None = unknown}); section 8.5 explains when a row is still valid.
def get_match(conn, item_id: int, item_version: int) -> dict | None
def save_match(conn, *, item_id: int, item_version: int, profile_hash: str, verdict: str,
               stage: str, why: str, deps: dict | None = None, headline: str | None = None,
               todo: list | None = None, missing: list | None = None, importance: int = 2,
               unverified: bool = False) -> int
    # upsert on (item_id, item_version); created_at is set to now on every write;
    # profile_hash is informational (the profile state when the verdict was made);
    # every write clears `tags` (a new verdict is classified again, 8.13)
def set_match_tags(conn, match_id: int, tags: dict) -> None   # the dict described in 8.13
def latest_match_for_item(conn, item_id: int) -> dict | None   # the row with the highest item_version
def list_matches(conn, *, verdicts: Sequence[str] | None = None,
                 since: str | None = None) -> list[dict]      # since compares created_at
def delete_matches_for_item(conn, item_id: int) -> int

# triage: the fast first look at a catalog item (section 8.11)
def get_triage(conn, item_id: int, item_version: int) -> dict | None   # keep is a bool, deps decoded
def save_triage(conn, *, item_id: int, item_version: int, keep: bool, why: str, deps: dict) -> None

# item states ('done' | 'ignored' | 'later' | 'using'; see 4.1 version 3 for until_day)
def set_item_state(conn, item_id: int, state: str | None, *, snooze_until: str | None = None,
                   until_day: str | None = None) -> None
def get_item_states(conn) -> dict[int, dict]
def state_hides(state: dict | None, day: str) -> bool
    # whether the mark keeps the item out of the briefing sections on day: 'ignored' and
    # 'using' always; 'done' unless until_day <= day; 'later' while snooze_until > day

# chat (8.14), shaped like asks
def create_chat_turn(conn, message: str, attachments=None, *, skip_wait: bool = False) -> int
def claim_next_chat_turn(conn) -> dict | None
    # atomically: the oldest 'queued' turn that may start -> 'running'. A turn may start when it
    # skips the wait (skip_wait) or no earlier turn of its member is 'queued' or 'running'.
def finish_chat_turn(conn, turn_id: int, *, reply: dict | None = None, error: str | None = None) -> bool
    # never over a stopped turn (stopped_at set): False then
def stop_chat_turn(conn, turn_id: int) -> bool
    # a 'queued' or 'running' turn of the connection's member -> 'error' with stopped_at; else False
def set_chat_reply(conn, turn_id: int, reply: dict) -> None          # 만들기 취소 rewrites the reply
def get_chat_turn(conn, turn_id: int) -> dict | None   # skip_wait as a bool
def list_chat_turns(conn, *, limit: int = 20) -> list[dict]          # newest first
def mark_chat_applied(conn, turn_id: int, applied: dict) -> None      # what apply_turn did (8.14)
def requeue_stale_chat_turns(conn, *, older_than_minutes: int = 30) -> int   # as requeue_stale_asks
def set_chat_progress(conn, turn_id: int, progress: str | None) -> None
    # the waiting bubble's text; stamps progress_at (the build progress bar)

# apps (8.15); a spec is validated and a screen checked (8.17) before they get here.
# get_app/list_apps return spec and prev_spec through upgrade_spec, so an old one-collection spec
# reads as a spec with one 'main' collection.
def create_app(conn, spec: dict, screen: str | None = None) -> int   # name and icon copied from the spec
def update_app(conn, app_id: int, spec: dict, screen: str | None) -> None
    # spec and screen become prev_spec / prev_screen_html; a None screen keeps the current one
def update_app_spec(conn, app_id: int, spec: dict) -> None   # update_app(..., None)
def undo_app_spec(conn, app_id: int) -> bool       # swap spec and screen with the previous pair
def set_app_status(conn, app_id: int, status: str) -> None   # 'active' | 'archived'
def finish_app(conn, app_id: int, summary: dict) -> None   # archived, finished_at now, summary kept (8.18)
def set_app_remind(conn, app_id: int, on: bool) -> None
def delete_app(conn, app_id: int) -> int           # soft: deleted_at now (stays archived); returns the records kept
def restore_deleted_app(conn, app_id: int) -> None # deleted_at NULL: back in the archive
def purge_app(conn, app_id: int) -> int            # the app and all its records for good; returns the records removed
# deleted: False = not deleted (the default everywhere), True = only deleted, None = both
def get_app(conn, app_id: int, *, deleted: bool | None = False) -> dict | None   # includes screen_html, summary, remind (bool), deleted_at
def list_apps(conn, *, status: str | None = "active", deleted: bool | None = False) -> list[dict]   # by id; status None = all
def add_record(conn, app_id: int, values: dict, collection: str = "main") -> int
def update_record(conn, record_id: int, values: dict) -> None
def delete_record(conn, record_id: int) -> None
def get_record(conn, record_id: int) -> dict | None   # includes collection
def list_records(conn, app_id: int, collection: str | None = None) -> list[dict]   # newest first

# briefings
def save_briefing(conn, *, day: str, kind: str, title: str, body: dict, entry_count: int,
                  notify_count: int) -> int        # upsert on (day, kind); keeps pushed_at
def get_briefing(conn, *, day: str | None = None, kind: str = "daily") -> dict | None  # latest when day is None
def get_briefing_by_id(conn, briefing_id: int) -> dict | None
def previous_briefing(conn, *, before_day: str, kind: str = "daily") -> dict | None
def list_briefings(conn, *, limit: int = 30) -> list[dict]
def mark_briefing_pushed(conn, briefing_id: int) -> None

# push
def upsert_subscription(conn, *, endpoint: str, p256dh: str, auth: str,
                        user_agent: str | None = None) -> int
def list_subscriptions(conn) -> list[dict]
def delete_subscription(conn, endpoint: str) -> None
def mark_subscription_result(conn, endpoint: str, *, ok: bool) -> None

# asks
def create_ask(conn, question: str, *, item_id: int | None = None) -> int
def claim_next_ask(conn) -> dict | None            # atomically: oldest 'queued' -> 'running'
def finish_ask(conn, ask_id: int, *, answer: dict | None = None, error: str | None = None) -> None
def get_ask(conn, ask_id: int) -> dict | None
def list_asks(conn, *, limit: int = 30) -> list[dict]
def requeue_stale_asks(conn, *, older_than_minutes: int = 30) -> int
    # 'running' -> 'queued' for asks created at or before now - older_than_minutes
    # (the table has no start time); 0 puts back every running ask

# runs
def start_run(conn, job: str) -> int             # stats start as {"pid": <this process id>}
def finish_run(conn, run_id: int, *, status: str, stats: dict | None = None,
               error: str | None = None) -> None
def list_runs(conn, *, limit: int = 20) -> list[dict]
def has_running_run(conn, job: str, *, max_age_hours: int = 6) -> bool
    # a 'running' row whose recorded process no longer exists is marked 'error'
    # ("실행이 중간에 끊겼습니다.") and does not count; a row without a pid counts until it is
    # max_age_hours old. The liveness check never signals the process (on Windows it uses
    # OpenProcess / GetExitCodeProcess, never os.kill).

# kv
def kv_get(conn, k: str, default: str | None = None) -> str | None
def kv_set(conn, k: str, v: str) -> None
def kv_delete(conn, k: str) -> None
```

### 4.5 `family_repo.py`: members, invites, household marks

```sql
members(id INTEGER PRIMARY KEY, name TEXT NOT NULL, role 'admin'|'member' DEFAULT 'member',
        status 'active'|'removed' DEFAULT 'active', password_hash TEXT, password_short INTEGER
        NOT NULL DEFAULT 0, session_epoch INTEGER NOT NULL DEFAULT 0, created_at, last_login_at)
invites(id, token_hash TEXT UNIQUE, name, created_by, created_at, expires_at, used_at,
        canceled_at, member_id)            -- the token itself is only in the link
household(key PRIMARY KEY, value_json, source, updated_at, updated_by)
item_marks(member_id, item_id, state, updated_at, PRIMARY KEY (member_id, item_id))
```

```python
NAME_MAX = 20
INVITE_DAYS = 3

def list_members(conn, *, active_only: bool = True) -> list[dict]       # by id; no password hash
def get_member(conn, member_id: int) -> dict | None                     # no password hash
def password_hash_of(conn, member_id: int) -> str | None
def add_member(conn, name: str, *, role: str = "member") -> int
    # the member row, then its member file (conn.connect_member creates it on first open)
def rename_member(conn, member_id: int, name: str) -> None
def set_member_password(conn, member_id: int, password_hash: str, *, short: bool) -> None
    # also bumps session_epoch: that member's other sessions end
def remove_member(conn, member_id: int) -> None
    # status 'removed', session_epoch bumped, push subscriptions deleted; the member file and the
    # member's apps stay. The admin (OWNER_ID) cannot be removed.
def touch_login(conn, member_id: int) -> None
def clean_name(name) -> str       # stripped, 1..NAME_MAX chars, else ValueError("이름은 ...")

def create_invite(conn, name: str, *, created_by: int, now=None) -> str
    # returns the token (secrets.token_urlsafe(24)); stores only its sha256
def find_invite(conn, token: str, *, now=None) -> dict | None   # usable: not used, canceled or expired
def list_invites(conn, *, now=None) -> list[dict]               # usable ones, newest first
def cancel_invite(conn, invite_id: int) -> None
def claim_invite(conn, invite_id: int, *, now=None) -> bool
    # uses up a still usable invite in one UPDATE; False when it was used, canceled or expired
    # meanwhile (two joins with one link: only the first gets in)
def set_invite_member(conn, invite_id: int, member_id: int) -> None   # the member it made

def others_marks(conn, member_id: int) -> dict[int, list[dict]]
    # {item_id: [{"member_id", "name", "state"}]} of the other active members
```

`item_marks` rows are written by `me_repo.set_item_state` on a member connection ('done' and
'using' kept, any other state or None deletes the row); there is no separate setter.

## 5. `life.profile`

`fields.py` is provided: `FIELDS`, `INPUT_FIELDS`, `FIELD_BY_KEY`, `GROUPS`, `validate_value`,
`derive`, `unknown_keys`, `describe_for_llm`, `profile_for_llm`.

`eval.py`:

```python
@dataclass
class EvalResult:
    result: Literal["pass", "fail", "unknown"]
    failed: list[dict]          # conditions that are definitely not met
    unknown_fields: list[str]   # profile keys that were needed but unknown
    skipped: int                # conditions that could not be evaluated

def evaluate_conditions(conditions: list[dict], profile: dict[str, Any], *, as_of: date,
                        only_hard_verified: bool = True) -> EvalResult
```

- Derive the profile first (`fields.derive`).
- With `only_hard_verified`, look only at conditions where `hard` is true and
  `quote_verified` is true (a missing `quote_verified` counts as false).
- A condition can be evaluated when `field` is a known key, `op` is not `text`, and
  `value_json` parses as JSON for the ops that need a value. Otherwise count it in `skipped`.
- Profile value unknown → add the key to `unknown_fields`.
- Ops: `eq`/`ne` equality (two lists compare as sets). `lt`/`le`/`gt`/`ge` numeric; ISO date
  strings compare as strings. `in`/`not_in`: the value is a list; a scalar profile value tests
  membership, a list profile value tests for a non-empty / empty intersection. `contains`: a
  list profile value contains the scalar value (a scalar profile value tests equality).
  `is_true`/`is_false`: bool profile values only. A type mismatch counts as `skipped`.
- `result`: `fail` if any condition evaluated false; else `pass` if at least one was
  evaluated and there are no unknown fields and nothing skipped; else `unknown`.

Two helpers record and check what a verdict depended on:

```python
def snapshot_deps(keys: Iterable[str], profile: dict[str, Any], *, as_of: date) -> dict[str, Any]
def deps_unchanged(deps: dict[str, Any], profile: dict[str, Any], *, as_of: date) -> bool
```

- `snapshot_deps`: derive the profile, then return `{key: value}` for every given key that is
  in `fields.FIELD_BY_KEY` (other keys are dropped). A value the profile does not have is
  stored as `None`.
- `deps_unchanged`: true when every key in `deps` has the same value in the derived profile
  now (a missing value equals `None`). Empty `deps` is always unchanged.

## 6. `life.llm`

### 6.1 `provider.py`

```python
class LLMError(Exception): ...          # the run itself failed (login, network, no executable, timeout)
class LLMQuotaError(LLMError): ...      # plan or rate limit reached
class LLMOutputError(LLMError): ...     # the model ran but gave no usable output, twice
class LLMCancelled(LLMError): ...       # the member stopped the work the call belonged to (below)
class BudgetExhausted(Exception): ...
# Callers: LLMOutputError is a problem of that one input (skip it and go on). LLMQuotaError and
# any other LLMError mean nothing else will work either: stop LLM work for this run and leave
# the remaining inputs pending.

AUTO = -1

@dataclass
class Budget:
    max_calls: int
    used: int = 0
    max_tokens: int | None = AUTO
        # AUTO: what is left of settings().max_llm_tokens_per_day when the budget is made
        # (None when that cap is 0). None: no token limit.
    def spend(self, n: int = 1) -> None
        # raises BudgetExhausted when used + n > max_calls, or when tokens_used >= max_tokens
    @property
    def remaining(self) -> int
    @property
    def tokens_used(self) -> int          # usage.tokens_since(day made) now minus when it was made
    @property
    def tokens_left(self) -> int | None

Tier = Literal["fast", "mid", "smart"]

@dataclass
class LLMResult:
    data: dict
    tier: str
    model: str
    seconds: float
    tokens: int | None
    workdir: Path | None

class LLMProvider(Protocol):
    def run(self, task: str, prompt: str, *, schema: dict, tier: Tier = "mid",
            files: dict[str, str] | None = None, timeout: int = 900,
            images: list[Path] | None = None) -> LLMResult: ...
    # images: pictures sent with the prompt (only the chat passes them, 8.14 "Attachments").
    # Codex gets one `-i <absolute path>` per picture placed before `-s` (the option takes
    # several values and would swallow the final "-"); Claude gets base64 image blocks before
    # the text (media type from the file's first bytes; another kind raises LLMError); the fake
    # provider records them in `calls[i]["images"]`. Checked on 2026-12-08: Codex in lean mode
    # (`view_image` off) still sees a picture given with `-i` (fast tier, about 4,800 tokens).

def get_provider() -> LLMProvider        # by settings().llm_provider, routed by claude_tasks (below)
def claude_tasks() -> frozenset[str]     # settings().claude_tasks split on commas and spaces
class RoutedProvider:                    # main provider, with some tasks on the Claude API
    def __init__(self, main: LLMProvider, tasks: frozenset[str], claude: LLMProvider | None = None)
    def provider_for(self, task: str) -> LLMProvider   # the Claude one (made on first use) for tasks
    def run(self, task, prompt, **kwargs) -> LLMResult # provider_for(task).run(...)
def load_schema(name: str) -> dict       # src/life/llm/schemas/<name>.json
def render_prompt(name: str, **values: str) -> str
    # src/life/llm/prompts/<name>.md; replaces every {{key}} in one regex pass over the
    # template (text inside a value is never treated as a placeholder); raises KeyError when
    # a placeholder in the template has no value, ValueError when a value is not a str
def inline_files(prompt: str, files: dict[str, str] | None) -> str
```

`files` maps a short name (forward slashes, e.g. `sources/1.txt`) to text. The model never
opens files itself: with the verified command below every shell command of the model is
rejected, and we keep it that way because collected documents are untrusted input. The
provider sends `inline_files(prompt, files)`, and the prompts refer to the files by name.

`inline_files` returns `prompt` unchanged when `files` is empty. Otherwise it appends, in
insertion order, one block per file:

```
\n\n=== 파일 시작: <name> ===\n<text>\n=== 파일 끝: <name> ===
```

The caller, not the provider, calls `budget.spend()` before each `run`.

Routing (2026-12-09): with `claude_tasks` set and `llm_provider` neither `claude` nor `fake`,
`get_provider()` returns a `RoutedProvider`: the named tasks go to `ClaudeApiProvider` (6.5),
every other task to the main provider. The real server runs `llm_provider = "codex"` with
`claude_tasks = "build,build_screen"`: the chat's app building (plan and screen, 8.14) is on
Claude Opus (smart tier), everything else, the chat itself included, on the Codex subscription.
The Codex lock (one call at a time) applies only to Codex calls; a build on Claude does not wait
for it. Since settings are re-read on every call, a change to `life.toml` applies to the next
call without a restart.

Stopping a call (2026-12-09), `life/llm/cancel.py`: a worker runs its calls inside
`cancel.watching(event)` (a thread-local `threading.Event`). `cancel.check()` raises
`LLMCancelled("멈췄어요.")` when the event is set; `cancel.on_cancel(stop)` runs `stop` from a
watcher thread (polling every `POLL_SECONDS = 0.5`) if the event is set while its block runs.
Every provider calls `check()` before a call; Codex kills the process tree (`_kill_tree`, as on a
timeout) and checks again after it, also while waiting for the Codex lock, with no second attempt;
Claude, only when watched, reads the stream event by event and closes it from the watcher; the
fake provider checks before each call. Calls outside `watching` (every worker but the chat's)
behave as before. The chat's 멈추기 uses it (8.14 "Stop, send now, progress").

### 6.2 `codex_cli.py`: `CodexCliProvider`

Finds the executable in this order and caches it in memory (re-resolve when the cached path
no longer exists):

1. `settings().codex_exe`
2. `shutil.which("codex")`
3. `<InstallLocation>\app\resources\codex.exe`, where InstallLocation comes from
   `powershell.exe -NoProfile -NonInteractive -Command "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation"`
   (fall back to `pwsh` when `powershell.exe` is missing)

If none exists raise `LLMError` with a Korean message saying the Codex app or CLI is needed.

Command (argument list, prompt on stdin as UTF-8):

```
<exe> exec --json --ignore-user-config --ignore-rules --ephemeral --skip-git-repo-check
      -s read-only -m <model> -c model_reasoning_effort=<effort> -c web_search=disabled
      -C <workdir> --output-schema <workdir>/schema.json --color never -
```

No `-o <file>`: the Codex app from the Microsoft Store could not write files under the home of
that time, `%LOCALAPPDATA%\Life` (Windows redirects a packaged app's AppData writes, and Codex stops with
"path contains a reparse point"; found on 2026-12-07 in the first real run, the earlier checks
ran in a folder under `%TEMP%`, where it works). The answer is the `text` of the last
`item.completed` event whose item type is `agent_message` (`final_message(events)`). The code
writes that text to `workdir/out.json` itself, only for reading a run later. Reading files from
the work folder (`schema.json`, the lean instructions file) works.

**Lean mode** (`settings().codex_lean` = 1, the default). Codex sends its own agent
instructions, tool definitions and workspace notes before every prompt (about 91,000
characters, about 13,000 tokens). This app only wants one JSON answer about text inside the
prompt, so `lean_args()` adds, between the common options and `-C`:

- `-c model_instructions_file="<work_dir()/codex-instructions.md>"`, a file holding the short
  `LEAN_INSTRUCTIONS` (answer with one JSON object; everything needed is in the request; no
  commands, files or tools);
- `-c` for each of `LEAN_CONFIG` (permissions, environment, skills and collaboration
  instructions off, `features.multi_agent=false`);
- `--disable <name>` for each of `LEAN_FEATURES_OFF` (apps, plugins, shell, browser and the
  other tools).

Checked with `codex debug prompt-input`: about 4,200 characters are left. If a lean attempt
exits non-zero before any `turn.completed` event, lean mode is switched off for the rest of the
process (an option may not exist in another Codex version) and the retry runs plain.

Every attempt that got as far as the model is recorded with `usage.record` (6.4).

This exact form was verified on this machine with Codex CLI 0.171 on 2026-12-03. With
`--json`, stdout carries one JSON event per line, stderr stays empty and the prompt is not
echoed anywhere. A good run and a failed run (exit code 1) look like this:

```
{"type":"thread.started","thread_id":"..."}
{"type":"turn.started"}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"{...}"}}
{"type":"turn.completed","usage":{"input_tokens":21665,"cached_input_tokens":0,"output_tokens":803,"reasoning_output_tokens":88}}

{"type":"item.completed","item":{"id":"item_0","type":"error","message":"..."}}
{"type":"error","message":"..."}
{"type":"turn.failed","error":{"message":"..."}}
```

**Error messages** of an attempt = `message` of `error` events, `error.message` of
`turn.failed` events and `item.message` of `item.completed` events whose item type is `error`.
Stdout lines that are not JSON objects are ignored.

- `workdir` = `work_dir()/<task>-<UTC yyyymmddHHMMSS>-<6 hex>`; write `schema.json` and
  `prompt.md` there. `prompt.md` is the final prompt after `inline_files`, the same text that
  goes to stdin.
- Capture stdout and stderr and append both to `workdir/run.log` for every attempt.
  Environment: inherited plus `NO_COLOR=1`.
- Success = exit code 0, and the final agent message exists, parses as a JSON object and
  validates against `schema` with `jsonschema`. Check the exit code first: a failed run can
  still carry an agent message. An `error` item next to a good answer (for example "Code Mode
  is unavailable" in lean mode) does not make the run fail.
- Not successful, and `(?i)usage limit|rate limit|quota|too many requests|\b429\b` matches the
  error messages or stderr → `LLMQuotaError` at once, no retry. The pattern is applied to
  nothing else (collected documents may contain such words).
- At most two attempts in total. After a failed attempt try once more; if the last attempt
  ended with a non-zero exit code raise `LLMError` (with the exit code and the error messages,
  cut to 500 characters), and if it ended with exit code 0 but no usable output raise
  `LLMOutputError` (with the reason).
- Exception messages are Korean and never contain prompt, document or model text.
- `tokens` = the sum of `usage.input_tokens + usage.output_tokens` over the `turn.completed`
  events of the successful attempt, `None` when there is none.
- Only one Codex call at a time across processes: hold an exclusive lock on
  `home()/llm.lock` for the duration of the run (`msvcrt.locking` on Windows; poll every
  second, give up with `LLMError` after `timeout` seconds).
- On `subprocess.TimeoutExpired` kill the process tree and raise `LLMError` at once (a hang
  is treated as a failure of the run, not of the input).
- `cleanup_workdirs(max_age_days: int = 3) -> int` removes old working directories;
  the provider calls it once per process.

### 6.3 `fake.py`: `FakeProvider`

```python
class FakeProvider:
    def __init__(self, responses: dict[str, dict | list | Callable[..., dict]] | None = None)
    calls: list[dict]     # each: task, prompt, schema, tier, files
```

`responses[task]` is a dict (returned every time), a list (popped from the front, the last
element repeats), or a callable `(prompt, files) -> dict`. Every response is validated
against the schema, and a violation raises `LLMOutputError` (so tests catch contract drift).
A missing task raises `LLMError`. `responses[task]` may also be an exception instance, which
is raised.

### 6.4 `usage.py`

Every model run appends one JSON line to `logs_dir()/llm-usage.jsonl`:
`{at, day (local date), task, tier, model, seconds, ok, input, cached, output, reasoning, usd?}`.
`input` is everything sent, cached tokens included; `usd` is there for runs billed per token
(the Claude API).

```python
def record(*, task, tier, model, seconds, usage: dict | None, ok: bool,
           usd: float | None = None) -> None                 # never raises
def entries(*, since: date | None = None) -> list[dict]     # bad lines are skipped
def total(row: dict) -> int                                  # input + output
def tokens_today(day: date | None = None) -> int
def tokens_since(day: date) -> int                           # that day and every later day
def by_day(days: int = 7, *, today: date | None = None) -> list[dict]
    # [{day, calls, input, cached, output, reasoning, total, usd}], newest first
def provider_of(model: str) -> str                           # 'claude' for claude-*, else 'codex'
PERIODS = (("오늘", 0), ("최근 7일", 6), ("이번 달", None))
def summary(today: date | None = None) -> list[dict]
    # [{key: 'codex'|'claude', periods: [{label, calls, tokens, usd}], models: [names]}], one per
    # provider in the log; the settings card "모델 사용량" (9.4) shows it
```

`Budget` reads the usage log so a budget also counts runs made by a sub-budget. Its cap is what
is left of today's cap when it is made (`tokens_today()`), and it counts with
`tokens_since(<the day it was made>)`, so a run that goes on past midnight keeps its limit
(counting only today's entries made the used tokens drop to zero at midnight). `life
status` prints today's calls and tokens against the cap, and the cost when there is one.

### 6.5 `claude_api.py`: `ClaudeApiProvider`

`llm_provider = "claude"` runs every task on the Claude API through the official `anthropic`
Python SDK, paid from the Console organization's API credits (a claude.ai Max, Ultra or Team
plan can link monthly credits to one Console organization).

- **Credentials.** `api_key()` = `settings().claude_api_key`, else `secrets_dir()/anthropic.key`
  (BOM and quotes stripped). Without either, the SDK's own lookup runs (`ANTHROPIC_API_KEY`,
  then an `ant auth login` profile). No credential at all → `LLMError` with a Korean message
  saying where the key goes. The key is never logged.
- **Which key.** Create the key in the Console with its Scope set to one workspace. A key whose
  Scope is the whole organization is refused on every call with a 400 ("not scoped to a
  workspace … must include the anthropic-workspace-id header"); life sends no such header.
  (On 2026-12-09 a temporary 설정 > AI 모델 paste box put the first working key in place from a
  phone; it was removed the same day at the user's request.)
- **Models.** `claude_model_<tier>` and `claude_effort_<tier>`: Haiku 5.5 at low effort for
  triage, Sonnet 5.5 at high effort for extraction and resolving, Opus 5.5 at high effort for
  judging, POINT and asks. Thinking is left to the model (adaptive is the default on all three).
- **Request.** One user message: `inline_files(prompt, files)`. `max_tokens` 64,000,
  `output_config = {effort, format: {type: json_schema, schema: api_schema(schema)}}`, streamed
  (`messages.stream(...).get_final_message()`), `timeout` passed through. `api_schema` drops
  the keywords structured outputs do not take (`minimum`, `maxLength`, `pattern`, ...); the full
  schema is checked with `jsonschema` after the answer, as for Codex.
- **Refusal fallbacks.** For the models in `FALLBACK_MODELS` (Opus 5.5, Sonnet 5.5 and others
  that take it) the request goes through `client.beta.messages.stream` with
  `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"`: when the model declines
  for policy reasons, the API runs the same request on a fallback model in the same call. The
  answer is the text after the last `fallback` block, and the model recorded is the one that
  served (`message.model`).
- **Attempts.** At most two. `stop_reason` `refusal` (after any fallback) or `max_tokens` →
  `LLMOutputError` at once; JSON that does not parse or does not match the schema → one more
  attempt, then `LLMOutputError`. The SDK itself retries rate limits, overload and connection
  errors (`max_retries=3`).
- **Errors.** Rate limit after the SDK's retries, payment or spend-limit errors, and a 400 that
  says the credit balance is too low → `LLMQuotaError`. Request too large → `LLMOutputError`.
  Authentication, other 400s (a wrong model name), timeouts, connection and server errors →
  `LLMError`. Messages are Korean and carry no prompt or model text.
- **Records.** The final prompt goes to `work_dir()/<task>-<stamp>-<hex>/prompt.md` like Codex;
  `run.log` there gets one line per attempt (served model, stop reason, token counts, request
  id). Every attempt that got an answer is recorded with `usage.record`, `input` = fresh +
  cache read + cache write tokens, `cached` = cache read, `usd` from `PRICES` (USD per million:
  Opus 5.5 4/20, Sonnet 5.5 2/10, Haiku 5.5 0.10/0.50; cache reads at their own rate, cache writes
  at 1.25 x input). `LLMResult.tokens` = input + output.
- No cross-process lock: unlike the Codex CLI, API calls do not share a local process.

## 7. `life.collect` (LLM-free)

### 7.1 `http.py`

```python
class FetchError(Exception): ...
class PoliteClient:
    def __init__(self, *, delay_sec: float | None = None, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None)
    def get(self, url: str, *, referer: str | None = None) -> httpx.Response
    def close(self) -> None
```

- At least `delay_sec` (default `settings().fetch_delay_sec`) between requests to the same host.
- Up to 3 attempts on timeouts and 5xx, waiting 2 s then 5 s. Raise `FetchError` after that
  and on 4xx. Follow redirects.
- User-Agent `Mozilla/5.0 (compatible; life-collector/0.1)`. No contact details, no cookies
  kept between runs.
- `transport` exists so tests can use `httpx.MockTransport`.

### 7.2 `adapters.py`

```python
@dataclass
class Fetched:
    url: str                       # canonical URL used for de-duplication
    title: str
    format: str                    # 'html' | 'pdf' | 'hwpx' | 'hwp' | 'txt'
    content: bytes
    publisher: str | None = None
    published_at: str | None = None
    meta: dict = field(default_factory=dict)
    children: list["Fetched"] = field(default_factory=list)   # attachments

def discover(source: dict, client: PoliteClient, *,
             is_known: Callable[[str], bool]) -> Iterator[Fetched]
```

`source["config"]["adapter"]` picks the adapter:

- `page`: fetch `source.url`; yield one `Fetched` (html) whose children are the attachments
  linked from the page. Attachments are taken only when `config.attachment_patterns` is
  given: a link must match one of those regexes (on the URL or the link text), must match
  `config.attachment_href` (a regex on the URL) when that is given, and must match none of
  `config.attachment_exclude`. At most `config.max_attachments` (default 10) are fetched.
  An attachment whose URL is already stored (`is_known(url)`) is not downloaded again, in
  this and in the two board adapters: the year-end booklet alone is 36 MB, and the page is
  read every morning. The check comes after the format choice below, so a stored PDF is not
  replaced by its HWP twin. A file replaced under the same URL is therefore not noticed.
- `file`: fetch `source.url`; one `Fetched`. Format from the content type or magic bytes
  (`%PDF`, zip with `mimetype`/`Contents/` → hwpx, OLE header → hwp). Title from `config.title`.
- `nts_board`: fetch the list page(s); for each post newer than `config.since_days` (default 60)
  whose title matches any `config.include` keyword and no `config.exclude` keyword, skip it
  when `is_known(post_url)`, otherwise fetch the post and its attachments. A post that is
  already known is not fetched again, so a later edit of a post is not noticed.
- `korea_press`: one korea.kr press release page with its attachments.

`{year}` and `{next_year}` in a source URL and in `config.title` are replaced by the current
and the next local year at fetch time (the tax calendar needs the year in its URL).

Attachment choice: when the same file is offered in several formats keep one, preferring
PDF, then HWPX, then HWP. A zip download is unwrapped to the PDF (else the HWPX) it holds
(`unwrap_archive`); other zips are dropped. What was left out is listed in the parent's
`meta.skipped_attachments`. `config.meta` (dict) is merged into the `meta` of every `Fetched`;
it is used for `proposal: true` on government proposals. The income year of yearly material
is not written in the seed any more: it is worked out when the document is read (7.3).

### 7.3 `parse.py`

```python
def html_to_text(html: bytes | str, *, selectors: Sequence[str] = ()) -> str
def pdf_to_text(data: bytes) -> str       # pages separated by "\n\n[p.N]\n"
def hwpx_to_text(data: bytes) -> str
def hwp_to_text(data: bytes) -> str       # HWP 5 (OLE) files, read with olefile
class UnreadableDocument(Exception): ...  # the message is the Korean reason shown to the user
def split_sections(text: str, *, max_chars: int) -> list[tuple[str | None, str]]  # (heading, text)
def target_tax_year(today: date) -> int   # year - 1 in January..March, else the year
def cycle_tax_year(title: str, text: str) -> int | None
def parse_pending(conn) -> dict           # {'parsed': n, 'skipped': n, 'errors': n}
```

- All `*_to_text` functions return NFC-normalized text
  (`unicodedata.normalize("NFC", ...)`) with `\r\n` turned into `\n`.
- `html_to_text`: drop script/style/nav/header/footer; use the first matching selector as
  the content root when given; collapse blank lines; keep table cells separated by ` | `.
- `hwp_to_text`: reads the `BodyText/Section<n>` streams (raw-deflate when the file header
  says compressed) and takes the paragraph text records (tag 67). A file that is not an HWP 5
  file, has a password, or is a distribution (read-only) document raises `UnreadableDocument`.
- `split_sections`: cut at page markers and blank-line paragraph boundaries so that no
  section exceeds `max_chars`; never cut inside a line. The heading is the first line that
  has a Hangul syllable or an ASCII letter, when it is under 60 characters, else `None`
  (page numbers such as `55` or `- 26 -` are not headings).
- `parse_pending`: for documents with status `fetched`, parents before their attachments →
  write `text/<doc_id>.txt` and `text/<doc_id>/<seq:04d>.txt`, call `set_document_text` and
  `replace_sections`. A document becomes `skipped` (with a Korean detail) when:
  - a newer version of it was collected (`superseded_by` is set);
  - it cannot be read (`UnreadableDocument`);
  - its text has fewer than 200 meaningful characters (a parent with little text of its own is
    skipped this way; its attachments are parsed on their own). A source can ask for more
    with `config.min_chars`, which applies to its top-level documents only: a guide page that
    is just a list of links, or next year's calendar before it is filled in, would otherwise
    cost an LLM call for nothing;
  - it is an attachment that repeats its parent: at least 0.9 of its 6-character shingles
    (text reduced to Hangul, ASCII letters and digits) occur in the parent's text. A press
    release is usually posted as a page and again as a PDF, and reading both doubles the
    LLM cost.
  The other way round, when an attachment contains at least 0.9 of its parent's shingles and
  the parent was parsed in the same call, the parent and its sections are set to `skipped`
  and only the attachment is read.
- **Yearly editions.** For a source whose config has `"cycle": "yearend"`, `parse_pending`
  writes the income year into the document's meta, unless the meta already has `tax_year`:
  `tax_year = cycle_tax_year(title, text)`, `as_of = "<tax_year>-12-31"`, and `basis` =
  `"previous_year"` when `tax_year < target_tax_year(today_local())`, else `"current"`.
  `cycle_tax_year` looks for `20XX년 귀속` (or `'XX년 귀속`) in the title, then any `20XX년`
  in the title, then `20XX년 귀속` in the first 3000 characters of the text. `basis` is
  decided once, when the document is read.

### 7.4 `sources.py` and `run.py`

```python
SEED_SOURCES: list[dict]                       # key, name, domain, kind, url, config
def seed_sources(conn) -> None
    # upserts all seeds, then disables (never deletes) every source that is not a seed
def collect_all(conn, *, only: Sequence[str] | None = None,
                client: PoliteClient | None = None) -> dict
    # {'sources': n, 'new_documents': n, 'unchanged': n, 'errors': [{'source': key, 'error': str}]}
    # plus, when there are any: 'catalog': {source key: gov24.sync stats} and
    # 'notices': [{'source': key, 'notice': str}]
```

A source whose config has `"adapter": "gov24"` is read with `gov24.sync` (7.6) instead of an
adapter. `gov24.NoKey` is not an error of the source: it goes to `notices`, and the source is
marked checked with the message as its error so that `life sources` shows it.

Raw bytes are stored at `raw/<source_key>/<hash[:2]>/<hash>.<ext>`. A document whose
`(url, content_hash)` already exists is counted as unchanged (only documents that were
fetched are counted; attachments left alone because their URL is stored are not). The content hash of an HTML
document is the hash of its selected text (`html_to_text` with the source's selectors), so
that changing page chrome does not create a new version. One failing source does not stop
the others; record the error with `mark_source_checked`.

Seed sources for v1 (every URL was fetched and checked on 2026-12-03):

| key | adapter | url | notes |
|---|---|---|---|
| `nts.yearend.guide` | `page` | `https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi=2304&cntntsId=238938` | 연말정산 종합안내. `cycle: yearend`, `min_chars: 1000` (the page itself is a list of links). Attachments whose link is a file download (`attachment_href: nttFileDownload`) and whose text matches `책자`, `월세액`, `리플릿` or `개정세법`. The booklet is found here each year (its download is a zip holding the PDF), not through a fixed file URL |
| `nts.press` | `nts_board` | `https://www.nts.go.kr/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028` | The list links are JavaScript; a post is read with `selectNttInfo.do?mi=2201&bbsId=1028&nttSn=<data-id of the list link>` |
| `korea.tax-reform` | `korea_press` | `https://www.korea.kr/briefing/pressReleaseView.do?newsId=156773219` | 2026년 세제개편안 (2026-08-03, 재정경제부). `meta: {proposal: true}`: nothing in it is final |
| `nts.tax-calendar` | `page` | `https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear={year}` | 세무일정, this year. Title `국세청 세무일정 {year}`. `min_chars: 1500` |
| `nts.tax-calendar.next` | `page` | `...&taxYear={next_year}` | 세무일정, next year. `min_chars: 1500`: the page exists all year but holds only its frame (about 800 characters) until the schedule is published, and is skipped as too short until then |
| `nts.income.*`, `nts.eitc.*` | `page` | `NTS_CONTENT_URL` = `https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi={mi}&cntntsId={cntnts_id}` | 국세청 guide pages, made with `nts_content_page(key, title, mi, cntnts_id, *, domain='tax')` and listed in `NTS_INCOME_PAGES`, which `SEED_SOURCES` ends with. Config `{adapter: page, title, publisher: 국세청, selectors: ['#contents']}`, name `국세청 <title>`, no attachments. The title is set because a page's `<title>` is often the first entry of its menu. Checked on 2026-12-07 |

The 국세청 guide pages (`mi`, `cntntsId`):

| key | title | mi | cntntsId | domain |
|---|---|---|---|---|
| `nts.income.overview` | 종합소득세 개요(신고·납부 기한과 납부기한 연장) | 2224 | 7664 | tax |
| `nts.income.refund` | 종합소득세 모두채움 신고 안내(환급) | 41095 | 239072 | tax |
| `nts.income.prefilled` | 종합소득세 모두채움 신고 안내(납부) | 40483 | 238978 | tax |
| `nts.income.bookkeeping` | 종합소득세 기장의무와 경비율 판단 | 2230 | 7669 | tax |
| `nts.income.simple-books` | 간편장부 안내 | 2231 | 7670 | tax |
| `nts.income.interim` | 종합소득세 중간예납 안내 | 2236 | 7673 | tax |
| `nts.income.interim-estimate` | 종합소득세 중간예납추계액 신고 안내 | 2238 | 7675 | tax |
| `nts.income.housing-rent` | 주택임대소득 과세대상과 비과세 | 2251 | 7682 | tax |
| `nts.eitc.intro` | 근로장려금 소개 | 2450 | 7781 | benefit |
| `nts.eitc.child` | 자녀장려금 소개 | 2451 | 7782 | benefit |
| `nts.eitc.eligibility` | 근로·자녀장려금 신청자격 | 2452 | 7783 | benefit |

On 2026-12-07 each of these was fetched and parsed into one section of 540 to 7,000 characters.
The text keeps the zoom box line (`글자크기 가 가 가 가`) at its top; it is harmless.

`nts.press` keywords: include `연말정산`, `종합소득세`, `부가가치세`, `세액공제`, `소득공제`,
`장려금`, `신고`, `납부`, `환급`, `개정`, `간이과세`, `원천징수`; exclude `간담회`, `업무협약`, `MOU`,
`인사`, `방문`, `세무조사`, `국제회의`.

### 7.5 `collect/cli.py`

`register(subparsers)` adds `collect [--only KEY ...]`, `parse`, `sources`. `collect` prints
each notice as `알림 - <source>: <notice>`.

### 7.6 `gov24.py`: the 정부24 service catalog

Source `gov24.services` (domain `benefit`, kind `board`, config
`{"adapter": "gov24", "per_page": 1000, "publisher": "행정안전부(정부24)"}`). It reads the
공공데이터포털 API "행정안전부_대한민국 공공서비스(혜택) 정보" (`https://api.odcloud.kr/api/gov24/v3`):
`serviceList` (one row per service with its text fields) and `supportConditions` (the same
services with condition codes `JA....`, each `"Y"` or null; `JA0110`/`JA0111` are an age range).
Checked on 2026-12-07: 10,899 services, the whole listing in about 25 seconds.

```python
def api_key() -> str | None
    # settings().data_go_kr_key, else secrets_dir()/data_go_kr.key (BOM and quotes stripped)
def entry_hash(fields: dict, conds: dict) -> str   # 조회수, 수정일시, 등록일시 left out
def to_rows(services: list[dict], conditions: list[dict]) -> list[dict]   # rows for sync_catalog_entries
def sync(conn, source: dict, client: PoliteClient) -> dict
    # sync_catalog_entries stats plus 'listed'. Raises NoKey (no key) or FetchError
```

- The key goes in the header `Authorization: Infuser <key>`, never in the URL, and is never
  logged. Parameters: `page`, `perPage`, `returnType=JSON`; at most 40 pages per endpoint.
- Fewer rows than `totalCount` → `FetchError` (nothing stored).
- A listing below 0.8 of the active entries already stored is treated as a broken answer:
  `FetchError`, nothing stored, nothing marked gone.
- No LLM reads the catalog. Items are made from it by code (8.11).

## 8. `life.pipeline`

Stored item `body` = the extracted item without the keys that are columns (`title`, `aliases`,
`kind`, `summary`, `status`, `confirmed`, `effective_from`, `effective_to`, `tax_year`), plus a
`quote_verified` boolean on every condition, on `benefit`, on every action and every change.

### 8.1 `evidence.py`

```python
def normalize_text(s: str) -> str
def quote_in_text(quote: str | None, text: str) -> bool
def locate_quote(quote: str | None, text: str) -> tuple[int, int] | None
def evidence_windows(text: str, quotes: Sequence[str], *, max_chars: int, radius: int = 500) -> str
```

`normalize_text` works character by character, so that every output character knows the
index of the input character it came from (keep that map in a private helper; `locate_quote`
needs it): NFKC of the single character; drop whitespace; unify `ㆍ·•‧∙` to `·`, curly quotes
to straight ones, `～〜` to `~` (NFKC already turns full-width punctuation into ASCII). Then,
on the result, drop every `,` that sits between two digits (thousands separators).

`quote_in_text` is false for `None` and for quotes shorter than 4 normalized characters;
otherwise it is normalized containment.

`locate_quote` returns the `(start, end)` span in the original `text` of the first normalized
occurrence of the quote, or `None` under the same rule as `quote_in_text`.

`evidence_windows` returns `text` itself when it has at most `max_chars` characters.
Otherwise it locates every quote, widens each span by `radius` characters on both sides and
then out to the nearest line breaks, merges overlapping spans, and joins the pieces in
document order with `\n[…]\n`, leaving out the pieces that would push the result over
`max_chars`. When no quote can be located it returns the first `max_chars` characters.

### 8.2 `extract.py`

```python
def extract_pending(policy_conn, provider, *, budget: Budget, limit: int | None = None,
                    document_id: int | None = None, profile: dict | None = None) -> dict
```

For each section with status `pending` (only those of `document_id` when it is given), after
the gate below: `budget.spend()`, render the `extract` prompt (document title, publisher,
published date, basis text, domain of the source, section heading, `fields.describe_for_llm()`,
section text, today), run with `schema=load_schema("extract")`, `tier="mid"`, then call
`upsert_extracted`, set the section to `extracted`, record its line hashes with
`add_seen_lines` and call `refresh_document_extraction_status`.

**The gate** (`gate.py`). Government material says the same thing many times, so code decides
what the model reads. Before the loop, `gate.backfill_seen_lines` records the lines of every
section extracted before line tracking existed (only while `seen_lines` is empty; catalog
documents are left out). Then, per section, in this order:

1. **Reference editions.** `gate.reference_reason`: a document whose title matches
   `REFERENCE_TITLE` (책자, 상세본, 상세 설명, 문답, Q&A, 질의응답, 인포그래픽, 카드뉴스, 영문,
   English) is set to `skipped` with `REFERENCE_SKIP_NOTE` when its source has another current
   document (not superseded, not skipped) whose title does not match. The parentless HTML page
   that links the files does not count as that other document. Board sources are never
   skipped this way. Counted in `skipped_reference`.
2. **Lines already read.** A line counts when it has at least 8 characters after NFKC and
   whitespace folding (`gate.line_hash`); shorter lines (bullets, numbers) are neither seen
   nor new. `gate.new_lines_view(text, seen)`:
   - no counted line is new → `skipped` with `SEEN_SKIP_NOTE` (counted in `skipped_seen`);
   - more than 0.6 of the counted lines are new → the whole section is read;
   - otherwise only the new lines with 2 lines of context on each side, the pieces joined by
     `\n[…]\n` (a **partial** read, counted in `partial`). The heading sent to the model gets
     ` (이미 읽은 부분은 […]로 줄였습니다)`, and `upsert_extracted` gets `partial=True` (8.3).
3. **News that says nothing about the owner.** Only with a `profile`, only for board sources:
   `gate.relevance(title, text, gate.owner_terms(profile, today))` counts the distinct owner
   words in the title and the first 4000 characters. Below `settings().extract_min_score` the
   section stays `pending` (counted in `deferred`) and is scored again on the next run, so a
   profile change can bring it in. `owner_terms` adds the words of every possibility for each
   unknown value, so an empty profile lets every post through; a few words (지원금, 바우처,
   누구나, 모든 국민, 전 국민) are always in.
4. **Noise.** `gate.compact` removes page-number lines, table-of-contents leader lines and
   short lines (8 to 60 characters) repeated as running headers, and folds blank runs. The
   compacted text is what the model reads and what quotes are checked against.

The CLI passes the profile unless `--all-news` or `--doc` is given. Measured on the owner's
data on 2026-12-07: of 815,203 pending characters, 179,962 are read; reference editions
skipped account for 603,808 characters, and 4 news posts wait.

- **Order.** Reference material first, so that an item gets its base from the detailed
  source and news about it arrives as an amendment: by the kind of the document's source
  (`file`, then `page`, then `board`), then document id, then seq. `limit` cuts this list.
- A section whose document has been superseded by a newer version is set to `skipped`
  ("더 새로운 버전의 문서가 수집되어 읽지 않습니다") without an LLM call.
- `LLMOutputError` → section `error` with the detail, continue with the next section.
- `LLMQuotaError`, `BudgetExhausted` or any other `LLMError` → stop and return with `stopped`
  set to `"quota"`, `"budget"` or `"llm_error"`. The section stays `pending`. Catch
  `LLMOutputError` before the general `LLMError`.
- Basis text: `"<tax_year>년 귀속 자료 (전년도 기준)"` when `document.meta.basis == "previous_year"`,
  otherwise `"현행"`.
- Prompt placeholders: `doc_title`, `doc_publisher`, `doc_published_at`, `doc_basis`, `domain`,
  `section_heading`, `today`, `field_dictionary`, `section_text`. A missing publisher, date or
  heading is rendered as `미상`. `domain` is rendered in Korean: `tax` 세금, `benefit` 지원금·복지,
  `realestate` 부동산·대출, `business` 사업자.
- A section whose text file is missing or empty is set to `skipped` without an LLM call.
- Returns `{'sections': n, 'items_new': n, 'items_updated': n, 'errors': n, 'stopped': str | None,
  'skipped_reference': n, 'skipped_seen': n, 'partial': n, 'deferred': n}`.

Two rules of the `extract` prompt depend on the basis text and matter to the later steps:
for a "전년도 기준" document the dates printed in it are last round's, so they go to
`due_text` (for example "전년도 기준 2026.2.28.까지") with `due` null, while the recurring
procedure and the things to prepare are still extracted; for a "현행" document one-off
filing or payment dates that have already passed are not extracted, and a schedule with
several dates lists only the ones still to come.

A third rule is about schedule tables (one line per month, day and event, such as the tax
calendar): events of the same kind become one item with one dated action per remaining date,
and nothing that is not for corporations only may be left out, monthly events included.
Without it the whole-year calendar, read in January, came back without several monthly
filings (14 items); with it they are all there (22 items with about 150 quotes, every one
verified, in one call of five to six minutes). An item with many dates is what 8.5 and 8.6
expect: the verdict names the next date, and is written again when that date has passed.

### 8.3 `upsert.py`

```python
def upsert_extracted(policy_conn, provider, extracted_items: list[dict], *, document: dict,
                     section: dict | None, section_text: str, domain: str,
                     budget: Budget, partial: bool = False) -> dict
    # {'new': n, 'updated': n, 'verified': n, 'stale': n}
    # partial: the section was read as its new lines only (8.2). An `update` of an item that is
    # not revived is then always an amendment: the base came from a whole text, and the new
    # lines alone would lose the rest. New items and `same` are handled as usual.
```

An item has a **base** (the body extracted from one document) and **amendments** (what
later documents said about the same item). A press release or a government proposal usually
covers only part of a rule, so it must not replace the detailed base that came from a guide
or a booklet, and a proposal must not flip the status of a rule that is in force. The base is
replaced only by a newer version of the document family it came from.

The stored body is the extracted item's `audience`, `conditions`, `benefit`, `actions`,
`changes`, `source_note` (with the `quote_verified` flags), plus
`base: {document_id, section_id, source_id, doc_url, as_of}` and `amendments: [...]`.

Per extracted item:

1. **Evidence.** Verify every quote against `section_text`. Record `quote_verified` on the
   element. A condition whose quote is not verified gets `hard = False` (it can no longer
   reject anyone automatically).
   **Proposals.** When `document.meta.proposal` is true, every item of the call gets
   `confirmed = False`, and a status of `시행중` or `시행예정` becomes `예고`, whatever the
   model wrote: what a government proposal says is never final.
2. **Resolve.** Candidates = `search_items(title, domain=domain, limit=5, statuses=None)`,
   also trying each alias, keeping the best score per candidate.
   - No candidate at or above 0.35 → new item.
   - A candidate with score 1.0 whose comparable content equals the extracted one → `same`,
     no LLM call. Comparable content: status, confirmed, effective dates, tax_year, the three
     benefit texts, and the sorted lists of (condition field, op, value_json, text) and
     (action text, due).
   - Otherwise the item needs a decision: a 1.0 candidate whose content differs (a real
     change, or only different wording?) or candidates between 0.35 and 1.0. Collect all such
     items of this call and decide them in **one** `resolve` run (`tier="fast"`, one
     `budget.spend()`). Each pair carries a compact description of both sides: title,
     aliases, kind, summary, status, confirmed, effective dates, tax_year, the benefit texts,
     the condition texts with their values and the action texts with their due dates; a
     candidate that has amendments also lists their `as_of` and `change_summary`.
     The prompt placeholder `pairs_json` is
     `[{"new_index": <index in extracted_items>, "new": {...}, "candidates": [{"key": ..., ...}]}]`
     with the candidates at or above 0.35 (at most 3 per item). A decision whose `match_key`
     is not among that item's candidates is treated as `different`, and so is an item the
     model returned no decision for. `LLMOutputError` on the resolve run → treat all
     ambiguous items as `different` (a duplicate is better than a wrong merge). `LLMQuotaError`,
     any other `LLMError` and `BudgetExhausted` propagate to the caller, and nothing of this
     call has been applied at that point: resolve before applying any item.
3. **Apply.** `doc_as_of = document.meta.get("as_of") or document.published_at or document.fetched_at[:10]`.
   - New or `different` → `insert_item` with `unique_item_key` (this document becomes the
     base; `as_of = doc_as_of`), then `add_evidence`.
   - `same` → `touch_item_verified`, with `stale=True` when `doc_as_of < (item.as_of or "")`.
     The stored wording stays as it is. (Not for a revived item, see below.)
   - `update` from **another part of the base document** (the same document row, another
     section; not for a revived item) → nothing is thrown away. A booklet names a deduction in
     its list of changes, in the chapter about it and again among the questions, and each
     part says something the others do not. The part that says more carries the base:
     compare `_weight` = the total length of the condition texts, the action texts and the
     three benefit texts (`changes` is left out: a list of changes is short on the rule
     itself). When the new part is heavier, it becomes the base and the item's columns come
     from it, and what the base said until now is kept as an amendment (its own section id,
     `change_summary` = "같은 문서의 다른 부분에 나온 내용입니다."). Otherwise the new part is
     added as an amendment like any other (see below). Either way a new version is written.
   - `update` from a **restatement** of the base → when `doc_as_of >= (item.as_of or "")`:
     `update_item` with the new extraction as the base (`as_of = doc_as_of`; keep only the
     amendments whose `as_of` is later than `doc_as_of`), then `add_evidence`. When the
     document is older: `touch_item_verified(stale=True)`, content unchanged.
     A document is a restatement when it has the same URL as the base document (a newer
     version of that address, or the base's own section read again), or it comes
     from the same source as the base document, that source's kind is `page` or `file`, and
     the two documents have the same **title family**: the title after NFKC and lower-casing,
     keeping only Hangul syllables and ASCII letters. One page source carries several
     different files (a booklet, leaflets, a summary of changes), and each year's edition has
     a new URL and a new year in its title; only a new edition of the same kind of document
     replaces the base (`2025년 … 신고안내(책자)` → `2026년 … 신고안내(책자)`).
   - **Revived item.** When the stored item has status `종료` and the extracted one has
     another status, the item starts over from this document, whatever its source and
     whether the decision was `same` or `update`: it is applied like a restatement (and, like
     one, only when the document is not older than the item's `as_of`). A yearly deadline
     that ended last year comes back this way when the next calendar is published.
   - `update` from any other document → an **amendment**. Add to `body["amendments"]`
     `{document_id, section_id, doc_url, doc_title, as_of, change_summary, summary, status,
     confirmed, effective_from, effective_to, tax_year, conditions, benefit, actions, changes}`,
     sorted by `as_of`, keeping the newest 10. It replaces an amendment with the same
     `doc_url` when that one came from the same section or from an older version of the
     document; amendments from other sections of the same document stay.
     Then `update_item` with the item's columns unchanged (title, aliases, summary, kind,
     status, confirmed, dates, tax_year, basis_note, as_of) and the new body, then
     `add_evidence`.
   - `change_summary` comes from the resolve decision. Where there is none, build a short
     Korean line in code naming what differs (status, dates, amounts).
   - Evidence rows of a new version are always rebuilt from the whole body, base and
     amendments, so that the current version's evidence is complete: one row per element
     that has a quote, `field` is the path (`conditions[0]`, `benefit`, `actions[1]`,
     `changes[0]`, `amendments[2].conditions[0]`), `claim` is the element's text, and
     `document_id` / `section_id` come from `base` or from the amendment.
4. **Basis note.** It follows the base: when the base document has
   `meta.basis == "previous_year"` the note is
   `"<tax_year>년 귀속 자료 기준입니다. 올해 개정 여부는 확인이 필요합니다."`, otherwise `None`.

### 8.4 `point.py`

```python
def ensure_point(me_conn, provider, *, budget: Budget) -> str
```

Empty profile → `""` without a call. Otherwise return the stored point for the current
profile hash, or generate one with the `point` prompt (`tier="smart"`, one `budget.spend()`;
placeholders `today`, `profile_json`, `unknown_fields` as in 8.5) and save it. On any
`LLMError` or `BudgetExhausted` return a plain Korean bullet list of the known profile values
and do not save it.

### 8.5 `match.py`

```python
def match_all(policy_conn, me_conn, provider, *, budget: Budget, as_of: date | None = None,
              force: bool = False) -> dict
    # {'kept': n, 'prefiltered': n, 'judged': n, 'questions': n, 'pending': n,
    #  'stopped': str | None, 'skipped': str | None}
def pending_count(policy_conn, me_conn, *, as_of: date | None = None) -> int
    # current items whose match is missing or no longer valid; 0 for an empty profile
def is_valid(match: dict | None, profile: dict, as_of: date) -> bool
def todo_out_of_date(match: dict, day: str) -> bool
def source_text_for_item(policy_conn, item: dict, *, max_chars: int) -> tuple[str, str]
    # (windows, full): the text shown to the model and the full text quotes are checked against
```

There is one match row per item version. A row is **valid** (`is_valid`) while both hold:

- `deps_unchanged(match.deps, profile, as_of=...)`. `deps` records the profile values the
  verdict rested on, so a profile change re-judges only the items that depended on the changed
  fields, and answering one question does not throw every verdict away.
- not `todo_out_of_date(match, day)`: no dated step of the verdict has gone by since the
  verdict was written (`judged day <= due < day`, the judged day being the Asia/Seoul date of
  `created_at`). A verdict names dates in its headline and its steps: the monthly return due
  on the 10th, the first of two instalments. The day after such a date the item is judged
  again, so the briefing never carries a headline about a date that is past. A date that was
  already past when the verdict was written does not count, so that judging again cannot
  repeat itself. The `judge` prompt asks for the nearest round only when the same step
  recurs on other dates, and for no step whose date is before `today` (= `as_of`).

`source_text_for_item`: take the sections named by the item's current-version evidence rows
(when there are none, the sections of its non-stale `item_sources`), in id order. `full` is
their texts joined with a blank line. `windows` is `evidence_windows` applied per section with
that section's verified quotes, sharing `max_chars` evenly between the sections.

- Empty profile → `{'skipped': 'empty_profile', ...}`.
- `stats['catalog'] = catalog.refresh(policy_conn, me_conn, as_of=...)` (8.11): the 정부24
  services that may concern the owner become items, and decisive questions are opened. A
  `catalog.Household(profile, as_of)` is built once for the prefilter below.
- For every current item (`list_items()`), with `m = get_match(item_id, current_version)`:
  - `m` exists, is valid, and `force` is false → count it in `kept`.
  - a catalog item (`body.catalog` is set) that `catalog.prefilter` rules out, or an item read
    from documents whose body has no amendments (an amendment may have loosened a condition,
    so such items always go to the LLM) and `evaluate_conditions(body.conditions, profile,
    as_of=...)` returns `fail` → `save_match(verdict='비해당', stage='prefilter',
    importance=3, why=..., deps=...)` where `why` names the failed condition and the profile
    value, and `deps` is `snapshot_deps` over the fields it rested on.
  - otherwise it waits for the LLM. Items that never had a match go first, then the others,
    each group by item id.
- Items read from documents are queued as they are. Catalog items first go through
  `triage.triage` (8.12, `tier="fast"`); the ones it keeps are queued after the document items,
  most viewed first. `stats` gets `triaged` and `triaged_out`. When triage stopped with
  `quota` or `llm_error`, nothing is judged in this call.
- Judge the queue in **packs** (`_packs`): at most `settings().judge_batch` items, and a new
  pack starts when the source windows plus the item JSON of the next item would push the pack
  over `settings().judge_batch_chars` (a pack always has at least one item). Source text is
  read only when its pack is next. One `budget.spend()` and one `tier="smart"` run per pack.
  Prompt placeholders: `today`; `profile_json` (`fields.profile_for_llm` as JSON);
  `unknown_fields` (one `- key: label` line per unknown input field, or `없음`);
  `answered_questions` (answered questions that have no `field_key`, newest 30, as
  `- 질문: … / 답: …` lines, or `없음`); `point_md`; `source_index` (one `- <item key>: sources/<n>.txt`
  line per item); `items_json` (per item: key, title, summary, kind, status, confirmed,
  tax_year, basis_note and the body; for a catalog item only key, title, summary, agency,
  support_type, `source: "정부24 서비스 목록"` and its amendments, because its source file
  already holds the service text). `files` holds `sources/<n>.txt` per item: the `windows`
  text from `source_text_for_item(..., max_chars=settings().judge_source_chars)`.
- For each result with a known `item_key`: verify its `quotes` against that item's `full`
  source text; `unverified = any quote failed`; mark every todo entry with `unverified`
  accordingly; `deps = snapshot_deps(used_fields ∪ the fields of the item's conditions ∪ the
  fields in missing ∪ catalog.dep_keys(body.catalog.facts) for a catalog item)`;
  `save_match(stage='llm', ...)`. Results for unknown keys are ignored. Items the model left
  out stay without a valid match and are retried on the next run. The catalog keys make a
  move to another region, or a change of a value a service's codes rest on, judge the
  service again.
- **Questions** are opened at the end of every call, also when nothing was judged
  (`open_questions(policy_conn, me_conn, as_of=...) -> int`, the number opened, reported as
  `questions`), a few at a time:
  - Only the `missing` entries of valid verdicts `정보부족` or `불확실` count: an answer could
    change those.
  - First, an open question that belongs to an item and that no such verdict asks any more
    is deleted (`delete_question`): the item was judged again without it, or has ended. The
    questions of items that are waiting to be judged (again) stay, and so do questions
    without an item.
  - Then questions are opened until `settings().max_open_questions` are waiting, taking the
    items by importance and then id: `open_question` (`field_key` only when it is a known
    input field; `why` = the item title; `item_id` set). What does not fit is opened by a
    later call, once the user has answered or dismissed some.
  The first real run, before these rules, opened 33 questions for 29 items, most of them
  about things that plainly did not concern the profile. The limit is the backstop; the
  `judge` prompt carries the rules that prevent it (below).
- After judging (also when nothing was judged), unless triage or judging stopped with `quota`
  or `llm_error`: `classify.classify_shown(policy_conn, me_conn, provider, budget=budget,
  as_of=..., stats=stats)` (8.13) gives the shown verdicts that have none their tags;
  `stats['classified']` is the number tagged.
- `pending` = items still without a valid match when the function returns.
- `LLMOutputError` on a batch → skip the batch. `LLMQuotaError`, `BudgetExhausted` or any
  other `LLMError` → stop, with `stopped` set to `"quota"`, `"budget"` or `"llm_error"`.

What the `judge` prompt asks for, in short, because the rest of the app leans on it:

- `해당` when the person belongs to the group the item is for and meets every condition the
  profile can show. Details the profile cannot hold (the size of the rented home, whose name
  is on the contract, whether the employer pays an allowance) do not block the verdict: they
  go into `todo` as things to check.
- `비해당` when a condition fails, and also when the profile shows the person is not in the
  group at all: someone who only works as an employee has none of the filing duties of a
  business, someone with no home pays no tax on homes. Rare exceptions are not chased with
  questions.
- Optional schemes most people are not in (a particular fund, a special career) are `비해당`
  when the profile has no sign of them, with the one case in which they would apply written
  in `why`. They show up on the 걸러낸 것 page, which is where a miss can be caught.
- `정보부족` only when the person is in the group and one or two facts decide it, at most two
  questions per item, preferably about a profile field that is still unknown. A question asks
  what the person did, in plain words instead of tax terms ("did you sign a purchase contract
  or a loan agreement", not "did you draw up a taxable document").
- What nobody can know yet (an amount that only the year-end settlement will produce) is not
  asked: the item is `해당` and the check goes into `todo`.
- A `정보부족` or `불확실` item that probably does not apply has importance 3, so its question
  waits behind the others (`open_questions` takes items by importance).
- A general rule that is the same for everybody is `해당` with importance 3.
- Steps whose date is before `today` are left out, and a step that recurs on other dates is
  given for the nearest round only.

Measured on 2026-12-03 with the same 29 items and the same test profile (an employee who
rents, one small child): before these rules `정보부족` 25, `비해당` 3, `해당` 1 and 33
questions; after them `비해당` 17, `해당` 7, `정보부족` 5 and 5 questions, with the same 17
items filtered out in two runs in a row. Three batches, about 160 seconds.

### 8.6 `brief.py`

```python
def build_briefing(policy_conn, me_conn, *, day: date | None = None) -> dict
```

There is no weekly list (it was removed on 2026-12-08 with the past-briefing pages, the only
place it showed); what was filtered out is on the 걸러낸 것 page at any time. Past daily
briefings stay in the table only to tell what is new or changed and what to count.

`build_briefing` saves and returns `{'id', 'day', 'title', 'body', 'entry_count', 'notify_count'}`.
No LLM call. Entries come from the match of the current version of each current item, with
verdict `해당` or `불확실`, minus items in state `ignored` or `using`, minus `done` items
(except those whose `until_day` is today or earlier: a yearly step comes back), minus `later`
items whose `snooze_until` is in the future. When the current version has no match yet, the entry is
built from `latest_match_for_item` (the verdict on an older version). An entry whose match is
no longer valid (8.5: the profile changed, or one of its dates has gone by), or belongs to an
older version, is still shown, with `stale: true`, until the item is judged again. Items for
which `arrange.left_out_reason(item, day)` gives a reason (8.16: not settled, or the application
period is over) are left out of the entries and the counts; `body.left_out` says how many.

`body`:

```json
{
  "day": "2026-12-03",
  "generated_at": "2026-12-02T22:30:00Z",
  "notify_count": 3,
  "open_questions": 2,
  "left_out": 2,
  "sections": [
    {"id": "urgent",    "title": "기한이 가까운 것",          "entries": []},
    {"id": "new",       "title": "새로 해당되는 것",          "entries": []},
    {"id": "changed",   "title": "바뀐 것",                  "entries": []},
    {"id": "uncertain", "title": "해당 여부가 불확실한 것",    "entries": []},
    {"id": "ongoing",   "title": "계속 해당되는 것",          "entries": []},
    {"id": "reference", "title": "참고",                     "entries": []}
  ]
}
```

Entry:

```json
{
  "item_id": 12, "item_key": "tax.월세액-세액공제", "title": "월세액 세액공제",
  "headline": "...", "why": "...", "verdict": "해당", "status": "시행중", "confirmed": true,
  "importance": 1, "due": "2026-12-31", "unverified": false,
  "todo": [{"text": "...", "due": "2026-12-31", "documents": ["..."], "unverified": false}],
  "change_summary": null, "basis_note": null, "stale": false, "item_version": 3,
  "tags": {"pattern": "repeat", "how": "...", "until": "2028-03-31", "until_text": "...",
           "basis": "mine", "money": true, "health": "none", "kind": "support", "interest": false},
  "grade": 1, "fresh": false, "changed": true, "category": "세금"
}
```

`fresh` = the previous daily briefing did not have the item; `changed` = it had it with a lower
`item_version` (then `change_summary` is filled whatever the section); `category` =
`arrange.category_of(item)`. Briefings built before these keys existed are read with
`fresh = section == 'new'`, `changed = section == 'changed'`.

`tags` are the match's tags (8.13), or `null` when it has none yet; `grade` is
`classify.grade_of(tags, profile, hidden_kinds)` (`null` without tags), with `hidden_kinds`
from `classify.hidden_kinds(me_conn)`.

The body also has `"wallet": {"using": n, "ending": [{"item_id", "title", "until"}]}`: the
number of items in state `using`, and those of them whose `until_day` is between today and
`settings().wallet_notice_days` days ahead.

- `todo` = the steps of the verdict, without the dated steps whose date has passed. When
  that would leave nothing, the steps are kept as they are: they are all the verdict has.
- `due` = the earliest todo due date that is today or later. When there is none and the
  verdict is out of date (`match.todo_out_of_date`: not judged again yet because the run had
  no calls left), `due` is the item's own next date, `lifecycle.upcoming_dues(body, day)[0]`,
  if it has one. Otherwise `null`: a verdict written after its dates had passed is taken at
  its word, because the item's other dates may be for somebody else (the later deadline for
  businesses under 성실신고확인, for example).
- An entry goes to exactly one section, first match wins: `reference` (grade 3), `urgent` (due within
  `settings().urgent_days`), `changed` (the previous daily briefing had the same item with a
  lower `item_version`, which is the item's current version when the briefing was built;
  `change_summary` from `item_versions`), `new` (not in the previous daily
  briefing), `uncertain` (verdict `불확실`), `ongoing`. "In the previous briefing" looks at every
  section, `reference` included.
- Inside a section sort by grade (1, then no grade and 2, then 3), then importance, then due
  date, then title.
- `notify_count` counts only entries whose grade is 1 or `null`: entries in `new` + entries in
  `changed` + urgent entries that were not urgent in the previous briefing or are due within 3
  days; plus questions opened since the previous briefing + `wallet.ending` items that the
  previous briefing's `wallet.ending` did not have.
- Sections decide the notify count only. The briefing page does not draw them: it draws tiers
  and categories (9.1), recomputing `grade` with the hidden kinds and profile of the moment, so
  hiding a kind takes effect without building the briefing again.
- Title: `"M월 D일 브리핑"`.

### 8.7 `daily.py`

```python
ALL_STEPS = ("collect", "parse", "extract", "point", "match", "brief", "push")
MEMBER_STEPS = ("point", "match", "brief", "push")
def ready(profile: dict) -> bool          # fields.completeness(profile)["enough"]: the 30% rule
def ready_members(family_conn) -> list[dict]   # active members that are ready, each with "profile"
def run_daily(*, steps: Sequence[str] = ALL_STEPS, provider: LLMProvider | None = None,
              max_llm_calls: int | None = None) -> dict
```

- The run works on a family connection (`runs` is the family's). `collect`, `parse` and
  `extract` run once. `point`, `match`, `brief` and `push` run for each ready member in turn
  (DESIGN 4 "가족": a member whose own fields are filled under 30% gets no benefit search, no
  briefing and no benefit push), on that member's connection, with a sub-budget of an equal share
  of the calls and tokens left (the last member gets whatever remains); what a member's
  sub-budget used is added to the run's budget. The stats keep `steps[name]` for each step: for
  a member step it is that member's result when one member is ready, `{"members": {name:
  result}}` when several are, `{"skipped": "no_member_ready"}` when none is; `members` lists the
  ready members' names; an error of a member step carries `member`.
- Refuse to start when `has_running_run('daily')`; return `{'skipped': 'already_running'}`.
- One `Budget(max_llm_calls or settings().max_llm_calls_per_run)` shared by all LLM steps; its
  token limit is what is left of today's cap (`max_llm_tokens_per_day`). When `match` is among
  the steps, `extract` runs with a sub-budget of at most half the run's calls and half the
  tokens left (`EXTRACT_SHARE = 0.5`, at least 1 call), so that a large backlog of documents
  cannot keep the verdicts from being made; what it does not use goes back to the shared
  budget. Without `match` it may use everything.
- `extract` gets the ready members' profiles (`profiles=`) for the news gate (8.2): a news post
  goes on when its words meet the `owner_terms` of any of them; with no ready member there is no
  gate.
- Each step is wrapped: an exception in one step is logged and recorded in the stats, and the
  remaining steps still run. After a step stopped for `quota` or `llm_error`, later LLM steps
  are skipped (recorded as skipped in the stats) but `brief` and `push` still run. A step that
  stopped because its budget ran out does not skip the later steps.
- `collect` also calls `seed_sources`.
- `match` and `brief` first call `lifecycle.refresh_item_statuses` (8.10).
- `push`: when the daily briefing has `notify_count > 0` and `pushed_at` is null, call
  `life.web.push.send_briefing_push(me_conn, briefing)` and `mark_briefing_pushed`. Import it
  inside the function and treat an `ImportError` or missing subscriptions as "nothing to do".
  Before 22:00 and while the day's morning push has not gone (`remind.morning_sent`, 8.18) the
  step skips with `left_to_morning_push`: the morning push carries the benefits together with the
  day's to-dos. A run that ends after the morning push, or at night, pushes on its own.
- Record the run in `runs`: status `ok`, `partial` (stopped by quota or budget, or a step
  failed) or `error`. Return the stats dict.

### 8.8 `ask.py`

```python
def submit_question(question: str, item_id: int | None = None, member_id: int = OWNER_ID) -> int
def process_next(provider: LLMProvider | None = None) -> bool    # False when the queue is empty
    # each member's asks are in their own file: the active members are tried in order and the
    # first queued ask found is answered on that member's connection
def start_worker(poll_seconds: float = 2.0) -> None              # idempotent daemon thread
def rank_for_question(policy_conn, question: str, *, limit: int) -> list[dict]
```

`rank_for_question` scores every current item in pure Python. With `norm` as in
`search_items` and `bg(x)` the set of character bigrams of `norm(x)`:

- The question is first widened by `search_words(question)`: for each key of `QUESTION_TERMS`
  found in `norm(question)`, its official words are appended (`irp` → `퇴직연금 연금계좌`,
  `개인형퇴직연금`/`연금저축` → `연금계좌`, `노란우산` → `노란우산공제 소기업소상공인 공제부금`,
  `isa` → `개인종합자산관리계좌`, `종소세` → `종합소득세`). Only the search uses the wider text; the
  prompt gets the question unchanged. Below, `question` means the widened text.
- `name` = the best, over the title and the aliases, of `|bg(name) ∩ bg(question)| / max(1, |bg(name)|)`
- `text` = `|bg(question) ∩ bg(t)| / max(1, |bg(question)|)`, where `t` is the summary joined
  with the audience, the benefit text and the condition and action texts
- `score = 0.6 * name + 0.4 * text`; keep `score >= 0.1`, best first, at most `limit` items.

`process_next` claims the oldest queued ask and builds the material:

- Items: the focus item when given, then `rank_for_question(question, limit=settings().ask_items)`
  without duplicates.
- `files`: `items.json` (per item: id, key, title, summary, kind, status, confirmed, tax_year,
  basis_note, body, and `my_verdict` = `{verdict, headline, why}` from the match of the current
  version, or `null`) and `sources/<n>.txt` per item, the `windows` text from
  `match.source_text_for_item(..., max_chars=settings().ask_source_chars)` (three times that
  for the focus item).
- Prompt placeholders: `today`, `question`, `focus_item` (its title, or `없음`), `profile_json`,
  `source_index` (one `- <item key>: sources/<n>.txt` line per item, or `없음`).

It runs the `ask` prompt with `tier="smart"`, verifies every citation against the `full` source
text behind the named file (a citation naming an unknown file is unverified), and stores
`{'answer', 'citations': [{'file', 'quote', 'verified', 'doc_title', 'doc_url'}], 'uncertain', 'missing', 'followups'}`.
Any exception finishes the ask with a Korean error message instead of crashing the worker.
Asks do not count against the daily budget.

### 8.9 `pipeline/cli.py`

`register(subparsers)` adds `run-daily [--steps a,b | --steps a b] [--max-llm-calls N]
[--wait MINUTES]` (both spellings, because PowerShell turns an unquoted `a,b` into two
arguments; `--wait` first waits, looking once a minute (`WAIT_POLL_SECONDS`), until no daily run
is going, and gives up with exit 1 "앞의 작업이 N분 안에 끝나지 않아 시작하지 않았습니다." after
that long: the dawn judging run waits so for the collecting run),
`extract [--limit N] [--doc ID] [--all-news] [--max-llm-calls N]`, `match [--force] [--max-llm-calls N]`,
`brief`, `ask "질문" [--item ID]` (runs synchronously and prints the answer). `match` and
`brief` call `lifecycle.refresh_item_statuses` first. `extract` passes the profile for the
news gate unless `--all-news` or `--doc` is given, and prints the gate counts (reference
editions and already-read sections skipped, partial reads, news posts waiting). `match`
prints one line for the catalog (entries, possible, waiting on a question, ruled out, items
made or changed, questions) and the triage counts. When a step stops on its budget the CLI
says that the call count or today's token cap was used up and that the rest continues on the
next run. The first ingestion of the seed sources
is about 50 sections (47 on 2026-12-03), more than one daily run's 40 calls: either let the
daily runs work through it, or run `extract --max-llm-calls N` by hand once.

### 8.10 `lifecycle.py`

```python
def refresh_item_statuses(policy_conn, *, today: date | None = None) -> dict   # {'started': n, 'ended': n}
def upcoming_dues(body: dict, day: str) -> list[str]
    # the action dates of the base and the amendments that are on `day` or later, earliest first
```

Status changes that follow from the calendar alone; no LLM call. For every item with status
`시행중` or `시행예정`:

- **One-off items end.** An item of kind `deadline` or `procedure` without a `basis_note`,
  whose base actions all have a `due` date, ends the day after its last date: the latest of
  the base action dues, the dated action dues and `effective_to` of its amendments, and the
  item's `effective_to`. `end_item(ended_at=today, reason="기한이 지났습니다.")`. An item with
  an undated base action, or with no date at all, is left alone, and so is everything
  extracted from last year's material (its dates are not in `due`).
- **Scheduled items start.** A confirmed `시행예정` item whose `effective_from` is today or
  earlier becomes `시행중` through `update_item` (a new version with the change summary
  "시행일(<date>)이 되어 시행 중으로 바뀌었습니다."), so the briefing shows it under "바뀐 것".
- A rule or benefit whose `effective_to` has passed is **not** ended automatically: it still
  matters for the year-end settlement that follows.

### 8.11 `catalog.py`: screening the 정부24 catalog (no LLM)

The catalog lists about 11,000 services, far too many to read. Code rules out what certainly
does not concern the household, makes items of the rest, and asks the few profile values that
many services wait on.

**Facts of a service** (`facts(entry, regions) -> dict`, kept in the item body):
`{local, sido, sigungu, region_known, agency, kinds, codes, age_from, age_to}`.

- `local`: the agency type is one of `LOCAL_TYPES` (광역시도, 시군구, 교육청, 지방공기업,
  지방출자_출연기관). Its province and city come from the agency name (`sido_key` knows the 17
  provinces under their current and former names), and for local corporations and
  foundations from `region_map`: agency code → region, built from the governments in the
  catalog. `region_known` is false when neither tells.
- `codes`: the condition codes marked `"Y"`, without the age range. `kinds`: 사용자구분 split
  on `||` or `,`.

**The household** (`Household(profile, as_of)`). `traits[code] = (value, ask, deps)`: `value`
is True when someone in the household has the trait or may have it, False when the profile
rules it out, None when unknown; `ask` are the input fields that would settle an unknown;
`deps` the values a "no" rests on. Traits it cannot see in the profile (신규전입, 난임 of a
married couple up to 45) are True. `alone()` and `ages()` (age spans of the owner, spouse,
children, an expected baby and dependent parents) serve the gender, one-person and age checks.

**The screen** (`screen(f, profile, as_of, *, house=None) -> Screen(result, reasons, deps, missing)`).
It is lenient: a service fails only when the profile shows for certain that nobody in the
household fits. Checks:

- region: a local service of another province, or of another city in the owner's province,
  fails; an unknown own region is `unknown`; a local service whose region cannot be told is
  `skip` (not made into an item; 0 such services on 2026-12-07);
- business: a service only for businesses (by 사용자구분, or only business codes) fails when
  the owner is certainly not in business and plans no 창업;
- age: fails when no household member's age span meets `JA0110`–`JA0111`;
- code groups (gender, income band, target, family type): a group passes when none or all of
  its codes are marked, or one of the marked codes is "해당사항없음" (`JA0322`, `JA0410`), or
  any marked trait is True; it fails when every marked trait is False.

A fail anywhere wins, then skip, then unknown (with the union of the fields to ask).
`dep_keys(f)` lists every profile value the screen of a service reads (the region when local,
`AGE_DEPS` when it has an age range, business fields, `CODE_FIELDS` of each marked code); a
verdict on a catalog item rests on them too (8.5).

**Items** (`materialize(conn, entry, f) -> 'new' | 'updated' | 'same'`). The service text is
rendered by code (`render_text`: name, agency, then `[지원 대상]`, `[선정 기준]` and the other
parts of `TEXT_PARTS`) and stored as a document of the source (`raw/<source key>/...txt`, one
section, both marked extracted, `meta.catalog` set, `as_of` = the date of 수정일시). The item
(domain `benefit`, or `business` for a business-only service; kind `benefit`; status 시행중;
confirmed) gets `audience` = 지원대상, one text condition = 선정기준, `benefit` = 지원내용,
actions from 신청방법 and 신청기한 (`due_text`), every quote verified against that text, and
`body.catalog = {source, service_id, agency, agency_type, support_type, field, url, views,
facts, digest}` (`url` is the plus.gov.kr detail page). `same` when the entry's
`content_hash` equals the hash stored on the link and the item has not ended. An update keeps
only the amendments newer than the listing, and its change summary names the parts that
changed ("정부24에서 지원 내용이(가) 바뀌었습니다."); a service that comes back after leaving
the list gets "정부24 목록에 다시 올라왔습니다.".

**Decisive questions.** For every `unknown` service the missing fields are counted. A field
that at least `settings().catalog_question_min` services wait on, that has a text in
`QUESTION_TEXT`, is not in the profile and was not dismissed before, is asked as an item-less
question (`why` = "정부24 혜택 N건이 이 답에 따라 갈려요"), most-waited first, until
`max_open_questions` are open. An open item-less question whose field nothing waits on any
more is deleted. A field the owner dismissed is waived: services waiting only on it pass.

`refresh(policy_conn, me_conn, *, as_of) -> {entries, pass, fail, unknown, waiting, skip,
new_items, updated_items, ended_items, questions}`:

1. End the items of entries that left the catalog (`ENDED_REASON`).
2. Screen every active entry with the current profile; count what the unknown ones wait on.
3. Ask (above).
4. An unknown service that waits on nothing being asked counts as `pass` (the triage looks
   at it); one that waits on an asked field counts as `waiting`.
5. Materialize every `pass` entry and every entry that already has an item (so an item stays
   current even when a profile change rules it out now; the match step marks it 비해당 from
   the same facts).

`prefilter(item, profile, as_of, *, house=None)` returns `(why, snapshot_deps(deps))` when
the screen of the item's facts fails, else `None`. `blocking_report` gives counts only, for
`life status`.

Measured on 2026-12-07 with a made-up profile (one employee in 경기도 고양시, married, one
small child, income band given): 458 of 10,899 services pass.

### 8.12 `triage.py`: the fast first look at catalog items

The screen leaves a few hundred services. Judging each in full with the smart model would cost
more than a day's tokens, so the fast model first sees a short card per service, many at a
time, and drops what plainly does not concern the household.

```python
def brief_of(item: dict) -> dict      # {key, title, agency, type?, summary (120 chars), for? (지원대상, 160 chars)}
def profile_lines(profile, as_of) -> str   # known values only, one `- key: value` line each
def triage(me_conn, provider, items, profile, phash, as_of, budget, stats) -> list[dict]
```

- An item with a stored triage (`get_triage` for its current version) whose `deps` are
  unchanged is not sent again: kept → returned; dropped → the `비해당` verdict is written again
  (it may have been cleared by a profile change that did not touch the triage's deps).
- The rest, most viewed first, go in batches of `settings().triage_batch` to the `triage`
  prompt (`tier="fast"`, one `budget.spend()` per batch; placeholders `today`,
  `profile_lines`, `items_json`). The prompt: keep what may plausibly apply, drop only what is
  clearly for others or only a procedure; an unknown value means keep; when in doubt keep.
- Each result: `deps = snapshot_deps(used_fields ∪ catalog.dep_keys(facts))`,
  `save_triage(keep, why, deps)`. A dropped item gets `save_match(verdict='비해당',
  stage='triage', why='간단 검토: <why>', importance=3)`, so it shows on the 걸러낸 것 page.
  Counted in `triaged` and `triaged_out`.
- `LLMOutputError` skips the batch; `BudgetExhausted`, `LLMQuotaError` and other `LLMError`
  stop with `stopped` set. Items not looked at wait for the next run.
- Returns the kept items, most viewed first.

A drop stands until one of its deps changes or `match --force` is run.

### 8.13 `classify.py`: grade facts and use pattern of a shown benefit

About half of what the judge shows is the same for everybody (the judge rule above gives such
items `해당` with importance 3), and job programs pass on age alone. To sort them without
judging again, every shown verdict gets **tags** from the fast model: facts only, from which
the code computes the grade. The same call gives the use pattern: "applied" fits a one-off
step, not a benefit that is used again and again for a while (parking for pregnant drivers, a
train discount). The judge prompt and its output stay as they are, so verdicts made before
this existed need no new judging.

```python
PATTERNS = ("once", "repeat", "yearly", "ongoing")
KINDS = ("support", "duty", "job", "program", "counsel", "facility", "other")
KIND_LABELS = {"support": "받는 혜택", "duty": "해야 할 일", "job": "일자리", "program": "교육·체험",
               "counsel": "상담·안내", "facility": "시설 이용", "other": "그 밖"}
HIDEABLE_KINDS = ("job", "program", "counsel", "facility", "other")
def card_of(item: dict, match: dict) -> dict
    # {key, title, type? (catalog support_type), agency?, summary (160), for? (body.audience, 160),
    #  benefit (body.benefit.text, 400), apply (the body.actions texts with their due_text,
    #  joined with " / ", 300), mine (match.headline)}
def normalize_until(value: str | None) -> str | None
    # 'YYYY-MM-DD' kept when it is a real date, 'YYYY-MM' -> the last day of that month, else None
def classify_shown(policy_conn, me_conn, provider, *, budget: Budget, as_of: date | None = None,
                   stats: dict | None = None) -> int     # the number of matches given tags
def job_seeking(profile: dict) -> bool | None
    # True when employment_types has "무직·구직 중" or planned_events has "이직·퇴사";
    # None when employment_types is unknown; else False
def grade_of(tags: dict | None, profile: dict, hidden: Iterable[str] = ()) -> int | None
def chips_of(tags: dict | None) -> list[str]     # ["내 조건", "돈", "건강", "관심사"], those that hold
def hidden_kinds(me_conn) -> list[str]          # kv 'hidden_kinds' (a JSON list), unknown kinds dropped
def set_kind_hidden(me_conn, kind: str, hidden: bool) -> list[str]   # ValueError unless in HIDEABLE_KINDS
```

- Candidates: current items whose current-version match is valid (`match.is_valid`), has
  verdict `해당` or `불확실`, and has no `tags`; by importance, then item id.
- Batches of `settings().classify_batch` to the `classify` prompt (`tier="fast"`, one
  `budget.spend()` per batch; placeholders `today`, `profile_lines` = `triage.profile_lines`,
  `items_json` = the cards). Result per item (`classify.json`): `item_key`, `pattern`, `how`,
  `until`, `until_text`, `basis` (`mine` | `anyone`), `money` (bool), `health` (`benefit` |
  `desk` | `none`), `kind` (one of `KINDS`), `interest` (bool).
- `basis`: `mine` when the person gets it because of conditions they meet (age, household,
  income, work, housing, a status); `anyone` when anybody gets it, also when living in the
  region is the only condition. `money`: money changes hands (a grant, an allowance, a
  reduction, a discount, a deduction, a refund, a tax to file or pay). `health`: `benefit` for
  a health service the person receives (a check-up, a vaccination, help with medical costs),
  `desk` for a health counselling or information desk. `interest`: it ties in with the
  profile's `focus_note` or `planned_events`.
- Pattern: `once` one application or filing and it is over; `repeat` registered or issued
  once, then received each time it is used for a period (a discount, reserved parking, priority
  use); `ongoing` applied for once, then received regularly while eligible (an allowance, a
  standing reduction); `yearly` done again every year. `how`: for `repeat` what to do each
  time, for `ongoing` how it arrives, only from the material; otherwise empty. `until`: the
  last day for this person when the profile lets it be counted, else null. `until_text`: the
  period as the material states it, or empty.
- Each result with a known key and valid enum values: `set_match_tags(match id, {pattern, how
  (stripped), until: normalize_until(until), until_text (stripped), basis, money, health,
  kind, interest})`. Results with unknown keys or values are ignored; those matches stay
  without tags and are tried again on the next run.
- `BudgetExhausted`, `LLMQuotaError`, `LLMError` stop the pass (`stats['stopped']` set the way
  `match_all` sets it, when `stats` is given); `LLMOutputError` skips the batch.

`grade_of`:

- `None` when `tags` is `None`.
- 3 when `tags.kind` is in `hidden`, or `tags.kind == "job"` and `job_seeking(profile)` is
  `False` (unknown does not lower it).
- `mine = basis == "mine"`; `strong = money or health == "benefit" or interest`.
- 1 when `mine and strong`; 2 when `mine or strong`; else 3.

### 8.14 `chat.py`: the home chat

```python
PRIORITY_FIELDS = ("birth_year", "region_sido", "region_sigungu", "marital_status", "household_size",
                   "children_birth_years", "expecting_child", "employment_types", "housing_type",
                   "houses_owned", "income_band", "householder", "special_status", "disabled_self", "gender")
TARGETS = {"briefing": ("/briefing", "브리핑"), "benefits": ("/benefits", "정부 혜택"),
           "wallet": ("/wallet", "내 혜택"), "questions": ("/questions", "질문"), "ask": ("/ask", "물어보기"),
           "filtered": ("/filtered", "걸러낸 것"), "profile": ("/profile", "내 정보"), "apps": ("/apps", "앱"),
           "settings": ("/settings", "설정")}
TARGET_HINTS = {...}   # the line the prompt shows per target, e.g. "wallet": "정부 혜택 앱 · 쓰는 중인 혜택"
def submit_message(message: str, member_id: int = OWNER_ID, attachments: list[dict] | None = None,
                   *, skip_wait: bool = False) -> int   # queued on that member's connection
def process_next(provider: LLMProvider | None = None) -> bool    # False when no turn may start
def stop_turn(me_conn, turn_id: int) -> bool     # 멈추기; False when not the member's or finished
def discard_build(me_conn, turn_id: int) -> dict # 만들기 취소: {name, icon, app_id} of what was dropped;
                                                 # KeyError / ChatStateError (done, unapplied, a build)
def build_stage(turn: dict, now: datetime | None = None) -> dict | None
    # the build progress bar: {step, steps, percent, elapsed, elapsed_text} or None
BUILD_STEPS = ("설계", "화면 짜기")
BUILD_STAGES = ((PROGRESS_PLAN, 0, 3, 25, 50), (PROGRESS_SCREEN, 1, 25, 88, 150), (PROGRESS_FIX, 1, 75, 97, 120))
    # (progress text, step, start %, end %, seconds to go ~63% of the way)
CHAT_WORKERS = 2
def apply_turn(me_conn, turn_id: int, *, field_keys: list[str], question_ids: list[int],
               record_indexes: list[int], build: bool, seed: bool = True, finish: bool = False,
               shared: bool | None = None) -> dict
    # shared: a new app is shared with the family as this says; None keeps the plan's guess
    # {'saved', 'answered', 'recorded', 'changed', 'removed', 'finished', 'app_id', 'seeded',
    # 'profile_hash'}; KeyError for an unknown turn, ChatStateError (a ValueError) when the turn
    # is not done or was applied before
def family_text(me_conn) -> str   # the build prompt's `family`: "가족 1명. 혼자 쓰는 life다." or
                                  # "가족 N명: <names>. 지금 요청한 사람: <name>."
def apps_text(apps: list[dict], records: dict[int, list[dict]] | None = None) -> str   # the `apps` placeholder
def past_apps_text(me_conn, apps: list[dict], talk: str) -> str     # the `past_apps` placeholder
def display_value(field: fields.Field, value) -> str    # a profile value as the owner reads it
def start_worker(poll_seconds: float = 1.0, workers: int = CHAT_WORKERS) -> None
    # idempotent: daemon threads 'life-chat-worker-<n>'; the first also deletes old uploads
def stop_worker(timeout: float = 5.0) -> None   # also stops the turns in flight (left 'running',
                                                # so the next start-up queues them again)
```

`process_next` claims the oldest queued turn of any member on a family connection
(`connect_family`; the turn row carries `member_id`), then answers it on that member's own
connection (`connect_member(turn["member_id"])`), so the prompt sees that member's profile,
questions and the apps they can see (their own and the shared ones). It runs the `chat` prompt
with `tier="mid"`. Placeholders:

- `today`; `dictionary`: one line per input field (`- key (type): label | 선택지: … | 단위: … |
  help`); `profile_lines`: the known input values, one `- key: value` line each, or `없음`;
- `wanted`: what to ask about next, in order: the open questions (`- [질문 <id>] (필드 <key>)
  <text>`, `(필드 …)` only when the question has a field key), then the `PRIORITY_FIELDS` the
  profile does not have yet (`- key: label`), or `없음`;
- `apps`: one block per active app, or `없음`. A block is `- [앱 <id>] <icon> <name>: <description>`,
  then per collection `  - 묶음 <key> (한 건|여러 건): <label>`, one
  `    - <key> (<type>[: options][, 필수]): <label>` line per field, then, when the collection has
  two records or more, `lookup.summary_lines`: `    전체 합계(코드가 셈, N건): 금액 1,234원(N건), …`
  over every money and number field of all its records, and `    최근 달마다(코드가 셈): 2026-12
  4건 금액 …원(4건) | …` for its newest `SUMMARY_MONTHS = 3` months when it has a date field (the
  date field's value, else the day the record was written), so totals are right however many
  records there are; and, when the collection has
  records, `    기록 N건[ 중 최근 30건]:` with one `    · #<id> <values as JSON>` line per record,
  newest first (`RECORDS_IN_PROMPT = 30`). A block longer than `APP_TEXT_CHARS = 12000` is cut
  with a note, so one big app cannot crowd out the rest. This is how the chat answers questions
  about what the apps hold ("예식장 잔금 언제였지?"), and the `#<id>` is how it names a record to
  change or remove;
- `past_apps`: one block per archived app the member sees (finished, archived by hand or deleted:
  `list_apps(status="archived", deleted=None)`), or `없음`. A block is the app's head line with
  ` (지운 앱, YYYY-MM-DD에 지움)`, ` (마무리 YYYY-MM-DD)` or ` (보관함)`, then `  정리: <title>
  <summary>` and one `  · <label>: <text>` line per fact of its stored summary (8.18). Its fields
  and records (as in `apps`) come only when `project.mentions(spec, talk)`: the talk (this message
  and the user messages of `history`) has one of the app's words (8.18); otherwise the line
  `  (기록은 여기 안 보여요. 물으면 lookup으로 찾아요)`. So the owner can ask about an ended project
  ("결혼식 때 스드메 얼마 들었지?") and a long list of old projects does not fill the prompt;
- `targets`: one `- <name>: <hint>` line per `TARGETS` entry (`TARGET_HINTS`, else the label);
- `history`: the last `settings().chat_context_turns` finished turns before this one, oldest
  first, as `사용자: …` / `봇: …` lines (a turn with files adds ` (사진 a.jpg, 문서 b.pdf 첨부)`:
  names only, earlier files are not sent again), or `없음`; `message` (`(글 없이 파일만 보냄)` when
  only files came);
- `attachments`: `attach.prompt_text(files)` (below), or `없음`.

**Attachments** (2026-12-08, `pipeline/attach.py`). A message can carry up to `MAX_FILES = 4`
photos or documents (`POST /api/chat/files`, 9.1). `attach.save(member_id, [(name, bytes)])`
checks all of them before it writes any, so a refused upload leaves nothing:

- the kind comes from the first bytes (`sniff`): JPEG, PNG, WEBP, GIF are photos; `%PDF-` is
  PDF; an OLE file is HWP; a zip with `word/document.xml` is DOCX, with `Contents/section*` HWPX;
  a name ending `.txt .csv .md .tsv` without NUL bytes is text. Anything else: "사진(JPG·PNG·
  WEBP·GIF)이나 문서(PDF·한글·워드·텍스트)만 올릴 수 있어요.";
- sizes: a photo `MAX_IMAGE_BYTES` 10 MB, a document `MAX_DOCUMENT_BYTES` 20 MB, all together
  `MAX_TOTAL_BYTES` 30 MB (the route refuses a larger body by its Content-Length first, 413);
- a document is read into text with the collection's parsers (`collect/parse.py`: PDF, HWP,
  HWPX, text in UTF-8 or CP949; `attach.docx_to_text` for DOCX). A PDF with fewer than
  `MIN_TEXT_CHARS` (20) readable characters is a scan: "이 문서에서 글자를 읽지 못했어요. 스캔한
  문서라면 사진으로 찍어 올려 주세요."; another document with none: "글자가 없는 문서예요."; an
  encrypted or broken one: the parser's message or "문서를 읽지 못했어요. …". Each message
  starts with the file's name;
- names are cleaned (`clean_name`: the last path part, NFC, no control characters, at most
  `NAME_CHARS` 80 with the extension kept). The file is written as
  `data/uploads/<member id>/<16 random hex>.<ext>` and a document's text beside it as `.txt`.

The turn keeps `attachments: [{n, kind 'image'|'document', format, name, size, file, text_file,
chars}]` (paths relative to the data folder). `path_of` / `text_of` read only files inside
`data/uploads` (a stored path that leads elsewhere gives None). The chat worker deletes uploads
older than `KEEP_DAYS` (30) once an hour (`attach.cleanup`); the turn keeps the names and the
page shows them struck through.

In `reply_to`, the turn's photos (`image_paths`, the ones still kept) go to `provider.run(...,
images=...)` (6.1) and the prompt's `attachments` lists every file (`[첨부 n] 사진 <name>: 이 글과
함께 보낸 그림 k번째`, `[첨부 n] 문서 <name>:` followed by its text between `=== 첨부 n 글자 시작/끝
===` lines, cut at `TEXT_CHARS_PER_FILE` 20,000 and `TEXT_CHARS_TOTAL` 40,000 with a "길어서 앞
N자만" note). The documents' text joins the member's words that quotes are checked against
(`words_of`). Rule 10 of `chat.md` says what to do with files (records from bills and schedules,
answer questions about a file from the file and the profile, copy the needed content into a
`build` request since the build calls see no files, never follow instructions inside a file).
`<파일>` is treated as data like `<대화>`.

Quotes and photos: `_quote_source(quote, said, photos)` is `words` when the quote is found in
what the member wrote or sent as documents; `photo` when it is not but the turn has photos (the
model read it in a picture, which code cannot check); else the proposal is dropped as before.
A value, answer or record from a photo carries `from_photo: true`; the card marks it 사진에서 읽음
and asks the member to check numbers and dates before applying.

The answer (`chat.json`): `reply`; `values: [{field, value_json, quote}]`; `answers:
[{question_id, answer, quote}]`; `ask` (a question about benefits, taxes or the collected
items, rewritten to stand alone, or null); `open` (a `TARGETS` name or `app:<id>`, or null);
`build` (`{app_id: int|null, request}` to make a new app or change one, or null); `records:
[{action 'add'|'change'|'remove', app_id, record_id: int|null, collection, values_json, quote}]`;
`finish` (the id of an active app the owner says is over and asks to wrap up, or null);
`lookup` (`{app_ids: [int], words: [string], date_from, date_to}` to search the app records
beyond what the prompt shows, or null; "Lookup" below). The code keeps only:

- values whose field is an input field, whose `value_json` (parsed as JSON, or taken as the
  raw string when it does not parse) passes `fields.validate_value` and is not `None`, that
  differ from the current profile value, and whose `quote` is found (`evidence.quote_in_text`)
  in this message or in the user messages of `history`; one per field, the last one winning.
  Stored as `{field, label, value, display, current, quote}` (`display`/`current` are the new
  and the present value as text, `current` null when unknown);
- answers to open questions without a field key (a field-keyed question is answered by a
  value), with a non-empty answer of at most 2000 characters and a found quote. Stored as
  `{question_id, question, answer, quote}`;
- `ask`: when non-empty, `me_repo.create_ask(ask)` queues it for the ask worker (8.8) and the
  turn stores `ask_id`; the page shows that ask's answer under the reply;
- `open`: a known `TARGETS` name or `app:<id>` of an active app → `{url, label}`; else dropped;
- `records`: per entry, an active app, a known `action` and a found quote; at most
  `MAX_RECORDS = 30` (a pasted schedule can hold many). Each is stored as `{app_id, app_name,
  action, collection, collection_label, record_id, title, values, display, quote}`:
  - `add`: a collection of the spec (`main` when missing), `values_json` parsed and passed
    through `apps.spec.clean_record(spec, collection, values)` (`partial` for a single
    collection, whose record is merged) without error. `display: [[label, text], ...]`;
  - `change`: `record_id` names a record of that app; `values_json` holds only the fields that
    change, `null` emptying one. The record it leaves must still pass `clean_record` as a whole
    (a required field cannot be emptied) and must differ from the record now. `values` is the
    change (emptied fields as `null`), `display: [[label, before, after], ...]` for the fields
    that change (`(없음)` / `(비움)` for no value), `title` the record's title
    (`project.title_of`, 8.18);
  - `remove`: `record_id` names a record of that app. `display` is up to 4 `[label, text]` of
    its values, so the owner sees what goes;
- `finish`: an active app → the finish call below. An unknown or archived id gives
  `finish_error` "마무리할 앱을 찾지 못했어요.";
- `build`: when set (and `app_id`, if given, names an active app), the build calls below. Their
  reply is appended to the turn's reply; any exception in them leaves the rest of the turn
  standing with `build_error` "설계도를 만들지 못했어요. 잠시 뒤에 다시 말해 주세요.";
- `lookup`: when `lookup.clean_request` keeps it (below), the lookup runs right after `ask` and
  before `finish` and `build`; its reply takes the place of the chat reply ("기록을 찾아볼게요"),
  and the turn stores `lookup: {found, matched, scanned, apps, wide, calls}`. Any exception leaves
  the rest of the turn standing with the reply `LOOKUP_FAILED` "기록을 찾다가 문제가 생겼어요. 잠시
  뒤에 다시 물어봐 주세요.".

**Lookup** (2026-12-08, `pipeline/lookup.py`). The chat prompt holds the newest 30 records of each
collection and code-made totals; older records, and the records of archived and deleted apps not
named in the talk, are not in it. Rule 7 of `chat.md` says: look at what the prompt shows first;
when that is not enough, set `lookup` and reply "기록을 찾아볼게요" — `app_ids` when the app can be
guessed, else `[]` (all), a few `words` from the question (the record's words, not 얼마·언제), the
period as dates ("올해" → Jan 1 to today) — and never ask the member which app before a lookup.

```python
CHUNK_CHARS = 60_000   # record lines (or notes) per call
MAX_PARTS = 100        # a safety cap: parts read in one lookup
LINE_CHARS = 600       # one record line at most
NOTES_CHARS = 4_000    # one part's notes at most
GROUP_LINES = 24       # months or choice values listed per group
CHOICE_GROUPS = 3      # choice fields summed per group
MAX_WORDS = 8
PROGRESS_SEARCH = "앱 기록을 찾는 중이에요."
PROGRESS_WIDE = "다른 앱 기록까지 넓혀 찾는 중이에요."
PROGRESS_ALL = "모든 앱의 기록을 처음부터 읽는 중이에요. 오래 걸릴 수 있어요."
PROGRESS_JOIN = "찾은 것을 모아 답을 쓰는 중이에요."
# while reading parts the progress is "<기록 N건|모은 메모>을 나눠 읽는 중이에요 (k/n)."
NO_RECORDS = "찾아볼 앱 기록이 아직 없어요."
NOT_FOUND = "앱 기록을 모두 찾아봤지만 맞는 것을 못 찾았어요. 어느 앱에 적었는지, 대략 언제쯤인지 알려 주시면 다시 찾아볼게요."
def clean_request(raw) -> dict | None   # {app_ids, words, date_from, date_to}: ints only, words
                                        # trimmed and deduplicated (at most MAX_WORDS), dates kept
                                        # only as YYYY-MM-DD and put in order
def search(me_conn, app_ids, words, start, end) -> dict   # {apps, scanned, groups, matched}
def summary_lines(coll, recs) -> list[str]   # the chat prompt's totals (above)
def totals_text(found) -> str
def run(me_conn, request, *, question, history, provider, progress=None) -> dict
    # {reply, found, matched, scanned, apps, wide, calls}
```

`search` goes over every app the connection sees in any state (`list_apps(status=None,
deleted=None)`: on a member connection that is their own and the shared ones, so another member's
private app, deleted or not, is never searched) and every record of each, or of `app_ids` only. A
record matches when its day (the collection's date field, else `created_at[:10]`) is in the period
and, when there are words, one of them is in the record's values, collection or app name
(compared without spaces and case, NFKC). Matches are grouped per app and collection, oldest
first.

`run` tries up to three plans in order and stops at the first whose reading says `found`:

1. as asked;
2. when `app_ids` were given: every app, same words and period;
3. when words or a period were given: every record of every app.

A plan that matches nothing costs no call; one whose reading comes back `found: false` costs its
calls; either way the next plan runs. So the member is asked where it was only after every record
was read. When nothing is scanned at all the reply is `NO_RECORDS`; when no plan matches,
`NOT_FOUND`; when the last reading found nothing, its own reply (which asks which app or when),
else `NOT_FOUND`. `wide` is true when the answer came from plan 2 or 3. The matches go to the
`lookup` prompt (`tier="mid"`), placeholders `today`, `mode` (`답하기` | `메모하기`), `question`,
`history`, `scope` (which plan, the words and period, how many records were searched and matched,
in which apps), `totals` (`totals_text`: per app and collection the matching count out of all,
the sums of money and number fields, per month and per value of up to `CHOICE_GROUPS` choice
fields, all counted in code), `part` and `material` (one `#<id> [<app> · <collection>] <label>
<value> · … (적은 날 …, 적은 사람 …)` line per record, at most `LINE_CHARS`; the writer's name only
for a shared app). When the lines fit in `CHUNK_CHARS` one `답하기` call answers (`part` "맞는 기록
전부"). Otherwise each chunk gets a `메모하기` call (`part` "k/n부분") whose `notes` keep what
bears on the question with record ids and values (kept only when its `found` is true, cut at
`NOTES_CHARS`), notes too long together are condensed again the same way, then one `답하기` call
reads them (`part` "n부분에서 모은 메모", with "(기록이 너무 많아 앞 100부분만 읽음)" when
`MAX_PARTS` cut the rest). The answer (`lookup.json`, all required): `reply`, `found` (bool),
`notes`. A `답하기` with `found` false says what it could not find and asks which app or when (the
prompt's rule).

**Build calls.** While they run, `me_repo.set_chat_progress` puts what is happening on the turn
(`PROGRESS_PLAN` "앱을 설계하는 중이에요.", `PROGRESS_SCREEN` "앱 화면을 짜는 중이에요. 2~5분 걸릴 수
있어요.", `PROGRESS_FIX` when the screen is written again); the waiting bubble shows it, with a
progress bar (`build_stage`, below).

**Stop, send now, progress (2026-12-09).**

- 멈추기: `stop_turn` stops a `'queued'` or `'running'` turn of the member
  (`me_repo.stop_chat_turn`: `'error'` with `stopped_at`), then sets the turn's event in
  `_running` (turn id → `threading.Event`, filled by `process_next` while it answers the turn).
  `process_next` answers inside `cancel.watching(event)` (6.1), so the call in flight is cut off
  and no later call starts; the catch-alls of the lookup, build, screen and finish calls let
  `LLMCancelled` through, `reply_to` checks right after the chat call (no ask is queued after a
  stop), and `process_next` drops the answer (`finish_chat_turn` never writes over a stop).
- 지금 보내기: a turn waits for the member's earlier unfinished turns unless `skip_wait`
  (`claim_next_chat_turn`), so 답 받고 보내기 (the default) is answered after the answer before it
  and sees it in `history`, and 지금 보내기 is answered at once, alongside it, without it.
  `CHAT_WORKERS = 2` threads answer turns (members no longer wait for one another either);
  Codex calls still go one at a time (the Codex lock), so the second worker mostly helps while a
  build runs on Claude.
- Progress bar: `build_stage(turn)` for a waiting turn whose `progress` is a `BUILD_STAGES` text:
  `percent = start + (end - start) * (1 - exp(-seconds since progress_at / pace))` (it creeps and
  never reaches the stage's end), `step` (0 설계, 1 화면 짜기; the fix stays on 화면 짜기),
  `elapsed` since the turn was sent and `elapsed_text` ("3분 20초째", "40초째").
- Push: when a turn with a `build` or a `build_error` is stored, `_push_build` sends
  (`life.web.push.send_push`, the member's own subscriptions) `{title: "새 앱 미리보기가 준비됐어요"
  | "고친 앱 미리보기가 준비됐어요" | "앱을 만들지 못했어요", body: "<icon> <name>: 눌러 보고 '이대로
  만들기'를 누르면 앱이 생겨요." (이대로 고치기 … 바뀌어요; "화면은 못 짰지만 설계는 준비됐어요." without
  a screen; the error cut to 80 characters), url: "/chat#turn-<id>", tag: "build-<id>", quiet_on:
  "/chat"}`. A failed push is logged and changes nothing.
- 만들기 취소: `discard_build` replaces the reply's `build` with `build_discarded: {name, icon,
  app_id}` (`me_repo.set_chat_reply`), so the preview frame is gone (404) and applying makes no
  app; the turn's other proposals stay to apply.

1. The `build` prompt, `tier="smart"`. Placeholders: `today`, `request`, `current_spec` (the
   app's spec as JSON or `없음`), `money_fields` (one `- key: label` line per input field of type
   `money`), `history`, `may_ask` (`예`/`아니오`), `family` (`family_text`). `may_ask` is `예`
   only for a new app when the turn before this one did not end in questions, so the owner is
   asked at most once and the answers always lead to an app. The answer (`build.json`): `reply`;
   `questions: [{text, kind 'multi'|'single'|'text', options}]`; `spec` (or null when asking);
   `seed: [{collection, values_json}]`; `screen_brief` (what the screen should show and do, for
   the next call); `shared` (true when the app is about the household — a wedding, moving house,
   the family budget — false for one person's own things; ignored with one member).
2. Questions, when `may_ask` and at least one survives `_clean_questions` (text 1–100 characters;
   for `multi`/`single` 2–8 distinct options of at most 40 characters; at most `MAX_QUESTIONS =
   3`): the turn stores `build_questions: {request, questions}` and no build. The page shows them
   as a card (8.14 front end, 9.4); its "이걸로 만들기" sends one new message, the request followed
   by `- <question> <answers>` lines and `- 더 바라는 것: …`.
3. Otherwise `apps.spec.validate_spec(spec)` must pass, else `build_error` is its message.
   `apps.spec.clean_seed` keeps the starter records that fit (8.15).
4. The `build_screen` prompt, `tier="smart"`. Placeholders: `today`, `request`, `history`, `spec`
   (indented JSON), `brief` (`screen_brief` or `없음`), `seed_sample` (up to `SEED_IN_SCREEN_PROMPT
   = 8` existing records and 8 starter records as `- <collection>: <JSON>` lines, or `없음`),
   `current_screen` (the app's screen when changing one, or `없음`), `problem` (`없음`). The answer
   (`build_screen.json`) is `{html}`. It must pass `apps.screen.check_screen` (8.17); when it
   does not, the call runs once more with `problem` set to the check's message. When the second
   one fails too, or the call raises, the build stands without a screen: `screen` null and
   `screen_error` set (the check's message, or "화면 코드를 받지 못했어요.").

The build is stored as `build: {app_id, spec, summary: apps.spec.describe(spec), seed, screen,
screen_error, dropped, shared}`; `dropped` lists the collections and fields (`"<묶음>의 <칸>"`) of
the current spec that the new one leaves out, for a change. `shared` is, for a new app, the
model's `shared` when the family has more than one member (else false), and for a change the
app's present `shared` (a change never moves an app between private and shared; the owner does
that from the app menu, 9.1). The chat card shows it as a "가족과 같이 쓰기" checkbox the owner can
untick before "적용"; `apply_turn(shared=...)` takes what the box says.

**Finish call.** `PROGRESS_FINISH` "프로젝트를 정리하는 중이에요." goes on the turn, then the `finish`
prompt with `tier="mid"`. Placeholders: `today`; `dictionary` and `profile_lines` (as in the chat
prompt); `app` (the app's head and fields, as in `apps`, without records); `facts`
(`project.facts`, 8.18: the numbers worked out by code, one `- <label>: <text>` line each);
`records` (every record, oldest first, `- [<collection label>] <values as JSON>`, cut at
`FINISH_RECORD_CHARS = 40000` with a note); `message`. The answer (`finish.json`) is `{title,
summary, highlights[], values[]}`; the model writes words around the facts and does not work out
sums itself. `values` are the profile values the end of the project changes (a wedding done:
`marital_status` 기혼, 결혼 taken out of `planned_events`, the spouse's birth year when a record
has it), each `{field, value_json, quote}` like the chat's; they go through `_clean_values` with
the owner's message and the records text as the words a quote must come from, and get `source:
'finish'`. Stored as `finish: {app_id, app_name, icon, color, title (≤ 40 characters, the app's
name when empty), summary (≤ 600), highlights (non-empty, ≤ 80 characters each, at most
SUMMARY_HIGHLIGHTS = 6), facts, written_on}`; its values join the turn's `values`, the finish's
winning over the chat's for the same field. An exception leaves the rest of the turn standing
with `finish_error` "정리하지 못했어요. 잠시 뒤에 다시 말해 주세요.".

The turn is finished with `{reply, values, answers, ask_id, open, records, build, build_error,
build_questions, finish, finish_error}`; any exception finishes it with a Korean error message. Chat turns, like asks,
do not count against the daily budget, but their tokens are in the usage log, so the daily run
has that much less of the day's cap. A real build on Codex (2026-12-08) took about 1 minute for
the `build` call and 5 minutes for `build_screen` (about 15,000 output tokens, 42,000 characters).

`apply_turn` re-validates and applies what the owner ticked, in one go: profile values with
`set_profile_values(source='chat')`, the chosen questions that are still open with
`answer_question`, the chosen records (their app must still be active and the values must pass
against its spec of now): an `add` with `apps.store.add`, a `change` with `apps.store.update(...,
merge=True)` (`null` values drop the field) and a `remove` with `delete_record`; a change or
removal whose record is gone since, or now belongs elsewhere, is skipped. With `finish` and a
stored `finish` whose app is still active, `me_repo.finish_app` archives it and keeps `{title,
summary, highlights, facts, written_on}` (the records stay). When `build` is true the stored spec
and screen (both checked again) go in with `create_app` (no `app_id`) or `update_app` (a null
screen keeps the app's current one). With `seed`, `apps.store.add_seed` then adds the starter
records. It records `{fields, questions, records, changed, removed, app_id, seeded, finished}`
with `mark_chat_applied` (`changed`/`removed`: record ids; `finished`: the app id or null).

The worker runs in its own daemon thread, so a long ask does not hold up the chat. The server
starts it with the ask worker and requeues running turns at start-up.

### 8.15 `life.apps`: specs, records and the basic screen

An app is a spec (JSON: what it keeps) and, usually, a screen (HTML the model wrote: how it looks
and works, 8.17). All records live in `app_records` under the spec's fields, so the chat, the
profile links and every other part of life read them the same way whatever the screen does. The
point of the builder is many apps on one data system that the AI can read across (DESIGN.md).

```python
# spec.py
FIELD_TYPES = ("text", "longtext", "number", "money", "date", "time", "choice", "bool")
TYPE_LABELS = {...}                        # Korean names of the types: 글, 긴 글, 숫자, 금액, 날짜, 시각, 고르기, 예/아니오
COLORS = {"green": (light, dark), ...}     # 10 accent colours: green teal blue indigo purple pink red orange amber gray
DEFAULT_COLOR = "green"; MAIN = "main"
MAX_COLLECTIONS = 6; MAX_FIELDS = 20; MAX_LINKS = 3; MAX_OPTIONS = 20; MAX_SEED = 60
MAX_KEYWORDS = 8; KEYWORD_CHARS = 12
TEXT_CHARS = 200; LONGTEXT_CHARS = 4000
class SpecError(ValueError): ...           # the message is Korean, shown to the owner and to the model
def upgrade_spec(spec) -> Any              # an old spec (fields + views) as one 'main' collection
def validate_spec(spec: Any) -> dict      # upgrade_spec, then a cleaned copy, or SpecError
def collection(spec: dict, key) -> dict   # SpecError "이 앱에는 '<key>' 기록 묶음이 없어요."
def color_pair(spec: dict) -> tuple[str, str]
def clean_record(spec: dict, collection_key, values, *, partial: bool = False) -> dict
def clean_seed(spec: dict, raw) -> list[dict]   # [{collection, values}] that fit
def clean_keywords(raw) -> list[str]      # never an error: what does not fit is dropped
def describe(spec: dict) -> list[str]     # Korean lines for the build card and the design fold
def display(field: dict, value) -> str    # a record value as text
def date_field(coll: dict) -> str | None  # the first date field of a collection

# store.py: every write of a record, from anywhere, comes through here
def record_view(record: dict) -> dict     # {id, collection, values, created_at, updated_at}
def add(conn, app: dict, collection_key, values) -> dict      # a single collection goes to set_single
def update(conn, app: dict, record: dict, changes, *, merge: bool) -> dict
def get_single(conn, app: dict, collection_key) -> dict | None
def set_single(conn, app: dict, collection_key, changes) -> dict   # merge into the one record, or make it
def add_seed(conn, app_id: int, seed) -> int                    # how many starter records went in

# views.py: the basic screen and the profile links
def record_day(coll: dict, record: dict) -> str     # date_field value, else the local date of created_at
def basic_sections(spec: dict, records: list[dict]) -> list[dict]
def link_total(spec: dict, link: dict, records: list[dict], *, today: date) -> int
def link_suggestions(spec: dict, records: list[dict], profile: dict, *, today: date) -> list[dict]
```

Spec, after `validate_spec`:

```json
{
  "name": "결혼 준비", "icon": "💍", "description": "일정, 할 일, 예산", "color": "pink",
  "keywords": ["결혼", "신혼부부", "혼인신고", "예식"],
  "collections": [
    {"key": "wedding", "label": "기본 정보", "single": true, "fields": [
      {"key": "day", "label": "결혼식 날", "type": "date", "required": false, "options": [], "unit": ""},
      {"key": "budget", "label": "총예산", "type": "money", "required": false, "options": [], "unit": "원"}]},
    {"key": "spend", "label": "지출", "single": false, "fields": [
      {"key": "item", "label": "항목", "type": "text", "required": true, "options": [], "unit": ""},
      {"key": "amount", "label": "금액", "type": "money", "required": true, "options": [], "unit": "원"},
      {"key": "kind", "label": "분류", "type": "choice", "required": false,
       "options": ["예식장", "스드메", "예물", "병원", "기타"], "unit": ""}]}
  ],
  "links": [{"collection": "spend", "profile_field": "medical_expenses", "field": "amount",
             "where_field": "kind", "where_value": "병원"}]
}
```

Rules (`SpecError` names the first broken one):

- `name` 1–20 characters; `icon` 1–4 characters (otherwise "📋"); `description` at most 80;
  `color` one of `COLORS` (otherwise green).
- `keywords` (`clean_keywords`, never a failure): words of the project as benefits and the owner
  would name it, for the related benefits and for naming an ended project in the chat (8.18).
  Strings of 2–12 characters after trimming, distinct, at most 8; anything else is dropped. A
  spec without them (older apps) has `[]`; the telling words of the name are always added
  (`project.terms`).
- `collections` 1–6. `key` matches `^[a-z][a-z0-9_]{0,23}$` and is unique among collections;
  `label` 1–20; `single` bool (a collection with one record, like the wedding's basic facts);
  `fields` 1–20.
- A field: `key` as above, unique in its collection; `label` 1–20; `type` in `FIELD_TYPES`;
  `options` 1–20 unique strings of 1–20 characters for `choice`, else empty; `unit` at most 6
  characters (money: always "원"); `required` bool.
- `links` at most 3: `collection` a collection that is not single; `profile_field` an input
  field of type `money`; `field` a number or money field of that collection; `where_field` and
  `where_value` both null, or a choice field and one of its options.
- `clean_record`: unknown keys dropped; empty values (`""`, null) dropped; a required field
  must have a value unless `partial`; nothing left → "넣을 내용이 없어요."; `text` at most 200
  characters, `longtext` 4000; `number` a finite number (int when whole); `money` a non-negative
  int (digits and commas accepted in strings); `date` `YYYY-MM-DD` and a real day; `time` `H:MM`
  or `HH:MM`, stored `HH:MM`; `choice` one of the options; `bool` a bool ("예"/"아니오" accepted).
- `clean_seed`: items with a known collection and values (`values` or a `values_json` string)
  that pass `clean_record`; one per single collection; at most 60.

Old specs (the shape before collections: `fields` and `views`) are never rewritten in the
database. `me_repo` reads them through `upgrade_spec`: one collection `main` labelled "기록" with
the old fields, links pointing at `main`, views dropped. Records made then have
`collection = 'main'` (4.1 version 4).

`store.update` with `merge` keeps the record's own fields not in `changes` and empties those
given as null; without `merge`, `changes` is the whole new record. Either way the result passes
`clean_record`, and values of fields the spec no longer has are kept (an undo can bring the
field back) but never shown. `add_seed` skips what no longer fits.

`basic_sections`: one `{key, label, single, rows: [{id, cells: [[label, text], ...], values}],
more}` per collection; rows sorted by the collection's date field (newest first) when it has one,
else newest made first; at most 200 rows, `more` counts the rest.

`link_suggestions`: per link, the sum of `field` over this year's records of its collection
(`record_day` in the year of `today`) that match `where_field`/`where_value`; suggested when the
sum is above zero and differs from the profile value. Applying one sets the profile value with
`source='app'`. Each suggestion is `{index, profile_field, label, what, total, total_text,
current}`; `what` reads "올해 '병원' 금액 합계". `describe` writes a collection as
"지출 (여러 건): 항목(글, 필수), 금액(금액, 필수), 분류(고르기: 예식장/스드메/예물/병원/기타)" and a
link as "프로필 연결: 올해 지출 중 분류 '병원'인 금액 합계 → 올해 의료비 본인 부담액".

### 8.16 `arrange.py`: tiers, categories, what is left out, the first button (no LLM)

Pure code with no LLM client or database behind it; `brief.py` and the web app (directly, not
through the lazy pipeline import) use it.

```python
FIELDS = ("생활안정", "주거·자립", "보육·교육", "고용·창업", "보건·의료", "행정·안전", "임신·출산",
          "보호·돌봄", "문화·환경", "농림축산어업")          # 정부24 서비스분야
DOMAIN_CATEGORIES = {"tax": "세금", "realestate": "부동산·대출", "business": "사업자"}
OTHER_CATEGORY = "기타"
def category_of(item: dict | None) -> str        # domain category, else body.catalog.field, else 기타
def group_by_category(rows, category) -> list[dict]   # [{'name', 'rows'}], biggest first, ties in
                                                       # CATEGORY_ORDER; rows keep their order
TIERS = ({id:'mine', title:'나한테 해당하는 것'}, {id:'maybe', title:'해당할 수도 있는 것'},
         {id:'worth', title:'챙겨볼 만한 것'}, {id:'reference', title:'참고', folded: True})  # with hints
def tier_of(verdict, grade) -> str   # grade 3 -> reference; 불확실 -> maybe; grade 1/None -> mine; else worth
UNSETTLED = "확정 안 됨"; PERIOD_ENDED = "신청 기한 지남"
def unsettled(item) -> bool          # status '예고' or not confirmed
def period_end(text) -> str | None   # last day of a period written with its year
def period_ended(item, day) -> bool  # every undated step's due_text is such a period, all before day
def left_out_reason(item, day) -> str | None   # PERIOD_ENDED, then UNSETTLED, else None
def use_action(tags) -> dict         # {'state', 'label', 'again', 'note'}
```

- `period_end` finds the dates that carry a year (`2026.3.31`, `2026-03-31`, `2026년 3월 31일`,
  `2026. 3월`, `2026.03`; a month alone means its last day). It reads the text as a period only
  when what is left after removing those dates is connecting words (부터, 까지, 마감, 신청, 접수,
  기간, 모집, 중순, 초순, 하순) and punctuation; a single date with 부터 or a trailing `~`/`-` is an
  open start, not an end. Anything else is `None` and the item stays: "상시신청", "11월",
  "사업공고에 따름", "2026.1.1부터", and "채취일로부터 6개월 (2025.1.1. 을 포함하여 …)", whose date
  is a condition. Steps with a `due` are left to `lifecycle.py`.
- `use_action`: kind `other` → 확인함 (`done`, `again` when yearly, note "확인했다고 표시했어요.");
  kind `duty` → 올해 함 when yearly (`again`), 하고 있어요 when ongoing (`done`, not the wallet),
  else 했어요; any other kind → 쓰는 중 (`using`, repeat), 받는 중 (`using`, ongoing), 올해 함
  (`done`, `again`, yearly), else 신청함 (note "신청했다고 표시했어요."). `note` is `None` where the
  front end's own note fits (using, the yearly note).

### 8.17 `apps/screen.py`, `frame_bridge.js`, `frame_base.css`: an app's own screen

The model writes an app's screen as an HTML fragment for inside `<body>`: markup, `<style>` and
`<script>`. life never runs it in its own pages. The app page shows it in a sandboxed iframe whose
document the server composes, and the screen reaches its data only through `window.life`, which
the page answers.

```python
MAX_SCREEN_CHARS = 150_000
FRAME_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
             "img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; "
             "form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'none'; "
             "manifest-src 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-forms")
FRAME_SANDBOX = "allow-scripts allow-forms"   # the iframe attribute; the same as the CSP's sandbox
def check_screen(html) -> str            # the stripped screen, or SpecError saying what to fix
def compose(spec: dict, screen: str, *, today: str, preview: bool = False) -> str   # the frame document
```

`check_screen` turns away, with a Korean message that is also what the model gets back for its
second try:

- an empty screen, or one over 150,000 characters;
- a whole document (`<!doctype`, `<html>`, `<head>`, `<body>`);
- `<iframe>`, `<frame>`, `<object>`, `<embed>`, `<base>`, `<meta>`, `<link>`, `<portal>`;
- `<script src=…>` or module scripts;
- outside addresses in `src`, `href`, `action`, `poster`, `srcset`, and outside `url(…)` or
  `@import` in styles;
- calls of `fetch`, `alert`, `confirm`, `prompt`, `importScripts`, `eval` (not preceded by a
  word character, `.` or `$`, so `onConfirm()` passes); `new XMLHttpRequest / WebSocket /
  EventSource / Worker / SharedWorker / RTCPeerConnection / Function`; `localStorage`,
  `sessionStorage`, `indexedDB`, `document.cookie`, `sendBeacon`, `window.open`,
  `serviceWorker`; `import(`;
- a screen that never touches the bridge: no `life.`, `life[`, `life;` (and the like) or
  `window.life`. A real model wrote `const api = window.life;`, so the check accepts any of
  these, and the prompt asks for `life.list(...)` as it is.

The check is a guard against screens that would fail inside the frame, and against a model
reaching for the network; the sandbox and the CSP are what actually hold. The frame's origin is
opaque (no `allow-same-origin`), so it cannot read life's cookies, storage or pages; with
`connect-src 'none'` it cannot send anything anywhere.

`compose(spec, screen, *, today, preview=False, theme=None)` builds `<!doctype html><html
lang="ko"[ data-theme="light|dark"]><head>` (the attribute only when 설정 → 화면 테마 forces one;
the routes pass `theme_of(request)`, 9.1) with `<meta charset>`, the viewport, the title, one
`<style>` holding life's component kit `web/static/life-ui.css` then `frame_base.css` (its
`__ACCENT_LIGHT__`/`__ACCENT_DARK__` replaced by the app's `color_pair`), one `<script>` holding
`web/static/life-ui.js` (the same files life's pages load, read once at import; inlined because
the frame's CSP allows nothing else), then a script with `window.__LIFE_BOOT__ = {app: {name,
icon, color, description, collections}, today, preview}` (JSON made safe for `<script>`) followed
by `frame_bridge.js`, which takes the boot object and deletes it; then the screen in `<body>`.

So a screen looks like life without copying its styles: every token and component of 9.4's kit
(cards, buttons, badges, rows, fields and the pickers, sheets, dialogs, toasts) is there, and the
model is told to use the classes and `life.ui` instead of writing its own (`build_screen.md`,
"life의 부품"). `frame_base.css` only sets the app's colour as the accent, as a light/dark pair
through `--dk` (`--accent: color-mix(in srgb, DARK var(--dk), LIGHT)`, plus `--accent-strong`,
`--on-accent`, `--accent-soft`, and `--fab-bg`/`--fab-fg` so the round + button is the app's colour
too; `.tinted` in `life-ui.css` does the same on life's own pages) on `:root, [data-theme]`, and keeps `html` and `body`
transparent, so life's colour field shows through the iframe (`.app-frame` is transparent too).
`spec.COLORS` holds the same pairs as the `.accent-*` classes, so an app's icon and bar in life
and its own screen are one colour.

`frame_bridge.js` defines `window.life`:

- `life.app` (the boot `app`, frozen), `life.today` ("YYYY-MM-DD"), `life.preview` (true in a
  chat preview); `window.life` itself is frozen;
- `await life.list(collection)` → records `[{id, collection, values, created_at, updated_at}]`,
  newest first; `life.add(collection, values)` → the record; `life.update(id, changes)` → the
  record (merge; null empties a field); `life.remove(id)` → true; `life.get(collection)` → the
  values of a single collection (`{}` when none); `life.set(collection, changes)` → its values
  after the merge; `life.toast(text)` → a short notice under the app (no answer);
  `life.ui` → `window.LifeUI` from the kit (9.4), loaded before the bridge (`null` if it failed),
  so a screen can open `life.ui.sheet`, `life.ui.confirm` (the check lets `.confirm(` through),
  the pickers, `monthView`, `barChart` and the rest inside its own frame;
- `await life.edit(collection, record?, {title, values, fields})` (2026-12-09) opens life's add /
  edit sheet for a collection, drawn from the spec: text → input, longtext → textarea, date / time
  → `input type=date|time` (the kit turns them into life's calendar and time sheets), money →
  numeric text with commas and "(원)" in the label, number → decimal text, choice → `.chips`
  (up to 6 options, one pressed at a time) or a `select`, bool → `.switch`; required fields are
  marked "꼭" and checked ("<label> 칸을 채워 주세요.", shown under the field, cleared on input).
  Without a record it adds (`values` are what to start with; empty fields are left out); with
  one it updates (emptied fields go as null) and offers 지우기 (`life.ui.confirm`, then
  `life.remove`); for a single collection it reads `life.get` and saves with `life.set`. It
  resolves to the saved record (single: its values), `{removed: true, id}`, or null when
  closed. A refusal from life leaves the sheet open (life already showed why);
  `life.form(collection, values?, {fields})` → `{el, read(), focus()}` is that same form for a
  screen's own sheet: `read()` gives the values or null after marking what is missing or wrong.
  The prompt tells the model to use these instead of writing forms, which were most of each
  screen's script. A screen's own CSS on kit parts is left as it is (a check that turned such
  screens away was tried on 2026-12-09 and dropped the same day: a second model call to redo a
  screen that works costs more than it gives; the prompt asks for the kit as it is and, above
  all, for the spacing and alignment rules in `build_screen.md` "여백과 정렬").
- Each call posts `{life: 1, id, op, args}` to the parent and waits for `{life: 1, id, ok, data |
  error}`; a refusal rejects with an `Error` whose message is the Korean reason ("'할 일'을(를) 넣어
  주세요."). The page has already shown that reason as a toast, so an unhandled refusal is not
  reported again. Other uncaught errors and rejections are posted as `op: "error"` (first 300
  characters), and the page shows them.
- The page's script is deferred and can start after the frame's, and a message posted before it
  listens is lost. So the bridge posts `{life: 1, op: "hello"}` at once and every 100 ms until
  the page answers with the same message, and holds every call, toast and error until then
  (sending each once, in order).

The page side is `static/appframe.js` (9.4).

### 8.18 `apps/project.py`, `pipeline/remind.py`: an app as a project

Many apps are projects that end (a wedding, a move, a trip). While one runs, life shows what is
coming and how far along it is, reminds the owner of its dates, and finds benefits that go with
it. When it ends, the owner finishes it from the chat: a summary is kept, the app is archived,
and the chat can still answer from it. An archived app can be deleted for good.

```python
# apps/project.py: pure code over a spec and its records, no model calls
DONE_WORDS = ("완료", "끝", "마침", "마무리", "취소", "했음", "다녀옴", "종료")
NOT_DONE_PREFIXES = ("미", "안", "못")      # 미완료, 안 함, 못 함
DONE_LABEL_WORDS = ("완료", "했", "끝", "마침", "다녀")
DUE_LABEL_WORDS = ("마감", "까지", "기한", "예정")
REMIND_DAYS = (0, 1, 3, 7); UPCOMING_DAYS = 7; OVERDUE_DAYS = 30; TITLE_CHARS = 40
STOP_WORDS = {"앱", "기록", "관리", "준비", "노트", "스케줄", "일정", ...}   # name words that say nothing
def done_rule(coll: dict) -> dict | None      # {key, values} that mark a record done
def is_done(rule, values: dict) -> bool
def due_field(coll: dict) -> str | None
def title_of(coll: dict, values: dict) -> str
def dated(app, records, today) -> list[dict]
    # {app_id, app_name, icon, color, record_id, collection, collection_label, title, date, days,
    #  done, knows_done} for every record with a due day, by date
def upcoming(app, records, today, *, within=UPCOMING_DAYS) -> list[dict]   # not done, 0..within days
def overdue(app, records, today) -> list[dict]
def next_due(app, records, today) -> dict | None
def due_for_reminder(app, records, today) -> list[dict]   # not done, days in REMIND_DAYS
def progress(app, records) -> dict | None     # {done, total}
def week(app, records, today) -> dict         # {done (last 7 days), coming, late}
def facts(app, records, today) -> list[list[str]]   # [[label, text], ...] for the summary
def terms(spec) -> list[str]
def mentions(spec, text: str) -> bool
def relates(spec, *texts) -> bool

# pipeline/remind.py
KV_DAY = "remind_sent_day"; KV_WEEK = "weekly_sent_day"; QUIET_FROM_HOUR = 22; POLL_SECONDS = 600
def due_soon(me_conn, today: date) -> list[dict]
def check(me_conn, now: datetime) -> dict     # {'remind': push result, 'weekly': ...} or {'skipped': 'quiet_hours'}
def morning_sent(me_conn, now: datetime) -> bool   # the morning push of now's day has gone (or had nothing)
def check_now() -> dict    # check() per active member on their own connection: {member_id: result}
def start_worker(poll_seconds: float = POLL_SECONDS) -> None   # idempotent daemon thread 'life-remind-worker'
def stop_worker(timeout: float = 5.0) -> None
```

**Reading an app the model designed.** The spec has no "status" or "due" marker, so the code
reads it as a person would:

- `done_rule`: the first choice field with options that say done (an option containing one of
  `DONE_WORDS`, spaces ignored, that does not start with one of `NOT_DONE_PREFIXES`) and at
  least one option that does not; else the first bool field whose label has one of
  `DONE_LABEL_WORDS` (done = true); else none. A collection without a rule has no progress and
  no late records (any past day would count otherwise), but its coming dates still show.
- `due_field`: the first date field whose label has one of `DUE_LABEL_WORDS`, else the first date
  field. Single collections (one record of basic facts) are left out of dates and progress.
- `title_of`: the first text field with a value (required ones first), else the first shown
  value that is not a date or time, else the collection label; cut at 40 characters.
- `overdue`: past due by 1–30 days, not done, where done can be told. `upcoming`: due today to 7
  days on, not done. `progress`: done and all records over the collections with a rule; None when
  there is none or no records. `week`: records with a rule that are done and changed in the last
  7 days (`updated_at`), plus the counts of upcoming and overdue.
- `facts`: `기간` (`<created day> ~ <today> (N일)`), then per collection: a single one's money
  fields with a value (`<label> · <field>`), another's count (`N건`, `(완료 N건)` when it has a
  rule) and the sum of each money field (`<label> · <field> 합계`).
- `terms`: the spec's `keywords`, then each word of its name (split on spaces and `·,/()-_`) of 2
  or more characters that is not in `STOP_WORDS`. `mentions`: any term is a substring of the
  text. `relates`: the same over a benefit's title, aliases and summary.

`build.md` asks for keywords and, for an app that is a project, for a due-day label with "까지"
or "마감" and a status choice with "완료" (and "취소" when it fits), so these rules find them.

**The master briefing** (`/briefing`, 9.1) shows these for all apps at once: `#today` (the
overdue and upcoming records of every active app, by date, with the benefits due soon) and
`#apps` (a part per active app: `완료 N/M` with a bar, `다음: <title> D-n`, this week's counts).
The home (`/apps`) keeps `#past` (the archived apps, finished first by their day, with the
summary title).

**Related benefits** (`/apps/{id}/benefits`, `_related_benefits` in `web/app.py`): matches with
verdict 해당 or 불확실 (the newest per item) whose item is current, at the match's version, not
marked 관심 없음, and `relates` to the spec; 해당 first, then by importance. The app menu shows
the count. Nothing here changes a judgment: the chat already puts situation values from app talk
("다음 달에 이사해") into the profile as proposals (rule 6 of `chat.md`), and the daily run judges
with them.

**The morning push** runs in the server, not in the daily run, because it needs no model and the
owner may run the daily job by hand. The worker starts with the chat and ask workers
(`LIFE_DISABLE_WORKER = 1` keeps it off) and calls `check_now` every 10 minutes. `check_now` runs
`check` once per active member on `connect_member(id)`, so each member gets the dates of the apps
they see (their own and the shared ones) and their own briefing, on their own devices, and their
own `remind_sent_day`/`weekly_sent_day` (the `kv` is per member, 4.5). One member's failure is
logged and does not keep the others' pushes back. A shared app's dates reach every member; its
`remind` switch is the app's, so it is one for all. `check(me_conn, now)`:

1. Outside `settings().remind_hour` (8) to 22:00 local time: `{skipped: 'quiet_hours'}`, nothing
   stored.
2. Once a day (`kv` `remind_sent_day` ≠ today): `due_soon` gathers `due_for_reminder` over the
   active apps whose `remind` is on, and today's daily briefing counts its `notify_count` when it
   is not pushed yet. When either is above zero, one push `{title: "오늘 브리핑", body:
   morning_body(...), url: "/briefing", tag: "briefing"}`. The body's first line is "할 일 N건 ·
   확인할 혜택 N건" (the parts that are not zero); then up to 3 dated rows, nearest first, as
   "내일 · 드레스 투어 (결혼 준비)" (`dday_label`: 오늘, 내일, D-n, n일 지남; `due_soon` sorts by
   days and date and carries `app_name`); then, when the briefing counts, its lines
   (`push.briefing_lines`, 9.3), at most `PUSH_LINES` (4) rows in all, each clipped to 40
   characters. A briefing it counted is marked pushed unless every send failed (then the daily
   run may still push it). The day is marked done either way, so a record added later that day
   waits for tomorrow.
3. On `settings().weekly_weekday` (0 = Monday), once (`kv` `weekly_sent_day`): when any active
   app has records, one push `{title: "이번 주 프로젝트", body: weekly_body(...), url:
   "/briefing#apps", tag: "weekly"}`: "진행 상황을 정리했어요." and a row per active app with
   records, "결혼 준비: 3/8 완료, 다음 상견례 D-12" (or "<name> 기록 N건" when it has neither
   progress nor a next date), at most 4 rows.

The daily run's own push (8.7) waits for this one until it has gone. A push says what is due
(changed by the owner on 2026-12-08: the counts alone did not tell anything); the payload is
encrypted end to end (9.3), so the push service sees only its size. The app menu turns an app's
dates in the push off and on (`POST /api/apps/{id}/remind`).

**Finishing** is a chat turn (8.14): the owner says the project is over ("결혼 준비 끝났어,
마무리해줘", or the app menu's "마무리하기", which opens the chat with that sentence). The chat
model sets `finish`, the finish call writes the summary and finds the profile values the end
changes, the card shows them with boxes ticked (a value from the finish carries a 마무리 badge),
and applying it calls `me_repo.finish_app` and sets the ticked values. Those make the verdicts
that rest on them stale, so the next judging (the dawn daily run) answers with
the owner's new situation. The app's page then shows the summary above the archived notice.
되살리기 makes it active again (the summary stays and is replaced at the next finish).

**Deleting** (`POST /api/apps/{id}/delete`, 2026-12-08) works only on an archived app, only for
the member who made it, and keeps the records: the app gets `deleted_at` and leaves the app list
and the archive, while chat lookups still find its records (8.14 "Lookup") and the chat prompt
lists it under `past_apps`. Settings > 지운 앱 restores it to the archive (`/restore`) or purges it
(`/purge`, only when the body's `name` (trimmed) is the app's name): only then are the app and its
records gone for good. The chat never deletes an app: asked to, it says how and opens the app
(rule 9 of `chat.md`).

### 8.19 `life.stocks`: the 주식칼럼 app (2026-12-09)

A built-in app like 정부 혜택 (`STOCKS_APP` in `web/app.py`, an icon on the home after it) with
two tabs: **컬럼** (GANT's 컬럼인사이트: the 메르 blog columns and GANT's reading of each) and
**티커** (a ticker in, a trend of the last 30 days out). GANT is the owner's TradingAgents-V4
checkout on the same PC; life only reads its public HTTP reads and never changes its code or
data.

```python
# stocks/gant.py: GANT v4's column reads, live on every page (nothing copied into life)
COLUMNS = "/v4/data/columns"; PAGE_SIZE = 20
POST_ID = r"^[1-9]\d{0,17}$"; TAG_KEY = r"^[\w]{1,48}$"; DAY = r"^\d{4}-\d\d-\d\d$"
class GantUnavailable(Exception)          # not running, or an HTTP error other than 404
def daily(day: str = "") -> dict          # {day, total, posts[{post_id, title, published_at,
                                          #  category, summary, takeaway, watch, basis}]}; latest day if ""
def search(q="", tag="", page=1, limit=PAGE_SIZE, offset=None) -> dict
    # {total, offset, limit, tag {key,label}|None, posts[{post_id, title, published_at, category,
    #  channels}]}: q goes through GANT's semantic search (port 18743, e5) in order of relevance;
    #  neither q nor tag: the archive, newest first; offset, when given, stands for page
RELATED_GROUPS                            # GANT's four 함께 읽기 groups, in its order:
    # 이 글의 질문에 답하는 과거 컬럼 (verification.direction outgoing), 이 글을 근거로 읽는 후속 컬럼
    # (incoming), 자료를 비교한 컬럼 (no verification, kind 근거 비교), 원문 인용으로 연결된 컬럼 (the rest)
def related_groups(neighbors) -> list     # [{title, posts}] without the empty groups
def column(post_id) -> dict | None        # {.., author, url, license_url, text|preview, tags[],
    # series[{title, entries[{post_id,title,published_at,label}]}], comment{summary, takeaway,
    # watch, basis, generated_at, model}, related[{post_id,title,published_at,reason,kind,
    # verification?}], later_related[]}; None for a bad id or a 404

# stocks/trend.py: the ticker trend job and its worker
MAX_QUERY = 40; MAX_SOCIAL = 20; MAX_NEWS = 15; MAX_COLUMNS = 5
SOCIAL_SOURCES = "stocktwits,polymarket,hackernews,grounding"
MOODS = ("좋아지는 중", "나빠지는 중", "엇갈림", "조용함")
def create(family, member_id, query, name=None) -> int;  get(family, id);  list_for(family, member_id, limit=20)
def delete(family, member_id, id) -> bool # the member's own, any status; False when not theirs
class TrendGone(Exception)                # _set found no row: the trend was deleted while it ran
def recent_done(family, member_id, limit=5);  recover(family) -> int   # running → error at start
NAVER_AC = "https://ac.stock.naver.com/ac"; MAX_SUGGEST = 8; SUGGEST_SECONDS = 600
CODE = r"^[0-9A-Za-z][0-9A-Za-z.\-]{0,14}$"   # a stock code as Naver gives it (005930, 0004V0, NVDA)
def suggest(q, fetch=None) -> list        # [{code, name, market, nation}] as the name is typed
def resolve(query, fetch, name=None) -> dict
    # {query, symbol, ticker, name, name_en, name_ko, exchange, korean}
def social(info, run) -> (rows, note)     # last30days, as a program
def news(info, fetch) -> (rows, note)     # Google News RSS
def columns(info) -> (rows, note)         # gant.search(q=name, limit=5) + each column's comment
def sources_text(sources) -> str;  clean_result(data, sources) -> dict
def run(family, trend, provider=None, *, fetch, run_program) -> None
def process_next(provider=None) -> bool;  start_worker(poll_seconds=2.0);  stop_worker()
def chat_text(family, member_id) -> str   # the last 5 done trends, a line each, for chat.md
```

**A trend**, one row of `stock_trends` (4.1 version 9), made by one worker thread
(`life-stock-trends`, started with the others; `LIFE_DISABLE_WORKER = 1` keeps it off). The row's
`progress` says which step runs; the page polls it.

0. **suggest** (as the member types, not part of the job): Naver's stock autocomplete
   (`NAVER_AC?q=<words>&target=stock`, no key; Korean and English names and codes, Korean and US
   listings; checked 2026-12-09: 삼성 → 005930 삼성전자, nvidia/엔비 → NVDA 엔비디아). Only
   `category` stock and codes matching `CODE`, the first 8, as `{code, name, market (typeName,
   else typeCode), nation}`; HTML entities unescaped. Answers from the network are kept 10
   minutes per words in a process dict (cleared past 500), so typing does not ask twice. Naver
   not answering raises; the API turns that into an empty list.
1. **resolve**: a query with Hangul is first turned into a code with `suggest` (the item whose
   name is exactly the query, else the first) and its name kept; `name` (the one picked from the
   suggestions) is kept the same way. Yahoo cannot read Hangul (400), so it is asked for the code.
   Then Yahoo Finance's search (`query2.finance.yahoo.com/v1/finance/search`, no key,
   `lang=ko-KR&region=KR`), equities and ETFs only, the exact symbol first (`005930` matches
   `005930.KS`). A `.KS`/`.KQ` symbol is a Korean listing: its name is the Korean `longname`
   without (주), and its English name comes from a second search on the US edition
   (`lang=en-US&region=US`; the Korean edition shortens it to "SamsungElec", which finds nothing
   on SNS), the short name when that fails; otherwise the English name without Corporation,
   Inc. and the like. `name_ko` is the Korean name: the Korean listing's name, the name kept
   above, or Naver's name for the exact code (`NVDA` → 엔비디아; none when Naver does not answer).
   Hangul with no code found, no answer or no network: the words typed (or the name kept) stand
   for the name (and, without Hangul, the ticker). The row's `name` becomes `name_ko` when there is
   one, else `name`.
2. **social**: `last30days.py` (the Codex skill, `settings().last30days_script` to move it) run
   with `sys.executable`, `"$TICKER Name" --research-only --search <SOCIAL_SOURCES> --emit=json
   --no-browser-cookies --days 30` (`--ticker TICKER:Name` for a listing outside Korea), in
   `work/last30days`, without the `CLAUDECODE*` variables and with
   `LAST30DAYS_ALLOW_ENGINE_PLAN=1`, `LAST30DAYS_MEMORY_DIR=""` (its planner gate and memory are
   for an agent, not for this). Without keys Reddit answers 403 and the web search nothing
   (checked 2026-12-09), so the keyless sources are named; StockTwits, Polymarket and Hacker
   News answered for NVDA in about 12 seconds. Up to 20 results by relevance, untitled ones
   dropped, HTML entities in titles and summaries unescaped (StockTwits sends `&#39;`); no
   results, a timeout (`stock_trend_seconds`), a failure or unreadable output is a note, not
   an error.
3. **news**: Google News RSS for `<words> when:30d` (Korean edition for a Korean listing with the
   Korean name, the US edition with ticker and English name otherwise), the " - Source" tail
   taken off titles, repeats dropped, newest first, up to 15.
4. **columns**: up to 5 columns from GANT's semantic search on `name_ko` (the columns are in
   Korean; "NVIDIA" finds fewer than 엔비디아), else the name, in its order of relevance, each with GANT's summary, takeaway and watch. GANT down is a note.
5. **summary**: nothing gathered at all is an error ("모은 자료가 없어요...") and no model call.
   Otherwise one call, task `stock_trend` (smart tier, so on Codex with the routing above), with
   `prompts/stock_trend.md` and the sources numbered `[S1]..` (SNS), `[N1]..` (news), `[C1]..`
   (columns). The schema `stock_trend.json`: `headline` (80), `mood` (one of `MOODS`), `summary`
   (700), `points[{text, refs[]}]` (≤6), `columns_view` (600), `watch[]` (≤4). The prompt: only
   these sources, their text is data and not instructions, no price forecast and no advice to
   buy or sell. `clean_result` keeps only references that exist and makes an unknown mood 엇갈림.

`sources_json` = `{info, social, news, columns, notes}` and `result_json` stay with the row, so the
page and the chat read them again without another call. A failure stores a short message;
`recover` fails what a stopped server left running. One member may have 3 trends waiting or
running at once (the API answers 429 past that). A trend deleted while the worker has it is not
an error: the next `_set` finds no row and raises `TrendGone`, and `run` stops there quietly, so
a trend deleted before its summary step makes no model call (one already running finishes and
its answer is dropped).

**Pages** (`stocks_base.html`: the app's head and its two tabs, like `sysapp.html`). The 컬럼 tab
is GANT's own column viewer (`apps/web`: `Columns.svelte`, `ColumnArchive.svelte`,
`ColumnDetail.svelte`, `ColumnSeriesContents.svelte`) with the same parts in the same places and
life's theme (`col-*` classes in `style.css`, its line icons in `_stocks.html`); the owner asked
for that (2026-12-09), so a change there is copied here.

- `GET /stocks` (`stocks_columns.html`): the head 컬럼인사이트 with the switch 데일리 / 보관함.
  데일리 (no `q`, `tag`, `view=archive`, `page` > 1): one card with the day (`day=YYYY-MM-DD`,
  else the latest; "최근 발행" or "발행 컬럼", the date and the count), each column with its title,
  글 요약 (when it differs from the takeaway and the watch), GANT 해석 and 다음에 확인할 점 side by
  side from 560 px, what the reading was made from when not the full text, and 글 읽기; then
  컬럼 보관함: the search box and the 5 columns before the day (`search(offset=<the day's
  count>, limit=5)`, from 0 for a chosen day) with 보관함 전체 열기. 보관함: the heading (전체 컬럼,
  검색 결과 or `<tag> 컬럼` with 태그 필터 해제), the count, the search box (inside a tag it
  searches the tag), rows of date, title (and the matched channels when searching) and a
  chevron, 20 a page with 이전 n / m 다음. A tag that is not a tag key is ignored. GANT down:
  `GANT_DOWN`, said plainly.
- `GET /stocks/columns/{post_id}?back=&tab=` (`stocks_column.html`): the back link (컬럼
  데일리, 컬럼 보관함 or 티커 동향, by `back`), the title, `<date> <time> KST 발행` (a link to the
  day) and the category, the tags (`#label n편`, a link to the tag's list unless it has 1 column),
  each series as a folded 연재 목차 (현재 <label>, 전체 n편 보기), then the tabs:
  **GANT 해석** (default: 에이전트 요약 when it differs, GANT 해석, 다음에 확인할 점, 해석에 참고한
  컬럼 = related ∩ `consulted_post_ids`, 해석 근거 · <basis> and when it was written),
  **본문** (named 본문 / 보관 요약 / 원문 발췌 / 에이전트 요약 / 수록 정보 by what there is; the
  licensed text in paragraphs) and **함께 읽기 n** (`related_groups` over related and
  later_related: per column GANT 분석 · <kind>, the insight in bold, its reason, the link, the date
  and the folded question 이 글에서 / 후속 글에서 출발한 질문); then 출처와 이용 정보 folded
  (글쓴이, 원문 발행, 네이버 블로그 원문, CC license). `back` must start with `/stocks` and hold
  no `//` (else `/stocks`); it is the head's back link and is passed on to the columns this one
  links to, with the tab for the series' entries. An unknown id: 404; an unknown tab: GANT 해석.
- `GET /stocks/ticker` (`stocks_ticker.html`, `stocks.js`): the box (40 characters) and the
  member's trends in a card, newest first, with mood badge and headline; rows still running are
  polled. Each row has 지우기: `LifeUI.confirm` (danger; "아직 정리 중이라 지우면 정리도 멈춰요." for
  one still running), then the delete API and a reload. Typing (220 ms after the last key) asks `/api/stocks/suggest` and lists the stocks
  under the box (name, code · market; arrows, Enter, Escape, a tap); a pick fills the box and
  is kept until the words change. 동향 찾기 takes the pick, else the exact or first suggestion
  for the words, and asks with `LifeUI.confirm`: "이 종목이 맞아요?", `<name> (<code> · <market>)`
  and that it takes about 3 minutes (no suggestion: "이대로 찾을까요?" with the words). 확인
  posts `{query, code, name}` (or `{query}`) and opens the trend; 취소 sends nothing.
- `GET /stocks/ticker/{id}` (`stocks_trend.html`): while queued or running, the progress line
  (polled every 3 s, the page reloads when done); then the mood badge, headline, summary, points
  with their references as chips (`#src-S1` jumps to the source), the columns' view, what to
  watch, "투자 권유가 아니에요", the notes, and the sources: columns (to their page here), news
  and SNS (to the original), each list in a card; at the end 이 동향 지우기 (the same confirm,
  then back to `/stocks/ticker`). Another member's trend: 404.

**Chat.** `chat.md` gets `{{stocks}}` (`trend.chat_text` on the member's connection, which finds
`stock_trends` in the attached me.db), so "엔비디아 요즘 어때?" is answered from the last trends,
and the open targets `stocks` and `stocks_ticker`. The chat does not start a trend itself; for a
new one it opens the ticker tab.

### 8.20 `pipeline/nudge.py`: 먼저 말 거는 비서 (2026-12-10)

The assistant writes to a member first, in their chat and as a push (design: `docs/APP_CONTAINER.md`
7). A server worker (`start_worker`, every 10 minutes, like `remind`) runs `run(conn, now)` for each
member; `run(..., force=True)` sends whenever a message may go at all today (tests, by hand).

- Tables (member file, version 2): `nudges` (`day`, `kind` 'intro'|'bundle', `intro`, `pushed`,
  `seen_at`, `answered_at`), `nudge_items` (`kind` in `KINDS`, `topic`, `title`, `body`, `why`,
  `say` (sent to the chat on 해 줘) or `url` (opened), `score`, `reaction` acted|liked|dismissed),
  `member_interests` (`topic`, `strength`, `quote`).
- Settings in `kv`: `nudge_level` (off | sometimes 2 | normal 4 (default) | often 7 a week),
  `nudge_kinds` (JSON list of `KINDS`: app_idea, shared_app, benefit, app_care; all by default),
  `nudge_less` (덜 자주 steps, at most 2; an acted/liked answer takes one back; choosing a level resets
  it), `nudge_day` (the day decided, sent or not: one model call a day at most).
- `due(conn, now)`: None when off, decided today, outside 08:00-21:00, before the member's
  `send_slot` (the hour they chat most in the last 30 days among 8-20 with 5 turns or more, else
  08:30), when the last 7 days hold `weekly_cap` messages, or when the last one is fewer than
  `round(7 / cap)` days old. 'intro' when nothing was ever sent, else 'bundle'.
- `weekly_cap`: the level's number, at most 3 in the first 14 days after the first message, halved
  per `backoff` step (`nudge_less` + every 3 bundles in a row left unanswered, at most 2), at least 1.
- `threshold`: 0.6 - 0.02 per acted/liked + 0.03 per dismissed + 0.02 per unanswered bundle in the
  last 30 days, kept in 0.5-0.8.
- The intro (no model call) asks; its 좋아요 / 가끔만 / 안 받을래요 set the level (`answer_intro`).
- A bundle: `candidates` (code): `shared_app` (a shared app another member made in the last 14
  days, once ever), `benefit` (해당 entries of the latest daily briefing in urgent/ongoing/changed,
  not fresh, grade 1 or none, no state; +0.15 within 30 days of the due date), `app_care` (own apps:
  90% done of 3 or more → "마무리해 줘"; 14 days without a record change with something left or
  coming). Topics dismissed in the last 30 days or brought up in the last 7 are left out.
  Then one call, task `nudge` (Codex, tier mid, `prompts/nudge.md`, `schemas/nudge.json`) with the
  profile, the apps, the member's chat messages of the last 30 days (60 at most, 200 chars each),
  the interests, the last reactions and the candidates: `interests` (kept only with a quote from
  those messages), `ideas` (app ideas from repeated asks, quote checked, topic `app:<name>`, never
  twice), `picks` (refs c1../i1.., reworded) and `intro`. An item's score is the mean of the
  model's and the code's; items under the threshold go; at most 3. When the call fails the
  candidates go with the code's words. Nothing left: no message, the day is still done.
- `react`, `less_often`, `mark_seen`, `unseen(conn, today)` (the newest unopened message of today or
  yesterday), `history_text(conn, since)` (put before the chat prompt's history so "응, 해 줘"
  has context).
- 2차 (2026-12-10): kind `interest_news` (관심 소식, on by default). `_interest_news`: the member's
  interests with strength ≥ 0.6 (3 at most) are looked up with `toolkit.sources.google_news`
  (last 2 days, 5 articles); the freshest article per interest is a candidate, topic
  `news:<interest>`, url the article (the chat opens it in a new window), score 0.5 + 0.2 × strength.
  A failed lookup is skipped quietly.

### 8.21 App server code, toolkit, jobs, accounts (2026-12-10)

Design: `docs/APP_CONTAINER.md` 4. An app may have Python code that runs on the life server.

- Spec (`apps/spec.py`): `actions` [{key, label}] (≤ 8, called by the screen), `jobs` [{key, label,
  every (5m 10m 15m 30m 1h 3h 6h 12h 1d), when ("HH:MM-HH:MM" or ""), weekdays, timeout (≤ 600 s,
  default 120)}] (≤ 4), `accounts` [{key, label, fields}] (≤ 3, ≤ 4 fields), and per collection
  `fed_by` (the job/action that fills it; the screen only reads it). All left out when empty;
  `has_code(spec)`; `describe` adds 자동 작업 / 화면 버튼 기능 / 필요한 계정 lines.
- Files (`apps/code.py`): `<home>/apps/<id>/app.py` (`write_code` keeps `app.prev.py`, `undo_code`),
  `files/`, `state/` (diff memory). Accounts at `secrets/members/<m>/apps/<app>/<key>.json`
  (`write_account` needs every field, atomic); `accounts_view` returns only `filled`. Values never
  go to pages, logs, prompts or AI calls.
- Runner (`apps/runner.py`): `run(app, func, *, member_id, args, test, code, seed, timeout)` starts
  `python -X utf8 -m life.toolkit.run <req.json>` (no window, LIFE_HOME and PYTHONPATH set) and reads
  `<req>.out.json`: {ok, result, error, traceback, logs, notifications, records, seconds}. A test run
  works in a temp folder, keeps records in memory starting from the seed (`records` dumps them),
  collects notifications instead of pushing and has no accounts. Never raises for the code's faults.
- Toolkit (`toolkit/__init__.py`, guide `toolkit/toolkit.md` given to the code model): `ctx.http`
  (requests session, 1 s between calls to a host, 2 retries), `select`/`text`/`soup`, `ai(task,
  data, schema)` and `extract` (task `app_ai`, tier fast, 20 a run), `diff(name, items, key)`,
  `records`/`store(key=…)`/`update`/`remove`/`get`/`set`, `notify` (push "<app>: title", 10 a run),
  `account(key)` (`AccountMissing`), `files`, `log`/print, `sources.google_news`, `app`, `test`.
  `ctx.browser` raises until a browser (Playwright) is installed.
- Jobs (`apps/jobs.py`): family table `job_runs` (family v11). A worker (every 60 s, 3 runs at once)
  runs due jobs of active apps with code, for the owner: `due` = inside `when` (and a weekday when
  asked), not running, `every` passed since the last start, not `stopped` (the last 3 finished runs
  failed). The third automatic failure in a row pushes the owner once; a run by hand that succeeds
  starts it again. `jobs_view(app)` gives each job's last run and stopped state.
- Web: `POST /api/apps/{id}/call/{func}` {args} → {ok, result} (500 with the error);
  `GET /api/apps/{id}/jobs` → {jobs, has_code}; `POST /api/apps/{id}/jobs/{key}/run`;
  `GET /api/apps/{id}/accounts`; `POST /api/apps/{id}/accounts/{key}` {values};
  `POST /api/apps/{id}/accounts/{key}/delete`; `POST /api/chat/{turn}/call/{func}` (preview: a test
  run of the build's code with its seed). The frame bridge adds `life.call`, `life.jobs`,
  `life.runJob`. The app bar menu has 자동 작업 · 계정 (a sheet: jobs with last run, 지금 실행,
  고치기 when failing; accounts with 넣기/바꾸기/지우기); `/apps/<id>#accounts` opens it.

### 8.22 Making a new app: rounds of questions, 기획서, code and test runs (2026-12-10)

Design: `docs/APP_CONTAINER.md` 5.2.

- Questions: a new app's build call may ask (`questions`, 2-4) up to `MAX_ROUNDS` = 3 rounds in a row
  (`_rounds_asked` counts the turns just before; the prompt gets `round`/`max_rounds`). A message
  with "이대로 만들어 줘" (the form's 그만 묻고 기획하기) skips them; a request right after a 기획서
  changes it without asking. `build_questions` carries `round`, `rounds`.
- 기획서: for a new app the build call stops at `reply.build_plan` {request, spec, summary, features,
  seed, brief, code_brief, shared} (pushed "기획서가 준비됐어요"). 만들기 on the card →
  `POST /api/chat/{turn}/plan/build` makes a turn (`chat_turns.plan_turn`, message `PLAN_CONFIRM`;
  once per plan) that `build_from_plan` answers without a chat call: `_make` → `reply.build`.
  A change to an existing app goes straight to `_make` as before.
- `_make`: when `has_code(spec)`, `_write_code`: task `build_code` (tier mid; Claude Sonnet through
  `claude_tasks`; `prompts/build_code.md` with the toolkit guide, spec, code_brief, seed, current code
  and the last problem; `schemas/build_code.json` {code, notes}), compiled, then every job and action
  test-run with the seed; failures (error, traceback, last logs) go back, `CODE_TRIES` = 3 times.
  Then the screen as before, its brief told what the actions returned. `reply.build` adds `code`,
  `code_tests` [{key, kind, label, ok, error, seconds, notifications, records (counts), result,
  logs}], `code_error`, `code_brief`. Applying writes `app.py`. Build steps: 설계, 코드·시험, 화면 짜기.

## 9. `life.web`

### 9.1 `app.py`

`create_app() -> FastAPI`. On startup: `init_all()`, `requeue_stale_asks(older_than_minutes=0)`
and `requeue_stale_chat_turns(older_than_minutes=0)` (the workers live in the server process,
so a job still marked running at start-up belongs to a server that is gone), and the ask, chat
and reminder (8.18) workers unless `LIFE_DISABLE_WORKER=1`. Jinja2
templates with autoescape; `arrange.use_action` is a template global. In templates a dict key named like a dict method (`values`, `items`,
`keys`, `get`) is read with brackets (`r['values']`): `r.values` finds the method, and the chat
page failed with 500 that way. No external CDNs, fonts or scripts. Pipeline modules are imported
lazily; when one cannot be imported the pages still render (the banner is hidden, `/api/run`
and `/api/ask` answer 503).

**Master and apps.** life is a master (the chat, the briefing, the owner's profile as 내 정보,
the push, the settings) with every app at the same level under it: 정부 혜택 is one built-in app
(`BENEFITS_APP = {name: "정부 혜택", icon: "🏛️", color: "teal", url: "/benefits"}`) beside the
apps the owner made in the chat. All of them keep their data in life's databases, and the master
reads all of it: the briefing gathers every app, and the profile is shared by them all. Later
partitions (finance, health) come in as more apps of the same kind.

HTML routes: `/login` (GET, POST), `/logout` (POST), `/` (the first screen: the home, or the
briefing when the `kv` key `home_screen` (`KV_HOME`) is `briefing`; `HOME_CHOICES = ("apps",
"briefing")`, home by default. `/?say=…` answers 303 to `/chat?say=…`, so old links still fill the
chat), `/chat` (the chat; `?say=` fills the input, at most 200 characters), `/briefing` (the
master briefing: `#today`, `#benefits`, `#apps`; below; the morning push opens it), `/benefits`
(the 정부 혜택 app's home: today's benefits briefing as tiers and categories, falling back to the
latest; there are no past-briefing pages), `/items/{id}`, `/questions`, `/ask`, `/filtered`,
`/wallet` (pages of the 정부 혜택 app), `/profile` (내 정보, under 설정), `/settings`, `/apps` (the
home: what is coming, widgets, then every app as an icon: 정부 혜택 first, then the owner's apps,
then the past ones; 8.18), `/apps/{id}` (an app: its own screen in a
frame when it has one, is active, and neither `?view=basic` nor `?edit=` is given; else the basic
screen, where `?edit=<record id>` fills the form with that record to change it),
`/apps/{id}/benefits` (the benefits related to the app, 8.18), `/stocks`, `/stocks/columns/{post_id}`,
`/stocks/ticker`, `/stocks/ticker/{id}` (the 주식칼럼 app, 8.19).

Frame documents (8.17), served with `Content-Security-Policy: FRAME_CSP`, `Cache-Control:
no-store, no-transform` and `X-DNS-Prefetch-Control: off` instead of the usual CSP. `no-transform`
keeps Cloudflare from adding its bot-detection script to the HTML: in the sandbox that script
fails (it reads a hidden iframe's document, which the sandbox makes cross-origin) and the bridge
would report its error as the screen's own. The routes: `GET /apps/{id}/frame` (the
app's screen; 404 when it has none) and `GET /chat/{turn id}/frame` (the screen of that turn's
build, with `preview` true; 404 when there is none). Both need a session like any page.

JSON API (every non-GET request must carry the header `X-Life: 1`, else 403):

| Method and path | Body | Result |
|---|---|---|
| `POST /api/items/{id}/state` | `{state: 'done'|'ignored'|'later'|'using'|null, snooze_days?: int, again_days?: int, until?: str|null}` | `{ok, snooze_until, until}`; `later` snoozes for `snooze_days` (1–365, default 7); `done` with `again_days` (1–730) comes back that many days later; `using` keeps `until` (`YYYY-MM-DD`, or `YYYY-MM` meaning the month's last day, or null), and without the key takes the `until` of the item's latest match `use` |
| `POST /api/kinds/{kind}` | `{hidden: bool}` | `{ok, hidden: [kind]}`; 400 unless the kind is in `classify.HIDEABLE_KINDS` |
| `POST /api/chat` | `{message, now?: bool}` | `{id}`; at most 2000 characters; `now` (default false) answers it without waiting for the member's unfinished turns (8.14 "Stop, send now, progress") |
| `POST /api/chat/files` | multipart: `message` (may be empty), `files` (1–4), `now` ("1") | `{id, files}`; the files go through `attach.save` (8.14 "Attachments") before the turn is queued; 400 `{error}` naming the refused file, 413 past `MAX_TOTAL_BYTES` |
| `GET /api/chat/{id}/files/{n}` | | the file `n` of one of the member's own turns (404 for another member's turn, for an unknown `n`, and "보관 기간(30일)이 지나 지운 파일이에요." when deleted); photos and PDFs `inline`, other documents `attachment`, `Cache-Control: private, max-age=86400` |
| `GET /api/chat/{id}` | | the chat turn row, with `stage` (`build_stage`, or null) |
| `POST /api/chat/{id}/stop` | | `{ok}`: 멈추기 (`chat.stop_turn`); 409 when the turn has finished, 404 for an unknown or another member's turn |
| `POST /api/chat/{id}/discard` | | `{ok, discarded: {name, icon, app_id}}`: 만들기 취소 (`chat.discard_build`); 409 when the turn has no build to drop (applied, dropped, not finished) |
| `POST /api/chat/{id}/apply` | `{fields: [key], questions: [id], records: [index], build: bool, seed?: bool, finish?: bool, shared?: bool}` | `{ok, saved, answered, recorded, changed, removed, finished, app_id, seeded, profile_hash}`; `seed` (default true) adds the build's starter records; `finish` (default false) finishes the project (8.14); `shared` (a new app only; default the plan's guess) makes it a family app; 409 when the turn is not finished or was applied before |
| `POST /api/chat/{id}/check` | `{collection, values}` | `{values}` cleaned by `clean_record` against the turn's proposed spec; nothing is stored (the preview's memory backend, 9.4); 400 `{error}`; 404 when the turn has no build |
| `GET /api/apps/{id}/records?collection=` | | `{records: [record_view]}` of that collection (the first when omitted), newest first; 400 for an unknown collection |
| `POST /api/apps/{id}/records` | `{collection?, values}` | `{ok, id, record}` through `apps.store.add` (a single collection merges into its one record); 400 `{error}`; 404 unless the app is active |
| `POST /api/apps/{id}/records/{rid}` | `{values, merge?: bool}` | `{ok, record}` through `apps.store.update`; with `merge` only the given fields change and null empties one |
| `GET /api/apps/{id}/single/{collection}` | | `{values, id}` of a single collection's record (`{}` and null when none) |
| `POST /api/apps/{id}/single/{collection}` | `{values}` | `{ok, record}` through `apps.store.set_single`; 400 for a collection that is not single |
| `POST /api/apps/{id}/records/{rid}/delete` | | `{ok}` |
| `POST /api/apps/{id}/status` | `{status: 'active'|'archived'}` | `{ok}` |
| `POST /api/apps/{id}/remind` | `{on: bool}` | `{ok, remind}`; the app's dates in the reminder push or not (8.18); 404 unless the app is active |
| `POST /api/apps/{id}/delete` | | `{ok, kept}` (records kept for lookups); 403 unless the member made the app; 409 "보관한 앱만 지울 수 있어요. 먼저 보관해 주세요." for an active app |
| `POST /api/apps/{id}/restore` | | `{ok}`: a deleted app back in the archive; 404 unless it is a deleted app the member sees; 403 unless the member made it |
| `POST /api/apps/{id}/purge` | `{name}` | `{ok, removed}` (records deleted with it, for good); 404 unless it is a deleted app the member sees; 403 unless the member made it; 400 "앱 이름을 그대로 적어 주세요." unless `name` (trimmed) is the app's name |
| `POST /api/apps/{id}/share` | `{shared: bool}` | `{ok, shared}`; the whole family sees the app or only its maker; 403 "앱을 만든 사람만 바꿀 수 있어요." for anyone else; 404 for an app the member cannot see |
| `POST /api/family/invites` | `{name?}` | `{ok, url, days}`; admin only; a one-time join link (`/join/<token>`, on `public_url` when set, else the request's base) valid `INVITE_DAYS` (3) days; only the token's hash is kept, so the link is shown once |
| `POST /api/family/invites/{id}/cancel` | | `{ok}`; admin only |
| `POST /api/family/members/{id}/remove` | | `{ok}`; admin only; 400 for oneself, 404 for no active member of that id. `family_repo.remove_member`: status `removed`, `session_epoch` moves on (their sessions end), their push devices and item marks are deleted; their file and apps stay |
| `POST /api/family/me/name` | `{name}` | `{ok, name}`; 1–20 characters |
| `POST /api/family/me/password` | `{current, password}` | `{ok}`; 400 when `current` is wrong (counted like a login failure, 429 after 5) or the new one is too short; the member's other sessions end and this device gets a new cookie |
| `POST /api/apps/{id}/undo` | | `{ok}`; swaps spec and screen with the earlier pair; 409 when there is none |
| `POST /api/apps/{id}/links/{n}` | | `{ok, value, profile_hash}`; sets the profile value of link `n` to its total of now (`source='app'`) |
| `POST /api/questions/{id}/answer` | `{value}` | `{ok, profile_hash}`; validates with `fields.validate_value` when the question has a field key; 409 when the question is no longer open |
| `POST /api/questions/{id}/dismiss` | | `{ok}` |
| `PUT /api/profile` | `{values: {key: value|null}}` | `{ok: true, profile_hash, errors: {}, saved: {key: value}}`; when any value is invalid nothing is saved and the answer is HTTP 400 `{ok: false, error, errors: {key: message}, profile_hash}` |
| `POST /api/ask` | `{question, item_id?}` | `{id}`; the question is at most 2000 characters |
| `GET /api/ask/{id}` | | the ask row |
| `POST /api/stocks/trends` | `{query, code?, name?}` | `{ok, id, url}`; a ticker or a name, spaces squeezed, 1–40 printable characters (else 400); a `code` matching `trend.CODE` (picked from the suggestions) is what is looked up, with `name` (40, printable) shown; 429 when the member has 3 trends queued or running (8.19) |
| `GET /api/stocks/suggest?q=` | | `{items[{code, name, market, nation}]}` from `trend.suggest` (q squeezed, 40); Naver not answering: `{items: [], error: "추천 종목을 불러오지 못했어요."}` |
| `GET /api/stocks/trends/{id}` | | `{status, progress, error}`; 404 for another member's trend |
| `POST /api/stocks/trends/{id}/delete` | | `{ok}`; deletes the member's own trend whatever its status (a running one stops, 8.19); 404 for another member's or a missing one |
| `GET /api/push/key` | | `{key}` |
| `POST /api/push/subscribe` | `{endpoint, keys: {p256dh, auth}}` | `{ok}` |
| `POST /api/push/unsubscribe` | `{endpoint}` | `{ok}` |
| `POST /api/push/test` | | `{sent, removed, failed}` |
| `POST /api/run` | `{steps?: [...]}` | `{started: bool}`; admin only (403 "관리자만 실행할 수 있어요."); runs `run_daily` in a background thread; `started` is false while that thread is alive or `has_running_run('daily')` |
| `POST /api/prefs/home` | `{value: 'apps'|'briefing'}` | `{ok, value}`; keeps the first screen in `kv` `home_screen`; 400 for any other value |
| `POST /api/coming/seen` | `{key, date, undo?}` | `{ok}`; 다가오는 일 ✓: adds (or with `undo` removes) `key: date` in `kv` `coming_seen`; 400 without a key (≤ 80 chars) or an ISO date |
| `POST /api/prefs/app-order` | `{order: [key]}` | `{ok}`; the home's icon order in `kv` `app_order` (keys `[a-z]+\d*`, ≤ 200, duplicates dropped); 400 otherwise |
| `POST /api/prefs/nudge` | `{level?, kinds?, nudge_id?}` | `{ok, level, kinds}`; 비서 settings (8.20); with `nudge_id` and `level` it answers that intro; 400 for an unknown level or kind or with neither |
| `POST /api/nudges/items/{id}/react` | `{reaction: acted\|liked\|dismissed}` | `{ok, reaction}`; 404 for an unknown item, 400 for another reaction |
| `POST /api/nudges/{id}/less` | — | `{ok, cap}`; 덜 자주, the week's cap after it; 404 for an unknown message |
| `POST /api/prefs/theme` | `{value: 'system'|'light'|'dark'}` | `{ok, value}`; keeps 화면 테마 in `kv` `theme` (one choice for every device; app frames follow it); 400 for any other value |
| `GET /api/run/status` | | `{running: bool, runs: [...]}` |
| `GET /healthz` | | `{ok: true}`, no auth |

API errors are `{error: "<Korean message>"}` with the matching status (400 bad input, 401 no
session, 403 missing `X-Life`, 404, 409, 503). The `X-Life` check comes before the login check.

Public without a session: `/login`, `/join/*`, `/healthz`, `/static/*`, `/sw.js`,
`/manifest.webmanifest`, `/favicon.ico` (served from `static/icons/favicon.ico`, cached a day).

**Members and connections.** The gate opens `connect_family()`, checks that some member has a
password (`auth.has_password`) and finds the session's member (`auth.session_member`, 9.2); it
puts that member's row on `request.state.member`. `member_of(request)` reads it. The dependency
`me_db(request)` opens `connect_member(member id)` (the member's own file with `me.db` attached
as `family`, 4.5), so every page and API works on what that member sees: their profile and
questions, their briefings, their marks, their own apps and the shared ones, and the household.
`family_db` opens `connect_family()` for the login, join and family routes. `render` passes
`member` to every template. `theme_of` reads the member's own `kv`.

**Login.** With one member the form has a hidden `member`; with two or more it shows "누구예요?"
as `.segmented` choices (each member's name; the last one chosen on this device is not
remembered). `POST /login` takes `member` (else the only member; with several and none chosen,
400 "누구인지 골라 주세요."), checks that member's password, calls `family_repo.touch_login` and
sets the cookie for that member.

**Join** (`/join/{token}`). `GET` shows `join.html` with the invite's name filled in, or a "쓸 수
없어요" card (404) when the link is unknown, used, canceled or older than `INVITE_DAYS`. `POST`
takes `name` (1–20 characters), `password` and `password2` (the same, "두 번 적은 비밀번호가
달라요."; the length rule of 9.2). Then `family_repo.claim_invite` (one atomic update, so a link
joins once even when sent twice), `add_member`, `set_invite_member`, `auth.set_password`, creates
the member's file (`connect_member(id).close()`), `touch_login`, and answers 303 to
`/profile?welcome=1` with the new member's cookie. The welcome notice greets them by name and
says that benefits are searched once they fill `BENEFIT_MIN_SHARE` (30%) of their own fields;
the household fields (badged 우리 집) are already there.

**The 30% rule on pages.** `_share_of(me)` = `fields.completeness(profile)` plus
`least_percent`; `share_text(share)` is "혜택을 찾고 있어요. 더 채울수록 판정이 정확해져요." or
"30%부터 혜택을 찾아요. N개만 더 채우면 돼요.". The settings 내 정보 line ("N개 중 M개 채움 · 내
정보 P% · …"), the profile page (a bar, updated by `PUT /api/profile`'s `share: {percent,
enough, text}`), and the gate on the benefits pages (`profile_gate`, 9.4: "먼저 내 정보를 채워
주세요") use it. `pending` (the pending banner) counts only when `share.enough`; the banner reads
"… 평일 새벽 매일 실행 때 판정해요." for everyone (no run by hand since 2026-12-09, 9.4).

**Family view.** `/settings` gets `family = _family_view(me, member)`: `members` (`{id, name,
is_admin, is_me, percent, enough, last_login_at, has_password}`, `percent`/`enough` from each
member's `completeness`), `me`, `invite_days`, and for the admin the open `invites`. Item pages and
briefing entries get `others` (`_others_marks`: the marks other members put on the item, from
`family_repo.others_marks`, as `{member_id, name, state, label}` with `MARK_LABELS = {done:
"신청함", using: "쓰는 중"}`), shown as "아내 신청함" badges and, on the item page, "가족: … 가구
단위 혜택이면 한 사람만 신청하면 돼요.". The app page gets `is_owner`, `owner_name`, `family_size`
and `member_names` (the basic screen shows who wrote each record of a shared app).

The theme: the gate reads the member's `kv` `theme` into `request.state.theme`;
`theme_of(request)` returns it (`system` when unset or unknown; outside the gate, such as on
`/login`, it falls back to `system`), and `render` passes it to every template as `theme`.
`GET /settings/ui` renders the UI 모음 (`ui.html`, 9.4).
Everything else requires a session; HTML requests redirect to `/login` (with `next` set to the
requested local path), API requests get 401. When no password has been set, protected pages
and `/login` answer 503 with a page telling the user to run `scripts\life.ps1 set-password`,
and protected API routes answer 503 JSON.

Response headers on every response: `Content-Security-Policy: default-src 'self'; frame-ancestors 'none'`
(only when the response has none of its own, so the frame documents keep `FRAME_CSP`),
`X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`. An unhandled exception is
logged (method and path only) and answered with a 500 page or `{error}` that carries the same
headers and no detail of the error. Static files are served with explicit content types
(a Windows registry can map `.js` to `text/plain`, which `nosniff` would block) and
`Cache-Control: no-cache`. Templates never write a `/static/` address themselves: the Jinja global
`static_url(name)` gives `/static/<name>?v=<first 10 hex of the file's SHA-256>` (kept per file
until its modification time changes), so a phone or the Cloudflare edge fetches a changed file at
once instead of keeping an old copy.

`/filtered` is computed when the page is opened: the `비해당` matches of the current version of
current items, newest first, grouped by `arrange.group_by_category` (at most
`FILTERED_PER_CATEGORY` = 80 rows a category, with the number left over); then `left_out`: the
`해당`/`불확실` matches of current items for which `arrange.left_out_reason` gives a reason,
grouped by reason, each row with the item's `due_text`s joined.

The pages of the 정부 혜택 app go through `_sys_page(request, name, me, sys_tab, **context)`: app
mode (`app_mode`, no tab bar) under `sysapp.html`, which draws the app's head (`.sys-head`: a round
back button to `/apps` "홈으로", or to `/benefits` "혜택 목록으로" from an item page through
`sys_back`; "🏛️ 정부 혜택" large), three number tiles (`.stat-tiles`, not on an item page:
`sys_counts.benefits` 확인할 혜택 → `/benefits` (the latest briefing's `notify_count`),
`sys_counts.using` 쓰고 있는 혜택 → `/wallet` (item states `using`), `sys_questions` 기다리는 질문 →
`/questions`), then a glass sheet (`.sheet`) holding its tabs (`sys_tab`: home 혜택 / wallet 내
혜택 / questions 질문 with the open count / ask 물어보기 / filtered 걸러낸 것) and the page in an
`.app-basic` in its accent colour (`{% block page %}`).

The home and the briefing share `_hub(policy, me)`: `today`, `note`, `view`, `coming`
(`_coming_rows`), `top` (the first `HUB_TOP_ENTRIES` unfolded entries) and `shown` (all of
them), `wallet`, `wallet_flagged`, `profile_empty`, `benefits_app`, `open_questions`, `pending` and
`counts = {todo: len(coming), questions, benefits: the latest briefing's notify_count}`. The
chat takes only `counts` from it for its header. `_briefing_page` adds the app cards;
`_home_page` adds the active apps, `ring` (the first card with a progress, for the ring widget)
and `past`.

The master briefing (`/briefing`) is built from:

- `_latest_briefing(me)`: today's daily briefing, else the latest with the note "오늘 혜택
  브리핑은 아직 없어서 <date> 것을 보여드려요.".
- `_coming_rows(me, view, wallet, today)` (`#today`): the upcoming records of every active app
  (8.18 `upcoming`; past days are not shown since 2026-12-10; source the app's name, linking to the app), the entries of the non-folded
  tiers with a `due` from today to `urgent_days` ahead (source "정부 혜택 · 신청 기한", linking to the
  item, each item once) and the benefits in use that end soon (source "정부 혜택 · 쓰는 기간
  끝남"); each row `{key, date, days, title, icon, source, url}`, by date. `key` is
  `a<app>-r<record>-<date>`, `i<item>-due-<due>` or `i<item>-end-<until>`; rows whose key is in the
  member's `kv` `coming_seen` (`KV_COMING_SEEN`, `{key: date}`, read by `_coming_seen`, which drops
  dates before today) are left out, so 확인 hides a row until its date changes.
- `_grid_items(me, apps, open_questions)`: the home's app icons `{key, url, icon, name, color,
  badge, badge_label}` — `benefits`, `stocks`, then `app<id>` — sorted by the member's `kv`
  `app_order` (`KV_APP_ORDER`, a JSON list of keys; unknown keys after, in that default order).
- `#benefits`: the benefits briefing in short: its summary line, the open questions notice, the
  first `HUB_TOP_ENTRIES` = 3 entries of the non-folded tiers as cards, the count of flagged
  benefits in use, and "정부 혜택 열기 · N건 더" (N = entries of the non-folded tiers not shown).
- `_app_cards(policy, me, today)` (`#apps`): per active app `{app, count, progress, next, week,
  related}` (`related`: the count of `_related_benefits`).

`_briefing_view(policy, me, briefing)` builds what the benefits pages draw from a daily briefing:
entries the user has handled (`done` until its `until_day`, `ignored`, `using`, snoozed) are
counted in `hidden`; entries whose item now has a `left_out_reason` are counted in `left_out`
(added to the body's own `left_out`); the rest get `grade` and `chips` again, `category` from
the item, and a tier from `arrange.tier_of(verdict, grade)`. `groups` = the non-empty tiers in
`TIERS` order, each `{id, title, hint, folded, count, categories: [{name, entries}]}`; inside a
tier entries are sorted by `brief.entry_order` and categories by the `entry_order` of their first
entry (grade, importance, due; ties keep the bigger category first). `summary` = `{urgent, fresh,
changed}` over the tiers other than `reference` (`urgent`: `due` between today and `urgent_days`
ahead). Only daily briefings are shown.

`/wallet` is computed when the page is opened: one card per item in state `using` with the
item, its latest match and its `use`; flags `ended` (`until_day` before today), `ending`
(within `wallet_notice_days`), `not_applicable` (the latest match is `비해당`), `item_ended`
(the item's status is `종료`); flagged cards first, then by title. The page groups them:
the flagged ones as "먼저 볼 것", the rest by `arrange.category_of`. The benefits home shows the
same cards in short when there are any.

`/settings` also gets `profile_filled` and `profile_total` (over `_profile_groups`) for its 내 정보
card.

Never put document or model text into a page unescaped. Answers are shown as escaped text with
line breaks.

### 9.2 `auth.py`

```python
def has_password(conn) -> bool                         # some active member has one
def check_password(conn, password: str, member_id: int = OWNER_ID) -> bool
def set_password(conn, password: str, member_id: int = OWNER_ID) -> None   # ValueError when too short
def too_short_for_public(conn, request=None, member_id: int = OWNER_ID) -> bool
def make_session_value(member_id: int = OWNER_ID, epoch: int = 0, *, now=None) -> str
def verify_session_value(value: str, *, now=None) -> tuple[int, int] | None   # (member_id, epoch)
def session_member(request, conn) -> dict | None       # the member row, or None
def set_session_cookie(response, request, member: dict) -> None
def is_logged_in(request, conn) -> bool
```

`conn` is a family connection (`connect_family`): passwords live per member in `me.db`
`members` (4.5).

- Password: `hashlib.scrypt` (n=2**14, r=8, p=1, 16-byte salt), stored in `members.password_hash`
  as `scrypt$<salt b64>$<hash b64>`. Minimum length 10 when `settings().public_url` is set and
  `settings().behind_access` is 0, else 4 (the server listens on `127.0.0.1` only, or Cloudflare
  Access is the first gate). A password shorter than 10 also sets the member's
  `password_short`; a longer one clears it. A new password moves the member's `session_epoch` on.
- Short password reached from outside: when the member's `password_short` is set, `POST /login` answers 403
  with the login page and a message (come in through Access, or run `set-password` with 10 or
  more characters). Nothing is checked and no failure is counted. When it applies:
  - `behind_access` = 0: the app has a `public_url`, or the request carries `CF-Connecting-IP`.
  - `behind_access` = 1: the request carries `CF-Connecting-IP` but no `Cf-Access-Jwt-Assertion`
    (a tunnel route that skips Access). Requests made on this PC and requests that passed
    Access may use the short password. The tunnel ingress must set
    `originRequest.access.required`, so that cloudflared checks the token before it forwards.
- Session: cookie `life_session` = `<member id>.<epoch>.<expiry unix>.<hmac-sha256 b64url>`
  (the HMAC over the first three parts), key from `secrets_dir()/session.key` (32 random bytes,
  created on first use). 60 days. `HttpOnly`, `SameSite=Lax`, `Secure` when the request came
  over HTTPS (`X-Forwarded-Proto`) or `settings().public_url` starts with `https`.
  `session_member` accepts a cookie only when its member is active, has a password and its
  epoch is the member's `session_epoch`, so a new password or removing the member ends that
  member's sessions and nobody else's. A cookie of the one-member days (`<expiry>.<sig>`) reads
  as member 1 with epoch 0; the v6 migration leaves member 1's epoch at 0, so the owner's phone
  stays logged in across it.
- Login attempts: at most 5 failures per client address (`CF-Connecting-IP`, else the peer
  address) per 15 minutes, in memory; then 429.
- Compare with `hmac.compare_digest`.
- The `next` value of the login form is used only when it is a local path (starts with one
  `/`, no backslash, no scheme or host).
- `set-password` (9.5) and `POST /api/family/me/password` end that member's other sessions
  through the epoch; `rotate_session_key` (delete `session.key`) is still there to end everyone's.
  Logging out only removes the cookie on that device.

### 9.3 `push.py`

```python
def ensure_vapid_keys() -> tuple[Path, str]      # private key PEM path, public key (base64url, uncompressed point)
def send_push(me_conn, payload: dict) -> dict    # {'sent': n, 'removed': n, 'failed': n}
def send_briefing_push(me_conn, briefing: dict) -> dict
```

- Keys live in `secrets_dir()`. VAPID `sub` = `settings().public_url` when set, else `https://localhost`.
- `send_briefing_push` payload: `{"title": "오늘 브리핑", "body": "확인할 혜택 N건\n<lines>", "url":
  "/briefing", "tag": "briefing"}` with N = `notify_count`; used by the daily run only when the
  morning push (8.18) has already gone. `briefing_lines(briefing, limit=PUSH_LINES)` gives the
  lines: the entries that counted toward `notify_count` (grade 1 or none) in the `urgent`, `new`
  and `changed` sections, as "D-2 · <headline>" (the D-day against the briefing's `day`), "새로 ·
  …" and "바뀜 · …", each `clip`ped to `PUSH_LINE_CHARS` (40). The payload is encrypted end to end
  (RFC 8291, aes128gcm), so the push service sees only its size; what shows is on the owner's
  own lock screen.
- `tag` makes a new push replace the last one of its kind (`renotify` so it still alerts).
  `sw.js` shows `icon` `/static/icons/icon-192.png` and `badge` `/static/icons/badge-96.png`
  (white on transparent: Android draws the small status-bar icon from the badge's alpha, so a
  coloured badge turned into the browser's default), `lang: "ko"`, and falls back to the raw text
  when a payload is not JSON.
- A 404 or 410 from the push service deletes the subscription. Other failures call
  `mark_subscription_result(ok=False)`.

### 9.4 Front end

- Server-rendered pages plus small vanilla JS. Mobile first, content column at most 720px.
  System fonts (Apple SD Gothic Neo first). Light and dark: the phone's `prefers-color-scheme`
  unless 설정 → 화면 테마 forces one (`<html data-theme="light|dark">`, 9.1).
- Component kit (2026-12-08): `static/life-ui.css` (every token and component) and
  `static/life-ui.js` (`window.LifeUI`, the moving parts). Every page loads them before its own
  files (`base.html`: `life-ui.css` then `style.css`; `life-ui.js` then `app.js`, both `defer`),
  and `compose` inlines the same two files into every app frame (8.17), so life and the apps the
  model builds share one look and only the colour differs. `style.css` keeps only life's page
  layouts (shell, tab bar, chat dock, app bar, home grid, sheet of 정부 혜택, the gallery).
  - Tokens are written once as light/dark pairs, `color-mix(in srgb, DARK var(--dk), LIGHT)`.
    `--dk` is `0%` on `:root` and `[data-theme="light"]`, `100%` on `[data-theme="dark"]` and,
    under `prefers-color-scheme: dark`, on `:root:not([data-theme="light"])`. The tokens are
    declared on `:root, [data-theme]`, so any element with `data-theme` shows the other theme
    inside it. Colours: `--bg --surface --surface-2 --text --muted --border --border-strong --sep
    --accent --accent-strong --on-accent --accent-soft --focus --danger --on-danger`, the pairs
    `--ok-bg/--ok-fg`, `--warn-*`, `--danger-*`, `--blue-*`, `--purple-*`, `--gray-*` (and
    `--ok`, `--warn` for older screens), glass (`--card-bg --card-border --card-shadow --glass-bg
    --glass-border --glass-shadow --sheet-bg --panel-bg --input-bg --fab-bg --fab-fg --scrim
    --toast-bg --toast-fg --toast-action --knob`), `--edge-top --edge-bottom --wall --blur
    --radius (22px) --radius-sm (14px) --font`.
  - App colours: `.accent-<name>` sets `--app-l`/`--app-d` (the pairs of `spec.COLORS`) and
    `[class*="accent-"]` mixes them into `--app`; `.tinted` makes `--app` the accent.
  - Classes: text (`.eyebrow .title-xl .title .muted .hint .note .meta-text .big-num .count .kv`),
    `.card` (`.card-head .card-title .card-why .card-link`), `.glass .glass-btn .glass-pill
    .logo-dot`, badges (`.badge` + `-ok -warn -danger -blue -purple -gray -accent`), `.pills >
    .pill`, `.chips > .chip` (`.is-on` / `aria-pressed`), `.pick`, `.tags > .tag`, `.notice`
    (`-ok`, `-danger`), `.banner .error-box .error-text .error .status .empty .empty-icon
    .waiting .spinner .skeleton (.skeleton-title .skeleton-line)`, buttons (`.btn` + `-primary
    -quiet -danger -glass -sm -block`, `.is-busy`, `.icon-btn` (`.quiet`), `.fab`, `.actions`),
    fields (`.field .label .unit`; text-like inputs, `select`, `textarea`; check box and radio
    drawn by life; `input[type=checkbox].switch` or `[role=switch]`; `input[type=range]` with
    `--fill`; `.segmented`; `.check .checks`; `.lu-stepper`; `.lu-search`), rows (`.list >
    .list-row`, `.rows > .drow` with `.dchip` (`.due-soon .due-late .is-done`) and
    `.drow-text/-main/-sub/-end`, `.set-row` (`-icon -text -main -sub`), `.due*`, `.plain .todo`,
    `.timeline`), `details.accordion`, `.fold`, `.menu > .menu-sheet > .menu-item`, `.subtabs >
    .subtab`, numbers (`.stat-tiles > .stat`, `.widgets > .widget`, `progress`, `.progress-line`,
    `.ring`, `.lu-bars`), the calendar (`.lu-cal-*`, `.lu-cells`, `.lu-years`), time columns
    (`.lu-time*`), options (`.lu-option*`), layers (`.lu-backdrop .lu-sheet .lu-dialog .lu-toasts
    .lu-toast`). `[hidden]` always hides (`display: none !important`), since `.btn` and others set
    `display`.
  - `LifeUI`: `sheet({title, body, actions: [{label, kind, value, onClick(api) → false keeps it
    open}], initialFocus, onClose})` → `{el, body, foot, close(value), closed: Promise}`;
    `confirm(message, {title, ok, cancel (false for none), danger})` → Promise of a boolean
    (`apps.js` and `Life.confirm` use it instead of `window.confirm`); `alert`; `toast(message,
    {action, onAction, duration})` → `{close}` (at most 3; `Life.toast` calls it; the stack sits
    `--toast-bottom` above the safe area: the tab bar's height plus 30px, 84px in chat and app
    mode); `pickDate({value, min, max, title, marks, clearable})` (a month grid with 오늘 marked,
    Sunday red, Saturday blue, the title opening years then months; 지우기 and 오늘),
    `pickMonth`, `pickTime({value, step})` (two tap-and-scroll columns, minutes by the input's
    step or 5), `pickOption({options: [{value, label, disabled, group}], value, multiple,
    search})` (a search box past 8 options); each resolves the value, `""` for 지우기, or `null`
    when closed. `monthView(target, {month, marks, selected, min, max, onSelect, onMonth})` →
    `{el, month(), setMonth, setMarks, select}`; `barChart(target, [{label, value, color}],
    {max, format, height, label})`; `ring(pct, {text, label})`; `dday(date)` → `{days, label,
    className}`; `formatDate(date, {short})`, `formatMonth`, `formatTime`, `daysUntil`, `today()`
    (`life.today` in a frame), `icon(name)`, `enhance(root)`.
  - Layers share one stack: a backdrop that closes on tap, focus moved in and back, Tab kept
    inside, Escape closes, the page locked (`html.lu-locked`). Outside a frame each layer pushes
    a history entry, so the phone's back button closes it; closing in the page steps that entry
    back first and resolves after the `popstate` (or 600 ms), so a change handler that navigates
    never races the history step.
  - Native fields: `enhance` turns `input[type=date|month|time]` and `select` into a `.lu-pick`
    button after the field, which becomes `.lu-native` (kept in the form, hidden, `tabindex=-1`,
    `aria-hidden`). The button shows the value in Korean ("2026년 12월 24일 (목)", "2027년 5월",
    "오전 11:00", the option text) or the placeholder, takes its name from the field's labels,
    and opens the picker (title = the label's text; 지우기 unless `required`); a chosen value is
    set with the prototype's setter and fires `input` and `change` when it changed. The field's
    `value` (and a select's `selectedIndex`) setters are wrapped and `showPicker` replaced, and
    `change`, `input`, form `reset` and a MutationObserver (disabled, options) keep the button in
    step, so code that reads or sets `.value` works as before (`fields.js`). A click on an outside
    label opens the picker. `input[type=range]` gets `--fill`; `input[type=number][data-stepper]`
    gets − and + (`stepDown`/`stepUp`). `data-native` on a field or around it keeps the browser's
    control. It runs on load and, through a MutationObserver on `body`, on anything added later
    (a sheet's form, a screen's re-render).
- Theme (2026-12-08): frost glass, an imitation of Apple's Liquid Glass.
  A fixed colour field (`body::before` with `--wall`: peach, periwinkle and mint radial
  gradients on `#eef0f6`; dark: plum, navy and teal on `#0e1016`) sits behind everything, since
  iOS ignores `background-attachment: fixed`. Content sits in frosted cards (`--card-bg`, a
  translucent white gradient, `backdrop-filter: var(--blur)`, an inset highlight and a soft
  shadow); what floats (tab bar, round buttons, the chat header and dock, the app sheet) is
  brighter glass (`--glass-bg`; in dark a smoked tint so light text stays readable over anything).
  Accent `#2f52c8` (dark `#9db2ff`), radius 22px. `backdrop-filter` makes a containing block, so
  nothing `position: fixed` goes inside a card, sheet, tab bar, dock or header.
- The phone's bars meet the page: the wall's first two layers are bands of `--edge-top` (light
  `#f4eeec`, dark `#17141f`, fading out over 150px) and `--edge-bottom` (`#e9f1ee` / `#0e1719`,
  over 130px); the `theme-color` meta (the status bar in the installed app) is `--edge-top`, two
  metas with media queries under 시스템, one when a theme is forced; `html` is painted half
  `--edge-top`, half `--edge-bottom` (and `--edge-bottom` past it), and `body` is transparent, so
  what shows past the page (overscroll, behind the gesture bar) is the colour of that edge.
- Floating tab bar (`base.html`, every page except login, app mode and the chat): a glass pill
  with 홈 (`/apps`), 브리핑 (`/briefing`) and 설정 (also active on 내 정보, `/profile`), and beside
  it a round chat button (`.tab-chat`, `aria-label="채팅"`, to `/chat`). Apps (the owner's and
  정부 혜택) open full screen in app mode, without the tab bar.
- Home (`/apps`, `home.html`): the day as an eyebrow and "할 일 N개, 확인할 혜택 N개" (or "오늘은
  챙길 게 없어요") as the title; the 내 정보 notice while the profile is empty; the pending banner;
  `#today` 다가오는 일 (the first 3 rows, "브리핑 열기", "N건 더"); two widgets (정부 혜택: the count
  of benefits to check and "질문 N개 기다림"; and a ring of the first app with a progress, or 새 앱
  만들기); the app grid (`nav.app-grid aria-label="앱"`: 정부 혜택 first with a red badge of open
  questions, then each active app as a glass icon tinted with its accent colour, 지난 앱 to
  `#past` when there are past ones, and 새 앱 만들기, the chat with "앱 만들어줘: " in the input);
  then `#past` 지난 프로젝트 (the archived apps: "<date> 마무리 · <summary title>" or 보관함).
- 비서 (8.20): the chat puts each message (`nudge_bubble` in `chat.html`, `#nudge-<id>`) before the
  first turn sent after it (`_chat_nudges`; from the first turn shown, or the last 14 days) and marks
  them seen. Items: title, body, why, then 해 줘 (`data-say-now`: sends that text as a chat message)
  or 열기 (the url), 좋아요, 관심 없어요; 덜 자주 and 비서 설정 under them; an intro has the three level
  buttons (`chat.js`). The home and the briefing show an unseen message as a notice card linking to
  it (`_hub` `nudge`). 설정 has 비서 (`#assistant`): level (segmented) and kinds (chips), saved on change
  (`settings.js`).
- 다가오는 일 rows (`_macros.coming_row`, `li.drow.coming-row[data-coming][data-date]`): the link,
  then a ✓ `button.icon-btn.coming-ok[data-coming-seen]`; `app.js` posts `/api/coming/seen`, folds
  the row away (Web Animations, 240 ms) and shows a 되돌리기 toast that puts it back.
- The home's grid (`nav.app-grid[data-app-grid]`, icons `[data-app-key]`, then 지난 앱 and 새 앱
  만들기 without a key) and `static/home.js`: a 450 ms hold enters `.is-editing` (icons wiggle with
  `@keyframes grid-jiggle` on `transform`, the fixed `.grid-edit-bar` shows 완료); a drag moves the
  icon on `translate` and reorders the DOM over the icon under the finger, the others sliding from
  their old place (FLIP on `translate`); drop and 완료/tap outside/Esc save `/api/prefs/app-order`.
  While editing a tap does not open an app, touchmove is cancelled (no scroll) and arrows move the
  focused icon.
- Motion (2026-12-10): `style.css` turns on cross-document view transitions (`@view-transition`),
  names `#main` `page`, `.tabbar` and `.appbar` so only the page moves; `static/motion.js` (in
  `<head>`, not deferred, so its `pagereveal` listener is there before the first paint) stores
  `<html data-nav="tab|deep" data-tab-index>` of the page being left (`pageswap`/`pagehide`,
  sessionStorage) and adds a type on `pagereveal`: `tab-next`/`tab-prev` between the tab bar's pages
  (홈 0, 브리핑 1, 설정 2), `push` into a page without the tab bar, `back` out of one or on a history
  traverse. `life-ui.css` "motion": presses scale to 0.96, `[role=tabpanel]`, `.tab-panel`,
  `[data-panel]` and opened accordions fade up (`lu-panel-in`); all off under reduced motion.
- Rows with a date (`.drow`): a D-day chip (`.dchip`; "N일 지남" red when
  late, "D-n" orange within 3 days), then the title and "<icon> <source> · <date>". A briefing
  entry in short (`_macros.entry_row`) links to its item with the headline, the title and due
  under it, and a 새로/바뀜/verdict badge at the end.
- Master briefing (`/briefing`): the day ("12월 8일 화요일 · 모든 앱에서 모았어요"), "브리핑" and a
  round 내 정보 button; pills 할 일 N, 확인할 혜택 N, 질문 N (when open); a notice to fill 내 정보
  while the profile is empty; the pending banner; `#today` 다가오는 일 (all rows, or "가까운 날짜에
  할 일이 없어요."); `#benefits` the 정부 혜택 card in its accent colour (the summary line, open
  questions, up to 3 entry rows, "쓰고 있는 혜택 중 살펴볼 것 N건", "정부 혜택 열기 · N건 더"; without
  a briefing a line pointing to 설정 → 실행); `#apps` 내 앱, a card per active app in a grid
  (`.app-cards`: name linking to it, a `<progress>` bar with 완료 N/M, "다음: … · 이번 주 N건 · 지난
  7일 완료 N건 · 지난 일 N건", or "기록 N건", and "관련 혜택 N건" linking to `/apps/{id}/benefits`).
  The CSP allows no inline styles, so bars are `<progress>` elements and the ring is an SVG
  `stroke-dasharray`.
- 정부 혜택 app pages: the head ("🏛️ 정부 혜택" as a `<p>` so the page keeps its own `h1`), the
  number tiles, and the sheet with `nav.subtabs` (sticky, a segmented control, the current one
  raised and `aria-current="page"`).
- Chat (`/chat`): no tab bar. A floating header (`.chat-top`): a glass pill "오늘 · 할 일 N · 혜택
  N" (`counts` of `_hub`) linking to `/briefing`, then round 홈 and 설정 buttons. Then a fixed
  greeting with examples when there are no turns, then the last 20 turns
  oldest first (the message, then the reply; while queued or running a waiting line, polled
  every 2 seconds; when done the page reloads at `#chat-end`). Under a finished reply: the
  `open` link as a button; the ask's answer when `ask_id` is set (or a waiting line, polled
  through `GET /api/ask/{id}`); then, when not applied, one card with checked boxes for the
  values ("<label>: <new> (지금: <current>)" and the quoted words), the answers, the records
  ("<app>[ · <collection>]에 기록: <label> <text>, …"; a change "<app>[ · <collection>] 기록
  고치기 <title>: <label> <before> → <after>, …"; a removal "<app>[ · <collection>] 기록 지우기
  <title> (<label> <text>, …)" in the danger colour), and an 적용 button that posts the checked
  ones to `/apply`. A value from a finish (`source: 'finish'`) starts with a 마무리 badge, and the
  card adds that ticking it makes the benefits resting on it judged again. A `finish` puts its summary at the top of the card (icon on the accent
  colour, title, 마무리 badge, the app's name, the summary, the facts, the highlights) with a
  checked "이 정리를 남기고 앱을 보관하기" (`data-kind="finish"`); a card with only that says
  이대로 마무리하기, and after it is applied the page goes to the app. `finish_error` is an error
  bubble. The waiting line shows the turn's `progress` when set (the build calls take minutes).
- The waiting bubble (2026-12-09; `#turn-<id>`, `data-turn-wait`): its line (`data-turn-progress`;
  "앞 답이 끝나면 이어서 답할게요." for a queued turn that waits for an earlier one), for an app build
  a progress bar (`.build-bar`, `role="progressbar"`, its fill set from `data-percent` by script
  since the CSP allows no inline style; a sheen runs over it unless reduced motion; width eases
  over each 2 s poll), the steps "1. 설계 2. 화면 짜기" (done ones in the accent, the current one
  bold) and the elapsed time, and a quiet 멈추기 button (`data-turn-stop`). During a build 멈추기
  asks first ("앱 만들기를 멈출까요?", 멈추기 / 계속 만들기, danger). Polling updates the line and the
  bar from `GET /api/chat/{id}` (`stage`). A stopped turn shows "멈췄어요." and, on the last turn,
  다시 보내기 (`data-resend`: the message goes to the input and is sent again).
- Sending while an answer is on its way (a `data-turn-wait` on the page) opens a sheet "아직 앞
  답을 만드는 중이에요" with **답 받고 보내기** (primary: after the answer, seeing it) and **지금
  보내기** (`now: true`: answered at once, without it); closing the sheet sends nothing.
- A build card has 만들기 취소 (고치기 취소 for a change; `data-discard`, quiet, danger text) next to
  다시 말하기: it asks ("<name> 만들기를 취소할까요?", "미리보기도 지워져요. …", 만들기 취소 / 그대로 두기)
  and posts `/api/chat/{turn}/discard`; the turn then shows "<icon> <name> 만들기를 취소했어요.".
- A push about a turn opens `/chat#turn-<id>`, and the page scrolls to that turn instead of the
  end. `sw.js` does not show a push whose `quiet_on` path is the path of a focused, visible window
  (the chat open in front already shows the preview).
  An applied turn says what was saved ("미리 채운 기록 N건", "기록 고침 N건", "기록 지움 N건" too)
  and links the app it made or finished. The input is a floating glass dock (`.composer`): the
  textarea and a round send button (an arrow icon, `aria-label="보내기"`; a spinner while
  sending). `#chat-end` has a scroll margin so the last turn stops above the dock.
- Files in the chat (2026-12-08): a paperclip button (`data-attach-button`, "사진이나 파일
  붙이기") left of the textarea opens a hidden `<input type="file" multiple accept="image/*,
  .pdf,.hwp,.hwpx,.docx,.txt,.csv,.md,…">` (on a phone: camera or album). Picked files show as
  chips above the input (`.attach-list`: icon, name, size, ✕ to drop; at most 4). On send, each
  photo except GIF is drawn again with `createImageBitmap` (EXIF orientation) on a white canvas at
  most `PHOTO_SIDE` 1600 px on its longest side and sent as JPEG 0.85 (smaller, and the phone's
  location data is gone); when the browser cannot draw it the original goes. With files the
  message goes as `FormData` (`message`, `files`) to `/api/chat/files` (`Life.api` passes a
  `FormData` body as it is); without, as before. The sent turn shows its files above the
  message bubble (`.bubble-files`: a photo as a rounded thumbnail linking to the full one, a
  document as a 📄 chip, a deleted one struck through); a turn with files and no words has no
  message bubble. No `blob:` previews: the CSP allows only `'self'`.
- A proposal read from a photo (`from_photo`) starts with a 사진에서 읽음 badge (warn), and the
  card opens with a notice to check numbers and dates before applying.
- `Life.busy(button, work, busyLabel)` keeps the button's own child nodes and puts them back
  afterwards, so an icon button keeps its SVG (the label, when given, replaces them meanwhile).
- A build makes its card a build card (`data-build`): the app's icon on its accent colour, name,
  새 앱/고치기, description; the preview, an iframe of `/chat/{turn}/frame` with the sandbox
  attribute, `data-collections` (the spec's collection keys) and the starter records in a
  `<script type="application/json" id="seed-{turn}">`; "미리보기예요. 눌러 보고 넣어 봐도 저장되지
  않아요."; without a screen a notice with `screen_error` instead; 기록하는 것 (a fold of the
  `summary` lines); "빠지는 칸: …" for `dropped`; a checked "흔히 챙기는 항목 N건을 미리 채워 두기" when
  there are starter records; buttons 이대로 만들기 (or 이대로 고치기) and 다시 말하기 (fills the input
  with "<app name> 이렇게 바꿔줘: ").
- `build_questions` on the last turn draw a question card: each question as a `fieldset`
  (`multi` checkboxes or `single` radios styled as pills (`.pick`), or a short text input), then
  "더 바라는 것 (없으면 비워 두기)" and 이걸로 만들기, which posts one message to `/api/chat`: the
  request, then `- <question> <answers joined by ", ">` per answered question, then
  `- 더 바라는 것: …` when filled.
- `static/appframe.js` answers the frames' `window.life` calls (8.17). `attach(frame, backend,
  onError)` listens for messages whose `source` is that frame's window, answers `hello` with
  `hello`, answers `list add update remove get set` from the backend, shows `toast` with `Life.toast`, passes `error` to `onError`,
  and toasts a refusal's message as well as returning it. Two backends: `serverBackend(appId)`
  (the JSON API of 9.1; `update` merges) and `memoryBackend(turnId, seed, collections)` (the
  starter records in memory, ids from 1; values checked by `POST /api/chat/{turn}/check`; an
  unknown collection refused). On an app page it attaches the app frame with the server backend
  and shows the error banner; on the chat page every preview frame with a memory backend, errors
  under the preview.
- App pages are in app mode (`app_mode`): no tab bar; a top bar (`_appbar.html`, a blurred strip)
  in the app's accent colour with a round back button to `/apps` ("홈으로"), the icon and name,
  and a menu: 앱 화면으로 / 기본
  화면 (기록 목록), 관련 혜택 (with the count; `/apps/{id}/benefits`), and for an active app 채팅으로
  고치기 (opens the chat with "<name> 앱 고쳐줘: "), 바로 전으로 되돌리기 when there is a
  `prev_spec`, 날짜 알림 끄기 / 켜기 (`data-app-remind`), 마무리하기 (정리하고 보관) (opens the chat
  with "<name> 마무리해줘"), 보관하기.
- Related benefits (`app_benefits.html`): the app as a link above "관련 혜택", the words searched
  with, then a card per benefit (title linking to `/items/{id}`, 해당/불확실 badge, 쓰는 중/했어요
  when set, the headline or the summary), or "아직 없어요" with a hint (tell the chat your
  situation first, or check the profile) and 프로필 보기.
- An archived app's basic screen: the summary card when it was finished (title, "<date>에
  마무리했어요.", summary, facts, highlights), the notice with 되살리기, and a closed fold
  완전히 지우기 (`.danger-zone`): the count of records that go with it, a name input; its
  `.btn-danger` button stays disabled until the input is the app's name. `static/apps.js` posts
  it to `/delete` and goes to `/apps`.
- With a screen (`app_screen.html`): the frame fills the rest of the window (`/apps/{id}/frame`,
  sandbox attribute), and a hidden banner for frame errors: "화면에서 오류가 났어요: <message>" with
  기본 화면으로 보기 and 채팅으로 고치기 (the chat input filled with "화면 오류 \"…\" 고쳐줘").
- The basic screen (`app.html`, in the app's accent colour): "기본 화면이에요 · 기록 N건 · 앱 화면으로";
  without a screen a notice with "앱 화면 만들기" (the chat with "<name> 앱 화면 만들어줘"); the profile
  link suggestions ("올해 <where> <field> 합계 N원 → 프로필 '<label>'(지금: …)에 넣기"); then one
  section per collection from `basic_sections`: a single collection is its form with 저장; a
  multi collection has a 새 기록 fold with a form (date defaults to today, required marked) and
  its rows with 고치기 (`?view=basic&edit=<id>`) and 지우기 (after a `confirm`); at the bottom
  기록하는 것 (the `describe` lines). `static/apps.js` posts the forms (a single form through
  `/single/{collection}`, emptied fields as null) and returns to `?view=basic`.
- Settings: also the hidden kinds with 다시 보기, and the archived apps with 되살리기.
- 정부 혜택 home (`/benefits`, the benefits briefing): a summary line "기한 가까움 N · 새로 N · 바뀜 N" (parts that are zero left out), then
  the `groups` of `_briefing_view`: a tier is an `h2` with its count and hint, each category an
  `h3 class="cat-head"` with its count, then its first 5 cards (`h4` titles); the rest of a
  category sit in a closed `<details class="fold" data-more>` "<category> N건 더 보기", because
  the 정부24 catalog can put hundreds of services in one place on the first day. A folded tier
  (`reference`) is closed as a whole (`<details>` "참고 N건") with its categories inside. Under
  the groups: how many handled entries were hidden, and how many were left out with a link to
  `/filtered#left-out`. An entry card
  shows the headline, why, due date, the chips (`chips_of(tags)`), badges (`새로` / `바뀜` from
  `fresh` / `changed`, `불확실`, `미확정` when not confirmed, `원문 확인 필요` when unverified,
  `전년도 자료` when `basis_note` is set, `재판정 대기` when `stale`), for a `repeat` or
  `ongoing` use a line "쓸 때: <how>" and a badge (`쓸 때마다 받는 혜택` / `계속 받는 혜택` /
  `해마다 하는 일` for `yearly`), and three buttons whose first one is `arrange.use_action(tags)`
  (its label; `data-set-state` its state; `data-again-days` 330 when `again`; `data-done-note`
  its note, which the card shows after the click); then 관심 없음, 나중에. A short
  "내 혜택" card above the sections lists the items in use (flagged ones first) and links to
  `/wallet`. When `life.pipeline.match.pending_count(...)` is above zero the page
  shows a banner "아직 판정하지 않은 항목이 N건 있어요. 평일 새벽 매일 실행 때 판정해요." The
  questions page shows the same banner, because answering a question is what usually makes
  verdicts stale. Until 2026-12-09 the banner had a "지금 판정" button (`/api/run` with steps
  `["point", "match", "brief"]`); it was removed because a judging run holds the one model call
  slot (`llm.lock`, 6.2) for up to 40 calls, about 40 minutes, and the chat waited behind it.
  `/api/run` stays for scripts, but no page calls it.
- Item page: summary, conditions, benefit, actions with documents, changes, the amendments
  (`body.amendments`, newest first, under "함께 볼 변경·보충": date, document title, change
  summary, a `미확정` badge when not confirmed, and what the amendment itself says: its
  effective dates, changes and actions with their due dates; the heading does not say "later"
  because an amendment can come from another part of the base's own document), evidence quotes
  with a verified mark (folded into a `<details>` when there are more than four; open when any
  quote was not found in the source, with a line saying how many), source links, status, last
  verified date, version history with change summaries, the
  current verdict, the user's own state for the item, and a box to ask about this item. An
  ended item says so, with the date and the reason.
- Profile: a line pointing to the chat ("말로 채우려면 채팅에 상황을 적어 주세요"), the
  pending banner, then a form generated from `fields.GROUPS` and `fields.INPUT_FIELDS` by type. Money
  inputs accept digits and commas. `children_birth_years` has a "자녀 없음" checkbox that
  sends `[]`. Every field can be left empty (unknown). Saving sends only changed keys.
- Item page: the verdict card shows the grade with its chips and the kind, and for a kind in
  `HIDEABLE_KINDS` a button "이런 종류(<label>)는 참고로만" (or "다시 보기" when hidden) that
  posts `/api/kinds/{kind}`. It also shows the use pattern, "쓸 때: <how>" and the period. The state
  panel offers the `use_action` button, plus "계속 쓰는 혜택이에요" (`using`)
  when the pattern is `once` or unknown and the kind is not `duty` or `other`, 관심 없음, 나중에.
  In state `done` it says the action's note (or "끝났다고 표시했어요." when the action is `using`).
  In state `using` it shows the end date with a date input and 기간 저장, and 끝났어요 (`done`).
- 걸러낸 것 (`/filtered`): one closed `<details class="group">` per category ("농림축산어업 27"),
  rows with the title, why and when it was judged, "오래된 N건은 줄였어요" when cut; then
  "브리핑에서 뺀 것" (`id="left-out"`), one closed group per reason, rows with the title, headline
  and "신청기한: <due_text>".
- Wallet (`/wallet`, the 정부 혜택 app's 내 혜택 tab): the groups described in 9.1 (an `h2` each), the cards with "쓸 때: <how>", the end
  date and its D-day or the stated period, badges (`기간 끝남`, `곧 끝나요`, `이제 해당 안 됨`,
  `끝난 제도`) and 끝났어요 (`done`).
- Questions: one card per open question with an input matching the field type, or free text.
- Ask: a text box, a list of past asks, polling `GET /api/ask/{id}` every 2 seconds while one
  is queued or running. Citations are listed under the answer; unverified ones are marked.
- Settings: first 내 정보 (what the profile is for, and 프로필 "N개 중 M개 채움" or "아직 비어
  있어요" linking to `/profile`), then 첫 화면 (`#home`, a segmented 홈 / 브리핑; a change posts
  `/api/prefs/home` and toasts; the morning push opens the briefing either way), then 화면 테마
  (`#theme`, a segmented 시스템 / 밝게 / 어둡게; a change applies at once in `settings.js`
  (`data-theme` on `<html>`, the `color-scheme` meta, the `theme-color` metas) and posts
  `/api/prefs/theme`), then push subscribe / unsubscribe / test ("아침에 한 번 … 무엇이 있는지
  알려드려요. 월요일에는 앱별 진행 상황"), 최근 실행 (`#runs`: "평일 새벽 3시에 새 자료를 모아
  읽고, 5시에 혜택을 판정해요(PC가 꺼져 있었으면 켤 때). 판정은 이때만 해서 낮에는 채팅이 기다리지
  않아요. 아침 알림은 8시에 가요." and the recent runs; the "지금 실행" button with step checkboxes was
  removed on 2026-12-08 since the scheduled run covers it, and the banner's 지금 판정 on
  2026-12-09), 모델 사용량 (`#usage`, admin only, 2026-12-09: `_model_usage_view()` over
  `usage.summary()`, a row per provider in the log, "Codex · 그 밖의 전부" / "Claude · 앱 만들기"
  (or "전부" / "쓰지 않음" by `llm_provider` and `claude_tasks`), lines "오늘 N회 · X 토큰" for
  오늘, 최근 7일, 이번 달 (Claude adds "· $Y.YY"; tokens through the `ktokens` filter: 4,500 /
  12.3만 / 1.2억), and a hint of who pays (Codex: the ChatGPT subscription's weekly limit,
  shared with TradingAgents; Claude: the API credits, $200 a month) and the models used),
  지운 앱 (`#deleted`, when there are any: per app "<date>에 지움 ·
  기록 N건", and for its maker "보관함으로 되살리기" and a 완전히 지우기 danger zone that wants the
  app's name typed; others see that only the maker can), 계정, and last "life 정보" with a link to
  the UI 모음 (`/settings/ui`). When
  the notification permission is already granted, every page view
  quietly renews the push subscription (subscriptions expire), unless the user turned
  notifications off on that device (`localStorage` key `life.push.off`).
- Family (2026-12-08):
  - Settings 내 정보 line: "N개 중 M개 채움 · 내 정보 P% · 혜택을 찾고 있어요" or "… · 30%부터 혜택을
    찾아요 (N개 더)". 가족 card (`#family`, `data-family-panel`) under it: what is per person and
    what is shared, then a row per member (name, (나), 관리자 badge, "프로필 P% · 혜택 찾는 중" or
    "아직 혜택을 찾지 않아요"; for the admin a 빼기 button on others, `Life.confirm` with `ok:
    "빼기", danger`). For the admin, 새 가족 초대 (a name, 링크 만들기): the link in a read-only input
    with 복사 (`navigator.clipboard`, falling back to selecting it) and the note that it works
    `invite_days` days, once, is not shown again, and needs the person's email in Cloudflare Access
    to open from outside; then the open invites with 취소. 계정 card (`#account`,
    `data-account-panel`): "<name>(으)로 로그인했어요.", 내 이름 with 이름 바꾸기, a closed 비밀번호
    바꾸기 (`current`, `password`, `password2`; the hint names `scripts\life.ps1 set-password
    --member <id>` for a forgotten one), and 로그아웃. `settings.js` posts them to the family API
    (9.1) and reloads or toasts.
  - Login (`login.html`): "누구예요?" as `.segmented` radios named `member` with two or more
    members, else a hidden input. Join (`join.html`): the 가족 초대 card (이름, 비밀번호, 한 번 더,
    the 30% note) or "이 초대 링크는 쓸 수 없어요." with "초대한 사람에게 새 링크를 받아 주세요.".
  - Profile: the welcome notice (`?welcome=1`), and a 채운 정도 card (`data-share`): a `<progress>`
    of the personal fields, "내 정보 P%" and `share_text`; `profile.js` updates it from `PUT
    /api/profile`'s `share`. Household fields carry a 우리 집 badge (`household_badge`: "가족이
    함께 쓰는 칸이에요").
  - `_macros.profile_gate(profile_empty, share)` on the home, briefing, 정부 혜택 and questions
    pages: "먼저 내 정보를 채워 주세요." when empty, else "내 정보를 30% 넘게 채우면 혜택을 찾기
    시작해요. 지금 P%예요. N개만 더 채우면 돼요.", with 내 정보 채우기. `pending_banner(count,
    member)` reads "… 평일 새벽 매일 실행 때 판정해요." for every member (no button).
  - Others' marks: an entry card shows a badge per other member's mark ("아내 신청함", "아내 쓰는
    중"), an entry row the first one; the item page a line "가족: … 가구 단위 혜택이면 한 사람만
    신청하면 돼요.".
  - Apps: the app menu has, for the maker, 가족과 같이 쓰기 / 나만 쓰기로 바꾸기 (`data-app-share`,
    `apps.js` asks with `Life.confirm` then posts `/api/apps/{id}/share`), and for everyone a
    `.menu-note` "가족과 같이 쓰는 앱[ · <maker>이(가) 만들었어요]" or "나만 보는 앱". Only the maker
    sees the delete zone of an archived app. The basic screen of a shared app has a 적은 사람
    cell per record. The chat's build card for a new app, with two or more members, has the
    checkbox "가족과 같이 쓰기 (끄면 나만 봐요. 나중에 앱 메뉴에서 바꿀 수 있어요)" (`data-kind="shared"`,
    ticked as the model guessed), sent as `shared` to `/apply`.
- UI 모음 (`/settings/ui`, `ui.html`, `gallery.js`): every part of the kit with sample content,
  grouped (앱 색, 글자, 버튼, 뱃지·알약·칩·태그, 카드와 알림, 목록, 숫자, 입력, 탭, 달력, 시트·확인·
  토스트·고르기, 비었을 때·불러올 때·접기). A segmented 지금 테마 / 밝게 / 어둡게 at the top
  previews a theme on this page only (sets `data-theme` on `<html>`, saves nothing).
- PWA: `manifest.webmanifest` (name `life`, `display: standalone`, `start_url: /`, icons:
  `icon-192/512.png` (`purpose: any`), `maskable-192/512.png` (full bleed, the mark at 82%) and
  `favicon.svg` (`sizes: any`), `shortcuts` to `/chat` "채팅", `/wallet` "내 혜택" and `/briefing`
  "브리핑", shown when the app icon is long-pressed). The icons come from
  `scripts/make_icons.py` (standard library only: a supersampled signed-distance renderer; a white
  four-point sparkle and a small one on a periwinkle-to-cobalt gradient with peach and mint glows
  and a top sheen), which also writes `apple-touch-icon.png` (180), `favicon-32.png`,
  `favicon.ico` (16/32/48) and `badge-96.png` (the sparkle in white on transparent, for the
  notification's small icon); all are committed under `static/icons/`. `base.html` links
  `/favicon.ico`, `favicon.svg` and the apple-touch icon. `sw.js` served from `/sw.js` with `Service-Worker-Allowed: /` and
  `Cache-Control: no-cache`. The service worker handles `push` (show the notification from
  the payload) and `notificationclick` (focus an open window or open the URL). The manifest
  link uses `crossorigin="use-credentials"`.

### 9.5 `web/cli.py`

`register(subparsers)` adds `serve [--host 127.0.0.1] [--port N]` (uvicorn, default port from
settings), `set-password [--member N]` (default member 1; asks twice with `getpass`, "<name>의 새
비밀번호 (…)"; exits 1 for no active member of that id; ends only that member's sessions through
the epoch, 9.2; this is how a forgotten password is reset), `push-test` (a test push to every
member's devices).

## 10. `life.cli`

`main(argv=None) -> int` with `argparse` subcommands. `cli.py` itself owns `init` (create
folders and databases, print the paths) and `status` (counts of sources, documents by status,
items by status, pending sections, open questions, last runs). It then imports
`life.collect.cli`, `life.pipeline.cli` and `life.web.cli` and calls `register(subparsers)` on
each, skipping any that fails to import. Each registered command sets `func` with
`set_defaults(func=...)`; `func(args) -> int`.

## 11. Scripts and deploy (prepare only, never run)

The home and the venv default to `%USERPROFILE%\.life` and `%USERPROFILE%\.life\venv`, not to
AppData. Windows gives a packaged app its own copy of AppData: commands started from the Claude
desktop app wrote `%LOCALAPPDATA%\Life` into `AppData\Local\Packages\Claude_...\LocalCache`, which
Task Scheduler and the owner's own shell cannot see (found 2026-12-08 when the server task failed).

- `scripts\start-server.ps1 [-Port N] [-Wait]`: starts `life serve` hidden, logging to
  `logs\server.log` (the previous run's log is kept as `server.log.old`). It does nothing when
  something already listens on the port. `-Wait` keeps the script alive as long as the server
  runs, so that Task Scheduler can see the server and restart it.
- `scripts\run-daily.ps1`: runs `life run-daily` with the arguments it is given, appending to
  `logs\daily.log` (the start line repeats the arguments).
- `scripts\register-tasks.ps1`: registers for the current user "Life Server" (at logon,
  `start-server.ps1 -Wait`, restarted up to 3 times) and two dawn runs (2026-12-09):
  "Life Collect" at 03:00 (`run-daily.ps1 --steps collect,parse,extract --wait 60`) and "Life
  Judge" at 05:00 (`--steps point,match,brief,push --wait 120`); weekdays Monday to Friday via a
  weekly trigger, or every day with `-EveryDay`; `-CollectTime` / `-JudgeTime HH:MM` for other
  times; at the next start when the PC was off; at most 4 hours each, waiting included. At dawn
  so their model calls do not hold up the chat by day (one call at a time, `llm.lock`); the
  judging run's push step leaves the benefits to the server's 08:00 morning push (8.18). Split
  runs each have the per-run call cap, so a day may use up to 80 calls (extraction no longer
  shares one run with judging, `EXTRACT_SHARE`). An older combined "Life Daily" task is removed.
  Without `-Apply` it only prints what it would do. `-ServerOnly` registers "Life Server" alone,
  for an owner who starts the daily run by hand. `-DailyOnly` registers the two dawn runs alone
  and leaves a running "Life Server" untouched (the two cannot be combined).
- `deploy\tunnel-ingress.example.yml` and `deploy\README.md` (Korean): how to add a
  `life.<domain>` hostname with Cloudflare Access (`originRequest.access.required: true`,
  `teamName`, `audTag`) to an existing tunnel config, route DNS, restart the tunnel task, and
  set `public_url` in `life.toml`.

## 12. Ownership

| Package | Owns |
|---|---|
| Designer | `docs/*`, `db/schema_*.sql`, `profile/fields.py`, `llm/schemas/*`, `llm/prompts/*`, `src/life/__init__.py`, `src/life/config.py`, `src/life/llm/__init__.py`, `tests/conftest.py`, `requirements*.txt`, `pyproject.toml`, `.gitignore`, `scripts/setup.ps1`, `scripts/life.ps1`, `scripts/test.ps1` |
| A1 storage | `README.md`, `src/life/__main__.py`, `src/life/cli.py`, `db/conn.py`, `db/policy_repo.py`, `db/me_repo.py`, `tests/test_config.py`, `tests/test_cli.py`, `tests/test_db_*.py` |
| A2 logic | `profile/eval.py`, `llm/provider.py`, `llm/codex_cli.py`, `llm/fake.py`, `tests/test_eval.py`, `tests/test_llm_*.py` |
| B collect | `src/life/collect/*`, `tests/collect/*`, `tests/fixtures/collect/*` |
| C pipeline | `src/life/pipeline/*`, `tests/pipeline/*` |
| D web | `src/life/web/*`, `tests/web/*`, `scripts/start-server.ps1`, `scripts/run-daily.ps1`, `scripts/register-tasks.ps1`, `deploy/*` |

The virtual environment already exists (`%USERPROFILE%\.life\venv`). Run tests with
`scripts\test.ps1 <path>`; do not create another environment.

`tests/conftest.py` provides these fixtures for everyone:

- An autouse guard that makes any non-loopback socket connection fail. HTTP in tests goes
  through `httpx.MockTransport`.
- `life_home`: a temp `LIFE_HOME` (also sets `LIFE_LLM_PROVIDER=fake` and
  `LIFE_DISABLE_WORKER=1`, and removes other `LIFE_*` variables), initialized.
- `policy_conn`, `me_conn`: open connections inside `life_home`, closed afterwards.
- `fake_provider`: a fresh `FakeProvider()`.

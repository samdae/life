# 10. Core: config, databases, family, profile data, login, push

Code: `life/core/` (not `llm/`: chapter 11; not `web/`: chapter 12), `life/cli.py` · Tests: `tests/core/`

The bottom layer. It knows nothing above it and is used by everything: where things are, the
databases, who the members are, what a profile is, who is logged in, how a push is sent, and the
contracts through which the layers above meet without importing each other (section 10).

```
config.py     paths under LIFE_HOME, settings, the clock
db/           conn.py (connections, schemas, migrations), kv.py, util.py, schema_*.sql
family.py     members, invites, the marks members see of each other
profile/      fields.py (the dictionary), eval.py (conditions), repo.py (storage), text.py, view.py,
              ui/fields.tsx (one field's input), ui/gate.tsx (the 내 정보 notice)
auth.py       passwords and sessions
push.py       web push: devices, keys, sending
evidence.py   is this quote in that text
http.py       a polite HTTP client
doctext.py    HTML, PDF, HWPX, HWP to text
context.py, registry.py, actions.py, report.py, events.py     the contracts
backup.py     life backup / life restore: the whole home in one zip (section 12)
```

## 1. Settings and paths (`config.py`)

```python
TZ = ZoneInfo("Asia/Seoul")
def home() -> Path            # $LIFE_HOME, else ~/.life (%USERPROFILE%\.life; never AppData, see section 13)
def data_dir() -> Path        # home()/data          (all dir helpers create the directory)
def raw_dir() -> Path         # data_dir()/raw
def text_dir() -> Path        # data_dir()/text
def work_dir() -> Path        # home()/work
def logs_dir() -> Path        # home()/logs
def secrets_dir() -> Path     # home()/secrets
def policy_db_path() -> Path  # data_dir()/policy.db
def me_db_path() -> Path      # data_dir()/me.db
def members_dir() -> Path     # data_dir()/members
def member_db_path(member_id: int) -> Path   # members_dir()/<id>.db
def data_path(rel: str) -> Path   # data_dir()/rel; resolves raw_path and text_path values
def now_iso() -> str          # '2026-12-03T01:02:03Z'
def today_local() -> date
def setup_logging(name: str = "life") -> None   # stderr + rotating file logs_dir()/life.log, idempotent

@dataclass(frozen=True)
class Settings:
    port: int = 8054
    public_url: str | None = None          # e.g. 'https://life.example.com'
    behind_access: int = 0                 # 1 = the tunnel passes only Cloudflare Access requests (section 5)
    llm_provider: str = "codex"            # 'fake' in tests; otherwise only the default while there is no
                                           # models.json (chapter 11 section 7): the provider that takes every call
    claude_tasks: str = ""                 # tasks Claude takes first while it is on, e.g. "build,build_screen"
                                           # (chapter 11); a TOML list works too
    codex_exe: str | None = None
    agy_exe: str | None = None             # Antigravity CLI (Gemini); otherwise PATH, then LOCALAPPDATA/agy/bin
    claude_api_key: str | None = None      # else secrets_dir()/anthropic.key, else the SDK's own lookup
                                           # (the models of each grade: models.json, chapter 11 section 7)
    max_llm_calls_per_run: int = 40
    max_llm_tokens_per_day: int = 400000   # input + output of all model runs in a local day; 0 = no cap
    codex_lean: int = 1                    # 1 = Codex without its agent instructions and tools (chapter 11)
    section_chars: int = 24000
    judge_batch: int = 12                  # items per judge call at most
    judge_batch_chars: int = 30000         # source text and item JSON per judge call at most
    triage_batch: int = 40                 # catalog items per triage call
    judge_source_chars: int = 4000         # source text per item in a judge call
    extract_min_score: int = 2             # news posts with fewer owner words wait (chapter 32)
    data_go_kr_key: str | None = None      # 공공데이터포털 key; otherwise secrets_dir()/data_go_kr.key
    max_open_questions: int = 7            # questions waiting for an answer at one time
    catalog_question_min: int = 10         # a value this many catalog services wait on is asked first
    ask_items: int = 8                     # items given to an ask call besides the focus item
    ask_source_chars: int = 3000           # source text per item in an ask call
    classify_batch: int = 25               # items per classify call (chapter 32)
    chat_context_turns: int = 6            # earlier chat turns given to a chat call (chapter 41)
    wallet_notice_days: int = 7            # a benefit in use that ends within this many days is announced
    remind_hour: int = 8                   # the morning push goes out once a day from this hour until 22:00 (chapter 40)
    weekly_weekday: int = 0                # the day of the weekly look at the projects, 0 = Monday (chapter 40)
    fetch_delay_sec: float = 2.0
    urgent_days: int = 14
    gant_url: str = "http://127.0.0.1:8035"   # GANT v4's viewer on this PC, for 주식칼럼 (chapter 35)
    last30days_script: str | None = None   # else ~/.codex/skills/last30days/scripts/last30days.py (chapter 35)
    stock_trend_seconds: int = 240         # how long the last30days run of one trend may take
    app_runtime: str = "auto"               # where app code runs: auto | container | process (chapter 22)
    app_memory: str = "1g"                 # an app container's caps (docker --memory, --cpus)
    app_cpus: str = "1"
    app_builder: str = "auto"               # who makes apps: auto (Claude Code when it can) | claude | classic (chapter 42)
    app_builder_model: str = "opus"         # Claude Code's model for it

def settings() -> Settings
```

**The home can move.** Everything life keeps is under `home()` (the databases, `life.toml`,
`models.json`, `secrets/`, the apps' folders, the collected files, the uploads), and nothing stored
names the folder it is in: files are kept relative to `data_dir()` (`raw_path`, `text_path`, an
attachment's `file`), the code finds the rest from `home()`. A copied home works in another folder or
on another machine (`tests/core/test_portable.py`; moving a home: `docs/HOMESERVER.md`).

`settings()` merges, lowest to highest priority: defaults, `home()/life.toml` (flat keys with
the same names, read with `tomllib`), environment variables `LIFE_<UPPERCASE_NAME>`.
It re-reads on every call (cheap), so tests can change the environment freely.

## 2. The databases (`db/`)

| file | what | who |
|---|---|---|
| `data/policy.db` (`schema_policy.sql`) | what the world says: sources, documents, sections, items and their versions, evidence, the 정부24 catalog | 정부 혜택 (chapters 30 to 32) |
| `data/me.db` (`schema_me.sql`) | what the family shares: members, invites, household, apps and their records, chat turns, push devices, runs, stock trends, job runs, the family's kv | everyone |
| `data/members/<id>.db` (`schema_member.sql`) | what is one member's: profile, questions, points, matches, triage, item states, briefings, asks, suggestions, their kv | that member |

A domain's tables are described in its own chapter; this chapter has the files, how they are
opened and changed, and the tables core itself reads (members, invites, household, profile, kv,
push devices).

### 2.1 `conn.py`

```python
OWNER_ID = 1                      # the first member, the admin (DESIGN 4 "가족")

class LifeConnection(sqlite3.Connection):
    member_id: int | None         # set by connect_member; None on a family or policy connection

def connect_policy() -> sqlite3.Connection
def connect_family() -> LifeConnection
    # me.db alone: the family's tables. member_id None: list_apps etc. see every app.
def connect_member(member_id: int) -> LifeConnection
    # config.member_db_path(member_id) (created with schema_member.sql and migrated like the
    # others under the name "member") as main, with me.db ATTACHed as `family`.
    # SQLite looks an unqualified table name up in main, then in the attached database, so the
    # personal tables (PERSONAL_TABLES: profile, questions, points, matches, triage, item_states,
    # briefings, asks; and kv, nudges) are the member's and every other table is the family's,
    # with no change to the queries. me.db is opened (and migrated) through connect_family first.
def connect_me() -> LifeConnection    # connect_member(OWNER_ID); what a single-person caller means
def init_all() -> None                # also creates the members folder and the owner's member file
```

The two files never hold a table of the same name, except `kv`: the family one keeps family
state, the member one (which wins on a member connection) keeps that member's settings. A
transaction that writes both files is atomic per file only; no code depends on more.

Each connect: `row_factory = sqlite3.Row`, `PRAGMA foreign_keys=ON`, `journal_mode=WAL`,
`busy_timeout=5000`, `check_same_thread=False`. On connect, if `PRAGMA user_version` is 0,
run the matching `schema_*.sql` with `executescript` and set `user_version` to 1. Then every
step in `MIGRATIONS[name]` (`{"policy": {2: ...}, "me": {2: ..., 12: ...}, "member": {2: ...}}`)
above the current version runs in order and sets `user_version` to its key. A new database goes
through the same steps. **Add a migration, never edit a schema file or an old step**; back the
databases up before a deploy that brings one.

Version 2:

- policy: `catalog_entries` (one row per listed 정부24 service: `source_id, ext_id` unique,
  `title, agency, agency_type, agency_code, user_kinds, views, fields_json, conds_json,
  content_hash, first_seen_at, last_seen_at, changed_at, gone_at, item_id, item_hash`) and
  `seen_lines(hash PRIMARY KEY, section_id)`.
- me: `matches.stage` also allows `'triage'` (the table is rebuilt and its rows copied), and
  `triage(item_id, item_version unique, keep, why, deps_json, created_at)`.

Version 3 (me only, one transaction):

- `profile.source` also allows `'chat'` (values the owner confirmed from the chat) and `'app'`
  (a sum from an app's profile link, chapter 22). The table is rebuilt and its rows copied.
- `item_states.state` also allows `'using'` (a benefit the owner keeps using or receiving), and
  a new column `until_day` (YYYY-MM-DD): for `using` the last day it can be used (null =
  unknown), for `done` the day the item comes back (null = never). `snooze_until` stays for
  `later`. The table is rebuilt and its rows copied.
- `matches.tags_json` (nullable): the facts the grade is computed from and the use pattern,
  set by `apps/benefits/pipeline/classify.py` (chapter 32).
- `chat_turns(id, message, status 'queued'|'running'|'done'|'error', reply_json, applied_json,
  error, created_at, finished_at)`, index on `status`: one row per chat message (chapter 41).
- `apps(id, name, icon, spec_json, prev_spec_json, status 'active'|'archived', created_at,
  updated_at)` and `app_records(id, app_id → apps ON DELETE CASCADE, values_json, created_at,
  updated_at)`, index on `app_records(app_id)`: the owner's own apps (chapter 22).

Version 4 (me only, one transaction; columns added, nothing rebuilt):

- `apps.screen_html` and `apps.prev_screen_html` (nullable): the app's own screen and the one
  before it, for one undo (chapter 22).
- `app_records.collection TEXT NOT NULL DEFAULT 'main'`, index on `(app_id, collection)`: which
  record collection of the spec a record belongs to. Records made before collections existed are
  `'main'`, the one collection an old spec is upgraded to.
- `chat_turns.progress` (nullable): what a running turn is doing ("앱 화면을 짜는 중이에요."), shown
  in the waiting bubble.

Version 5 (me only, one transaction; columns added, nothing rebuilt). An app is a project that
ends (chapter 22):

- `apps.finished_at` (nullable): when the owner finished the project. A finished app is also
  `archived`; an app archived by hand has no `finished_at`.
- `apps.summary_json` (nullable): the summary written at the finish, `{title, summary,
  highlights[], facts[[label, text]], written_on}`. Read as `summary`.
- `apps.remind INTEGER NOT NULL DEFAULT 1`: whether the app's dates are in the morning push
  (chapter 40). Read as a bool.

Version 6 (me only): the family (DESIGN 4 "가족"). A Python step (`_me_6`), not a script, because
it writes a second file:

1. `data/members/1.db` is written under a temporary name with `schema_member.sql` and the rows of
   me.db's `profile` (except `fields.HOUSEHOLD_KEYS`), `questions`, `points`, `matches`, `triage`,
   `item_states`, `briefings`, `asks` and `kv` (except `password`, `password_short`), then renamed
   over any file a failed earlier attempt left.
2. In one transaction on me.db: `members`, `invites`, `household`, `item_marks` are created
   (section 3); member 1 is inserted (name '나', role 'admin', the password hash and short flag
   from kv); the household keys of `profile` go to `household` (updated_by 1); `apps.owner_id
   INTEGER NOT NULL DEFAULT 1`, `apps.shared INTEGER NOT NULL DEFAULT 0`, `app_records.member_id`
   (nullable, who wrote it; null before the family), `chat_turns.member_id INTEGER NOT NULL
   DEFAULT 1`, `push_subscriptions.member_id INTEGER NOT NULL DEFAULT 1` are added; the moved
   tables are dropped and the moved kv rows deleted; `user_version` becomes 6.

A new me.db goes through the same step (with nothing to move), so it always has member 1. The
member database has its own `user_version` (1 = `schema_member.sql`, the shapes of version 5).
Version 6 also sets `app_records.member_id = 1` where it is null: before the family only the
owner could write.

Version 7 (2026-12-08) adds `chat_turns.attachments_json` (nullable): the photos and documents
sent with the message (chapter 41 "Attachments").

Version 8 (2026-12-08) adds `apps.deleted_at TEXT` (nullable). A deleted app is an archived app
with `deleted_at` set; its records stay for chat lookups (chapter 41 "Lookup") until it is purged.
A column rather than a third status, so the `status` CHECK constraint is not rebuilt.

Version 9 (2026-12-09) adds `stock_trends(id, member_id, query, symbol, name, status
'queued'|'running'|'done'|'error', progress, sources_json, result_json, error, created_at,
finished_at)`, index on `(member_id, id)`: one row per ticker a member looked into in 주식칼럼
(chapter 35). In me.db, so the trend worker reads it from a family connection and a member
connection finds it by its unqualified name.

Version 10 (2026-12-09) adds three `chat_turns` columns for the chat's 멈추기, 지금 보내기 and build
progress bar (chapter 41 "Stop, send now, progress"): `stopped_at TEXT` (nullable; a stopped turn
is `'error'` with `stopped_at` set and `error` null, so the `status` CHECK is not rebuilt),
`skip_wait INTEGER NOT NULL DEFAULT 0` (1: answered without waiting for the member's earlier
unfinished turns) and `progress_at TEXT` (nullable; when `progress` last changed).

Version 11 (2026-12-10) adds `job_runs(id, app_id, job_key, member_id, manual, started_at,
finished_at, ok, error, log_tail, result_json)`, index on `(app_id, job_key, id)`: each run of an
app's job or action (chapter 22), and `chat_turns.plan_turn` (nullable): the turn whose 기획서 this
turn builds (chapter 42).

Version 12 (2026-12-10) adds `browse_tasks(id, member_id, goal, start_url, status
'queued'|'running'|'done'|'error'|'stopped', progress, steps_json, result_json, error, created_at,
finished_at)`, index on `(member_id, id)`: 브라우저 일, the tasks a member gave the assistant to do
in a browser (chapter 47).

The member database, version 2 (2026-12-10): `nudges(id, day, kind 'intro'|'bundle', intro,
created_at, pushed, seen_at, answered_at)`, `nudge_items` (the items of a message with the member's
reaction) and `member_interests` (the topics the member cares about, each with their own words):
먼저 말 거는 비서 (chapter 43).

### 2.2 Rows, `util.py`, `kv.py`

- Every repo function takes the connection first and returns plain `dict`s (or `None`).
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

```python
# util.py
def dumps(value) -> str                                  # JSON as it is stored
def row(row, *, json_cols=(), bool_cols=()) -> dict | None   # a row by the conventions above
def limit_sql(limit) -> tuple[str, list]                 # (" LIMIT ?", [n]) for a query's end, ("", []) for none
def ago(**delta) -> str                                  # now minus a timedelta, as now_iso() writes it
def member_of(conn) -> int | None                        # whose connection this is; None for the family's

# kv.py: small settings and marks, per member on a member connection (table kv)
def get(conn, k, default=None) -> str | None
def set(conn, k, v) -> None
def delete(conn, k) -> None
```

A domain names its kv keys as constants (`KV_HOME`, `KV_THEME`, `KV_DAY`) in the module that owns
them.

## 3. The family (`family.py`)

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

`item_marks` rows are written by `set_item_state` of `apps/benefits/repo/member.py` on a member
connection ('done' and 'using' kept, any other state or None deletes the row); there is no
separate setter. The pages that use the family (inviting, joining, 설정) are chapter 45.

## 4. The profile's data (`profile/`)

The profile is shared by every app and by the assistant, so its data is here; its page is
chapter 44.

`fields.py` is the dictionary: `Field(key, label, group, type, options, help, unit, derived)`,
`FIELDS`, `INPUT_FIELDS` (not derived), `FIELD_BY_KEY`, `GROUPS`, `HOUSEHOLD_KEYS` (one answer
for the whole family) and `PERSONAL_FIELDS` (the rest), `validate_value(key, value)`,
`derive(profile, as_of=)`, `unknown_keys(profile)`, `describe_for_llm()`,
`profile_for_llm(profile, as_of=)`, and `completeness(profile)` → `{filled, total, percent,
enough}` with `enough` from `BENEFIT_MIN_SHARE` = 0.3: under 30% of the personal part, benefits
are not searched for that member (DESIGN 4 "가족").

The group 관심사 (`focus`) has `focus_areas` (관심 분야, a multichoice of `FOCUS_AREAS`: 일자리·취업,
창업·사업, 주거·내 집 마련, 결혼·임신·출산, 육아·보육, 교육·자기계발, 건강·의료, 부모님·가족 돌봄, 노후·연금,
생활비 지원, 세금·절세, 금융·저축·대출, 문화·여가, 환경·에너지, 안전·법률, 농어촌·귀농, 없음) and `focus_note`
(그 밖의 관심사, text, for what the list does not have). The benefits app ties each area to its
categories (chapter 32, `classify.FOCUS_CATEGORIES`).

`repo.py`: table `profile(key, value_json, source, updated_at)` in the member's file, `household`
in the family's.

```python
def get_profile(conn) -> dict          # the member's own values and the household's
def profile_hash(conn) -> str          # sha256 of the values: what a verdict was judged against
def write_values(conn, values, source) -> None      # no commit; a household key goes to household only
def set_profile_values(conn, values, *, source="user") -> str
    # validated values (None deletes the key), committed; an open question asking for one of the
    # keys is closed as answered. Returns the new profile_hash.
```

`text.py`: `dictionary_text()` and `profile_lines(profile)` (the dictionary and a member's values
for a prompt), `display_value(field, value)` (a value as the member reads it: 예/아니오, "1,000원"),
`parse_json(raw)`, and `clean_values(data, profile, said, photos=False)`: the check on the values
a model proposes. A value is kept only when its field exists and is not derived, it fits the
field, it differs from what is stored, and its `quote` is in what the member wrote (or, with
`photos`, may be from a document they sent: `from_photo`). `NOTE_KEYS` are the free-text fields.

`view.py` (for the pages' data): `field_view(f, value)` (everything an input of `ui/fields.tsx`
needs), `profile_groups(profile)`, `share_of(me_conn)` and `share_text(share)` (the 30% line).
`ui/fields.tsx` draws one field: `FieldInput({f, raw, onChange, error, prefix, allowUnknown,
initial})` (text, money, numbers, dates, a choice, several, yes/no, lists of years; 모름 where
`allowUnknown`), with `rawOf(f)` (what is on screen at first), `readField(type, raw)` (the value as
the server takes it; empty is `null`, unknown) and `shownRaw`. `ui/gate.tsx` `ProfileGate({empty,
share})` is the "먼저 내 정보를 채워 주세요" notice. The profile page, the judging questions of 정부
혜택, the home and the briefing use them.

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

## 5. Login and sessions (`auth.py`)

```python
def has_password(conn) -> bool                         # some active member has one
def check_password(conn, password: str, member_id: int = OWNER_ID) -> bool
def validate_new_password(password: str) -> str | None # a Korean error message, or None
def set_password(conn, password: str, member_id: int = OWNER_ID) -> None   # ValueError when too short
def too_short_for_public(conn, request=None, member_id: int = OWNER_ID) -> bool
def make_session_value(member_id: int = OWNER_ID, epoch: int = 0, *, now=None) -> str
def verify_session_value(value: str, *, now=None) -> tuple[int, int] | None   # (member_id, epoch)
def session_member(request, conn) -> dict | None       # the member row, or None
def set_session_cookie(response, request, member: dict) -> None
def clear_session_cookie(response) -> None
def is_logged_in(request, conn) -> bool
def safe_next(target: str | None) -> str               # a local path, else "/"
def rotate_session_key() -> None                       # ends every session of every member
```

`conn` is a family connection (`connect_family`): passwords live per member in `me.db`
`members` (section 3). The login pages and the gate that uses these are chapter 12.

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
- `life set-password` and the action `family.password` end that member's other sessions
  through the epoch; `rotate_session_key` (delete `session.key`) is still there to end everyone's.
  Logging out only removes the cookie on that device.

## 6. Web push (`push.py`)

```python
PUSH_LINES = 4; PUSH_LINE_CHARS = 40
def clip(text, limit=PUSH_LINE_CHARS) -> str     # one line of a push
def dday_label(days: int) -> str                 # "오늘", "내일", "D-3"
def upsert_subscription(conn, *, endpoint, p256dh, auth, user_agent=None) -> int   # this member's device
def list_subscriptions(conn) -> list[dict]       # the member's devices; every device on a family connection
def delete_subscription(conn, endpoint) -> None
def mark_subscription_result(conn, endpoint, *, ok: bool) -> None
def ensure_vapid_keys() -> tuple[Path, str]      # private key PEM path, public key (base64url, uncompressed point)
def send_push(me_conn, payload: dict) -> dict    # {'sent': n, 'removed': n, 'failed': n}
KV_MORNING_DAY = "remind_sent_day"; QUIET_FROM_HOUR = 22
def morning_sent(me_conn, now) -> bool           # the morning push of now's day has gone (or had nothing to say)
def digest_pending(me_conn, now) -> bool         # it is still to come: it will carry this notice too
```

- Keys live in `secrets_dir()`. VAPID `sub` = `settings().public_url` when set, else `https://localhost`.
- A payload is `{title, body, url, tag}`. It is encrypted end to end (RFC 8291, aes128gcm), so the
  push service sees only its size; what shows is on the member's own lock screen.
- `tag` makes a new push replace the last one of its kind (`renotify` so it still alerts).
  `sw.js` shows `icon` `/static/icons/icon-192.png` and `badge` `/static/icons/badge-96.png`
  (white on transparent: Android draws the small status-bar icon from the badge's alpha, so a
  coloured badge turned into the browser's default), `lang: "ko"`, and falls back to the raw text
  when a payload is not JSON.
- A 404 or 410 from the push service deletes the subscription. Other failures call
  `mark_subscription_result(ok=False)`.
- Who pushes what: the morning and weekly pushes (chapter 40), suggestions (chapter 43), a
  finished chat turn (chapter 41), and 정부 혜택's own nightly run when the morning push has already
  gone (chapter 30). What a push says is its sender's: this module has no app's words, only the
  sizes they keep to (`PUSH_LINES`, `clip`, `dday_label`).
- The device's part (`push.on`, `push.off`, `push.test`) is in the web shell (chapter 12).

## 7. Quotes (`evidence.py`)

Nothing a model says about a document is believed without a quote found in that document.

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

## 8. A polite HTTP client (`http.py`)

```python
class FetchError(Exception): ...          # .status when the server answered
class PoliteClient:
    def __init__(self, *, delay_sec: float | None = None, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None)
    def get(self, url: str, *, referer: str | None = None, headers: dict | None = None,
            params: dict | None = None) -> httpx.Response
    def close(self) -> None
```

- At least `delay_sec` (default `settings().fetch_delay_sec`) between requests to the same host.
- Up to 3 attempts on timeouts and 5xx, waiting 2 s then 5 s. Raise `FetchError` after that
  and on 4xx. Follow redirects.
- User-Agent `Mozilla/5.0 (compatible; life-collector/0.1)`. No contact details, no cookies
  kept between runs. `headers` may carry a key: it never appears in an error message.
- `transport` exists so tests can use `httpx.MockTransport`.

## 9. Documents to text (`doctext.py`)

```python
def html_to_text(html: bytes | str, *, selectors: Sequence[str] = ()) -> str
def pdf_to_text(data: bytes) -> str       # pages separated by "\n\n[p.N]\n"
def hwpx_to_text(data: bytes) -> str
def hwp_to_text(data: bytes) -> str       # HWP 5 (OLE) files, read with olefile
class UnreadableDocument(Exception): ...  # the message is the Korean reason shown to the user
MIN_TEXT_CHARS = 200                      # less than this is not a document worth reading
```

- All `*_to_text` functions return NFC-normalized text
  (`unicodedata.normalize("NFC", ...)`) with `\r\n` turned into `\n`.
- `html_to_text`: drop script/style/nav/header/footer; use the first matching selector as
  the content root when given; collapse blank lines; keep table cells separated by ` | `.
- `hwp_to_text`: reads the `BodyText/Section<n>` streams (raw-deflate when the file header
  says compressed) and takes the paragraph text records (tag 67). A file that is not an HWP 5
  file, has a password, or is a distribution (read-only) document raises `UnreadableDocument`.

Used by 정부 혜택's parsing (chapter 31) and by the chat for the documents a member sends
(chapter 41).

## 10. The contracts

How the layers meet. The rules for using them are in chapter 00 (sections 2 to 6); here are the
names.

### `context.py`: who is asking

```python
@dataclass
class Ctx:
    me                      # the member's connection
    member_id: int
    is_admin: bool = False
    today: date             # config.today_local() unless given (tests, a push for another day)
    address: str | None     # where the request came from (auth.client_address); None outside a request
    policy                  # the policy database, opened on first use
    Ctx.of(request, me, policy=None)               # for a logged-in request, from the route's connections
    Ctx.for_member(member_id, is_admin=False)      # for a worker or a command: opens the connection
    close()                                        # closes what it opened itself; also `with ctx:`
```

Everything an action, a report or an app's answer needs to know about its caller. A function
that takes a `Ctx` never opens the member's connection itself. `address` is read from the request
by `Ctx.of`, never from what a caller sends: an action that counts wrong guesses (the password)
counts them against it as the login does.

### `registry.py`: what there is

```python
@dataclass
class Page: key, url, label, hint=""      # a screen of an app the chat can open
@dataclass
class App: key, name, icon, color, url, order=100, report=None, answer_context=None, subjects=None,
           frame=None, pages=[]
def register(app) -> App; apps() -> list[App]; get(key) -> App | None     # the built-in apps
def add_report_provider(fn); reports(ctx) -> list[Report]                 # chapter 40
def answer_contexts(ctx, question, subject=None) -> list[dict]            # [{app, focus, sources}]: 물어보기
def subjects(ctx, ids) -> dict            # {id: {title, url, app}}: what a question can be about
def frame(page, request, me) -> dict | None    # the first app that draws its frame around that page
def pages() -> list[Page]                 # every app's screens, in the apps' order
def add_app_links(fn); app_links(ctx, app_row) -> list[dict]              # lines another domain adds to a built app's menu
def add_settings_section(key, order, template, context=None, script=None); settings_sections()   # chapter 46
def add_worker(start, name=None); start_workers()                         # a domain's background thread
def on_startup(fn); run_startup()                                         # put right what a dead server left
```

A domain registers in its `routes.py`, at import (`life.boot.load()` imports them all). The
assistant reaches an app only through here.

- `reports` leaves out an app whose report fails (logged); so do `subjects` and `frame`.
  `answer_contexts` does not: a question answered without its sources would mislead, so the
  failure is the answer's.
- `subjects` asks each app once for the ids (each id once, `None` dropped); the first app that
  knows an id names it. `pages` leaves out a key an earlier app has (logged).
- `frame`: an app may show one of the assistant's pages under its own tabs. It returns the
  template that page extends (with a block `page`) and the values that template reads, or `None`
  for a page it does not host.

### `actions.py`: what can be done

```python
CONFIRM = ("none", "card", "type_name")
TYPES = ("int", "str", "bool", "date", "number", "list", "object")
class ActionError(Exception): status, message
@dataclass
class Param: type, description="", required=True, choices=(), where=False
def action(key, *, label, params=None, confirm="card", admin_only=False, secret=False, chat=True,
           describe=None, confirm_name=None, where=None, help="", outcome=None)   # decorator; fn(ctx, **args)
def get(key) -> Action | None; all_actions() -> list[Action]
def clean_args(act, args) -> dict        # by the declared types; an unknown name or a wrong value is 400
def run(ctx, key, args=None, *, typed=None, source="screen")
def describe(ctx, key, args=None) -> dict    # {key, label, args, confirm, text, type?, url?, screen_only?}
def catalog(ctx=None) -> list[dict]          # what the chat's model reads
def outcome(ctx, key, args, result) -> dict  # {text?, url?, once?}: what the action says once it is done
ADMIN_ONLY = "관리자만 할 수 있어요."
```

- `run` checks the arguments, `admin_only`, and for `confirm="type_name"` that `typed` is
  `confirm_name(ctx, args)`; then calls the function and publishes the event `action`.
- A `secret` action is never run with `source="chat"`: `describe` then returns
  `screen_only` with the link from `where`. Of an action that is not for the chat (`secret`, or
  `chat=False`) `describe` and `catalog` read only the arguments declared `Param(..., where=True)`,
  the ones that say which screen it is done on (the app of an account): they are checked like any
  argument (a required one missing is 400), `describe(ctx, args)` and `where(ctx, args)` get them
  alone, and everything else the caller sent is dropped unread. `describe` refuses an admin-only
  action for a member who is not an admin (403 `ADMIN_ONLY`), as `run` does.
- `outcome(ctx, key, args, result)` calls the action's `outcome(ctx, args, result)` and keeps of
  its answer the non-empty strings `text` (a line on what came of it), `url` (a page to open: a path
  of life, starting with one `/`) and `once` (words to show now and keep nowhere). `{}` when the
  action has none, the key is unknown, or the function fails (the thing is done; a broken line must
  not turn it into a failure). The chat puts `text` and `url` on the card's row and shows `once` in
  a sheet at that moment (chapter 41); a screen's route answers with the action's own result.
- The screen calls `POST /api/actions/{key}` (`Life.act`) or a route of its own that calls
  `actions.run`; the chat shows `describe` as a card and calls `run` when the member presses 적용
  (chapter 41). Keys in use are listed in each domain's chapter.

### `report.py`: what an app tells the assistant

`Report(app, tiles, coming, notices, count, note, facts, summary, empty, progress, next, digest,
weekly, ideas, context, questions, badge, badge_label, extra)` with `AppRef`, `Tile`, `Coming`,
`Notice` (`style`: `row`, `callout`, `note`, `banner`), `Progress`, `Digest`, `Idea`, `Question`;
`top_notices()`, `styled(style)`, `shows()`. What each field becomes on the screen and in a push:
chapter 40.

- `context`: a few lines for the chat on what the app holds for the member now. `questions`:
  `Question(id, text, field_key="", action="")`, what the app waits to hear; the chat answers one
  with `actions.run(ctx, action, {"question_id": id, "answer": {"value": words}})` (chapter 41).
- `shows()`: whether the home and the briefing have anything of it to draw. A report with only
  `context` or `questions` is for the chat alone.
- `Source(key, row, text, full="", doc_of=None)`: a text an app hands over for a question
  (`App.answer_context`). The model reads `text` as a file and `row` as its line of `items.json`;
  a quote stands only when it is in `full` (`text` when empty); `doc_of(quote)` gives the title
  and address of the document it is from.

### `events.py`: something happened

```python
def publish(kind, *, member_id=None, **data) -> Event
def on(kind, fn) -> stop; subscribe(fn, kind=None) -> stop
```

In this process only. Kinds: `action` (key), `profile.changed` (keys), `app.purged` (app_id, name:
an app was removed for good; its id is never given to another app). Add a kind to the list in the
module when a domain starts publishing one.

## 11. The command line (`life/cli.py`)

`main(argv=None) -> int` with `argparse` subcommands. `cli.py` itself owns `init` (create
folders and databases, print the paths) and `status` (counts of sources, documents by status,
items by status, pending sections, open questions, last runs), and registers `backup` and `restore`
(`life.core.backup.register`, section 12). It then imports
`life.apps.benefits.collect.cli`, `life.apps.benefits.pipeline.cli`, `life.assistant.chat.cli`
and `life.cli_web` and calls `register(subparsers)` on each, skipping any that fails to import.
Each registered command sets `func` with `set_defaults(func=...)`; `func(args) -> int`.
`cli.py` is assembly, like `boot.py`: it may import any layer. A command that reads the registry
calls `life.boot.load()` first.

## 12. Backup and restore (`backup.py`)

`life backup <file.zip>` and `life restore <file.zip> [--home PATH] [--force]`: the whole home in
one zip, to move it to another machine (`docs/HOMESERVER.md`) or to keep a copy.

```python
def make(target: Path, *, home: Path | None = None) -> dict      # the manifest
def restore(source: Path, *, home: Path | None = None, force: bool = False) -> dict
def known_versions() -> dict[str, int]    # the newest schema version this code makes: policy, me, member
class BackupError(Exception)              # its message is for the member
```

- **What goes in**: every file under the home but what a machine makes again or must not carry:
  the folders `venv`, `logs` (an app's `logs/` too), `work`, `backups`, `before-restore-*`, caches;
  files with `.bak` in the name, `-wal`/`-shm`/`-journal`, `.lock`. So a new kind of state under the
  home is in the next backup without a change here. The secrets go in too (the command says so).
- **The databases** are copied with SQLite's online backup (`sqlite3.Connection.backup`): one
  consistent moment of each file while the server keeps running. Each one's `user_version` is in
  the manifest.
- `manifest.json` in the zip: `format` (1), `created_at`, `code` (`git describe` of the code that
  made it, or null), `databases` (`{path: user_version}`), `files` (`[{path, size, sha256}]`).
- The zip is written beside its name as `.part` and renamed at the end. A target that exists is
  refused, and so is one inside the home where it would be backed up itself (the home's `backups/`
  is fine).
- **Restore** puts the backup into `--home` (else `config.home()`). It refuses a home that has
  `data/me.db` or `data/policy.db`, or any other thing the backup holds (an empty folder a fresh
  setup made is fine), unless `--force`; then what the backup replaces is moved aside into
  `<home>/before-restore-<UTC stamp>/` first. Everything is unpacked into a staging folder inside
  the home and checked before anything is moved into place: each file's SHA-256, each database's
  `integrity_check`, and that no database is newer than this code (`known_versions`: "코드를 먼저
  새로 받으세요"). A path in the zip that is absolute or climbs (`..`) is refused. Stop the server
  before a restore: Windows does not move files in use.

## 13. Scripts and deploy (prepare only, never run without the owner's word)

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
  judging run's push step leaves the benefits to the server's 08:00 morning push (chapter 40).
  Split runs each have the per-run call cap, so a day may use up to 80 calls. An older combined
  "Life Daily" task is removed. Without `-Apply` it only prints what it would do. `-ServerOnly`
  registers "Life Server" alone, for an owner who starts the daily run by hand. `-DailyOnly`
  registers the two dawn runs alone and leaves a running "Life Server" untouched (the two cannot
  be combined).
- `deploy\tunnel-ingress.example.yml` and `deploy\README.md` (Korean): how to add a
  `life.<domain>` hostname with Cloudflare Access (`originRequest.access.required: true`,
  `teamName`, `audTag`) to an existing tunnel config, route DNS, restart the tunnel task, and
  set `public_url` in `life.toml`.
- `scripts\setup.ps1`, `scripts\life.ps1`, `scripts\test.ps1`: make the venv, run `life`, run
  pytest. `scripts\partest.py`, `scripts\names.py`, `scripts\docnames.py`: chapter 00 section 9.
- **Linux** (2026-12-11, the home server: `docs/HOMESERVER.md`, in Korean, is the runbook).
  `Dockerfile.life` has three stages: `base` (Python 3.12 slim, `requirements.txt`, a `life` command
  that runs `python -m life`, user `life` uid 1000), `check` (the dev requirements, Chromium with its
  libraries, the tests; runs `partest.py -n 8`) and `life` (Node 22 with the Codex and Claude Code
  CLIs, the code, `life init` then `life serve --host 0.0.0.0 --port 8054`, a health check on
  `/healthz`). `HOME` is `/home/life`: one volume holds the life home (`~/.life`) and the CLIs' logins.
  `compose.yaml` runs `life` on 127.0.0.1:8054 with `${LIFE_DATA}` (default `/srv/life`) at
  `/home/life`, the docker socket (life alone has it: it starts the apps' containers) with
  `group_add: ${DOCKER_GID}`, and `LIFE_HOST_HOME` (where the home is on the host, for the apps'
  bind mounts); `cloudflared` is in the `tunnel` profile, reading `${TUNNEL_DIR}` with the ingress
  pointing at `http://life:8054`. The images life builds itself through the socket:
  `docker/app-base.Dockerfile` (the apps' code, chapter 22) and `docker/dev.Dockerfile` on it (Claude Code
  making apps, chapter 42 section 10). `scripts/linux_check.py [--server]`: builds the check image and
  runs every test in it; with `--server` also builds the server image, starts it and expects
  `/healthz` to answer and `codex --version`, `claude --version`, `docker --version` to work.
  What was Windows-only and now is not: a model CLI starts in a process group of its own on Linux
  (`codex_cli.SPAWN`: `start_new_session`; `CREATE_NO_WINDOW` on Windows) so `_kill_tree` ends the
  group (`os.killpg`; `taskkill /T` on Windows); `find_agy` also looks in `~/.local/bin/agy`; the
  messages that name `scripts\life.ps1 set-password` also name `life set-password`. Run checks
  (`benefits/repo/runs.py _pid_alive`) and the cross-process lock (`fcntl` beside `msvcrt`) already
  had their Linux branch. The dawn runs on Linux are two crontab lines (`docs/HOMESERVER.md`).

## 14. Tests

`tests/core/`: `test_config.py`, `test_db_member.py` (a member's file beside the family's),
`test_family.py`, `test_profile_eval.py`, `test_auth.py`, `test_push.py`, `test_evidence.py`,
`test_http.py`, `test_actions.py`, `test_report.py`, `test_events.py`, `test_live.py` (chapter 12),
`test_portable.py` (a home copied elsewhere works), `test_backup.py` (a backup back whole in another
home; refused over data without `--force`; a broken or newer backup writes nothing),
`llm/` (chapter 11). `tests/conftest.py` gives everyone: a guard that makes any non-loopback
socket connection fail (HTTP in tests goes through `httpx.MockTransport`); `life_home` (a temp
`LIFE_HOME`, `LIFE_LLM_PROVIDER=fake`, `LIFE_DISABLE_WORKER=1`, other `LIFE_*` variables
removed, initialized); `policy_conn`, `me_conn`; `fake_provider`; and every domain loaded once
per session (`life.boot.load()`), as in the server.

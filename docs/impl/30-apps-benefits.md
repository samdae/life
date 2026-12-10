# 30. App: 정부 혜택

Code: `life/apps/benefits/` (app, views, routes, actions, runner, report, repo, templates, static)

The app as a whole: what it is, its tables and the functions that read and write them, its pages and
API, its actions, what it registers. How the data gets in is in two more chapters:
[31, collecting](31-apps-benefits-collect.md) and [32, the pipeline](32-apps-benefits-pipeline.md).

## What it does

정부 혜택 finds what a member can get or must do: tax rules, deadlines, allowances, public services. It
is one built-in app (`APP`: key `benefits`, name 정부 혜택, icon 🏛️, color teal, url `/benefits`,
order 10) beside the apps a member makes in the chat.

1. **Collect** (no model): public sources are fetched every day and split into sections; the 정부24
   list of about 11,000 services is kept as catalog entries. Chapter 31.
2. **Items**: the model reads each new section and writes *items* (a rule, benefit, procedure,
   deadline or change) with quotes from the source; code makes items of the catalog services that may
   concern a household. All of this is public data in `policy.db`. Chapter 32.
3. **Verdicts**: for each member whose profile is filled to 30%, every current item gets a verdict
   (`해당`, `불확실`, `정보부족`, `비해당`) with what to do, and the judging asks the member the few
   things it cannot know. Chapter 32.
4. **The briefing**: the day's list of what applies, built by code, and the count that the morning
   push carries. Chapter 32.
5. **The pages** (this chapter): the briefing as tiers and categories, an item with its sources and
   the member's verdict, the benefits in use (내 혜택), the questions, what was filtered out.

A member's marks, answers and verdicts are in that member's own file; the items are shared by all.

## Modules

| module | job | public names |
|---|---|---|
| `app.py` | who the app is | `APP` |
| `routes.py` | the HTTP side: pages and API, and what the app registers | `router`; kept for `tests/web`: `_run_daily`, `_run_thread` |
| `views.py` | what the pages show, worked out from the tables | below ("Views") |
| `actions.py` | what a member does, once for the screen and the chat | `set_state`, `hide_kind`, `answer_question`, `dismiss_question`, `run_now`, `CLEAR` |
| `runner.py` | the daily run started by hand (one background thread) | `start`, `thread`, `run_daily`, `work` |
| `report.py` | what the app tells the assistant | `build` (returns `None`: not filled yet, see "Left for the shell") |
| `repo/policy.py` | `policy.db` under one name | every function of the three modules below, and `CURRENT_STATUSES` |
| `repo/documents.py` | sources, documents, sections, the lines already read | below |
| `repo/items.py` | items, versions, evidence, item sources, the search by name | below |
| `repo/catalog_entries.py` | the 정부24 services as listed | below |
| `repo/member.py` | a member's questions, POINT, verdicts, triage, marks, briefings | below |
| `repo/runs.py` | the runs of the daily job | below |
| `collect/` | chapter 31 | |
| `pipeline/` | chapter 32 | |

`routes.py` holds only HTTP: what a page shows is in `views.py`, what a member does in `actions.py`,
the background thread in `runner.py` (all three were in `routes.py` before the refactor's stage 1).
`repo/policy.py` was one file of 578 lines; it is now a list of names (`from ...documents import
...`, `__all__`): the functions live in `documents.py`, `items.py` and `catalog_entries.py`, and
every caller still writes `policy_repo.get_item(...)`
(`from life.apps.benefits.repo import policy as policy_repo`). A new function goes into one of the
three and is named in `policy.py`. `repo/member.py` (285 lines) and `views.py` (367) stay whole: one
job each.

## Tables

The schema files belong to the core (`life/core/db/`, chapter 10): `schema_policy.sql` and migration 2
in `conn.py` for `policy.db`, `schema_member.sql` for a member's file, `schema_me.sql` for the family's.
`item_id` in a member's file refers to `policy.db` `items.id`.

**`policy.db`: public data only, never anything personal.**

| table | a row is | notes |
|---|---|---|
| `sources` | a place documents come from | `key` unique (`nts.press`), `domain` (`tax`, `benefit`, `realestate`, `business`), `kind` (`page`, `file`, `board`), `url`, `config_json` (the adapter and its options), `enabled`, `last_checked_at`, `last_error` |
| `documents` | one fetched version of a document | unique `(url, content_hash)`; `parent_id` for an attachment; `format` (`html`, `pdf`, `hwpx`, `hwp`, `txt`); `raw_path`, `text_path` (relative to the data folder); `meta_json` (`tax_year`, `basis`, `as_of`, `proposal`, `skipped_attachments`, `post_id`, `department`; `catalog` and `service_id` on a catalog document); `status` (`fetched`, `parsed`, `extracted`, `skipped`, `error`) with `status_detail`; `superseded_by` when a newer version of the URL came |
| `sections` | a document cut into pieces the model reads | unique `(document_id, seq)`; `heading`, `text_path`, `text_chars`; `status` (`pending`, `extracted`, `skipped`, `error`) |
| `seen_lines` | a line the extraction has read | `hash` (sha256 of the normalized line), `section_id` |
| `items` | one rule, benefit, procedure, deadline or change | `key` unique (`tax.월세액-세액공제`); `domain`; `kind` (`rule`, `benefit`, `procedure`, `deadline`, `change`); `title`, `aliases_json`, `summary`; `status` (`시행중`, `시행예정`, `예고`, `종료`); `confirmed`; `effective_from`, `effective_to`, `tax_year`, `basis_note`, `as_of`; `body_json`; `current_version`; `first_seen_at`, `updated_at`, `last_verified_at`; `ended_at`, `ended_reason` |
| `item_versions` | the item as it was at one version | unique `(item_id, version)`; `snapshot_json`, `change_summary`, `document_id` |
| `item_sources` | a document (and section) an item came from | unique `(item_id, document_id, section_id)`; `stale` = older than the item's current basis |
| `item_evidence` | a quote behind a claim | `version`, `field` (`conditions[0]`, `benefit`, `actions[1]`, `amendments[2].changes[0]`), `claim`, `quote`, `document_id`, `section_id`, `verified` |
| `catalog_entries` | one service of a catalog source (정부24) | unique `(source_id, ext_id)`; `title`, `agency`, `agency_type`, `agency_code`, `user_kinds`, `views`, `fields_json`, `conds_json`, `content_hash`; `first_seen_at`, `last_seen_at`, `changed_at`, `gone_at`; `item_id`, `item_hash` (the hash the item was last made from) |

**A member's file (`members/<id>.db`).**

| table | a row is | notes |
|---|---|---|
| `questions` | something the judging asks the member | `field_key` (a profile field, or null for a question in words), `text`, `why`, `item_id`, `status` (`open`, `answered`, `dismissed`), `answer_json` |
| `points` | the POINT memo for one state of the profile | `profile_hash` unique, `content_md` |
| `matches` | the verdict on one version of an item | unique `(item_id, item_version)`; `verdict` (`해당`, `불확실`, `정보부족`, `비해당`); `stage` (`prefilter`, `triage`, `llm`); `headline`, `why`, `todo_json`, `missing_json`, `importance` (1 to 3), `unverified`; `deps_json` (the profile values it rested on); `tags_json` (chapter 32, "Tags and the grade"); `profile_hash` (for information) |
| `triage` | the fast first look at a catalog item | unique `(item_id, item_version)`; `keep`, `why`, `deps_json` |
| `item_states` | the member's mark on an item | `item_id` primary key; `state` (`done`, `ignored`, `later`, `using`); `snooze_until` (for `later`); `until_day` (the last day of use for `using`, the day a `done` item comes back) |
| `briefings` | the briefing of one day | unique `(day, kind)`; `kind` is `daily` (weekly lists are no longer made); `title`, `body_json` (chapter 32, "The briefing"), `entry_count`, `notify_count`, `pushed_at` |
| `kv` | | key `hidden_kinds`: a JSON list of the kinds folded under 참고 |

The same file holds `asks` (물어보기), which is the chat's (chapter 41).

**The family's file (`me.db`).** `runs`: one run of the daily job (`job` = `daily`; `status` `running`,
`ok`, `partial`, `error`; `started_at`, `finished_at`; `stats_json`, which starts as `{"pid": ...}`;
`error`). `item_marks` `(member_id, item_id, state)`: a member's `done` and `using` marks, so the
others see that a benefit is taken care of; `set_item_state` keeps it and `life.core.family` reads it.

## The repos

Conventions (the same in every repo of life): the connection comes first; rows come back as plain
`dict`s (or `None`); a column ending in `_json` is decoded and named without the suffix (`body_json`
→ `body`, `config_json` → `config`, `meta_json` → `meta`, `todo_json` → `todo`, `deps_json` → `deps`,
`tags_json` → `tags`, `fields_json` → `fields`, `conds_json` → `conds`, ...); integer flags come back
as `bool` (`enabled`, `confirmed`, `verified`, `stale`, `unverified`); JSON is written with
`ensure_ascii=False`; a function that writes commits before it returns.

### `repo/policy.py` (`documents.py`, `items.py`, `catalog_entries.py`)

```python
CURRENT_STATUSES = ("시행중", "시행예정", "예고")

# documents.py: sources
def upsert_source(conn, *, key: str, name: str, domain: str, kind: str, url: str,
                  config: dict | None = None, enabled: bool = True) -> int
def list_sources(conn, *, enabled_only: bool = True) -> list[dict]
def get_source(conn, source_id: int) -> dict | None
def mark_source_checked(conn, source_id: int, *, error: str | None = None) -> None
def disable_sources_except(conn, keys: Sequence[str]) -> int
    # disables every source whose key is not in `keys` (rows and documents stay);
    # returns how many were newly disabled

# documents.py: documents
def find_document(conn, url: str, content_hash: str) -> dict | None
def latest_document_for_url(conn, url: str) -> dict | None      # the row with superseded_by IS NULL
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

# documents.py: sections
def replace_sections(conn, document_id: int, sections: list[dict]) -> list[int]
    # each dict: seq, heading, text_path, text_chars. Deletes the document's sections first.
def get_section(conn, section_id: int) -> dict | None
def list_sections(conn, *, document_id: int | None = None, status: str | None = None,
                  limit: int | None = None) -> list[dict]       # ordered by document_id, seq
def set_section_status(conn, section_id: int, status: str, detail: str | None = None) -> None
def refresh_document_extraction_status(conn, document_id: int) -> None
    # sets the document to 'extracted' when none of its sections is 'pending'

# documents.py: lines already read
def seen_line_hashes(conn, hashes: Sequence[str]) -> set[str]   # the given hashes that are stored
def add_seen_lines(conn, section_id: int | None, hashes: Sequence[str]) -> None   # insert or ignore

# items.py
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
    # adds the item_sources row (ignored if present); updates last_verified_at unless stale
def end_item(conn, item_id: int, *, ended_at: str, reason: str) -> None   # status -> '종료'
def add_evidence(conn, item_id: int, version: int, rows: list[dict]) -> None
    # each dict: field, claim, quote, document_id, section_id, verified
def list_evidence(conn, item_id: int, *, version: int | None = None) -> list[dict]  # default: current version
def list_item_sources(conn, item_id: int) -> list[dict]
    # joined: document_id, section_id, stale, doc_title, doc_url, doc_publisher,
    # doc_published_at, doc_format, section_heading, section_text_path
def list_versions(conn, item_id: int) -> list[dict]                       # newest first

# catalog_entries.py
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
```

`unique_item_key`: the slug is the title with whitespace runs turned into `-`, every character other
than Hangul, ASCII letters, digits and `-` removed, lowercased, cut to 60 characters. The key is
`f"{domain}.{slug}"`; if it is taken, `-2`, `-3`, ... is appended.

`search_items` is plain Python over the candidate rows (the table is small):

- `norm(s)`: NFKC, lowercase, everything removed except Hangul, ASCII letters and digits.
- For each item, `name_score` is the best over its title and aliases of: `1.0` if
  `norm(query) == norm(name)`; `0.8` if one contains the other (both at least 2 characters);
  otherwise the Jaccard similarity of their character-bigram sets.
- `term_bonus` = 0.1 × (the share of the query's whitespace-separated terms, normalized and at least
  2 characters long, that occur in `norm(summary)`).
- `score = min(1.0, name_score + term_bonus)`. Rows with `score >= 0.15` are returned, best first.

### `repo/member.py`

It takes a member's connection (`connect_member(id)`: the member's file with the family's attached).

```python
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
    # stores the answer; when field_key is set it also writes the profile value with
    # source='question' (life.core.profile.repo.write_values); when field_key is None and
    # item_id is set it deletes the matches of that item, so it is judged again with the answer
def dismiss_question(conn, question_id: int) -> None
def delete_question(conn, question_id: int) -> None   # only an open one: nothing asks it any more

# points
def get_point(conn, profile_hash: str) -> str | None
def save_point(conn, profile_hash: str, content_md: str) -> None

# matches: one row per item version. `deps` holds the profile values the verdict rested on
# ({key: value, None = unknown}); chapter 32 says when a row is still valid.
def get_match(conn, item_id: int, item_version: int) -> dict | None
def save_match(conn, *, item_id: int, item_version: int, profile_hash: str, verdict: str,
               stage: str, why: str, deps: dict | None = None, headline: str | None = None,
               todo: list | None = None, missing: list | None = None, importance: int = 2,
               unverified: bool = False) -> int
    # upsert on (item_id, item_version); created_at is set to now on every write;
    # every write clears `tags` (a new verdict is classified again)
def set_match_tags(conn, match_id: int, tags: dict) -> None
def latest_match_for_item(conn, item_id: int) -> dict | None   # the row with the highest item_version
def list_matches(conn, *, verdicts: Sequence[str] | None = None,
                 since: str | None = None) -> list[dict]      # since compares created_at
def delete_matches_for_item(conn, item_id: int) -> int

# triage
def get_triage(conn, item_id: int, item_version: int) -> dict | None   # keep is a bool, deps decoded
def save_triage(conn, *, item_id: int, item_version: int, keep: bool, why: str, deps: dict) -> None

# item states
def set_item_state(conn, item_id: int, state: str | None, *, snooze_until: str | None = None,
                   until_day: str | None = None) -> None
    # None clears the mark. Also keeps the member's row in the family's item_marks:
    # written for 'done' and 'using', deleted for anything else
def get_item_states(conn) -> dict[int, dict]
def state_hides(state: dict | None, day: str) -> bool
    # whether the mark keeps the item out of the briefing on `day`: 'ignored' and 'using'
    # always; 'done' unless until_day <= day; 'later' while snooze_until > day

# briefings
def save_briefing(conn, *, day: str, kind: str, title: str, body: dict, entry_count: int,
                  notify_count: int) -> int        # upsert on (day, kind); keeps pushed_at
def get_briefing(conn, *, day: str | None = None, kind: str = "daily") -> dict | None  # the latest when day is None
def get_briefing_by_id(conn, briefing_id: int) -> dict | None
def previous_briefing(conn, *, before_day: str, kind: str = "daily") -> dict | None
def list_briefings(conn, *, limit: int = 30) -> list[dict]
def mark_briefing_pushed(conn, briefing_id: int) -> None
```

### `repo/runs.py`

It takes a family connection or a member's (the table is the family's).

```python
def start_run(conn, job: str) -> int             # stats start as {"pid": <this process id>}
def finish_run(conn, run_id: int, *, status: str, stats: dict | None = None,
               error: str | None = None) -> None
def list_runs(conn, *, limit: int = 20) -> list[dict]
def has_running_run(conn, job: str, *, max_age_hours: int = 6) -> bool
    # a 'running' row whose recorded process no longer exists is marked 'error'
    # ("실행이 중간에 끊겼습니다.") and does not count; a row without a pid counts until it is
    # max_age_hours old. The liveness check never signals the process (on Windows it uses
    # OpenProcess / GetExitCodeProcess, never os.kill).
```

## Views (`views.py`)

What a page shows, worked out when the page is opened. Nothing here writes.

```python
def sys_page(request, name: str, me, sys_tab: str | None, **context) -> Response
def latest_briefing(me) -> tuple[dict | None, str | None]      # (briefing, note)
def briefing_view(policy, me, briefing: dict) -> dict
def wallet_cards(policy, me) -> list[dict]
def wallet_groups(cards: list[dict]) -> list[dict]
def item_view(policy, me, item: dict) -> dict
def question_cards(policy, me) -> list[dict]
def filtered_view(policy, me) -> dict
def related_benefits(policy, me, spec: dict) -> list[dict]
def pending_count(policy_conn, me_conn) -> int
def make_grader(me)                                            # (grade_of(tags), chips_of(tags))
def others_marks(me_conn) -> dict[int, list[dict]]
def match_is_stale(me_conn, match: dict | None, item: dict) -> bool
def app_links(ctx, app_row: dict) -> list[dict]                # registered, below
def settings_runs(ctx, request) -> dict                        # registered, below
def settings_kinds(ctx, request) -> dict                       # registered, below
```

Constants: `RUN_STEPS`, `STEP_LABELS`, `DOMAIN_LABELS`, `RUN_STATUS_LABELS`, `JOB_LABELS`,
`STATE_VALUES` (`done`, `ignored`, `later`, `using`), `MAX_QUESTION_CHARS` (2000),
`DEFAULT_SNOOZE_DAYS` (7), `MAX_SNOOZE_DAYS` (365), `MAX_AGAIN_DAYS` (730), `AGAIN_DAYS` (330: 올해 함,
a yearly step comes back after this many days), `FILTERED_PER_CATEGORY` (80), `USE_LABELS`,
`USE_BADGES`, `MARK_LABELS` (`{done: "신청함", using: "쓰는 중"}`), `WALLET_FLAGGED` ("먼저 볼 것").
`match_mod` is the judging module (`pipeline.match`) under the name `tests/web` replaces.

- **`sys_page`** draws a page of the app under `sysapp.html`: app mode (`app_mode`, no tab bar), the
  app's head (a round back button to `/apps`, "홈으로", or to `/benefits`, "혜택 목록으로", from an
  item page through `sys_back`; "🏛️ 정부 혜택"), three number tiles (not on an item page):
  `sys_counts.benefits` 확인할 혜택 → `/benefits` (the latest briefing's `notify_count`),
  `sys_counts.using` 쓰고 있는 혜택 → `/wallet` (item states `using`), `sys_questions` 기다리는 질문 →
  `/questions` (open questions); then a glass sheet holding the tabs (`sys_tab`: `home` 혜택,
  `wallet` 내 혜택, `questions` 질문 with the open count, `ask` 물어보기, `filtered` 걸러낸 것) and the
  page (`{% block page %}`). It also passes `share` (`profile_view.share_of(me)`, the 30% rule).
- **`latest_briefing`**: today's daily briefing, else the latest with the note "오늘 혜택 브리핑은 아직
  없어서 <date> 것을 보여드려요.".
- **`briefing_view`** turns a daily briefing into what the pages draw. Entries the member has handled
  (`state_hides`: `done` until its `until_day`, `ignored`, `using`, snoozed) are counted in `hidden`;
  entries whose item now has an `arrange.left_out_reason` are counted in `left_out` (added to the
  body's own `left_out`); the rest get `grade` and `chips` again (`make_grader`: the hidden kinds and
  the profile of now), `category` from the item, `others` (the family's marks) and a tier from
  `arrange.tier_of(verdict, grade)`. It returns `{briefing, groups, hidden, left_out, summary,
  open_questions, generated_at}`. `groups` are the non-empty tiers in `arrange.TIERS` order, each
  `{id, title, hint, folded, count, categories: [{name, entries}]}`; inside a tier the entries are
  sorted by `brief.entry_order` and the categories by the `entry_order` of their first entry (grade,
  importance, due; among equals the bigger category first). `summary` = `{urgent, fresh, changed}`
  over the tiers other than `reference` (`urgent`: `due` between today and `settings().urgent_days`
  ahead). Because grades, tiers and the left-out check are worked out on every view, hiding a kind
  or a passing deadline shows at once, without building the briefing again. Only daily briefings are
  shown: past briefings have no page.
- **`wallet_cards`**: one card per item in state `using`: `{item, match, use, until, ended, ending,
  not_applicable, item_ended, flagged}`. `use` is the latest match's tags; `ended`: `until_day` is
  before today; `ending`: within `settings().wallet_notice_days`; `not_applicable`: the latest match
  is `비해당`; `item_ended`: the item's status is `종료`. Flagged cards first, then by last day, then
  title. **`wallet_groups`** puts the flagged ones in one group "먼저 볼 것" and the rest by
  `arrange.category_of`.
- **`item_view`**: `{item, body, amendments (newest first), evidence (each with doc_title), sources,
  versions, match (the latest), match_stale, use (the match's tags), grade, grade_chips,
  hidden_kinds, kind_labels, hideable_kinds, state, others}`. `match_stale` (`match_is_stale`): the
  match is of an older version, or `match.is_valid` says the profile or the calendar moved on.
- **`question_cards`**: the open questions, each `{q, field, item_title}`; `field` is
  `profile_view.field_view` of the question's profile field (None for a question in words or about a
  derived field), so the card draws the same input as the profile page.
- **`filtered_view`**: `groups`: the `비해당` matches of the current version of current items, newest
  first, grouped by `arrange.group_by_category`, at most `FILTERED_PER_CATEGORY` rows a category with
  the number left over in `more`; `total`; `left_out`: the `해당`/`불확실` matches of current items
  for which `arrange.left_out_reason` gives a reason, grouped by reason (`{reason, rows}`), each row
  with the item's `due_text`s joined as `period`.
- **`related_benefits`**: the benefits judged `해당` or `불확실` (current version, not marked 관심
  없음) whose title, other names or summary has one of a built app's words
  (`life.tools.appkit.project.terms` / `relates`); `해당` first, then the more important.
- **`pending_count`**: `pipeline.match.pending_count`, or 0 when the judging cannot answer (the
  banner is then hidden). Pages count it only when `share.enough`.
- **`others_marks`**: `{item_id: [{member_id, name, state, label}]}` from
  `life.core.family.others_marks`, `label` like "아내 신청함".

## Pages

Every page needs a session. All but the last go through `sys_page`.

| address | template | what it shows |
|---|---|---|
| `/benefits` | `benefits.html` | the app's home: the benefits briefing (today's, else the latest with a note) |
| `/items/{id}` | `item.html` | one item; 404 "그 항목을 찾을 수 없어요." |
| `/wallet` | `wallet.html` | 내 혜택: the benefits in use |
| `/questions` | `questions.html` | the open questions |
| `/filtered` | `filtered.html` | 걸러낸 것: what was judged 비해당, and what the briefing leaves out |
| `/apps/{id}/benefits` | `app_benefits.html` | the benefits related to an app the member made; 404 "그 앱을 찾을 수 없어요." |

The tab 물어보기 (`/ask`) is the chat's page (chapter 41); it is drawn inside this app's frame
(`ask.html` extends `sysapp.html`).

- **The home (`/benefits`)**: the profile gate (`_profile.profile_gate`: "먼저 내 정보를 채워 주세요"
  below 30%), the pending banner, the note, a short "내 혜택" card (the first 5 benefits in use with
  their badges, flagged ones first, linking to `/wallet`), the open-questions notice, a summary line
  "기한 가까움 N · 새로 N · 바뀜 N" (zero parts left out), then the `groups` of `briefing_view`: a
  tier is an `h2` with its count and hint, each category an `h3 class="cat-head"` with its count,
  then its first 5 cards (`h4` titles); the rest of a category sit in a closed
  `<details class="fold" data-more>` "<category> N건 더 보기", because the 정부24 catalog can put
  hundreds of services in one place on the first day. A folded tier (`reference`) is closed as a
  whole (`<details>` "참고 N건") with its categories inside. Under the groups: how many handled
  entries were hidden, and how many were left out with a link to `/filtered#left-out`.
- **An entry card** (`_benefits.entry_card`): the headline (the title above it when they differ),
  the chips (`classify.chips_of`), why, for a `repeat` or `ongoing` use a line "쓸 때 <how>", the
  change summary, the steps with their dates and things to prepare, the due date, badges (`새로` /
  `바뀜` from `fresh` / `changed`, `불확실`, `미확정` when not confirmed, `원문 확인 필요` when
  unverified, `전년도 자료` when `basis_note` is set, `재판정 대기` when `stale`, the use pattern
  `쓸 때마다 받는 혜택` / `계속 받는 혜택` / `해마다 하는 일`, the family's marks), and three
  buttons: the first is `arrange.use_action(tags)` (its label; `data-set-state` its state;
  `data-again-days` 330 when `again`; `data-done-note` its note, which the card shows after the
  click), then 관심 없음 and 나중에.
- **The pending banner** (`_benefits.pending_banner`): "아직 판정하지 않은 항목이 N건 있어요. 평일
  새벽 매일 실행 때 판정해요." on the home and on the questions page (answering a question is what
  usually makes verdicts stale). It has no button: judging runs only in the dawn run, because a run
  by hand held the one model call slot for up to 40 calls and the chat waited behind it
  (2026-12-09).
- **The item page**: the domain (`DOMAIN_LABELS`) above the title, the status, 미확정 and 전년도 자료
  badges and the income year; a notice when the item has ended (the date and the reason) and the
  basis note; 요약 (summary, audience, effective dates, when it was last verified); **내 판정** (the verdict with 원문 확인 필요 / 재판정 대기, the headline,
  why, the steps, what is missing, the grade with its chips and the kind, the use pattern with "쓸
  때 <how>" and the period; for a kind in `HIDEABLE_KINDS` a button "이런 종류(<label>)는 참고로만",
  or "<label> 종류 다시 보기" when hidden, `data-kind-hide`); **내 처리 상태** (`data-state-panel`):
  what the member marked, the family's marks ("가족: … 가구 단위 혜택이면 한 사람만 신청하면 돼요."),
  and the buttons: the `use_action` button, "계속 쓰는 혜택이에요" (`using`) when the pattern is
  neither `repeat` nor `ongoing` and the kind is not `duty` or `other`, 관심 없음, 나중에, 표시 지우기
  when there is a mark; in state `using` a date input with 기간 저장 (`data-until-from`), 끝났어요
  (`done`) and 표시 지우기; then 조건 (필수 요건), 혜택 (text, 비율, 한도), 할 일과 준비물, 달라지는
  점, 함께 볼 변경·보충 (the amendments, newest first: date, document, change summary, 미확정, and
  what the amendment itself says: its effective dates, changes and actions; the heading does not
  say "later" because an amendment can come from another part of the base's own document), 근거 인용
  (the quotes with 원문에서 확인함 / 원문에서 못 찾음; folded when there are more than four; open
  when any quote was not found, with a line saying how many), 원문 (the source links; 오래된 자료
  for a stale one), 변경 이력 (the versions with their change summaries), and a form 이 항목에 대해
  물어보기 (`data-ask-form`).
- **내 혜택 (`/wallet`)**: the groups of `wallet_groups` (an `h2` each); a card has the badges
  (`기간 끝남`, `곧 끝나요`, `이제 해당 안 됨`, `끝난 제도`, the use pattern), "쓸 때 <how>", the
  period (the last day and its D-day, or the stated period, or "정해지지 않음" with a link to set
  it) and 끝났어요 (`done`).
- **질문 (`/questions`)**: one card per open question with the input of its profile field
  (`_profile.field_input`), or a text box (2000 characters); 저장 and 건너뛰기. Above them the
  pending banner; with no card, the profile gate and "지금 답할 질문이 없어요".
- **걸러낸 것 (`/filtered`)**: one closed `<details class="group">` per category ("농림축산어업 27"),
  rows with the title, why and when it was judged, "오래된 N건은 줄였어요" when cut; then "브리핑에서
  뺀 것" (`id="left-out"`), one closed group per reason (신청 기한 지남, 확정 안 됨), rows with the
  title, the headline and "신청기한: <due_text>".
- **관련 혜택 (`/apps/{id}/benefits`)**: the app as a link above "관련 혜택", the words searched with,
  then a card per benefit (title linking to `/items/{id}`, 해당 / 불확실, 쓰는 중 / 했어요 when
  marked, the headline or the summary), or "아직 없어요" with a hint and 프로필 보기. It extends
  `base.html`, not the app's frame: it belongs to the member's app.

Document and model text is never put into a page unescaped.

## API

Every non-GET request carries the header `X-Life: 1` (the shell answers 403 without it). A refusal is
`{"error": "<Korean message>"}` with its status.

| Method and path | Body | Result | Action |
|---|---|---|---|
| `POST /api/items/{id}/state` | `{state: 'done'|'ignored'|'later'|'using'|null, snooze_days?: int, again_days?: int, until?: str|null}` | `{ok, snooze_until, until}` | `benefit.state` |
| `POST /api/kinds/{kind}` | `{hidden: bool}` | `{ok, hidden: [kind]}` | `benefit.kind_hide` |
| `POST /api/questions/{id}/answer` | `{value}` | `{ok, profile_hash}` | `benefit.answer` |
| `POST /api/questions/{id}/dismiss` | | `{ok}` | `benefit.dismiss_question` |
| `POST /api/run` | `{steps?: [...]}` | `{started: bool}` | `benefit.run` |
| `GET /api/run/status` | | `{running: bool, runs: [the last 10]}` | |

Each POST route only builds the action's arguments from the address and the body and calls
`actions.run(Ctx.of(request, me, policy), key, args)`. The state route turns the body's `state: null`
into `"clear"` and `until: null` into `""` (in use, no last day); a `state` key it does not get stays
missing, which the action refuses.

## Actions (`actions.py`)

Whatever a button of this app does, the chat can do with the same checks (ground rules, section 4).
All five are confirmed with a card (`confirm="card"`).

| key | arguments | does | answers |
|---|---|---|---|
| `benefit.state` | `item_id` int; `state` str: `done`, `using`, `ignored`, `later` or `clear`; `snooze_days` int, optional; `again_days` int, optional; `until` str, optional | the member's mark on an item (`set_item_state`) | `{ok, snooze_until, until}` |
| `benefit.kind_hide` | `kind` str; `hidden` bool | a kind of benefit shown only under 참고, or shown again | `{ok, hidden: [kinds]}` |
| `benefit.answer` | `question_id` int; `answer` object `{"value": ...}` | answers a judging question | `{ok, profile_hash}` |
| `benefit.dismiss_question` | `question_id` int | skips a question (it is not asked again) | `{ok}` |
| `benefit.run` | `steps` list, optional | starts the daily run now, in the background | `{started: bool}` |

The card's line (`describe`) says what will happen in words: "'<title>' 12월 17일까지 나중으로
미루기", "'일자리' 종류는 참고로만 보기", "질문 '<text>'에 답하기: 650,000", "질문 '<text>' 건너뛰기",
"매일 실행을 지금 시작 (모든 단계)". A wrong argument is refused when the card is made, with the same
message the action would give. `where` (the screen the card links to): `/items/<id>` for
`benefit.state`, `/questions` for the two question actions.

The checks, with their answers:

- **`benefit.state`**: 400 "알 수 없는 상태예요." for another state; 404 "그 항목을 찾을 수 없어요.".
  `later` snoozes for `snooze_days` (1 to 365, default 7; 400 "미룰 날수는 1일에서 365일 사이여야
  해요."). `done` with `again_days` (1 to 730; 400 "다시 보일 날수는 1일에서 730일 사이여야 해요.")
  comes back that many days later (`until_day`). `using` keeps `until` as the last day: `YYYY-MM-DD`,
  or `YYYY-MM` meaning the month's last day (`classify.normalize_until`; 400 "끝나는 날은
  2027-03-31이나 2027-03처럼 적어 주세요."); an empty string means no last day; without the argument
  it takes the `until` of the item's latest match tags. `clear` takes the mark off.
- **`benefit.kind_hide`**: 400 "접을 수 없는 종류예요." unless the kind is in
  `classify.HIDEABLE_KINDS`. The list is kept in the member's `kv` (`hidden_kinds`).
- **`benefit.answer`**: 400 "요청 내용을 확인해 주세요." when `answer` has no `value`; 404 "그 질문을
  찾을 수 없어요."; 409 "이미 처리한 질문이에요." when the question is no longer open. A question on
  a profile field takes what that field takes (`fields.validate_value`; its message with 400; an
  unknown field: 400 "이 질문은 지금 답할 수 없어요. 건너뛰기를 눌러 주세요."; an empty value: 400
  "값을 입력해 주세요. 모르면 건너뛰기를 누르세요."). Any other question takes text (400 "답을
  입력해 주세요.", 400 "2000자 이내로 입력해 주세요."). The answer goes into the profile (source
  `question`) or, for a question in words about an item, clears that item's verdicts so that it is
  judged again.
- **`benefit.dismiss_question`**: 404 "그 질문을 찾을 수 없어요.".
- **`benefit.run`**: 403 "관리자만 실행할 수 있어요." unless the member is the admin (it spends the
  model quota of the whole family); 400 "실행할 단계를 확인해 주세요." for an empty list or an
  unknown step (`views.RUN_STEPS`). `started` is false while a run is going (below). No page calls
  it: the scheduled runs cover it. It stays for scripts and the chat.

The arguments are typed (`life.core.actions.Param`), so an argument of the wrong type, a missing
required one or an unknown one is refused before the function runs with the generic 400 "요청 내용을
확인해 주세요.". What changed for a hand-made request when the routes moved onto the actions
(2026-12-10; the pages send none of these): `{"state": "later", "snooze_days": null}` now snoozes
for the default 7 days (it was 400); a wrongly typed `snooze_days`, `again_days` or `until` that the
state does not read is 400 (it was ignored); the state route also takes `"state": "clear"`; `kind`
and text values are stripped of outer spaces; an `until` of only spaces means no last day; a
non-admin who sends `steps` that is not a list gets the 400 before the 403.

`Param` has no type for "any JSON value", so `benefit.answer` takes the answer wrapped in an object
(`{"value": ...}`, exactly the body the screen sends).

## The run started by hand (`runner.py`)

```python
def start(me, steps: Sequence[str] | None) -> bool
def thread() -> threading.Thread | None       # the thread of the last run started here
def run_daily(steps: Sequence[str] | None)    # pipeline.daily.run_daily, all steps or the given ones
work: Callable | None                         # called instead of run_daily when set
```

`start` runs the daily job in one background thread (`life-run`, a daemon) of the server process and
returns False, starting nothing, while the thread of an earlier call is alive or
`runs_repo.has_running_run(me, "daily")`. An exception in the run is logged ("manual run failed").
The scheduled runs are the `run-daily` command (chapter 32); both end in `pipeline/daily.py`.

`routes.py` keeps two names for the shell's API tests: `_run_daily(steps)` (it sets
`runner.work = lambda steps: _run_daily(steps)`, so a test that replaces `routes._run_daily` replaces
what the thread calls) and `_run_thread` (a module `__getattr__` that returns `runner.thread()`).

## What the app registers

At import of `routes.py` (the only file `boot.py` names):

- **`APP`** (`app.py`), and `APP.report = report.build`.
- **The actions**: importing `actions.py` registers the five.
- **Lines in a built app's menu**: `registry.add_app_links(views.app_links)` gives every app the
  member made a line `{label: "관련 혜택", url: "/apps/<id>/benefits", count}` (`count`: the number of
  `related_benefits`).
- **Two cards of 설정** (`registry.add_settings_section(key, order, template, context)`):
  - `runs`, order 70, `_settings_runs.html`, `views.settings_runs` → `{runs, running}`: 최근 실행
    (`id="runs"`): "평일 새벽 3시에 새 자료를 모아 읽고, 5시에 혜택을 판정해요(PC가 꺼져 있었으면 켤
    때). 판정은 이때만 해서 낮에는 채팅이 기다리지 않아요. 아침 알림은 8시에 가요." (plus "지금 실행
    중이에요." while one is going), then the last 10 runs: the job (`JOB_LABELS`), a status badge
    (`RUN_STATUS_LABELS`: 실행 중, 완료, 일부만 완료, 오류), when it started, the error, and the stats
    as JSON under 자세히. It has no button (the "지금 실행" button was removed on 2026-12-08).
  - `kinds`, order 90, `_settings_kinds.html`, `views.settings_kinds` → `{hidden_kinds: [(kind,
    label)]}`: 참고로만 보는 종류: a "<label> 다시 보기" button per hidden kind (`data-kind-hide`,
    `data-hidden="0"`), or "없어요. 항목 화면에서 '이런 종류는 참고로만'을 누르면 여기에 생겨요.".
- **Template globals** (`server.template_globals`): `DOMAIN_LABELS`, `USE_LABELS`, `USE_BADGES`,
  `AGAIN_DAYS` and `use_action` (`arrange.use_action`), which the macros of `_benefits.html` need
  wherever they are drawn (the briefing's pages too), and `STEP_LABELS` and `RUN_STEPS`, which no
  template uses since the "지금 실행" button went.

## Templates and scripts

`templates/`: `sysapp.html` (the app's frame; extends `base.html`; pages fill `{% block page %}`),
`benefits.html`, `item.html`, `wallet.html`, `questions.html`, `filtered.html` (all extend
`sysapp.html`), `app_benefits.html` (extends `base.html`), the 설정 partials `_settings_runs.html` and
`_settings_kinds.html`, and `_benefits.html`, the app's macros:

| macro | draws |
|---|---|
| `verdict_badge(verdict)` | 해당 / 불확실 / 정보 부족 / 해당 안 됨 |
| `due_badge(due)` | "<date> 까지 D-n" |
| `entry_row(e)` | a briefing entry as one short row linking to the item (the master's briefing) |
| `entry_card(e, actions=true, level=3)` | a briefing entry as a card with its buttons |
| `pending_banner(count, member=none)` | the pending banner |
| `chips(list)` | the grade chips |
| `use_button(u)` | the first state button of a card (`use_action`) |

`home.html` and `briefing.html` (the briefing, chapter 40) import `pending_banner` and `entry_row`,
and `ask.html` (the chat) extends `sysapp.html`: keep these names and arguments.

`static/questions.js` is the only script of the app. It is the page script of `/questions`
(`<main data-page="questions">`), written to the page rules (ground rules, section 7):

```js
Life.page("questions", {
  mount: function (root) { /* one click listener on root */ },
  unmount: function () { /* stop the wait for the refresh, take the listener off */ },
  update: function () {},  /* refreshed in place: nothing to do */
});
```

It keeps nothing between showings: the one listener is on the page itself and the card, its input
and its error box are looked up when a click comes. So `update` is empty and the page is refreshed
in place (by `Life.refresh()`, and by itself when the member's data changes): a card that stays is
the same node, with what was typed into it. It has no `live: false` (it polls nothing) and no
listener on `window` or `document`.

건너뛰기 posts `/api/questions/<id>/dismiss`. 저장 reads the card's input with `LifeFields.read`
(`fields.js`, the profile's), refuses an empty one ("값을 입력해 주세요. 모르면 건너뛰기를 누르세요."),
posts `/api/questions/<id>/answer` with `{value}` (the button reads "저장 중…") and toasts
"저장했어요.". Both show the page again with `Life.refresh()` once `Life.busy` is over, never inside
its work (busy puts the button's own label back when the work returns): 건너뛰기 at once, 저장 half
a second after the toast. `unmount` stops that wait, and a page that left while the request was on
its way is not refreshed. An error is shown in the card's `[data-error]`.

**Rows carry `data-key`**, so that a refresh in place follows a row when its list changes:

| element | `data-key` |
|---|---|
| a question card (`questions.html`) | `question-<question id>` |
| whatever is drawn for one item: `entry_card`, `entry_row`, a card of 내 혜택, a row of 걸러낸 것 (both lists), a card of 관련 혜택 | `benefit-<item id>` |
| a row of the 내 혜택 strip on `/benefits` | `wallet-<item id>` |
| a tier on `/benefits` | `tier-<tier id>` |
| a category group of 내 혜택 | `wallet-group-<category>` |
| a run in 설정 > 최근 실행 | `run-<run id>` |
| a "다시 보기" button in 설정 > 참고로만 보는 종류 | `kind-<kind>` |

The category heads and "더 보기" folds of `/benefits` and the groups of 걸러낸 것 have none: the
shell's page tests match their markup letter for letter. The lists of the item page (conditions,
steps, amendments, quotes, sources, versions) have none either: nothing is kept per row, and they
change only with a new version of the item. Inside a question card the profile's input already has
a `data-key` of its own, the field's key (`_profile.html`).

The other pages have no script of their own. The state buttons (`[data-set-state]` inside an
element with `data-item-id`: the cards and the item page's panel) and the kind buttons
(`[data-kind-hide]`) are handled by the shell's `app.js` (chapter 12), which posts the two routes
above; the app's pages only carry the attributes: `data-set-state` (`done`, `using`, `ignored`,
`later`, `clear`), `data-again-days`, `data-done-note`, `data-note`, `data-until-from` (the id of
the date input), `data-kind-hide` with `data-hidden` (`1` or `0`).

## Prompts

`prompts/`: `extract`, `resolve`, `point`, `triage`, `judge`, `classify` (an `.md` and a `.json`
schema each). They are the pipeline's: chapter 32.

## Left for the shell

- `report.py` is a stub. The briefing and the home still read this app themselves
  (`life.assistant.briefing.hub` and `remind`: `views.latest_briefing`, `briefing_view`,
  `wallet_cards`, `pending_count`, `related_benefits`, and `repo.member`), the chat's 물어보기 reads
  `repo.member`, `repo.policy`, `pipeline.match` (`_read_section`, `source_text_for_item`) and
  `pipeline.point.profile_json_text` and draws inside `views.sys_page`, and 먼저 말 거는 비서 reads
  `repo.member`. These crossings are the `KNOWN` lines "assistant.briefing -> apps.benefits",
  "assistant.chat -> apps.benefits" and "assistant.suggest -> apps.benefits" of
  `tests/test_layers.py`; they end with the report contract and `answer_context`.
- The words of the benefits push (`briefing_lines`, `send_briefing_push`) are in `life/core/push.py`.
- The item page's 물어보기 form has no script on that page (`ask.js` is loaded by `/ask` only), so
  the form does nothing there. It was so before the refactor.

## Tests

`tests/apps/benefits/`:

- `test_actions.py`: the five actions, every case twice with the same expectations: through the
  action's route and the way the chat runs it (`actions.run(..., source="chat")`), with what is
  stored afterwards; the catalog and the card's line.
- `test_repo_policy.py`: the policy repo through `repo/policy.py`: sources, documents and their
  versions, sections, items with their versions and evidence, the key, the search; also the
  connection set-up and the migration of a version 1 database.
- `test_page_keys.py`: the `data-key` of question cards, of what is drawn for an item on `/benefits`,
  `/wallet` and `/filtered`, and of the rows of the two 설정 cards.
- `collect/` and `pipeline/`: chapters 31 and 32.

The pages and the API as a whole are checked by the shell's `tests/web` (`test_pages.py`,
`test_api.py`, `test_arrange_pages.py`), which uses `views.pending_count`, `views.match_mod`,
`routes._run_daily` and `routes._run_thread` by name. Fixtures shared with other domains:
`tests/support/pipeline.py` (`mk_doc`, `put_item`, `extracted`, `budget`) and `tests/support/web.py`
(`client`, `seeded`).

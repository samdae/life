# 22. Tools: the app kit

Code: `life/tools/appkit/` · Tests: `tests/tools/appkit/` · Why it is so, and what is still to come:
[APP_CONTAINER.md](../APP_CONTAINER.md), [DESIGN.md](../DESIGN.md) 9 "App in App"

The shape of an app a member made in the chat: a spec (what it keeps), its records, a screen of its
own, server code, and what is done to the app as a whole (보관, 마무리, 지우기, 완전히 지우기, 같이 쓰기).
The builder (chapter 42) writes specs, screens and code; the app kit checks them, keeps them, shows them
and runs them. Nothing here knows a particular app: one kit stands for all of them. The built-in apps
(chapters 30, 35) are domains of their own, not specs of this kit.

## 1. Map

| File | What it is | Names other domains call |
|---|---|---|
| `routes.py` | the front door: the app's page, its frame, the JSON API (section 11); registers the two 설정 sections, the jobs worker and the report provider | none (`boot.py` imports it) |
| `actions.py` | what is done to an app as a whole, once for the screen and the chat (section 10) | the keys `app.*` through `life.core.actions` |
| `report.py` | what the member's apps tell the assistant (`life.core.report`): one `Report` an app in use, registered with `registry.add_report_provider` | `build_all`, `build` |
| `repo.py` | the tables `apps`, `app_records`, `job_runs` (section 2) | `list_apps`, `get_app`, `create_app`, `update_app`, `update_app_spec`, `finish_app`, `list_records`, `get_record`, `add_record`, `update_record`, `delete_record`, `count_records` |
| `spec.py` | a spec: validation, readers, the spec in words; a record against its collection (section 3) | `validate_spec`, `upgrade_spec`, `SpecError`, `collection`, `date_field`, `color_pair`, `has_code`, `clean_record`, `clean_seed`, `clean_keywords`, `describe`, `display`, `MAIN`, `COLORS`, `EVERY`, `EVERY_LABELS`, the limits |
| `values.py` | the field types: one value cleaned on its way in, shown as text | through `spec` (`spec.SpecError`, `spec.display`, `spec.FIELD_TYPES`) |
| `store.py` | every write of a record, from anywhere | `add`, `update`, `get_single`, `set_single`, `add_seed`, `record_view` |
| `views.py` | the basic screen and the profile links (section 4) | `basic_sections`, `form_sections`, `record_form`, `record_day`, `link_total`, `link_suggestions` |
| `screen.py`, `frame_bridge.js`, `frame_base.css` | an app's own screen: the guard and the frame document (section 5) | `check_screen`, `compose`, `frame_response`, `version`, `FRAME_SANDBOX`, `FRAME_CSP`, `MAX_SCREEN_CHARS` |
| `code.py` | the app's folder, its source (`src/`, a git repository), the members' account values (section 6) | `save`, `write_code`, `read_code`, `undo_code`, `history`, `app_dir`, `src_dir`, `read_account`, `accounts_view`, `remove_all` |
| `runner.py` | one function of an app's code, run in a container or in a process of its own | `run`, `kind_of`, `failed`, `closed`, `Running` |
| `containers.py` | the container runtime: whether one can run, the app image, one `docker run` (section 6) | `use_container`, `why_not`, `prepare`, `image`, `labels`, `clean_up`, `command`, `run` |
| `api.py` | life's app API for a run in a container: sessions and their calls (section 6) | `open_session`, `close_session`, `find`, `answer`, `PATH` |
| `jobs.py` | the scheduled jobs, their runs, the worker | `start_worker`, `stop_worker`, `check_now`, `run_job`, `jobs_view` |
| `project.py` | an app as a project: due days, done, progress, the words that find related things (section 7) | `upcoming`, `overdue`, `next_due`, `due_for_reminder`, `progress`, `week`, `facts`, `terms`, `mentions`, `relates`, `REMIND_DAYS` |
| `finish.py`, `prompts/finish.md`, `prompts/finish.json` | finishing a project (section 8) | `draft`, `apply` |
| `describe.py` | an app as text for a prompt (section 13) | `apps_text`, `app_head`, `app_body`, `cut_app`, `summary_lines`, `sums_text`, `grouped`, `record_day`, `day_of` |
| `ui/` | `app.page.tsx` (the basic screen), `app_screen.page.tsx` (the page around the frame), `appbar.tsx` (the bar and menu of both, and their sheets), `frames.tsx` (the frames' bridge), `apps.section.tsx` (설정's 보관한 앱 and 지운 앱) (section 12) | page names `app`, `app_screen`; `AppFrame`, `PreviewFrame` |

Other modules import these as `from life.tools.appkit import spec as app_spec` and call through the module
(`app_spec.clean_record(...)`). The CSS of these pages (`.appbar`, `.app-frame`, `.app-basic`, `.rec-*`,
`.frame-error`, `.code-row`) is still in `core/web/static/style.css` (ground rules 7: moved when changed).

Not here: the home `/apps` and the master briefing (chapter 40), the morning push of due days
(`assistant/briefing/remind.py`, chapter 40), building and changing an app (chapters 41, 42), the chat's
preview frames (`/chat/{turn}/frame`, `/api/chat/{turn}/check`, `/api/chat/{turn}/call/{func}`: chapter 41),
the tools an app's code works with (`life.tools.toolkit`, chapter 21), the benefits related to an app
(`/apps/{id}/benefits`, chapter 30, which adds its line to the app's menu with `registry.add_app_links`).

## 2. Data

All in the family's database (`me.db`; the tables are made in `life/core/db/conn.py`), read and written
only by `repo.py`.

```
apps(id, name, icon, spec_json, prev_spec_json, screen_html, prev_screen_html,
     status 'active'|'archived', finished_at, summary_json, remind, owner_id, shared, deleted_at,
     created_at, updated_at)
app_records(id, app_id → apps ON DELETE CASCADE, collection DEFAULT 'main', values_json, member_id,
            created_at, updated_at)                 index (app_id), (app_id, collection)
job_runs(id, app_id, job_key, member_id, manual, started_at, finished_at, ok, error, log_tail,
         result_json)                               index (app_id, job_key, id); no foreign key
```

- `spec_json` / `screen_html` with `prev_spec_json` / `prev_screen_html`: the spec and the screen, and the
  pair before them (one step of undo). `name` and `icon` are copied from the spec.
- `finished_at`, `summary_json` (`{title, summary, highlights[], facts[[label, text]], written_on}`): set
  when the project was finished (section 8). `remind`: its due days are in the morning push.
- `owner_id`: the member who made it. `shared`: the whole family sees it; otherwise only its maker.
  `app_records.member_id`: who wrote the record. `deleted_at`: section 9.
- `job_runs`: one row per run of a job or a "지금 실행" (`manual`), for whom it ran, how it ended.

Files, under the life home (never in the repository):

```
<home>/apps/<id>/src/            the app's source, a git repository life commits to:
                                 app.py (the code), spec.json and screen.html (copies of the database's),
                                 app.prev.py (the code before the last change; not in git)
<home>/apps/<id>/files/ state/ logs/                       what the code keeps (state/: diff memory)
<home>/secrets/members/<member>/apps/<app>/<account>.json  a member's values for one account of the app
```

`repo.py` (a spec is validated and a screen checked before they get here):

```python
def create_app(conn, spec, screen=None, *, shared=False) -> int   # owned by the connection's member
def update_app(conn, app_id, spec, screen) -> None    # the old pair becomes prev; a None screen keeps the screen
def update_app_spec(conn, app_id, spec) -> None       # update_app(..., None)
def undo_app_spec(conn, app_id) -> bool               # swap spec and screen with the pair before; False: none
def set_app_status(conn, app_id, status) -> None      # 'active' | 'archived'
def set_app_shared(conn, app_id, shared) -> None
def set_app_remind(conn, app_id, on) -> None
def finish_app(conn, app_id, summary) -> None         # archived, finished_at now, the summary kept
def delete_app(conn, app_id) -> int                   # deleted_at now (stays archived); the records kept
def restore_deleted_app(conn, app_id) -> None         # deleted_at NULL: back in the archive
def purge_app(conn, app_id) -> int                    # the app, its records and its job_runs, in one commit; notes the id
def app_ids(conn) -> set[int]                         # every app there is, whoever sees it, whatever its state
# deleted: False = not deleted (the default everywhere), True = only deleted, None = either
def get_app(conn, app_id, *, deleted=False) -> dict | None
def list_apps(conn, *, status="active", deleted=False) -> list[dict]    # by id; status None = any
def add_record(conn, app_id, values, collection="main") -> int
def update_record(conn, record_id, values) -> None
def delete_record(conn, record_id) -> None
def get_record(conn, record_id) -> dict | None
def list_records(conn, app_id, collection=None) -> list[dict]           # newest first
def count_records(conn, app_id) -> int
def start_job_run(conn, app_id, job_key, member_id, *, manual=False) -> int | None   # None: the app is gone
def finish_job_run(conn, run_id, *, ok, error, log_tail, result) -> None
def list_job_runs(conn, app_id, job_key=None, *, limit=10) -> list[dict]             # newest first
```

- **Who sees an app.** On a member's connection `get_app` and `list_apps` give the shared apps and the
  member's own; another member's "나만" app reads as missing. On a family connection (workers) nothing
  is hidden. An app row has `spec` and `prev_spec` (through `upgrade_spec`), `summary`, `remind` and
  `shared` as bools, `screen_html`, `status`, `finished_at`, `deleted_at`, `owner_id`.
- **The states of an app.** In use (`status='active'`); archived (`'archived'`: by 보관하기, or by 마무리
  with `finished_at` and a summary); deleted (archived with `deleted_at`: out of every list and page, its
  records still found by the chat); purged (nothing left). The jobs of an app run only while it is in use.
- **An id is never given again.** `apps.id` is a plain `INTEGER PRIMARY KEY`, which SQLite gives again
  once the app with the highest id is purged; a chat turn, a push or a link that names the old app must
  not reach a new one. So `purge_app` notes the id in the family's `kv` (`KV_LAST_ID`, `apps_last_id`:
  the highest id that went; `family.kv` on a member's connection) and `create_app` counts on from the
  highest id there is or was (one `INSERT`, so two members making an app at once get two ids). No
  schema change: a database from before this rule has no mark and may give one old id again, which is
  why `create_app` still removes whatever is under the new id (`job_runs` rows, the folder, account
  values: `code.remove_all`) before it returns. `purge_app` removes the `job_runs` itself (they have no
  foreign key). What other domains keep by app id points at nothing after a purge; the action
  publishes `app.purged` (section 9) for one that wants to clean up.

## 3. Spec and records

An app is a spec (JSON: what it keeps) and, usually, a screen (HTML the model wrote: how it looks and
works, section 5). All records live in `app_records` under the spec's fields, so the chat, the profile
links and every other part of life read them the same way whatever the screen does.

```python
# spec.py
COLORS = {"green": (light, dark), ...}     # 10 accents: green teal blue indigo purple pink red orange amber gray
DEFAULT_COLOR = "green"; DEFAULT_ICON = "📋"; MAIN = "main"
MAX_COLLECTIONS = 6; MAX_FIELDS = 20; MAX_LINKS = 3; MAX_OPTIONS = 20; MAX_SEED = 60
MAX_KEYWORDS = 8; KEYWORD_CHARS = 12
MAX_ACTIONS = 8; MAX_JOBS = 4; MAX_ACCOUNTS = 3; MAX_ACCOUNT_FIELDS = 4
EVERY = {"5m": 300, ..., "1d": 86400}; EVERY_LABELS = {"5m": "5분마다", ..., "1d": "하루 한 번"}
JOB_TIMEOUT = 120; MAX_JOB_TIMEOUT = 600
def upgrade_spec(spec) -> Any              # an old spec (fields + views) as one 'main' collection
def validate_spec(spec) -> dict            # upgrade_spec, then a cleaned copy, or SpecError
def clean_keywords(raw) -> list[str]       # never an error: what does not fit is dropped
def has_code(spec) -> bool                 # it has an action or a job, so it needs server code
def collection(spec, key) -> dict          # SpecError "이 앱에는 '<key>' 기록 묶음이 없어요."
def color_pair(spec) -> tuple[str, str]
def date_field(coll) -> str | None         # the first date field of a collection
def clean_record(spec, collection_key, values, *, partial=False) -> dict
def clean_seed(spec, raw) -> list[dict]    # [{collection, values}] that fit
def describe(spec) -> list[str]            # Korean lines for the build card and the basic screen's fold

# values.py: the field types. spec.py shows these names as its own (spec.SpecError, spec.display, ...)
FIELD_TYPES = ("text", "longtext", "number", "money", "date", "time", "choice", "bool")
TYPE_LABELS = {...}                        # 글, 긴 글, 숫자, 금액, 날짜, 시각, 고르기, 예/아니오
NUMERIC = ("number", "money"); TEXT_CHARS = 200; LONGTEXT_CHARS = 4000
class SpecError(ValueError): ...           # the message is Korean, shown to the owner and to the model
def clean(field, value) -> Any             # the value as the field keeps it, or SpecError
def display(field, value) -> str           # a value as text ("1,234,567원", "예")

# store.py: every write of a record, from anywhere, comes through here
def record_view(record) -> dict            # {id, collection, values, created_at, updated_at}
def add(conn, app, collection_key, values) -> dict            # a single collection goes to set_single
def update(conn, app, record, changes, *, merge) -> dict
def get_single(conn, app, collection_key) -> dict | None
def set_single(conn, app, collection_key, changes) -> dict    # merge into the one record, or make it
def add_seed(conn, app_id, seed) -> int                       # how many starter records went in
```

A spec, after `validate_spec`:

```json
{
  "name": "캠핑 빈자리", "icon": "⛺", "description": "자리가 나면 알림", "color": "teal",
  "collections": [
    {"key": "watch", "label": "지켜볼 날짜", "single": false, "fields": [
      {"key": "day", "label": "날짜", "type": "date", "required": true, "options": [], "unit": ""}]},
    {"key": "found", "label": "난 자리", "single": false, "fields": [
      {"key": "site", "label": "자리", "type": "text", "required": true, "options": [], "unit": ""},
      {"key": "price", "label": "값", "type": "money", "required": false, "options": [], "unit": "원"}],
     "fed_by": "check"}
  ],
  "links": [],
  "keywords": ["캠핑"],
  "actions": [{"key": "check_now", "label": "지금 확인"}],
  "jobs": [{"key": "check", "label": "빈자리 확인", "every": "30m", "when": "06:00-23:00",
            "weekdays": false, "timeout": 120}],
  "accounts": [{"key": "camp", "label": "캠핑장 계정", "fields": ["id", "password"]}]
}
```

Rules (`SpecError` names the first broken one):

- `name` 1–20 characters; `icon` 1–4 characters (otherwise "📋"); `description` at most 80; `color` one
  of `COLORS` (otherwise green).
- `keywords` (`clean_keywords`, never a failure): the words of the project as benefits and the owner
  would name it (section 7). Strings of 2–12 characters, distinct, at most 8; anything else is dropped.
- `collections` 1–6. `key` matches `^[a-z][a-z0-9_]{0,23}$` and is unique among collections; `label`
  1–20; `single` bool (a collection with one record, like a wedding's basic facts); `fields` 1–20;
  `fed_by` (optional): the action or job of the code that fills it. The basic screen then offers no
  form for it, and the name is dropped when the spec has no such function.
- A field: `key` as above, unique in its collection; `label` 1–20; `type` in `FIELD_TYPES`; `options`
  1–20 unique strings of 1–20 characters for `choice`, else empty; `unit` at most 6 characters (money:
  "원" when none); `required` bool.
- `links` at most 3: `collection` a collection that is not single; `profile_field` an input field of
  the profile of type `money`; `field` a number or money field of that collection; `where_field` and
  `where_value` both null, or a choice field and one of its options.
- Server code (section 6), each part left out of the spec when empty: `actions` at most 8 `{key, label}`
  (functions the screen calls); `jobs` at most 4 `{key, label, every, when, weekdays, timeout}` (`every`
  a key of `EVERY`; `when` "HH:MM-HH:MM" or ""; `timeout` 10–600 seconds, else 120); `accounts` at most 3
  `{key, label, fields}` (1–4 distinct field names, `["id", "password"]` when none). Actions and jobs
  are functions of one module, so they share one set of keys; `ctx`, `life`, `main`, `test`, `self` are
  not allowed as keys.
- `clean_record`: unknown keys dropped; empty values (`""`, null) dropped; a required field must have a
  value unless `partial`; nothing left → "넣을 내용이 없어요.". Each value through `values.clean`: `text`
  at most 200 characters, `longtext` 4000; `number` a finite number (int when whole; digits and commas
  accepted in strings); `money` a non-negative int; `date` `YYYY-MM-DD` and a real day; `time` `H:MM` or
  `HH:MM`, kept as `HH:MM`; `choice` one of the options; `bool` a bool ("예"/"아니오" accepted).
- `clean_seed`: items with a known collection and values (`values`, or a `values_json` string) that pass
  `clean_record`; one per single collection; at most 60.

Old specs (the shape before collections: `fields` and `views`) are never rewritten in the database.
`repo.py` reads every spec through `upgrade_spec`: one collection `main` labelled "기록" with the old
fields, links pointing at `main`, views dropped. Records made then have `collection = 'main'`.

`store.update` with `merge` keeps the record's own fields not in `changes` and empties those given as
null; without `merge`, `changes` is the whole new record. Either way the result passes `clean_record`,
and values of fields the spec no longer has are kept (an undo can bring the field back) but never
shown. `add_seed` skips what no longer fits.

`describe` writes a collection as "지출 (여러 건): 항목(글, 필수), 금액(금액, 필수), 분류(고르기: 예식장/기타)", a
link as "프로필 연결: 올해 지출 중 분류 '병원'인 금액 합계 → 올해 의료비 본인 부담액", and for server code
"자동 작업: 빈자리 확인 · 30분마다 (06:00-23:00)", "화면 버튼 기능: 지금 확인", "필요한 계정: 캠핑장 계정".

## 4. The basic screen

The records as plain lists with a form per collection (`ui/app.page.tsx`, page name `app`). It is what an app
shows before it has a screen, for an archived app, and always when asked (`?view=basic`), so records
never depend on a screen the model wrote.

```python
# views.py
MAX_ROWS = 200
def record_day(coll, record) -> str                    # its date field's value, else the local day it was made
def basic_sections(spec, records) -> list[dict]
def record_form(coll, values, *, fill_today) -> list[dict]
def form_sections(spec, records, editing=None) -> list[dict]
def link_total(spec, link, records, *, today) -> int
def link_suggestions(spec, records, profile, *, today) -> list[dict]
```

- `basic_sections`: one `{key, label, single, rows: [{id, cells: [[label, text], ...], values,
  member_id}], more}` per collection; rows by the collection's date field (newest first) when it has
  one, else newest made first; at most 200 rows, `more` counts the rest.
- `record_form`: the collection's fields, each with `value` and `text` (what its input shows: money with
  commas, a bool none); with `fill_today` an empty date field starts as today.
- `form_sections`: `basic_sections`, each with `form` (of the record being edited, of the one record of
  a single collection, or an empty one for a new record), `editing` (that record, in its section) and
  `fed_by`.
- `link_suggestions`: per link, the sum of `field` over this year's records of its collection
  (`record_day` in the year of `today`) that match `where_field`/`where_value`; suggested when the sum
  is above zero and differs from the profile value. Each is `{index, profile_field, label, what, total,
  total_text, current}`; `what` reads "올해 '병원' 금액 합계". Applying one (`POST
  /api/apps/{id}/links/{n}`) sets the profile value with `source='app'`.

The page: "기본 화면이에요 · 기록 N건 · 앱 화면으로"; without a screen a notice with 앱 화면 만들기 (the chat
with "<name> 앱 화면 만들어줘"); the link suggestions with 프로필에 넣기; then a section per collection: a
single collection is its form with 저장; a collection the code fills (`fed_by`) says "자동 작업이 채우는
기록이에요."; any other has a 새 기록 fold with its form, and its rows with 고치기
(`?view=basic&edit=<id>`) and 지우기; a shared app shows 적은 사람 per record; at the bottom 기록하는 것
(the `describe` lines). An archived app has, above its sections, the summary card when it was finished,
the notice with 되살리기 and, for its maker, the fold 앱 지우기 (section 9); its sections list the records
without forms or buttons.

Both pages of an app are in app mode (`app_mode`: no tab bar) under the bar of `ui/appbar.tsx`: a bar in the app's
accent colour with a round back button to `/apps`, the icon and name, and a menu. The menu, top to
bottom: 앱 화면으로 / 기본 화면 (기록 목록); the lines other domains registered
(`registry.app_links(ctx, app)`, e.g. 관련 혜택 N건); for an app in use: 자동 작업 · 계정 (when the spec has
jobs, actions or accounts), 채팅으로 고치기 (the chat with "<name> 앱 고쳐줘: "), 바로 전으로 되돌리기 (when
there is a `prev_spec`), 날짜 알림 끄기 / 켜기, for the maker 가족과 같이 쓰기 / 나만 쓰기로 바꾸기 (in a
family of two or more), 마무리하기 (정리하고 보관), 보관하기; for the maker, in any state, 완전히 지우기; and a
note "가족과 같이 쓰는 앱[ · <maker>이(가) 만들었어요]" or "나만 보는 앱".

## 5. An app's own screen

The model writes an app's screen as an HTML fragment for inside `<body>`: markup, `<style>` and
`<script>`. life never runs it in its own pages. The app page (`ui/app_screen.page.tsx`, page name
`app_screen`) shows it in a sandboxed iframe whose document the server composes, and the screen reaches
its data only through `window.life`, which the page around it answers (`ui/frames.tsx`).

```python
# screen.py
MAX_SCREEN_CHARS = 150_000
FRAME_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
             "img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; "
             "form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'none'; "
             "manifest-src 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-forms")
FRAME_SANDBOX = "allow-scripts allow-forms"   # the iframe attribute; also the template global `frame_sandbox`
def check_screen(html) -> str             # the stripped screen, or SpecError saying what to fix
def compose(spec, screen, *, today, preview=False, theme=None) -> str    # the frame document
def frame_response(spec, screen, *, preview, theme=None) -> Response     # compose, with the frame's headers
def version(spec, screen) -> str          # 12 hex characters: what the frame shows (below)
```

`check_screen` turns away, with a Korean message that is also what the model gets back for another try:

- an empty screen, or one over 150,000 characters;
- a whole document (`<!doctype`, `<html>`, `<head>`, `<body>`);
- `<iframe>`, `<frame>`, `<object>`, `<embed>`, `<base>`, `<meta>`, `<link>`, `<portal>`;
- `<script src=…>` or module scripts;
- outside addresses in `src`, `href`, `action`, `poster`, `srcset`, and outside `url(…)` or `@import` in
  styles;
- calls of `fetch`, `alert`, `confirm`, `prompt`, `importScripts`, `eval` (not preceded by a word
  character, `.` or `$`, so `onConfirm()` and `life.ui.confirm()` pass); `new XMLHttpRequest /
  WebSocket / EventSource / Worker / SharedWorker / RTCPeerConnection / Function`; `localStorage`,
  `sessionStorage`, `indexedDB`, `document.cookie`, `sendBeacon`, `window.open`, `serviceWorker`;
  `import(`;
- a screen that never touches the bridge: no `life.`, `life[`, `life;` (and the like) or `window.life`.

The check is a guard against screens that would fail inside the frame, and against a model reaching
for the network; the sandbox and the CSP are what actually hold. The frame's origin is opaque (no
`allow-same-origin`), so it cannot read life's cookies, storage or pages; with `connect-src 'none'` it
cannot send anything anywhere. A screen that needs the outside asks the app's server code
(`life.call`, section 6).

`compose` builds `<!doctype html><html lang="ko"[ data-theme="light|dark"]><head>` (the attribute only
when 설정 → 화면 테마 forces one; the routes pass `theme_of(request)`) with `<meta charset>`, the
viewport, the title, one `<style>` holding the UI kit's `life-ui.css` (chapter 20) then `frame_base.css`
(its `__ACCENT_LIGHT__`/`__ACCENT_DARK__` replaced by the app's `color_pair`), one `<script>` holding the
kit's `life-ui.js` (the same files life's pages load, read once at import; inlined because the frame's
CSP allows nothing else), then a script with `window.__LIFE_BOOT__ = {app: {name, icon, color,
description, collections}, today, preview}` (JSON made safe for `<script>`) followed by
`frame_bridge.js`, which takes the boot object and deletes it; then the screen in `<body>`.
`frame_base.css` only sets the app's colour as the accent (a light/dark pair) and keeps `html` and
`body` transparent, so life's colour field shows through the iframe.

`frame_response` serves it with `Content-Security-Policy: FRAME_CSP`, `Cache-Control: no-store,
no-transform` and `X-DNS-Prefetch-Control: off` instead of the usual CSP. `no-transform` keeps
Cloudflare from adding its bot-detection script to the HTML: in the sandbox that script fails and the
bridge would report its error as the screen's own.

`version(spec, screen)` is a hash of the screen and of the part of the spec the screen gets. The app
page puts it on the iframe as `data-version`; the frame's address (`/apps/{id}/frame`) never changes.
So when the page is refreshed in place the iframe stays the same node and is not loaded again, except
after 되돌리기 or a rebuild, when the version differs (section 12).

`frame_bridge.js` defines `window.life` (frozen):

- `life.app` (the boot `app`, frozen), `life.today` ("YYYY-MM-DD"), `life.preview` (true in a chat
  preview);
- `await life.list(collection)` → records `[{id, collection, values, created_at, updated_at}]`, newest
  first; `life.add(collection, values)` → the record; `life.update(id, changes)` → the record (merge;
  null empties a field); `life.remove(id)` → true; `life.get(collection)` → the values of a single
  collection (`{}` when none); `life.set(collection, changes)` → its values after the merge;
- `await life.call(name, args)` → what the app's action returned (section 6); `life.jobs()` → the jobs
  with their last run (`jobs_view`); `life.runJob(key)` → the job's result, run now;
- `life.toast(text)` → a short notice under the app (no answer); `life.ui` → `window.LifeUI` from the
  kit, so a screen can open `life.ui.sheet`, `life.ui.confirm`, the pickers, `monthView`, `barChart`;
- `await life.edit(collection, record?, {title, values, fields})` opens life's add / edit sheet for a
  collection, drawn from the spec (text → input, longtext → textarea, date / time → the kit's calendar
  and time sheets, money → numeric text with commas, number → decimal text, choice → chips up to 6
  options or a select, bool → a switch; required fields marked "꼭" and checked). Without a record it
  adds; with one it updates (emptied fields go as null) and offers 지우기; for a single collection it
  reads `life.get` and saves with `life.set`. It resolves to the saved record (single: its values),
  `{removed: true, id}`, or null when closed. `life.form(collection, values?, {fields})` → `{el,
  read(), focus()}` is that same form for a screen's own sheet.

The messages: each call posts `{life: 1, id, op, args}` to the parent and waits for `{life: 1, id, ok,
data | error}`; the ops are `list add update remove get set call jobs run_job`. A refusal rejects with
an `Error` whose message is the Korean reason; the page has already shown it as a toast. Other uncaught
errors and rejections are posted as `op: "error"` (first 300 characters), a toast as `op: "toast"`. The
page's script is deferred and can start after the frame's, and a message posted before it listens is
lost: so the bridge posts `{life: 1, op: "hello"}` at once and every 100 ms until the page answers with
the same message, and holds every call, toast and error until then (sending each once, in order).
Apart from these answers the page sends the frame nothing: a frame is not told that its records changed
elsewhere (the chat added one, a job ran); a screen reads them again the next time it calls `life.list`.

## 6. Server code

An app may have Python code that runs on the life server: it is how an app does real work (watch a
site, gather news, push when something changes). Design: APP_CONTAINER.md 4. The tools the code works
with (`ctx`) are the toolkit's (chapter 21); the kit keeps the code, runs it and schedules it.

```python
# code.py
MAX_CODE_CHARS = 120_000; MAX_ACCOUNT_VALUE = 500
def app_dir(app_id, *, make=True) -> Path         # <home>/apps/<id>, with src/ files/ state/ logs/ unless make=False
def src_dir(app_id, *, make=True) -> Path         # <home>/apps/<id>/src
def code_path(app_id) -> Path                     # src/app.py
def read_code(app_id) -> str | None
def save(app_id, *, code=None, spec=None, screen=None, message="고침") -> str | None   # write what is given, commit
def write_code(app_id, code) -> None              # save(code=...); the one before it stays as app.prev.py
def undo_code(app_id) -> bool                     # swap app.py and app.prev.py, commit
def commit(app_id, message) -> str | None         # git add -A + commit in src/ (made a repository first); the hash
def history(app_id, limit=20) -> list[dict]       # [{hash, when, message}], newest first
def account_filled(member_id, app_id, key) -> bool
def read_account(member_id, app_id, key) -> dict | None      # for the app's code only (ctx.account)
def write_account(member_id, app_id, account, values) -> None   # every field of the account, atomically
def delete_account(member_id, app_id, key) -> bool
def accounts_view(member_id, app) -> list[dict]   # [{key, label, fields, filled}]: never the values
def account_dirs(app_id) -> list[Path]            # every member's folder for the app's accounts
def remove_all(app_id) -> bool                    # the folder and every member's account values, for good
def left_ids() -> set[int]                        # the ids with a folder or account values
def sweep(keep) -> list[int]                      # remove_all for every such id not in `keep`; the ids now clean

# runner.py
ACTION_TIMEOUT = 60
class Running(Exception)                          # the app's code is running now
def kind_of(spec, func) -> str | None             # "action" | "job"
def run(app, func, *, member_id, args=None, test=False, code=None, seed=None, timeout=None) -> dict
def failed(error, **more) -> dict                 # the answer for a run that did not start or finish
def closed(app_id)                                # context manager around removing an app for good

# jobs.py
POLL_SECONDS = 60; MAX_PARALLEL = 3; FAILS_TO_STOP = 3; LOG_TAIL_LINES = 40
INTERRUPTED = "life 서버가 다시 켜지느라 중간에 멈췄어요. ..."   # the error of a run a restart cut short
def in_window(job, now) -> bool
def stopped(runs) -> bool                         # the last three finished runs all failed (INTERRUPTED ones not counted)
def due(app, job, runs, now) -> bool
def run_job(app, job_key, member_id, *, manual=False) -> dict
def jobs_view(app) -> list[dict]                  # [{key, label, every, every_label, when, stopped, last}]
def check_now(pool=None) -> int                   # start what is due; how many
def recover() -> int                              # at the worker's start: end runs left without an end, remove leftover containers
def start_worker(poll_seconds=POLL_SECONDS) -> None   # idempotent daemon thread 'life-jobs-worker'
def stop_worker(timeout=5.0) -> None
```

- **The code** is one module per app: a function per action (`def check_now(ctx, args) -> dict`) and
  per job (`def check(ctx) -> None`), named by the spec's keys. Applying a build (chapter 41,
  `chat/apply.py`) saves the app's source with `save`: the code when there is one, and copies of the
  spec and the screen, so `src/` is the whole app as files (what Claude Code works on, chapter 42).
  Each save is a commit of `src/` (`git` with life's own name; without git the files are written and
  nothing is committed). An app made before 2026-12-11 kept `app.py` in its folder: `app_dir` moves it
  (and `app.prev.py`) into `src/` the first time the folder is used.
- **A run** (`runner.run`) goes in a container when `containers.use_container()` (below), else in a
  process: `python -X utf8 -m life.tools.toolkit.run <request.json>` in the app's folder (no window;
  `LIFE_HOME` and `PYTHONPATH` set), reading `<request>.out.json`. Either way the answer is `{ok,
  result, error, traceback, logs, notifications, records, seconds}`, the code is `src/app.py`, the
  time limit is the job's `timeout` (60 seconds for an action), and it never raises for the code's
  faults: a crash, no answer or the time limit come back as `{ok: false, error}`.
- **In a container** (2026-12-11, docs/APP_CONTAINER.md): `docker run --rm -i` of the app image
  `life-app-base:<hash>` (docker/app-base.Dockerfile: Python, requests, bs4, Playwright with Chromium,
  and the app SDK `src/life_app` only; the hash is of the Dockerfile and the SDK, so an SDK change
  is a new image), or `life-app-<id>:<hash>` built on it the first time when the app's `src/` has a
  `requirements.txt` with `python -m life_app.run`: the request on stdin, the answer as the last line of
  stdout. Mounted: the app's `src/` read only at `/app/src`, its `files/` and `state/`; nothing else
  of the home. No port, no docker socket, `--cap-drop ALL`, `no-new-privileges`, `--memory`
  (`app_memory`, 1g), `--cpus` (`app_cpus`, 1), 512 processes. The code reaches the records, the
  model, push and its accounts through **life's app API** (`api.py`): the runner opens a session
  (a random token; the app, the member, test or not; a `life.tools.toolkit.Ctx` of life's own that
  answers each call the way a run in a process would), passes the token in the environment, and
  closes the session when the container ends (a test run's records come from it). `POST
  /internal/apps/run/<op>` (`records.list|add|update|remove|set`, `ai`, `notify`, `account`) with
  `Authorization: Bearer <token>`: no token or an ended one is 401, a request through the tunnel
  (`Cf-Connecting-Ip`) 403, another app's record 400, an unknown op 404; the session also caps AI
  calls (20) and pushes (10), refuses push in a test run, and has no accounts in a test run.
  `/internal/` is a public prefix of the shell's gate (no login: the token is the credential).
- **Which runtime**: `app_runtime` in life.toml: `auto` (the default: a container when `why_not()` is
  None), `container` (always; a run that cannot is `{ok: false, error: "앱을 컨테이너로 돌리지
  못했어요: ..."}`), `process`. `why_not`: no `LIFE_APP_API` (only `life serve` sets it, to
  `http://host.docker.internal:<port>`, which Docker Desktop routes to this PC's 127.0.0.1; compose.yaml
  sets `http://life:8054` and `LIFE_APP_NETWORK`), the engine does not answer (`docker version`,
  believed for 5 minutes), or the image is not built yet (`prepare` builds it in the background, so
  runs use a process meanwhile). Folders are given to docker as this machine's paths: under
  `LIFE_HOST_HOME` when life itself is in a container.
- **A test run** (`test=True`, the builder's, before the app exists) works in a temporary folder with
  the code given, keeps records in memory starting from the seed (`records` in the answer), collects
  notifications instead of pushing and has no accounts.
- **Jobs.** The worker (registered with `registry.add_worker`; every 60 seconds; three runs at once, one
  per app) runs the due jobs of the apps in use that have code, for the app's owner (their accounts,
  their pushes). `due`: inside `when` (and on a weekday when `weekdays`), not running, `every` passed
  since the last start, not `stopped`. `run_job` notes the run in `job_runs` (`log_tail`: the last 40 log
  lines and the traceback). A job whose last three finished runs all failed is `stopped`: the worker
  leaves it alone, and the scheduled run that made it so pushes the owner once ("<app>: '<job>'을
  멈췄어요") and publishes the event `app.job_stopped` (`app_id`, `job`, `error`; the builder tries to fix
  the app: chapter 42 section 11). A 지금 실행 that succeeds starts it again.
- **A restart** (2026-12-11). No app container stays up: each run is one `docker run --rm` that ends
  with the run, so a restart has nothing to start again. What is kept is the database (`apps.status`,
  `deleted_at`: only apps in use and not deleted have their jobs run, and an archived app's actions
  are refused) and the folders; the images are built again the first time they are missing. Before
  its first check the worker runs `recover`: a run the stopped life left without `finished_at` would
  look running for ever (`due`), so it is ended as failed with `INTERRUPTED`, which `stopped` does not
  count (a restart is not the code's fault); the job is due again at once. Every container life starts
  (app runs, and Claude Code turns of chapter 42) has the labels `life.home=<hash of the home's path>`
  and `life.boot=<this process>`; `containers.clean_up` removes those of this home from another process
  (`docker rm -f`), so a test life on the same docker never touches the real one's.
- **Accounts** (what the code signs in with at an outside site) are a member's own: a shared app's
  code runs with the values of the member it runs for. They are typed into life's own form (the 자동 작업
  · 계정 sheet), kept under `secrets`, and never leave `code.py` except to the app's code
  (`ctx.account(key)`): no page, log, prompt, chat or AI call has them; pages get only `filled`.
  The builder knows the account's key and field names, nothing more.
- **While an app is removed for good** (`runner.closed(app_id)`, section 9): `Running` is raised when a
  real run of it is in flight in this process, and until the block ends no run of it starts (`run`
  answers "그 앱을 찾을 수 없어요."). `start_job_run` keeps no row for an app that is gone.

## 7. An app as a project

Many apps are projects that end (a wedding, a move, a trip). While one runs, life shows what is coming
and how far along it is, reminds the owner of its dates, and finds benefits that go with it.
`project.py` is pure code over a spec and its records, no model calls: the spec has no "status" or
"due" marker, so the code reads an app the way a person would.

```python
DONE_WORDS = ("완료", "끝", "마침", "마무리", "취소", "했음", "다녀옴", "종료")
NOT_DONE_PREFIXES = ("미", "안", "못")      # 미완료, 안 함, 못 함
DONE_LABEL_WORDS = ("완료", "했", "끝", "마침", "다녀")
DUE_LABEL_WORDS = ("마감", "까지", "기한", "예정")
REMIND_DAYS = (0, 1, 3, 7); UPCOMING_DAYS = 7; OVERDUE_DAYS = 30; TITLE_CHARS = 40
STOP_WORDS = {"앱", "기록", "관리", "준비", "노트", "스케줄", "일정", ...}   # name words that say nothing
def done_rule(coll) -> dict | None            # {key, values} that mark a record done
def is_done(rule, values) -> bool
def due_field(coll) -> str | None
def title_of(coll, values) -> str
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
def mentions(spec, text) -> bool
def relates(spec, *texts) -> bool
```

- `done_rule`: the first choice field with options that say done (an option containing one of
  `DONE_WORDS`, spaces ignored, that does not start with one of `NOT_DONE_PREFIXES`) and at least one
  option that does not; else the first bool field whose label has one of `DONE_LABEL_WORDS` (done =
  true); else none. A collection without a rule has no progress and no late records (any past day
  would count otherwise), but its coming dates still show.
- `due_field`: the first date field whose label has one of `DUE_LABEL_WORDS`, else the first date field.
  Single collections (one record of basic facts) are left out of dates and progress.
- `title_of`: the first text field with a value (required ones first), else the first shown value that
  is not a date or time, else the collection label; cut at 40 characters.
- `overdue`: past due by 1–30 days, not done, where done can be told. `upcoming`: due today to 7 days
  on, not done. `progress`: done and all records over the collections with a rule; None when there is
  none or no records. `week`: records with a rule that are done and changed in the last 7 days
  (`updated_at`), plus the counts of upcoming and overdue.
- `facts`: `기간` (`<created day> ~ <today> (N일)`), then per collection: a single one's money fields
  with a value (`<label> · <field>`), another's count (`N건`, `(완료 N건)` when it has a rule) and the sum
  of each money field (`<label> · <field> 합계`).
- `terms`: the spec's `keywords`, then each word of its name (split on spaces and `·,/()-_`) of 2 or more
  characters that is not in `STOP_WORDS`. `mentions`: any term is a substring of the text. `relates`:
  the same over a benefit's title, aliases and summary.

The builder's prompt asks for keywords and, for an app that is a project, for a due-day label with
"까지" or "마감" and a status choice with "완료", so these rules find them. Who reads this: the home and
the master briefing and the morning push (chapter 40; an app's `remind` switch takes its dates out of the
push), the related benefits (chapter 30), the chat and the nudges (chapters 41, 43).

## 8. Finishing

Finishing ends a project with a summary: the app is archived, its page shows the summary above the
archived notice, and the chat still answers from its records.

```python
# finish.py
FINISH_RECORD_CHARS = 40_000; SUMMARY_HIGHLIGHTS = 6
SUMMARY_KEYS = ("title", "summary", "highlights", "facts", "written_on")
def draft(me_conn, app, message, profile, provider) -> dict   # the proposal; nothing is stored
def apply(me_conn, app_id, proposal) -> bool                  # archived with the summary; False: not in use
```

- `draft`: the numbers are worked out by code (`project.facts`), the words by the model (prompt `finish`,
  schema `finish.json`, task `finish`, tier `normal`: the app's head and fields, the facts, every record
  oldest first cut at 40,000 characters, the owner's message), and the profile values the end changes (a
  wedding done: married), each quoting the records or the owner's words (`clean_values`). It returns
  `{app_id, app_name, icon, color, title (≤ 40), summary (≤ 600), highlights (≤ 6 of ≤ 80), facts,
  written_on, values}`; each value carries `source: "finish"`.
- `apply`: `repo.finish_app` with the `SUMMARY_KEYS` of the proposal, when the app is still in use.
  Setting the ticked profile values is the caller's.
- **It is a chat turn** (chapter 41): the owner says the project is over ("결혼 준비 끝났어, 마무리해줘"),
  the chat calls `draft`, shows the card with the profile values ticked, and 적용 calls `apply`. The app
  menu's 마무리하기 (정리하고 보관) is a link that opens the chat with "<name> 마무리해줘". It stays a link
  on purpose: the draft is a model call, and its card (the summary, the profile values to tick) is the
  chat's. There is no finish action and no finish route in the kit.
- 되살리기 makes a finished app active again; the summary stays and is replaced at the next finish.

## 9. Archiving, deleting, purging

Four ways an app leaves use. All but the last can be taken back:

| Step | Who | What happens | Back |
|---|---|---|---|
| 보관하기 (`app.archive`) | any member who sees the app | `status='archived'`: no longer among the apps in use, listed in 설정 → 보관한 앱; its page is the basic screen without forms; its jobs stop | 되살리기 (`app.activate`) |
| 마무리 (section 8) | through the chat | archived, with `finished_at` and the summary | 되살리기 |
| 지우기 (`app.delete`) | its maker; an archived app only | `deleted_at` set: out of every list and page; the records stay and the chat still finds them | 설정 → 지운 앱 → 보관함으로 되살리기 (`app.restore`) |
| 완전히 지우기 (`app.purge`) | its maker; in any state | the app, its records, the runs of its code, its folder and every member's account values for it are gone | none |

**완전히 지우기** is in the app's own menu (for the maker; an app in use or archived) and in 설정 → 지운 앱
(a deleted app has no page). Either way the member types the app's name, and the request is
`POST /api/apps/{id}/purge {name}`. The menu opens a sheet (`LifeUI.sheet`) with what will go
(`actions.purge_warning`: "‘<name>’ 앱과 기록 N건[, 앱 코드와 저장한 계정]을 모두 없애요. 채팅에서도 더는 찾을
수 없고 되돌릴 수 없어요.") and a name input; 완전히 지우기 stays disabled until the input is the name; then a
toast and the home. What the action does, in order:

1. the app in any state (`get_app(..., deleted=None)`), 404 when the member cannot see it, 403 "앱을 만든
   사람만 할 수 있어요." for anyone but its maker; 400 unless the typed name is the app's (the core's check);
2. `runner.closed(app_id)`: 409 "이 앱의 자동 작업이나 기능이 지금 실행되고 있어요. 끝난 뒤에 다시 해 주세요."
   while its code runs; no run of it starts until the end;
3. `repo.purge_app`: the records, the `job_runs` and the app row, in one commit;
4. `code.remove_all`: the folder (code, the one before it, files, state, logs) and every member's
   account values for the app. A file some program holds open stays (logged) and goes when life
   starts again (below). Nothing of another app is touched;
5. `events.publish("app.purged", member_id, app_id, name)`, for domains that keep something by app id.

Step 3 is one transaction. Step 4 is repeated at the server's start: `actions.sweep_purged`
(`registry.on_startup`) removes the folder and the account values under every id that is the id of no
app at all (`code.sweep(repo.app_ids(family))`), so account values never outlive a purge for long.
Only ids without an app row are touched: an archived or deleted app keeps everything.

## 10. Actions

What is done to an app as a whole is written once in `actions.py` (ground rules 4) and reached two
ways: the screen's routes of section 11 call `actions.run(ctx, key, args, typed=...)` and keep their
addresses and answers; the chat offers the same keys with `source="chat"`. A function never trusts its
caller: an app the member may not see reads as missing (404 "그 앱을 찾을 수 없어요."), and who may and in
which state is checked inside.

| Key | Params | Confirm | Checks | Returns |
|---|---|---|---|---|
| `app.archive` | `app_id` | card | an app the member sees, not deleted | `{app_id, name, status: "archived"}` |
| `app.activate` | `app_id` | card | the same | `{app_id, name, status: "active"}` |
| `app.delete` | `app_id` | card | 403 unless the maker ("앱을 만든 사람만 지울 수 있어요."); 409 unless archived ("보관한 앱만 지울 수 있어요. 먼저 보관해 주세요.") | `{app_id, name, kept}` (records kept) |
| `app.restore` | `app_id` | card | a deleted app; 403 unless the maker | `{app_id, name}` |
| `app.purge` | `app_id` | type_name: the app's name | any state; 403 unless the maker; 409 while its code runs | `{app_id, name, removed}` (records removed) |
| `app.share` | `app_id`, `shared` bool | card | 403 unless the maker ("앱을 만든 사람만 바꿀 수 있어요.") | `{app_id, name, shared}` |
| `app.remind` | `app_id`, `on` bool | card | an app in use | `{app_id, name, remind}` |
| `app.undo` | `app_id` | card | an app in use; 409 "되돌릴 이전 설계가 없어요." | `{app_id, name}` |
| `app.job_run` | `app_id`, `job_key` str | card | an app in use; 400 "이 앱에 그런 자동 작업은 없어요." | `{ok, error, result, logs}` (the last 20 log lines) |
| `app.account_set` | `app_id`, `key`, `values` object | secret | 400 "이 앱에 그런 계정은 없어요."; 400 with what is wrong with the values | `{app_id, name, key}` |
| `app.account_delete` | `app_id`, `key` | secret | 404 "그 계정을 찾을 수 없어요." | `{app_id, name, key}` |

- Every action has `label`, `describe` (the card's line, e.g. "‘결혼 준비’ 앱을 보관해요. 기록은 그대로 남고
  설정에서 되살릴 수 있어요.") and `help` (for the chat's model: when to pick it). `describe` runs the
  action's own checks of who may and in which state, so the card of something that would be refused is
  refused already; what only the run can tell (nothing to undo, the code running) is said then.
- The two account actions are `secret`: the chat cannot run them (403 "이 일은 화면에서 직접 해 주세요.")
  and no value passes through a prompt. `actions.describe` gives the screen instead: `url`
  `/apps/{app_id}#accounts` (the page opens its 자동 작업 · 계정 sheet at once) and "‘<name>’ 앱의 계정은 앱
  메뉴의 ‘자동 작업 · 계정’에서 직접 넣거나 지워 주세요.". Of their arguments the chat reads `app_id` alone
  (`ACCOUNT_APP`, a `Param(where=True)`: it says whose screen): the catalog lists no other, and
  whatever else the model sends is dropped unread. `key` and `values` are optional only so that the
  address can be asked with the app alone.
- What an action says in the chat once it is done (`outcome`, chapter 10): `app.activate` gives the
  app's page as `url` (열어 보기); `app.job_run` says nothing more when the run went well, and for a
  run that failed "돌려 봤지만 끝까지 가지 못했어요. <the error, 200 characters>" with
  `/apps/{app_id}#accounts` (the sheet shows the run and its lines). The others say "했어요.".
- `app.undo` swaps the spec and the screen with the pair before and takes the code of the source's
  version before (`code.file_at(app_id, "HEAD~1", "app.py")`), saved as a new version "되돌림"; doing it
  again comes back.
- `app.job_run` runs for the member who asks (their accounts, their pushes).
- The core publishes the event `action` after each one; `app.purge` also publishes `app.purged`.

Not actions, on purpose: the records (`/records*`, `/single/*`: the chat proposes record changes on
cards of its own, through the same `store` functions as the screens), `/call/{func}` (what an app's own
screen does through `life.call`), `/links/{n}` (the basic screen's 프로필에 넣기), and finishing (section 8).

## 11. Pages and API

Pages (a session is needed like for any page; 404 page "그 앱을 찾을 수 없어요." for an app the member
cannot see or a deleted one):

- `GET /apps/{id}`: the app's own screen in a frame (page `app_screen`) when it has one, is in use, and
  neither `?view=basic` nor `?edit=` is given; else the basic screen (page `app`), where
  `?edit=<record id>` fills the form with that record to change it. Both are React pages
  (`server.page`): `routes.app_bar` gives what the bar draws (the app's id, name, status, 알림, 같이 쓰기,
  whether there is a design to go back to; its colour and icon; whether it has code; the menu's links;
  who may purge and the purge's words), the basic screen adds its sections (the rows without their raw
  values; `by` names who wrote a record of a shared app), the link suggestions and the `describe` lines,
  and the screen page adds the frame's `sandbox` and `version`.
- `GET /apps/{id}/frame`: the frame document (section 5); 404 when the app has no screen.

JSON API (every non-GET request carries `X-Life: 1`; a refusal is `{error}` with the status):

| Address | Body | Answer |
|---|---|---|
| `GET /api/apps/{id}/records?collection=` | | `{records: [record_view]}` of that collection (the first when omitted), newest first; 400 for an unknown collection |
| `POST /api/apps/{id}/records` | `{collection?, values}` | `{ok, id, record}` through `store.add` (a single collection merges into its one record); 400 `{error}`; 404 unless the app is in use |
| `POST /api/apps/{id}/records/{rid}` | `{values, merge?: bool}` | `{ok, record}` through `store.update`; with `merge` only the given fields change and null empties one |
| `POST /api/apps/{id}/records/{rid}/delete` | | `{ok}`; 404 "그 기록을 찾을 수 없어요." |
| `GET /api/apps/{id}/single/{collection}` | | `{values, id}` of a single collection's record (`{}` and null when none) |
| `POST /api/apps/{id}/single/{collection}` | `{values}` | `{ok, record}` through `store.set_single`; 400 for a collection that is not single |
| `POST /api/apps/{id}/call/{func}` | `{args}` | `{ok, result}`: one of the spec's actions, run now for the member; 400 "이 앱에 그런 기능은 없어요."; 500 with the code's error |
| `GET /api/apps/{id}/jobs` | | `{jobs: jobs_view, has_code}` |
| `POST /api/apps/{id}/jobs/{key}/run` | | `app.job_run`: `{ok, error, result, logs}` |
| `GET /api/apps/{id}/accounts` | | `{accounts: [{key, label, fields, filled}]}` for the member |
| `POST /api/apps/{id}/accounts/{key}` | `{values}` | `app.account_set`: `{ok}` |
| `POST /api/apps/{id}/accounts/{key}/delete` | | `app.account_delete`: `{ok}` |
| `POST /api/apps/{id}/status` | `{status}`: `"active"` or `"archived"` | `app.activate` / `app.archive`: `{ok}`; 400 for another status |
| `POST /api/apps/{id}/delete` | | `app.delete`: `{ok, kept}` |
| `POST /api/apps/{id}/restore` | | `app.restore`: `{ok}` |
| `POST /api/apps/{id}/purge` | `{name}` | `app.purge`: `{ok, removed}`; 400 "앱 이름을 그대로 적어 주세요." unless `name` (trimmed) is the app's name |
| `POST /api/apps/{id}/share` | `{shared: bool}` | `app.share`: `{ok, shared}` |
| `POST /api/apps/{id}/remind` | `{on: bool}` | `app.remind`: `{ok, remind}` |
| `POST /api/apps/{id}/undo` | | `app.undo`: `{ok}` |
| `POST /api/apps/{id}/links/{n}` | | `{ok, value, profile_hash}`; sets the profile value of link `n` to its total of now (`source='app'`) |

A new button may also call the generic `POST /api/actions/{key}` (`Life.act`); there the wrong name for
a purge reads "이름을 그대로 적어 주세요." (the core's words).

Registered at import of `routes.py`: the 설정 sections `archived` (order 100: 보관한 앱, each a link to its
page) and `deleted` (order 110: 지운 앱, per app "<date>에 지움 · 기록 N건", and for its maker 보관함으로
되살리기 and a 완전히 지우기 fold that wants the name typed), both drawn by `ui/apps.section.tsx`; the
worker `jobs.start_worker`; the report provider `report.build_all`.

## 12. What the pages do: `ui/`

Each page is a React page (`definePage`, chapter 12). After a change it calls `refresh()` (once the busy
button is free again) or `go(url)`. Neither page sets `live: false`: a refresh underneath breaks nothing
here (the shell holds it back while a sheet is open or a field has focus), and a redraw keeps the
app's frame as it is.

- **`appbar.tsx`**. `AppBar` draws the bar and its menu (section 4). `usePanels()` is one call of a
  panel (the menu, a notice, a list of records: `data-app-panel`): asked first where it needs to be
  (`confirm`), busy while it runs, a refusal shown in that panel's error line, then the page again;
  the menu closes once its call is done. `openCodeSheet(appId, name)`: the 자동 작업 · 계정 sheet lists
  the jobs (every, the last run, 지금 실행, and 고치기 to the chat when the last run failed or the job
  stopped) and the accounts (넣기 / 바꾸기 / 지우기; the values go in a second sheet and straight to
  `/accounts/{key}`); after an account changed the sheet closes and the page is drawn again, or the
  sheet opens again when the page was opened as `#accounts` (which opens it by itself). The 완전히
  지우기 sheet wants the app's name typed before its button works, posts `/purge {name}` and goes home.
  Sheets are `core/web/ui/sheet.tsx` `openSheet`: a LifeUI sheet whose body (and foot) React draws.
- **`app.page.tsx`**. A record form per collection holds what is typed; it posts to `/records`,
  `/records/{id}` or `/single/{collection}` (a single form sends emptied fields as null), then goes back
  to `?view=basic` (a new record's form starts empty again). 지우기 of a row, 프로필에 넣기 and 되살리기 are
  panel calls; 앱 지우기 asks, posts `/delete` and goes home.
- **`app_screen.page.tsx`** draws `AppFrame` (below) and the error banner: an error the screen reports
  shows with 기본 화면으로 보기 and 채팅으로 고치기, whose link takes the first error of the screen with it
  ("화면 오류 \"…\" 고쳐줘"); another `version` hides it.
- **`frames.tsx`** answers the frames' `window.life` calls. One `message` listener on `window` while a
  frame is attached; only messages whose `source` is an attached frame's own window are answered:
  `hello` with `hello`, the ops from the frame's backend, `toast` with a toast, `error` to `onError`; a
  refusal is toasted as well as returned.
  - `AppFrame({appId, version, onError})`: answered by `serverBackend(appId)` (the JSON API of section
    11; `update` merges). A new `version` loads the same element again; the same version leaves it be.
  - `PreviewFrame({turnId, ...})` (the chat's build cards): `memoryBackend(turnId, seed, collections)`,
    the starter records in memory, ids from 1; values checked by `POST /api/chat/{turn}/check`; `call`
    and `run_job` are a test run of the build's code (`POST /api/chat/{turn}/call/{func}`, with a toast
    "미리보기라 시험으로 돌렸어요."), `jobs` is empty; an unknown collection is refused; nothing is stored.
- **`apps.section.tsx`**: 보관함으로 되살리기 posts `/restore`; the purge form's button works while the
  input is the app's name and posts `/purge {name}`; then the page is drawn again.
- Rows that come and go carry `data-key`: a record row (`row.id`), a link notice (`link-<index>`), the
  rows of 보관한 앱 and 지운 앱 (the app's id).

Tests: `tests/tools/appkit/test_pages_pressed.py` presses the pages in Chromium (a record added and
deleted, 보관하기 and 되살리기, 완전히 지우기 wanting the name, 자동 작업 · 계정 with an account put in, the
screen answered through the bridge and its error banner).

## 13. An app as text

`describe.py`: an app for a prompt (the chat's, the finish's): its head, its collections and fields, the
newest records, and the sums that code counts, so totals are right however many records there are.

```python
RECORDS_IN_PROMPT = 30; APP_TEXT_CHARS = 12000; GROUP_LINES = 24; SUMMARY_MONTHS = 3
def app_head(app) -> str                   # "- [앱 3] 💍 결혼 준비: 일정과 예산"
def app_body(app, rows) -> list[str]       # per collection: key, kind, fields, summary_lines, the newest 30 records
def cut_app(text) -> str                   # at most 12,000 characters per app
def apps_text(apps, records=None) -> str   # every app (records: {app id: rows}), or "없음"
def summary_lines(coll, recs) -> list[str] # "전체 합계(코드가 셈, N건): ..." and "최근 달마다(코드가 셈): ..."
def sums_text(coll, recs) -> str           # each number and money field: its sum and how many
def grouped(coll, recs, key_of, newest_first) -> list[str]   # "<key> N건 <sums>" per group, at most 24
def record_day(coll, rec) -> str | None    # its date field, else the day it was written
def day_of(value) -> str | None
```

The `[앱 N]` of `app_head` is the app's id: it is what the chat's model puts in an action's `app_id`.
The text of `spec.describe` (section 3) is for people; this one is for models.

## 14. Tests

`tests/tools/appkit/`: `test_spec.py` (specs, record values, the basic screen's sections and forms, profile
links), `test_screen.py` (the screen guard, the frame document, the bridge's and the page script's
texts), `test_screens_web.py` (the app pages, the frame, the records API, the frame's version, the
keyed rows, the page-script rules), `test_project.py` and `test_projects_web.py` (due days, progress;
archiving, finishing, deleting, restoring, purging on the pages), `test_code.py` and `test_code_web.py`
(code files, accounts, the runner with real processes, jobs and the worker's rules, a restart's
unfinished runs, their API),
`test_app_container.py` (the container's side stood in for here, calling the app API through the test
client: a real run and a test run reach life only through their session; what the API refuses; the
docker line and its labels; removing only this home's leftovers; the runtime setting; the SDK alone without life, and old code's imports; `src/` and its
history),
`test_actions.py` (every action both ways: through its route and through `actions.run(...,
source="chat")`; who may; the purge leaving nothing; an id used again). Pages and API together with the
other domains: `tests/web` (the shell's).

## 15. Not built, and known gaps

- APP_CONTAINER.md 3.2: the app store and copying an app (`apps.listed`, `origin_id`, `origin_version`,
  `/apps/store`), the storage page (`/apps/storage`). A copy will be a new app id with its own `src/`,
  `files/` and `state/` and no container of its own to keep up; an app's own image is named by app id
  today (`life-app-<id>:<hash>`), so a copy with a `requirements.txt` builds its own (from cached layers); 4.2: `ctx.browser` is there since 2026-12-10 (chapter 21 3.9).
- The frame bridge has no page-to-frame message, so an open screen does not follow records that change
  elsewhere until it reads again.
- References by app id that other domains keep (chat cards, push links, the home's icon order) are
  not removed with the app: they point at nothing (ids are never given again, section 2), and a domain
  that wants them gone listens to `app.purged`.

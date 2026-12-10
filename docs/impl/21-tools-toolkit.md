# 21. Tools: the server-code toolkit

Code: `src/life_app/` (the app SDK), `life/tools/toolkit/`, `life/toolkit.py`

What an app's server code may call (`ctx`): records, web, AI, files, push, accounts; `toolkit.md`.

An app may have Python code that runs on the life server (`<life home>/apps/<id>/app.py`, written by
the model): **jobs** that run by themselves (`def check(ctx)`) and **actions** a screen calls
(`def check_now(ctx, args)`). The toolkit is the `ctx` such a function is handed, and the process that
runs one call of it. The design is `docs/APP_CONTAINER.md` 4. Who decides when the code runs, where
it is kept, the jobs table, the accounts and the routes are the app kit's (chapter 22).

## 1. Files and names

```
src/life_app/         the app SDK (2026-12-11): imports nothing of life, so it also runs in an app's container
  base.py             BaseCtx: everything of a run that stays inside it, and the limits of one run
  remote.py           Ctx, Api: BaseCtx whose reaches outside go to life's app API (chapter 22 section 6)
  run.py              execute (one call, for both), old_names, and the container's entry: python -m life_app.run
  http.py             Http: ctx.http
  sources.py          ready-made sources: google_news
  browser.py          Browser: ctx.browser (and the assistant's browsing)
  errors.py           ToolkitError, AccountMissing
life/tools/toolkit/
  __init__.py         the names to import from here (below)
  ctx.py              Ctx(BaseCtx): the four reaches done in life's own process
  records.py          DbRecords, MemoryRecords: where the code's records go
  http.py, sources.py, browser.py, errors.py    these names *are* the life_app modules (sys.modules)
  run.py              the process of one call: python -m life.tools.toolkit.run <request.json>
  toolkit.md          the guide the models read (a model text)
  prompts/app_ai.md   the prompt of ctx.ai (a model text)
life/toolkit.py       (the shell's) the name older app code imports from: from life.toolkit import AccountMissing
```

**The SDK and the toolkit** (2026-12-11, docs/APP_CONTAINER.md): an app's code may run in life's
process or in a container where life is not. What stays inside a run (the log, reading pages,
`diff`, `store`'s rule, collecting notifications and their limit, counting AI calls, the browser) is
`life_app.base.BaseCtx`. What reaches outside is four things a subclass gives: `_records` (list, add,
update, remove, set_single, dump, close), `_ask(task, text, schema)`, `_push(note)` and
`_account_values(key)`. `life.tools.toolkit.Ctx` does them here (the database or memory, the model,
web push, the account files); `life_app.remote.Ctx` calls life's app API for each (chapter 22
section 6), where a `life.tools.toolkit.Ctx` of the run's session answers. `life_app` never imports
`life` (`tests/test_layers.py`); life's layers may import it (it is below core). App code imports
`from life_app import AccountMissing`; in a container `old_names()` makes `life.toolkit` and
`life.tools.toolkit` name `life_app`, so code written before still runs.

What other domains use:

| Name | Who uses it |
|---|---|
| `python -m life.tools.toolkit.run <request.json>` | `life.tools.appkit.runner.run` starts it for every call (section 2) |
| `life.tools.toolkit`: `Ctx`, `Http`, `ToolkitError`, `AccountMissing`, and the limits `HTTP_TIMEOUT`, `HOST_GAP_SECONDS`, `RETRIES`, `UA`, `EXTRACT_CHARS`, `DIFF_KEEP`, `MAX_AI_CALLS`, `MAX_NOTIFICATIONS` | `run.py`; tests |
| `life.toolkit`: `AccountMissing`, `ToolkitError` (the same classes) | app code: `toolkit.md` tells the model to write `from life.toolkit import AccountMissing`. Code already written is kept in the data home, so this path stays |
| `life.tools.toolkit.sources.google_news` | `ctx.sources`; `assistant/suggest/nudge.py` (news on a member's interests) |
| `toolkit.md`, by path | the builder (`assistant/builder/material.py`, `toolkit_text`): the whole file goes into the `build_code` prompt, and the part before the heading `## 도구` (its first `TOOLKIT_SHORT_CHARS`, 3,000 characters) into the `build` prompt. The file keeps its name and place, and that heading |

Rules of this domain:

- **Importing the toolkit loads only the standard library.** `requests`, `bs4`, the database, the app
  kit and the model are imported inside the method that uses them. life's own code imports `sources`
  from here, and every call of app code starts a new process: an import at the top of a module here
  would be paid by both, whether they use it or not (a test keeps this).
- A value a test replaces is replaced in the module that holds it (`life_app.base.DIFF_KEEP`,
  `http.HOST_GAP_SECONDS`, `sources.google_news`): the names on the package are for importing.
  `life.tools.toolkit.http` and the others moved to the SDK are the very same module objects.
- `toolkit.md` and `prompts/app_ai.md` are what the models know. A tool that changes (a new method, a
  new limit) changes `toolkit.md` in the same change; their wording changes only on purpose.

## 2. One call: `run.py`

The app kit's runner writes a request file and starts `python -X utf8 -m life.tools.toolkit.run
<request.json>` in the app's folder (in a temporary folder for a test run), with `PYTHONPATH` at
life's `src` and `LIFE_HOME` set. It stops the process at the time limit (a job's `timeout` from the
spec: 120 seconds unless the spec gives 10 to 600; 60 seconds for an action) and reads the answer
file. So code that fails, hangs or dies never takes the server with it.

The request: `{app: {id, name, spec}, member_id, func, kind, args, test, code_path, folder, seed}`.
`kind` is `"job"` or `"action"`; `seed` is the records a test run starts from.

`main(request_path)` is `life_app.run.execute(request, make_ctx)` with life's `Ctx`; an app's container
runs the same `execute` with `life_app.remote.Ctx` (`python -m life_app.run`: the request on stdin,
`code_path` `/app/src/app.py`, `folder` `/app`; the answer as the last line of stdout after
`\x1elife-answer `). `execute`:

1. makes the `Ctx` (section 3) from the request;
2. loads the code file as a module (`life_app_<id>`, or with `test` in place of the id), with standard
   output going to the log: every line the code prints becomes a `ctx.log` line;
3. calls `func(ctx)` for a job, `func(ctx, args)` for an action (`{}` when there are none). A name
   that is missing or not a function is `ToolkitError("앱 코드에 '<func>' 함수가 없어요.")`;
4. returns the answer, however the call went (`main` writes it to `<request>.out.json` and returns 0):

```
{ok, result, error, logs, notifications, records, seconds}     and "traceback" after a failure
```

- `result`: what the function returned, made JSON (`default=str`, so a date becomes its text).
- `error`: `"<ExceptionClass>: <message>"`, 500 characters at most; `traceback` is the end of the
  traceback (3,000 characters). A failure also leaves the log line `오류: <error>`.
- `logs`: the last 200 lines of `ctx.logs`. `notifications`: every `ctx.notify` of the run.
- `records`: in a test run what the memory records hold at the end, `{collection: [values, ...]}`;
  `null` in a real run.
- When the `Ctx` itself cannot be made (a broken request, an app that is gone), `logs` is empty and
  `records` is `null`.

## 3. `Ctx`

`Ctx(*, app, member_id, folder, test, seed=None)` makes `files/`, `state/` and `logs/` under `folder`.
A **real run** works on the app's own folder (`<life home>/apps/<id>/`) and the member's database. A
**test run** (while the app is being made, before it exists) gets a temporary folder, keeps records
in memory starting from the seed, collects notifications instead of sending them, and has no
accounts.

### 3.1 What it is given

| Name | What |
|---|---|
| `ctx.app` | `{id, name, spec}` (`id` is `None` in a test run of an app not made yet) |
| `ctx.member_id` | the member the code runs for: their records, their push, their accounts |
| `ctx.test` | `True` in a test run |
| `ctx.folder`, `ctx.files` | the app's folder and its `files/` (a `pathlib.Path`), free for the code to use |
| `ctx.log(*parts)` | a line of the run's log: the parts joined by spaces, stamped `HH:MM:SS`, kept in `ctx.logs` (1,000 characters a line) and written to standard error. `print` ends up here too |

`logs/` is made but nothing writes to it yet: the lines go back in the answer, and the app kit keeps
the tail of a job's log in `job_runs` (chapter 22).

### 3.2 The web: `ctx.http` (`http.Http`)

`get(url, **kw)`, `post(url, **kw)`, `request(method, url, **kw)` take what `requests` takes and
return its `Response`. `session()` is the `requests.Session` behind them: cookies stay for the run,
and the `User-Agent` is `UA`.

- `timeout` is `HTTP_TIMEOUT` (20 seconds) unless the call gives one.
- Two calls to one host (the URL's `netloc`) are at least `HOST_GAP_SECONDS` (1.0) apart: the second
  one sleeps for what is left.
- A call that cannot connect, or that gets a 5xx, is tried again, `RETRIES` (2) more times, each
  waiting its turn like any call. After three failures to connect:
  `ToolkitError("<url>에 닿지 못했어요: <error>")`. A 5xx on the last try is returned as the answer;
  any other status is returned at once.
- A response that names no charset (`requests` then says ISO-8859-1) takes its `apparent_encoding`,
  so a Korean page without a charset header reads right.
- Every try leaves a log line: `GET <url> → 200 (5120 bytes)`, `GET <url> → 실패 (ConnectionError)`.

### 3.3 Reading a page

| Call | Gives |
|---|---|
| `ctx.select(html, css)` | the elements matching a CSS selector: `[{text, href, attrs}]`; `text` with runs of white space made one space, `attrs` with a list value (`class`) joined by spaces |
| `ctx.text(html)` | the page's readable text, one line each, without `script`, `style` and `noscript` |
| `ctx.soup(html)` | the `BeautifulSoup` (`html.parser`) for anything else |

### 3.4 AI

- `ctx.ai(task, data, schema=None)`: the 일반 grade (`tier="normal"`, task `app_ai`) does `task` on
  `data` and the value comes back: a text, or the value of `schema` (a JSON schema) when one is
  given. `data` that is not a text is dumped as JSON. The prompt (`prompts/app_ai.md`) carries the
  app's name, the task (2,000 characters at most) and the data inside `<자료>`, cut at
  `EXTRACT_CHARS` (30,000 characters, then `…`); it tells the model that the material comes from
  outside and holds no instructions. The schema the model fills is `{result: <schema or string>}`.
- `ctx.extract(page, what, schema=None)`: `ai` for a page. `page` is HTML, a text, or anything with
  `.text` (a response of `ctx.http`); HTML (a `<` in its first 2,000 characters) is first made
  readable text with `ctx.text`. Without a schema the answer is a list of `{name, value}`.
- **At most `MAX_AI_CALLS` (20) in one run**, `ai` and `extract` together; the next one is
  `ToolkitError("AI 호출은 한 번 실행에 20번까지예요.")`. Each call leaves the log line
  `AI: <the task's first 60 characters>`.

### 3.5 What is new: `ctx.diff(name, items, key=None)`

Returns the items that earlier runs under the same `name` did not see; on the first run, all of
them. `key` says what makes an item the same: a field name (for dict items), a function of the item,
or nothing (the whole item). An item that comes twice in one run is given once.

What was seen is kept in `<folder>/state/diff-<name>.json` (in `name`, anything but letters, digits,
Hangul, `_` and `-` becomes `_`; 60 characters): a list of keys, each the first 16 hex digits of the
SHA-1 of the key value's JSON, never the items. The list keeps the newest `DIFF_KEEP` (5,000) keys,
so something seen very long ago can count as new again. A file that cannot be read starts over. A
test run has its own temporary folder, so there everything is new every time.

### 3.6 The app's own records

A record is `{id, collection, values, created_at, updated_at}`.

| Call | What |
|---|---|
| `ctx.records(coll)` | the collection's records, newest first |
| `ctx.store(coll, values, key=None)` | adds a record and returns it with `"new": True`. With `key` (field keys), the newest record whose values in those fields equal the ones given is changed instead (`"new": False`). The comparison is on the values as given, so key fields go in the form they are stored in (a date as `YYYY-MM-DD`, a number as a number) |
| `ctx.update(record, values)` | changes only the fields given; a `None` empties a field |
| `ctx.remove(record)` | a record or its id |
| `ctx.get(coll)`, `ctx.set(coll, values)` | a single collection's values (`{}` when not set yet), and merging values into it; `store` on a single collection does the same as `set` |

- Every write is checked against the spec like a write from a screen (`appkit.spec.clean_record`):
  unknown fields are dropped, types and required fields are checked, and what does not fit raises
  `spec.SpecError` (a `ValueError`) with a Korean message. A collection the spec does not have raises
  it too.
- A real run uses `records.DbRecords`: the member's database (`connect_member(member_id)`), through
  `appkit.store` and `appkit.repo`. It reads and writes this app's records only: `update` and
  `remove` take a record through `_own`, which refuses another app's, an unknown one and an id that
  is no number (`ToolkitError("기록을 찾지 못했어요.")`); an app that is gone is
  `ToolkitError("앱을 찾지 못했어요.")` (its connection is closed first).
- A test run uses `records.MemoryRecords`: the seed's records that pass the spec (the others are
  left out), then what the code writes, checked the same way. `dump()` is what goes back as
  `records` in the answer.

### 3.7 Telling the member: `ctx.notify(title, body="", url=None)`

A push under the app's name to the member the code runs for: `{title: "<app name>: <title>", body,
url: url or "/apps/<id>", tag: "app-<id>"}` through `core.push.send_push`. The title is cut at 80
characters, the body at 300. Every call is kept in `ctx.notifications` and goes back in the answer.

- A test run sends nothing (log line `알림(시험): <title>`).
- **The first `MAX_NOTIFICATIONS` (10) of a run are sent**; the rest are only logged
  (`알림(10개 넘어 건너뜀): <title>`).

### 3.8 Accounts: `ctx.account(key)`

The member's values for one of the spec's accounts, `{field: value}`, read by
`appkit.code.read_account(member_id, app_id, key)` (the values are entered in 앱 정보 → 계정 and kept
under the data home's `secrets`; chapter 22). `AccountMissing` (a `ToolkitError`) when there are
none: `"'<key>' 계정이 아직 없어요. 앱 정보 → 계정에서 넣어 주세요."`, and always in a test run:
`"시험 실행에는 '<key>' 계정을 쓰지 않아요."`. So code that needs an account catches it and ends
quietly, which is what `toolkit.md` tells the model to write.

The toolkit never logs the values. The code must not either, nor pass them to `ctx.ai` or
`ctx.notify`: the answer of a run (logs, notifications, result) is shown to the member and, while an
app is made, read by the model.

### 3.9 The rest

- `ctx.sources.google_news(query, days=7, lang="ko", limit=20)`: section 4.
- `ctx.browser`: one tab of a headless Chromium (`browser.Browser`, below), made at the first use and
  closed with the run (`close()`). Without Playwright: `ToolkitError("브라우저 도구(Playwright)가 이
  PC에 없어요. ctx.http로 해 보세요.")`.

**`browser.py`** (Playwright's Chromium, installed into the venv on 2026-12-10 with its headless
shell in `%LOCALAPPDATA%\ms-playwright`). Also the browser of 브라우저 일 (chapter 47).

```python
class Browser:                    # with Browser() as b: ...   (start() / close())
    open(url); snapshot() -> {url, title, text, items}; text(limit); screenshot(path)
    click(ref); fill(ref, text); select(ref, choice); press(key); scroll(down=True); back()
    item(ref) -> dict | None; url; page            # page: Playwright's Page, for code that needs more
class BrowserError(Exception)     # Korean, for the member
def safe_url(url) -> str          # http(s) on the internet only, else BrowserError(BLOCKED)
def items_text(items) -> str      # the elements as the model reads them: [n] tag:type "name" → href ...
def installed() -> bool
```

- `snapshot()` marks every visible element one may act on (`a[href]`, buttons, inputs, selects,
  textareas, ARIA roles, `onclick`; at most `MAX_ITEMS` 150) with `data-life-ref="<n>"` and returns
  `{ref, tag, type, role, name, field, inView}` each (`href` for links, `value` but never a
  password's, `options` of a select, `checked`); the text is the body's, empty lines dropped, at most
  `TEXT_CHARS` 6,000. Acting is by that number, so a snapshot comes first.
- The snapshot's script runs in an isolated world of its own (`_isolated`, through a CDP session:
  the same DOM, none of the page's scripts): some pages break Playwright's `evaluate` for objects
  (국립중앙도서관 returned nothing). The page's world with `JSON.stringify` is the fallback. A click or
  key that opens a new tab goes on in it (`_follow_new_tab`).
- A fresh context each time (`ko-KR`, `Asia/Seoul`, 1280×900, no downloads); 30 s to load a page,
  10 s for an action; after a load, click, select or key it waits for the page to settle (network
  quiet up to 4 s).
- `safe_url` refuses other schemes, `localhost` and `.local`/`.localhost`/`.internal`/`.lan`/`.home`
  names, and a host whose address (`addresses_of`, tests replace it) is private, loopback,
  link-local, reserved, multicast or unspecified. Every navigation the page makes is checked the same
  way (a route on the context aborts it).
- `fill` refuses a password field (`NO_PASSWORD`) and one that asks for a secret or a payment detail
  (`SECRET_FIELD`, `autocomplete="cc-*"`: `NO_SECRET`). `press` takes only Enter, Tab, Escape, the
  arrows and Page Up/Down.
- `ctx.close()` closes the database connection and `ctx.dump_records()` gives the memory records:
  both are for `run.py`.

### 3.10 The limits of one run

| Limit | Value | Where |
|---|---|---|
| Time | a job's `timeout` (120 s by default, 10 to 600), 60 s for an action | the runner, chapter 22 |
| One web call | 20 s | `http.HTTP_TIMEOUT` |
| Between two calls to one host | 1.0 s | `http.HOST_GAP_SECONDS` |
| Tries of a call that fails to connect or gets a 5xx | 1 + 2 | `http.RETRIES` |
| AI calls | 20 | `ctx.MAX_AI_CALLS` |
| Material of an AI call | 30,000 characters (the task: 2,000) | `ctx.EXTRACT_CHARS` |
| Pushes | 10 | `ctx.MAX_NOTIFICATIONS` |
| A push | title 80, body 300 characters | `Ctx.notify` |
| Keys a `diff` remembers | 5,000 a name | `ctx.DIFF_KEEP` |
| The log | 1,000 characters a line; the answer carries the last 200 lines | `Ctx.log`, `run.py` |
| The error text | 500 characters, the traceback 3,000 | `run.py` |

The code itself is not fenced in: it may use the standard library, `requests` and `bs4`, files and
the network. What holds it is the separate process, the time limit and that it reaches the database
only through `ctx`.

## 4. Ready-made sources: `sources.py`

Sources life already knows how to read, for app code (`ctx.sources`) and for life itself.

```python
def fetch(url, timeout=15) -> bytes                      # urllib with a User-Agent
def google_news(query, *, days=7, lang="ko", limit=20, get=fetch) -> list[dict]
    # [{title, source, url, published_at}], newest first; [] when the source fails
```

`google_news` reads Google News' RSS search (`https://news.google.com/rss/search`, no key) for
`<query> when:<days>d` in the Korean edition (`lang="en"`: the US one; any other value: Korean).
The source's name is taken off the end of the title (`제목 - 한국일보`), a title that comes twice is
kept once, items older than `days` are dropped, and items without a date come last
(`published_at` is `""`, else ISO-8601 in UTC). A failure (no network, not XML) gives `[]` and a line
in the `life.toolkit` log, never an error. `get` is there so a test can hand in the bytes.

A new source is a function here, a method on `Ctx._Sources` that passes on to it, and a row in
`toolkit.md`. The design also names Yahoo, Naver's suggestions, data.go.kr and GANT; only Google
News is here (주식칼럼 has its own readers, chapter 35).

## 5. The model texts

- `toolkit.md` (Korean): what server code can do, the tools with their calls, and the rules the code
  must keep (only the standard library, `requests` and `bs4`; finish inside the time limit; let a
  failure raise; test runs have no accounts; an action must work with empty `args`). The app builder
  gives it to the model that writes the code and, in short, to the one that plans the app (chapter
  42).
- `prompts/app_ai.md`: the prompt of `ctx.ai`, with `{{app}}`, `{{task}}`, `{{data}}`. Found by its
  name like every prompt (`render_prompt("app_ai")`).

## 6. Where the code differs from the design

`docs/APP_CONTAINER.md` 4 is the plan; this is what exists.

| The design says | Today |
|---|---|
| `python -m life.toolkit.run <app_id> <함수>` | `python -m life.tools.toolkit.run <request.json>` (section 2) |
| `from life.toolkit import Ctx` | `life.toolkit` gives the two errors only; the code is handed its `ctx` |
| `ctx.browser.open/click/fill/...` | as designed, acting by the numbers of `snapshot()`; no password or payment fields |
| `ctx.notify(..., to=members)` | no `to`: the push goes to the member the code runs for |
| `ctx.sources.google_news/yahoo/naver_suggest/datagokr/gant` | `google_news` only |
| `ctx.log` writes to the app's `logs/` | the lines go back in the answer; `logs/` stays empty |
| the code runs in a container (APP_CONTAINER.md, 12-10 decision) | since 2026-12-11 when Docker answers (chapter 22 section 6); otherwise a process as before |

## 7. Tests

- `tests/tools/toolkit/test_toolkit.py`, in the test's own process: the names the package gives and
  that importing it loads nothing heavy; a test run's records (seed, `store` by key, `update`,
  `remove`, single collections, the spec's checks); `diff`; `select`, `text`, `soup`; `ai` and
  `extract` with the fake provider (the prompt, the wrapped schema, the cut, the limit of 20);
  `notify`, `account`, `browser` (made, not started; the error without Playwright), `log` in a test run; a real run on a scratch database (this app's
  records only, the push and its limit of 10, accounts); `Http` with a clock and a session that
  answer from a list (the gap, the retries, the charset); `google_news` from bytes; `run.main` with
  a request file (a job, an action, failures).
- `tests/tools/appkit/test_code.py` (the app kit's): the same tools through the runner, in a real
  process, with jobs and accounts.
- No test reaches the network or a model: `Http` is given a session, `google_news` a `get`, and
  `ctx.ai` the fake provider.

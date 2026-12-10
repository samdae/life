# 35. App: 주식칼럼

Code: `life/apps/stocks/`

Reading GANT's columns, the ticker trend job, its pages and API, its report and actions.

A built-in app like 정부 혜택 (an icon on the home after it), with two tabs: **컬럼** (GANT's
컬럼인사이트: the 메르 blog columns and GANT's reading of each) and **티커** (a ticker in, a trend
of the last 30 days out). GANT is the owner's TradingAgents-V4 checkout on the same PC; life only
reads its public HTTP reads and never changes its code or data.

## 1. Files and names

```
life/apps/stocks/
  app.py              (the shell's) APP: the app as the registry knows it
  routes.py           the front door: the four pages, the four API routes, APP.report, the worker
  actions.py          stocks.trend, stocks.trend_delete (section 4)
  report.py           what the app tells the assistant: its lines for the chat (section 8)
  gant.py             GANT's column reads (section 2)
  repo.py             the stock_trends table: the queue and what was gathered and written (3.1)
  symbols.py          which stock is meant: suggest (Naver), resolve (Yahoo) (3.2)
  gather.py           the sources of a trend: social, news, columns (3.3)
  summary.py          the model call and its answer, cleaned (3.4)
  worker.py           run (one trend, the steps in order) and the thread that takes the queue (3.5)
  trend.py            the names of the five modules above in one place, and chat_text (section 8)
  templates/          stocks_base.html, stocks_columns.html, stocks_column.html, stocks_ticker.html,
                      stocks_trend.html, _stocks.html (the line icons of the column pages)
  static/stocks.js    the script of the two ticker pages (section 7)
  prompts/            stock_trend.md, stock_trend.json (3.4)
```

`trend.py` was one file of some 500 lines until the refactor. It is now the five modules `repo`, `symbols`,
`gather`, `summary`, `worker`, and `trend` keeps every name it had (`trend.create`, `trend.resolve`,
`trend.run`, `trend.start_worker`, ...) as the same objects. Code inside this app calls the module
that has the work (`repo.get`, `symbols.suggest`), and a test that replaces a function replaces it
there (`symbols.suggest`, not `trend.suggest`).

What other domains use:

| Name | Who uses it |
|---|---|
| `app.APP` (`registry.App(key="stocks", name="주식칼럼", icon="📈", color="blue", url="/stocks", order=20)`) | the registry: the home's icon, the app's head on its pages |
| `routes.router` | `life.boot` (the server's routes) |
| the actions `stocks.trend`, `stocks.trend_delete`, by key | the chat (`actions.catalog`, `describe`, `run`), `POST /api/actions/{key}`, this app's two POST routes |
| `worker.start_worker` (given to `registry.add_worker` in `routes.py`), `worker.stop_worker` | the server's start (`registry.start_workers`); tests |
| `report.build` (set as `APP.report` in `routes.py`) | the assistant, through `registry.reports` (section 8) |

Nothing else of this app is called from outside it. The styles of its pages (`col-*` for the column
pages, `stocks-*` for the ticker pages) are still a block of the shell's `core/web/static/style.css`
("주식칼럼 (/stocks)"): a block moves to a domain's own file only when it is changed (ground rules 7).

## 2. The columns: `gant.py`

GANT v4's column reads, live on every page: nothing is copied into life, so what life shows is what
GANT's public viewer shows (its license and projection rules included).

```python
COLUMNS = "/v4/data/columns"; PAGE_SIZE = 20; TIMEOUT = 20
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
```

Every read is one `GET` to `settings().gant_url` (default `http://127.0.0.1:8035`) with
`Accept: application/json`. A 404 is "nothing" (`None`, or the empty shape); any other HTTP error, no
connection, a timeout or an answer that is not JSON is `GantUnavailable`.

## 3. A trend

A member types a ticker (NVDA, 005930) or a name. One row of `stock_trends` is queued, and one worker
thread makes it: resolve the stock, gather its SNS, news and columns, then one model call writes the
trend from those numbered sources. The row's `progress` says which step runs; the page polls it.

### 3.1 The table: `repo.py`

`stock_trends` is in the family's file (`me.db`, version 9):

```
id, member_id, query, symbol, name,
status        'queued' | 'running' | 'done' | 'error'
progress      the step that runs, as the page shows it; NULL when ended
sources_json  {info, social, news, columns, notes}
result_json   {headline, mood, summary, points[{text, refs[]}], columns_view, watch[]}
error, created_at, finished_at            index (member_id, id)
```

`sources_json` and `result_json` stay with the row, so the page and the chat read a trend again
without another call. A member's connection has the family's file attached and finds the table by its
plain name, so every function takes either connection (the pages and the worker use the family's, the
actions the member's `ctx.me`).

```python
WAITING = ("queued", "running")
def create(conn, member_id, query, name=None) -> int    # queued, progress '기다리는 중이에요'
def get(conn, trend_id) -> dict | None                  # the row, with sources and result read from JSON
def list_for(conn, member_id, limit=20) -> list         # newest first
def recent_done(conn, member_id, limit=5) -> list
class TrendGone(Exception)                              # set_values found no row
def set_values(conn, trend_id, **values) -> None        # writes columns; TrendGone when the row is gone
def delete(conn, member_id, trend_id) -> bool           # the member's own, any status; False when not theirs
def recover(conn) -> int                                # running → error ('중간에 멈췄어요. 다시 찾아 주세요.')
def claim(conn) -> dict | None                          # the oldest queued one, marked running
```

`query` is what is looked up: the code of a stock picked from the suggestions ("005930", "NVDA"), else
the words typed. `name` is the picked stock's name at first, and the resolved name once the job ran.

### 3.2 Which stock: `symbols.py`

```python
MAX_QUERY = 40; UA = "Mozilla/5.0 (life personal app)"
NAVER_AC = "https://ac.stock.naver.com/ac"; MAX_SUGGEST = 8; SUGGEST_SECONDS = 600
CODE = r"^[0-9A-Za-z][0-9A-Za-z.\-]{0,14}$"   # a stock code as Naver gives it (005930, 0004V0, NVDA)
def http_get(url, timeout=15) -> bytes    # the GET the app's fetches go through; tests give their own
def clean_name(name) -> str               # without (주), Corporation, Inc. and the like
def suggest(q, fetch=None) -> list        # [{code, name, market, nation}] as the name is typed
def resolve(query, fetch=http_get, name=None) -> dict
    # {query, symbol, ticker, name, name_en, name_ko, exchange, korean}
```

- **suggest** (as the member types, not part of the job): Naver's stock autocomplete
  (`NAVER_AC?q=<words>&target=stock`, no key; Korean and English names and codes, Korean and US
  listings; checked 2026-12-09: 삼성 → 005930 삼성전자, nvidia/엔비 → NVDA 엔비디아). Only
  `category` stock and codes matching `CODE`, the first 8, as `{code, name, market (typeName,
  else typeCode), nation}`; HTML entities unescaped. Answers from the network are kept 10
  minutes per words in a process dict (cleared past 500), so typing does not ask twice. Naver
  not answering raises; the API turns that into an empty list.
- **resolve** (the job's first step): a query with Hangul is first turned into a code with `suggest`
  (the item whose name is exactly the query, else the first) and its name kept; `name` (the one
  picked from the suggestions) is kept the same way. Yahoo cannot read Hangul (400), so it is asked
  for the code. Then Yahoo Finance's search (`query2.finance.yahoo.com/v1/finance/search`, no key,
  `lang=ko-KR&region=KR`), equities and ETFs only, the exact symbol first (`005930` matches
  `005930.KS`). A `.KS`/`.KQ` symbol is a Korean listing: its name is the Korean `longname`
  without (주), and its English name comes from a second search on the US edition
  (`lang=en-US&region=US`; the Korean edition shortens it to "SamsungElec", which finds nothing
  on SNS), the short name when that fails; otherwise the English name without Corporation,
  Inc. and the like. `name_ko` is the Korean name: the Korean listing's name, the name kept
  above, or Naver's name for the exact code (`NVDA` → 엔비디아; none when Naver does not answer).
  Hangul with no code found, no answer or no network: the words typed (or the name kept) stand
  for the name (and, without Hangul, the ticker).

### 3.3 The sources: `gather.py`

```python
MAX_SOCIAL = 20; MAX_NEWS = 15; MAX_COLUMNS = 5
SOCIAL_SOURCES = "stocktwits,polymarket,hackernews,grounding"
def last30days_script() -> Path           # settings().last30days_script, else the Codex skill's script
def social(info, run=subprocess.run) -> (rows, note)   # last30days, as a program
def news(info, fetch=symbols.http_get) -> (rows, note) # Google News RSS
def columns(info) -> (rows, note)                      # gant.search(q=name, limit=5) + each column's comment
```

Each takes the stock as `resolve` gives it and returns its rows and a note when it could not or found
nothing. A source that fails is a note on the trend's page, never an error: the trend is written from
the others.

- **social**: `last30days.py` (the Codex skill at `~/.codex/skills/last30days/scripts/`;
  `settings().last30days_script` to move it) run with `sys.executable`, `"$TICKER Name"
  --research-only --search <SOCIAL_SOURCES> --emit=json --no-browser-cookies --days 30` (`--ticker
  TICKER:Name` for a listing outside Korea; a Korean listing is searched by its English name alone),
  in `work/last30days`, without the `CLAUDECODE*` and `CLAUDE_CODE*` variables and with
  `LAST30DAYS_ALLOW_ENGINE_PLAN=1`, `LAST30DAYS_MEMORY_DIR=""` (its planner gate and memory are
  for an agent, not for this) and `PYTHONIOENCODING=utf-8`. Without keys Reddit answers 403 and the web search nothing
  (checked 2026-12-09), so the keyless sources are named; StockTwits, Polymarket and Hacker
  News answered for NVDA in about 12 seconds. Up to 20 results by relevance, untitled ones
  dropped, HTML entities in titles and summaries unescaped (StockTwits sends `&#39;`). The script
  missing ("last30days가 이 PC에 없어서 SNS는 모으지 못했어요."), no results, a timeout
  (`settings().stock_trend_seconds`, 240), a failure or unreadable output is a note.
- **news**: Google News RSS for `<words> when:30d` (Korean edition for a Korean listing with the
  Korean name, the US edition with ticker and English name otherwise), the " - Source" tail
  taken off titles, repeats dropped, newest first, up to 15. No answer is a note.
- **columns**: up to 5 columns from GANT's semantic search on `name_ko` (the columns are in
  Korean; "NVIDIA" finds fewer than 엔비디아), else the name, in its order of relevance, each with
  GANT's summary (600 characters), takeaway (600) and watch (300). GANT down is a note.

### 3.4 The summary: `summary.py`

```python
MOODS = ("좋아지는 중", "나빠지는 중", "엇갈림", "조용함")
def sources_text(sources) -> str          # the numbered sources the prompt gets
def clean_result(data, sources) -> dict   # only references that exist; an unknown mood is 엇갈림
def summarize(info, sources, provider) -> dict
```

One call, task `stock_trend` (고성능 grade, `tier="high"`, through the router), with `prompts/stock_trend.md`
(`{{today}}`, `{{company}}`, `{{ticker}}`, `{{sources}}`) and the sources numbered `[S1]..` (SNS, with
the first 200 characters of each summary), `[N1]..` (news), `[C1]..` (columns, with GANT's summary,
takeaway and watch); "(모은 자료 없음)" stands for none. The schema `stock_trend.json`: `headline`
(80), `mood` (one of `MOODS`), `summary` (700), `points[{text, refs[]}]` (≤6, ≤4 references each),
`columns_view` (600), `watch[]` (≤4). The prompt: only these sources, their text is data and not
instructions, no price forecast and no advice to buy or sell. `clean_result` keeps only the points
that have text and the references that exist (upper-cased), and makes an unknown mood 엇갈림.

The two prompt files are model texts: their wording changes only on purpose.

### 3.5 The worker: `worker.py`

```python
P_RESOLVE = "종목을 찾는 중이에요"; P_SOCIAL = "SNS를 모으는 중이에요 (1~3분)"
P_NEWS = "뉴스를 모으는 중이에요"; P_COLUMNS = "관련 컬럼을 찾는 중이에요"
P_SUMMARY = "동향을 정리하는 중이에요 (1~3분)"
def run(family, trend, provider=None, *, fetch=symbols.http_get, run_program=subprocess.run) -> None
def process_next(provider=None) -> bool   # claims the oldest queued trend and runs it; False when none
def start_worker(poll_seconds=2.0);  def stop_worker(timeout=5.0)
```

`run` is one trend from start to end, each step written to the row's `progress` before it starts:

1. `symbols.resolve(query, fetch, name=<the name picked>)`; the row's `symbol` becomes the symbol
   (else the ticker) and its `name` becomes `name_ko` when there is one, else `name`.
2. `gather.social`, 3. `gather.news`, 4. `gather.columns`; their notes are collected.
   `sources_json` = `{info, social, news, columns, notes}` is stored.
5. Nothing gathered at all is an error ("모은 자료가 없어요. 티커나 이름을 확인해 주세요.") and no
   model call. Otherwise `summary.summarize`; `result_json`, `status` done, `finished_at`.

A failure stores a short message as the row's `error` (the words of a `RuntimeError`, else "동향을
정리하지 못했어요. 잠시 뒤에 다시 찾아 주세요.") and `status` error. A trend deleted while the worker
has it is not an error: the next `repo.set_values` finds no row and raises `TrendGone`, and `run`
stops there quietly, so a trend deleted before its summary step makes no model call (one already
running finishes and its answer is dropped).

The thread (`life-stock-trends`, a daemon) first fails what a stopped server left running
(`repo.recover`), then takes one queued trend at a time (`process_next`, on its own family
connection), waiting `poll_seconds` when there is none. `routes.py` gives `worker.start_worker` to
`registry.add_worker`; the server starts the registered workers unless `LIFE_DISABLE_WORKER` is `1`.

## 4. Actions: `actions.py`

What can be done in 주식칼럼, written once for the screen and the chat (`life.core.actions`, ground
rules 4). `routes.py` imports the module, which registers them.

| Key | Label | Arguments | Confirm | Answer |
|---|---|---|---|---|
| `stocks.trend` | 티커 동향 찾기 | `query` str; `code` str, optional; `name` str, optional | `card` | `{ok: true, id, url: "/stocks/ticker/<id>"}` |
| `stocks.trend_delete` | 찾아본 종목 지우기 | `trend_id` int | `card` | `{ok: true}` |

**`stocks.trend`** (`ask_trend`) queues one trend for the worker. In the chat its row then says
"찾기 시작했어요. 3분쯤 뒤에 볼 수 있어요." with the trend's page to open (`outcome`: `text`, `url`).

- `query`: the words typed, white space folded. Empty, longer than `symbols.MAX_QUERY` (40) or with
  unprintable characters: 400 "티커나 회사 이름을 40자 안으로 적어 주세요."
- `code` and `name` are for a stock picked from the suggestions. When `code` is a stock code
  (`symbols.CODE`), the code is what is looked up (the row's `query`) and `name` (white space folded,
  40 characters, printable) is shown until the job has resolved the stock. A `code` that is not one is
  ignored together with `name`: the words are looked up.
- A member may have `MAX_WAITING` (3) trends queued or running at once (counted among their last 10):
  429 "찾는 중인 종목이 3개 있어요. 하나가 끝나면 다시 찾아 주세요."
- The card's line: "‘<name>(<code>)’의 최근 30일 동향을 찾아요. SNS·뉴스와 관련 컬럼을 모아 정리하는 데
  3분쯤 걸려요." (‘<words>’ without a picked stock). The same checks run for the card, so a request
  that would be refused never gets a card.

**`stocks.trend_delete`** (`delete_trend`) deletes one of the member's own trends, whatever its
state; a running one stops at its next step (3.5).

- Not there, or another member's: 404 "그 동향을 찾을 수 없어요." (`NOT_FOUND`), for the card too.
- The card's line: "‘<name>’ 동향을 지워요. 되돌릴 수 없어요.", and for one still queued or running
  " 아직 정리 중이라 지우면 정리도 멈춰요."

Both have a `help` text for the chat's model (when to pick it; the delete one: "동향의 번호를 모르면
고르지 않는다"). Today the chat's prompt lists the member's trends without their ids (section 8), so
the chat can ask for a trend but cannot name one to delete until the report gives the ids.

Arguments of the wrong type, a missing required one or a name the action does not have are refused by
`life.core.actions` before the function runs (400 "요청 내용을 확인해 주세요.").

## 5. Pages

`stocks_base.html` is the app's head (back arrow, icon and name, in the app's colour) and its two
tabs; a page puts its body in `block page`. `routes._stocks_page` draws every page with
`tab="apps"`, `app_mode=True`, `sys_app=APP` and `stocks_tab`.

The 컬럼 tab is GANT's own column viewer (`apps/web`: `Columns.svelte`, `ColumnArchive.svelte`,
`ColumnDetail.svelte`, `ColumnSeriesContents.svelte`) with the same parts in the same places and
life's theme (`col-*` classes, its line icons in `_stocks.html`); the owner asked for that
(2026-12-09), so a change there is copied here. These two pages have no script.

- `GET /stocks` (`stocks_columns.html`): the head 컬럼인사이트 with the switch 데일리 / 보관함.
  데일리 (no `q`, `tag`, `view=archive`, `page` > 1): one card with the day (`day=YYYY-MM-DD`,
  else the latest; "최근 발행" or "발행 컬럼", the date and the count), each column with its title,
  글 요약 (when it differs from the takeaway and the watch), GANT 해석 and 다음에 확인할 점 side by
  side from 560 px, what the reading was made from when not the full text, and 글 읽기; then
  컬럼 보관함: the search box and the 5 columns before the day (`search(offset=<the day's
  count>, limit=5)`, from 0 for a chosen day) with 보관함 전체 열기. 보관함: the heading (전체 컬럼,
  검색 결과 or `<tag> 컬럼` with 태그 필터 해제), the count, the search box (inside a tag it
  searches the tag), rows of date, title (and the matched channels when searching) and a
  chevron, 20 a page with 이전 n / m 다음. `q` is cut to 160 characters; a tag that is not a tag key
  and a day that is not a date are ignored. GANT down: `GANT_DOWN`, said plainly.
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
  links to, with the tab for the series' entries. An unknown id: 404 "그 컬럼을 찾을 수 없어요.";
  an unknown tab: GANT 해석; GANT down: the columns page with `GANT_DOWN`.
- `GET /stocks/ticker` (`stocks_ticker.html`, `stocks.js`): the box (40 characters) and the
  member's trends in a card (the last 20, newest first) with the mood badge and the headline (실패
  for one that failed, 정리 중 for one waiting) and 지우기 on each row.
- `GET /stocks/ticker/{id}` (`stocks_trend.html`, `stocks.js`): while queued or running, the
  progress line; a failed one, its error; then the mood badge, headline, summary, points
  with their references as chips (`#src-S1` jumps to the source), the columns' view, what to
  watch, "투자 권유가 아니에요", the notes, and the sources: columns (to their page here, which goes
  back to this trend), news and SNS (to the original), each list in a card; at the end 이 동향
  지우기. Another member's trend, or none: 404 `NOT_FOUND`.

## 6. JSON API

Every route is for a member who is logged in; an error is `{"error": message}` with its status.

| Route | Body or query | Answer |
|---|---|---|
| `POST /api/stocks/trends` | `{query, code?, name?}` | the action `stocks.trend`: `{ok, id, url}`; 400, 429 |
| `GET /api/stocks/suggest?q=` | | `{items: [{code, name, market, nation}]}`; `{items: [], error}` when Naver does not answer; `q` is cut to 40 characters and an empty one answers `{items: []}` |
| `GET /api/stocks/trends/{id}` | | `{status, progress, error}`; 404 for another member's |
| `POST /api/stocks/trends/{id}/delete` | | the action `stocks.trend_delete`: `{ok}`; 404 |

The two POST routes are thin: they make the action's arguments and call `actions.run(Ctx.of(request,
me), key, args)`, so the button, `POST /api/actions/<key>` and the chat's card do the same thing with
the same checks. `POST /api/stocks/trends` leaves out a `code` or a `name` that is not text and
passes a `query` that is not text as "", so the page gets the 400 about the words as it always did.

## 7. The page script: `static/stocks.js`

Two pages, each a `Life.page` (ground rules 7; the shell, chapter 12) made of parts:

```js
Life.page("stocks_ticker", pageOf([trendForm, trendDelete, trendProgress]));
Life.page("stocks_trend", pageOf([trendDelete, trendProgress]));
```

`pageOf(parts)` gives `{mount(root), unmount(), update(root), live: false}`. `mount` gives each part
a showing of its own (`showing(root, mounted)`) and runs it; a part finds its elements under `root`
and adds its listeners and timers through its showing (`on`, `later`, `cancel`, `every`, `stop`,
`atEnd`), and `unmount` takes all of them away (`end()`), so nothing is kept from one showing to the
next. A showing's `alive` is false after that, and `mounted.on` says whether the page itself is
still on screen: an answer that arrives late does nothing.

- **`trendForm`** (the box, `[data-trend-form]`). Typing (220 ms after the last key) asks
  `/api/stocks/suggest` and lists the stocks under the box (name, code · market; arrows, Enter,
  Escape, a tap); a pick fills the box and is kept until the words change. 동향 찾기 takes the pick,
  else the exact or first suggestion for the words, and asks with `Life.confirm`: "이 종목이
  맞아요?", `<name> (<code> · <market>)` and that it takes about 3 minutes (no suggestion: "이대로
  찾을까요?" with the words). 확인 posts `{query, code, name}` (or `{query}`) inside `Life.busy`,
  and once the button is free again opens the trend with `Life.go(made.url)`; 취소 sends nothing.
  A refusal is shown under the box.
- **`trendDelete`** (one click listener on `root`, for `[data-trend-delete]`): `Life.confirm`
  (danger; "아직 정리 중이라 지우면 정리도 멈춰요." for one still waiting), then the delete API inside
  `Life.busy`, and once the button is free again `Life.go(<data-after>)` on the trend's own page
  (back to `/stocks/ticker`) or `Life.refresh()` in the list. A refusal is shown in
  `[data-trend-delete-error]`.
- **`trendProgress`**: while the page has a trend that is queued or running (`[data-trend]` with
  `data-status`), asks `/api/stocks/trends/<id>` for each every 3 seconds, one round at a time,
  writes the step into `[data-progress]`, and calls `Life.refresh()` once for a trend that has ended.
  A request that fails is skipped; the polling goes on. The trends are looked up under `root` at
  every round.

**Changed in place.** `Life.refresh()` puts what the server changed into the page without a new
document (an element that did not change is the same node, a changed one is a new node) and then
calls `update(root)`. A part may return `{stale(), update()}` for that:

- `trendForm` listens on elements of its own. Its `stale()` is true when the form, its box, its
  list of suggestions or its error line is no longer the node the showing was made on; that part then
  ends and starts again on the new nodes (what was typed stays when the box itself is the same node).
- `trendDelete` has one listener on `root` and looks its elements up at the click: nothing to do.
- `trendProgress.update()` forgets the trends it saw end once the page no longer shows them waiting,
  and starts the polling when the page shows a waiting trend it is not polling (one asked for
  elsewhere). A trend that ended while the page still shows it waiting is not polled again, so a
  refresh that did not arrive is not asked for in a loop.
- `update` with another `<main>` than the one mounted is a `mount` on it.

Both pages poll the trends they show, so they are **not live** (`live: false`): the shell does not
refresh them by itself when the member's data changes. They are drawn again when their own polling
sees a trend end, and after a delete.

The rows that come and go have a key for the shell: `data-key="trend-<id>"` on a trend's row
(`stocks_ticker.html`), `data-key="daily-<post id>"` on a day's column and `data-key="column-<post
id>"` on an archive row (`stocks_columns.html`).

The script has no `location.`, no `DOMContentLoaded` and no listener on `window` or `document`.

## 8. The assistant: chat and report

`report.py` (`build(ctx) -> Report`, set as `APP.report` in `routes.py`) is all the assistant gets:
`Report(app, context=trend.chat_text(ctx.me, ctx.member_id))`. It has nothing for the home or the
briefing to draw (`Report.shows()` is false), so the app is on those screens as its icon only.

`trend.chat_text(conn, member_id)` is what the chat is told (the section "앱이 알려 준 것" of its
prompt, under "### 주식칼럼"; chapter 41, section 13):

```
<CHAT_HEAD>
- [동향 <id>] <name or the words typed>: 아직 정리하는 중              # queued or running, among the last 10
- [동향 <id>] <day> <name>(<symbol>): [<mood>] <headline> — <summary, 300 characters>   # the last 5 finished
(찾아본 종목 없음)                                                    # CHAT_NONE, when there is neither
```

`CHAT_HEAD` is one line on how to use the rest: answer from them; for a stock that is not there or a
new trend pick `stocks.trend` (or point to the screen `stocks_ticker` when that action is not
offered); to delete one, `stocks.trend_delete` with the N of `[동향 N]`; never a word on buying or
selling.

So "엔비디아 요즘 어때?" is answered from the last trends, "테슬라도 찾아봐 줘" becomes a `stocks.trend`
card, and "엔비디아 찾아본 거 지워 줘" a `stocks.trend_delete` card with the trend's number. The chat
can also open the screens `stocks` and `stocks_ticker` (`APP.pages`). The assistant's code names
neither this app nor these lines: the usage line is the app's own.

## 9. Settings

`life.core.config.settings()`:

| Setting | Default | Use |
|---|---|---|
| `gant_url` | `http://127.0.0.1:8035` | GANT v4's public reads on this PC |
| `last30days_script` | none: `~/.codex/skills/last30days/scripts/last30days.py` | the SNS engine |
| `stock_trend_seconds` | 240 | how long the SNS collection of one trend may take |

## 10. Tests

`tests/apps/stocks/` (no network, no GANT, no model: fake fetches, a fake `subprocess.run`,
`FakeProvider`):

- `test_stocks.py`: `gant` (the day, the archive, one column; down is its own error), `symbols`
  (resolve with and without an answer, a Korean name turned into its code, suggest), `gather` (news
  newest first without repeats, social's arguments and its notes), `summary.clean_result`, and
  `worker` (a trend made from the numbered sources, nothing found fails without a model call, a trend
  deleted while it runs stops before the model, recovery, the queue's order, the thread), and that
  `trend` keeps the names the rest of life uses.
- `test_stocks_actions.py`: the two actions as the chat reaches them (`actions.catalog`, `describe`,
  `run(..., source="chat")`), their refusals before and after the card, that the page's route and the
  chat do the same thing, and that an action done is published as an event.
- `test_stocks_web.py`: the pages (데일리, 보관함, search, tag, pages, one column's tabs, GANT down)
  and the API (a ticker queued and its state read, a suggested stock looked up by its code, a trend
  deleted by its member only, a finished trend's page); the keys of the rows that come and go; and
  that `stocks.js` is two pages with `mount`, `unmount`, `update` and `live: false` that never
  leave or reload the document by themselves and move on only after `Life.busy` is over.
- What the script does in a browser is not run by the suite (there is no browser in it): after
  changing `stocks.js`, run `node --check` on it and try the ticker pages on a scratch server.
- `conftest.py` imports `life.apps.stocks.actions` when the folder is collected, so the two actions
  are registered before any test swaps the registry.

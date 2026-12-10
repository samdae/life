# 40. Assistant: the briefing

Code: `life/assistant/briefing/` · Tests: `tests/assistant/briefing/`

What the assistant tells first, without being asked: the home, the 브리핑 tab, the morning push and
the weekly look. All of it is drawn from the **reports** of the apps (`life.core.report`, chapter 00
section 5): the briefing knows no app. `tests/test_layers.py` holds that (no import of an app, no
template of an app).

```
routes.py     /, /briefing, /apps and the three small APIs; registers the 설정 section and the worker
hub.py        gathers the reports for the two pages (gather), the page functions
actions.py    prefs.home, coming.seen, prefs.app_order
remind.py     the morning push and the weekly push, and their worker
templates/    home.html, briefing.html, _report.html (every app drawn alike), _briefing.html (coming_row),
              _settings_home.html (설정 > 첫 화면)
static/       home.js (the app grid), coming.js (다가오는 일 ✓), home-prefs.js (설정 > 첫 화면)
```

## 1. What an app hands over

`registry.reports(ctx)` returns one `Report` per app: the built-in apps in the registry's order (each
`App.report`), then what the report providers add (`life.tools.appkit.report.build_all`: one per
active app the member sees). A source that fails is logged and left out, so one broken app does not
take the briefing down (`tests/assistant/briefing/test_hub.py`).

| field of `Report` | drawn as |
|---|---|
| `app: AppRef` (`key`, `name`, `icon`, `color`, `url`, `made`) | the card's head; `made` puts it under 내 앱 |
| `tiles[0]` | its headline number: the home's title ("…, 확인할 혜택 3개") and widget, the briefing's first pill to `#<key>` |
| `tiles[1:]` | pills of their own, to their `url` (질문 2 → `/questions`) |
| `coming: [Coming]` | rows of 다가오는 일 (`key`, `date`, `title`, `url`, `source`, `icon`); `remind` = said in the morning push |
| `notices` by `style` | `banner` on top of both pages; `callout` a marked line in the card; `row` the card's rows (the first `HUB_TOP_ENTRIES` = 3, then "… 열기 · N건 더"); `note` small print |
| `count`, `note`, `facts`, `summary`, `empty` | the number by the name; a line on top of the card; "기한 가까움 **1**"; "이번 주 2건 · …"; what to say without rows |
| `progress`, `next` | the bar "완료 1/4" and "다음: 드레스 투어 D-1"; the first made app with a progress is the home's ring |
| `badge`, `badge_label` | the number on the app's icon in the home's grid |
| `digest: Digest(head, lines, sent)` | the app's own part of the morning push; `sent()` is called once the push went |
| `weekly` | the app's line of the weekly push |

| `context`, `questions` | nothing here: the chat reads them (chapter 41) |

An app counts its days from `ctx.today`. 정부 혜택: `life/apps/benefits/report.py` (chapter 30); the
apps a member made: `life/tools/appkit/report.py` (chapter 22); 주식칼럼
(`life/apps/stocks/report.py`, chapter 35) reports only `context`, so it has no part here:
`gather` keeps a built-in app's report only when `Report.shows()`.

## 2. `hub.py`

```python
KV_HOME = "home_screen"; HOME_CHOICES = ("apps", "briefing")   # what / opens
KV_COMING_SEEN = "coming_seen"   # {row key: its date}: rows the member marked 확인
KV_APP_ORDER = "app_order"       # the member's order of the home's icons
HUB_TOP_ENTRIES = 3

def gather(ctx) -> dict             # everything both pages draw
def build(policy, me) -> dict       # gather() for a caller with only its connections (the chat's header counts)
def coming_rows(me, reports, today, *, hidden=True) -> list[dict]
def seen_rows(me, today) -> dict[str, str]
def app_order(me) -> list[str]
def briefing_page(request, policy, me) -> Response
def home_page(request, policy, me) -> Response
```

`gather(ctx)` returns `today`, `coming`, `reports` (built in), `made`, `all_reports`, `heads`
(`[(report, its first tile)]`), `counts` (`todo` = rows of 다가오는 일, `questions` = the built-in apps'
badges, and each app's headline number under its key: `counts["benefits"]`), `top`, `banners`,
`busy`, `profile_empty`, `share` (`profile_view.share_of`), `nudge` (an unseen suggestion,
chapter 43).

- `coming_rows`: every report's `Coming` in one list by `(date, title)`, each
  `{key, date, days, title, icon, source, url, remind}`. A row whose key is in `coming_seen` is left
  out; the key holds the date (`a<app>-r<record>-<date>`, `i<item>-due-<due>`, `i<item>-end-<until>`),
  so a moved date shows the row again. `seen_rows` drops marks whose day has passed.
- `_grid_items(me, reports)`: the home's icons `{key, url, icon, name, color, badge, badge_label}`:
  the registry's apps (also one that reports nothing), then the made apps, sorted by `app_order`
  (keys not in it after, in that default order).
- `home_page` adds `grid`, `ring` and `past` (the archived apps, newest first).

## 3. Pages

| | |
|---|---|
| `GET /` | the home, or the briefing when `home_screen` is `briefing`; `/?say=…` answers 303 to `/chat?say=…` |
| `GET /apps` | the home (`home.html`, page `home`) |
| `GET /briefing` | the briefing (`briefing.html`, page `briefing`); the morning push opens it |
| `POST /api/prefs/home` `{value}` | action `prefs.home` → `{ok, value}` |
| `POST /api/coming/seen` `{key, date, undo?}` | action `coming.seen` → `{ok}` |
| `POST /api/prefs/app-order` `{order}` | action `prefs.app_order` → `{ok}` |

- **Home**: the day, the title ("할 일 N개" and each headline number, or "오늘은 챙길 게 없어요"), the
  내 정보 notice while the profile is empty, the banners, `#today` (the first rows of 다가오는 일,
  "브리핑 열기"), the widgets (`report_widget` for every headline number, the ring or 새 앱 만들기), the
  grid `nav.app-grid[data-app-grid]` (icons `[data-app-key]`, then 지난 앱 and 새 앱 만들기), `#past`.
- **Briefing**: the pills, the banners, `#today` (all rows, or "가까운 날짜에 할 일이 없어요."), a
  `report_section` per built-in app (`id` = the app's key), then `#apps` 내 앱 with a `report_card`
  per made app.
- `_report.html` is the only place that turns a report into markup: `notice_row`, `report_body`,
  `report_section`, `report_card`, `report_widget`, `banners_of`. A new app gets its part of both
  pages by returning a `Report`: no template of its own.
- 다가오는 일 rows (`_briefing.html` `coming_row`, `li.drow.coming-row[data-coming][data-date]`): the
  link, then ✓ `[data-coming-seen]`. `coming.js` (a part of the pages `home` and `briefing`) posts
  `/api/coming/seen`, folds the row away and offers 되돌리기 in a toast (`{undo: true}`; the row is
  put back when its list is still on screen, else the page is refreshed).
- `home-prefs.js` (a part of `settings`): the choice of the first screen, saved at once
  (`/api/prefs/home`). Like every part of 설정 it listens on the page's root and has `update`, so the
  page is redrawn in place.
- `home.js` (`Life.page("home")`): a 450 ms hold on an icon makes the grid `.is-editing` (the icons
  wiggle, `.grid-edit-bar` shows 완료); a drag moves the icon and the others slide out of its way;
  drop, 완료, a tap outside or Esc save the order (`Life.act("prefs.app_order")`). Arrow keys move the
  focused icon. It listens on the grid and removes its window and document listeners in `unmount`;
  `update` starts over only when the grid is a new element. While `.is-editing` the live refresh
  waits (chapter 12).

## 4. Actions (`actions.py`)

| key | arguments | confirm | |
|---|---|---|---|
| `prefs.home` | `value`: `apps` \| `briefing` | card | what `/` opens |
| `coming.seen` | `key`, `date`, `undo?` | card | hide a row of 다가오는 일 until its date changes; `undo` shows it again |
| `prefs.app_order` | `order`: app keys, first to last | card | the named apps first, the others keep their order after them (the screen names them all) |

The routes above only pass the request's values to `actions.run`; the chat offers the same three.

## 5. The pushes (`remind.py`)

No model, so it runs in the server: a worker thread (`start_worker`, every `POLL_SECONDS` = 600)
calls `check_now()`, which runs `check(me_conn, now)` for every member with their own connection:
the apps they see, their briefing, their devices, their own `kv` marks. One member's failure is
logged and does not hold the others back.

```python
KV_DAY = "remind_sent_day"; KV_WEEK = "weekly_sent_day"; DUE_LINES = 3
def check(me_conn, now) -> dict        # {"remind": push result, "weekly": push result} | {"skipped": "quiet_hours"}
def due_soon(reports, today) -> list[dict]   # the Coming marked remind, nearest first
def morning_body(due, digests) -> str
def weekly_lines(reports) -> list[str]
def weekly_body(me_conn, today) -> str       # the weekly push as this member would get it
def check_now() -> dict; start_worker(); stop_worker(); morning_sent(me_conn, now)
```

1. Outside `settings().remind_hour` (8) to 22:00: `{"skipped": "quiet_hours"}`.
2. Once a day (`remind_sent_day` ≠ today): `due_soon` and every report's `digest`. With either, one
   push `{title: "오늘 브리핑", body, url: "/briefing", tag: "briefing"}`. The body's first line is
   "할 일 N건 · <each digest's head>"; then up to `DUE_LINES` dates ("내일 · 드레스 투어 (결혼 준비)")
   and the digests' lines, `PUSH_LINES` (4) in all, each clipped to 40 characters. Each digest's
   `sent()` is called unless every send failed (정부 혜택 marks its briefing pushed there; if not,
   its own nightly run may still push it). The day is marked either way.
3. On `settings().weekly_weekday` (0 = Monday), once: with any `Report.weekly`, one push
   `{title: "이번 주 프로젝트", body, url: "/briefing#apps", tag: "weekly"}`: "진행 상황을 정리했어요."
   and a line per app ("결혼 준비: 0/1 완료, 다음 상견례 D-44").

## 6. Tests

`test_hub.py` (a made-up app gets its part of both pages and of the push; a failing report),
`test_remind.py` (the texts and the once-a-day rules), `test_actions.py`; the pages with real apps:
`tests/tools/appkit/test_projects_web.py`, `tests/web/test_pages.py`; the reports themselves:
`tests/apps/benefits/test_report.py`, `tests/tools/appkit/test_report.py`.

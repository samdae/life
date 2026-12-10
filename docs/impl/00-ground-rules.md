# 00. Ground rules

The rules every domain follows. Read this before changing anything; then read only the chapter of
the domain you work in ([index](../IMPLEMENTATION.md)). What life is and why: [PRODUCT.md](../PRODUCT.md),
[DESIGN.md](../DESIGN.md).

## 1. The layers

life is a personal assistant (비서 = 마스터) that does things (apps) with tools, on common ground.

```
assistant   life/assistant/   briefing, chat, builder, suggest, profile, family, settings
   ↓        sees every app, but only through the registry
apps        life/apps/        benefits (정부 혜택), stocks (주식칼럼): same depth, same shape
   ↓        do not know each other
tools       life/tools/       ui (부품 모음), toolkit (서버 코드 도구), appkit (앱 규격)
   ↓        used by the apps and the assistant
core        life/core/        config, db, llm, web shell, auth, push, family, profile data,
                              registry, actions, report, events
```

- **Imports go downward only.** `core` imports nothing above it. One app never imports another.
- **Below core: the app SDK** (`src/life_app`, 2026-12-11). It runs in an app's container, where life
  is not, so it imports nothing of `life`; any layer may import it. App code imports only it.
- **The assistant does not reach into an app.** An app registers what it offers (section 3) and the
  assistant asks the registry. Adding an app must not need a change in the assistant.
- **Shared data lives in `core`.** Profile values and members are read and written through
  `life.core.profile` and `life.core.family`. The screens and talk that fill them are the assistant's.
- **Assembly is one place.** `life/boot.py` (the web app) and `life/cli.py` (commands) name every
  domain. They are the only files outside the rule.
- **A test keeps it.** `tests/test_layers.py` reads every import (Python, and the React sources'
  relative imports) and every template's `extends/include/from`. A crossing that has to stay for a while is listed there in `KNOWN` with how
  it ends; a new crossing fails, and so does a `KNOWN` line that no longer happens (delete it then).
  The list is empty today.
- The apps a member made in the chat live outside the repository (`~/.life/apps/<id>/`), with the same
  shape (spec, screen, `app.py`, records). The app kit (`life/tools/appkit`) stands for all of them.

## 2. The shape of a domain

```
<domain>/
  __init__.py    one line: what this is, and its chapter file
  routes.py      the front door: `router = APIRouter()` with its pages and API, and everything it
                 registers when imported (section 3). boot.py imports this file and nothing else.
  app.py         (apps) only `APP = registry.register(registry.App(...))`: who it is
  actions.py     what can be done here, once, for the screen and the chat (section 4)
  report.py      (apps) what it tells the assistant (section 5)
  repo.py        the tables this domain owns (a folder repo/ when there are several)
  *.py           the work. Split a file that passes about 400 lines.
  ui/            its React pages and parts (section 7): <x>.page.tsx, <x>.section.tsx, <x>.frame.tsx
  static/        its CSS (and a file the browser loads as it is: the shell's, the kit's)
  prompts/       its prompts (.md) and schemas (.json)
```

- **Found by name.** Pages (`server.page(request, "item", data)` draws `definePage("item")`), the
  templates left (`server.render(request, "login.html")`), static files (`/static/life-ui.css`,
  `{{ static_url('life-ui.css') }}`) and prompts (`render_prompt("judge")`, `load_schema("judge")`)
  are looked up by name across every domain's folder. A name used twice stops the server at start
  (`server.check_unique()`), fails the page test (`tests/web/test_page_scripts.py`) or the prompt
  test.
- **Addresses do not change.** Page and API paths, `/static/<name>`, CLI commands, table and file names
  stay as they are (the installed PWA, push links and scheduled tasks depend on them).
- Call across modules through the module (`views.pending_count(...)`, not a name imported from it), so a
  test can replace one attribute.
- A domain's own tests live in `tests/<layer>/<domain>/` (section 9).

## 3. The registry (`life.core.registry`)

How a domain offers things without being imported. Registered at import of its `routes.py`.

| What | Call | Who asks |
|---|---|---|
| a built-in app (key, name, icon, color, url, order) | `registry.register(registry.App(...))` in `app.py` | the home's icons, the briefing |
| its report | `APP.report = report.build` (or `registry.add_report_provider(fn)` for many apps at once) | `registry.reports(ctx)`: the home, the briefing, the pushes; the chat reads its `questions` (what it waits to hear, each with the action that answers it) and its `context` (its own lines for the chat) |
| what it knows for a question | `APP.answer_context = fn(ctx, question, subject)` → `{"focus": title or None, "sources": [core.report.Source]}` | `registry.answer_contexts(...)` (물어보기). An app that fails here fails the answer |
| what a question can be about | `APP.subjects = fn(ctx, ids)` → `{id: {"title", "url"}}` | `registry.subjects(ctx, ids)` (the 물어보기 page) |
| its frame around a page of the assistant | `APP.frame = fn(page, request, me)` → `{"frame": {"name": its React frame (`defineFrame`), ...what it draws}, "shell": the page's tab and mode}` or `None` | `registry.frame("ask", request, me)`: 물어보기 stands under 정부 혜택's tabs |
| the screens the chat can open | `registry.App(..., pages=[registry.Page(key, url, label, hint)])` | `registry.pages()` (the chat's `open`) |
| a background worker | `registry.add_worker(start)` | boot, once (not when `LIFE_DISABLE_WORKER=1`) |
| a start-up repair | `registry.on_startup(fn)` | boot, before the workers |
| a card of 설정 | `registry.add_settings_section(key, order, context)` on the server, `defineSection("settings", key, Card)` in its `ui/*.section.tsx` | the 설정 page; `context(ctx, request)` returns what its card draws (merged into the page's data), `None` hides it |
| lines in a built app's menu | `registry.add_app_links(fn(ctx, app_row))` | the app kit's app bar |

`Ctx` (`life.core.context`): who is asking. `Ctx.of(request, me, policy=None)` in a route,
`Ctx.for_member(member_id)` in a worker (close it). Fields: `me` (the member's connection, the family
file attached), `member_id`, `is_admin`, `today`, `policy` (opened on first use).

## 4. Actions (`life.core.actions`): every feature also through the chat

Whatever a button does, the chat must be able to do, with the same checks. So the thing is written
once, as a function of `(ctx, **args)` in the domain's `actions.py`:

```python
@action("app.purge", label="앱 완전히 지우기", confirm="type_name",
        params={"app_id": Param("int", "지울 앱")},
        describe=lambda ctx, a: "...", confirm_name=lambda ctx, a: app_name)
def purge_app(ctx, app_id: int) -> dict:
    ...   # checks who may (ActionError(403, ...)), does it, returns a dict
```

- The screen's API route keeps its address and answer and calls `actions.run(ctx, key, args, typed=...)`.
  A new button may call the generic `POST /api/actions/{key}` (`Life.act(key, args, typed)`).
- The chat lists `actions.catalog(ctx)` to the model, shows a card from `actions.describe(ctx, key, args)`
  for the one it picked, and runs it with `source="chat"` when the member presses 적용.
- The function never trusts its caller: ownership ("나만" apps, the maker only), state and limits are
  checked inside. A refusal is `ActionError(status, message)` with words the member can read; the shell
  turns it into the usual `{"error": message}` answer.
- `confirm`: what the screen asks first: `"none"`, `"card"` (a yes), `"type_name"` (the member types
  `confirm_name(ctx, args)`, e.g. the app's name). In the chat every action waits for 적용 on its card.
- `secret=True` (passwords, an app's account values): never through the chat or a prompt; the chat
  gives the screen's link (`where`). `chat=False`: needs the member's own device (push subscription).
  Of such an action the chat reads only the arguments that say which screen (`Param(..., where=True)`:
  the app whose accounts they are), never a value it would store.
- `outcome=lambda ctx, args, result: {...}`: what the action says once it is done, where a button's
  own screen would show it: `text` (a line), `url` (a page of life to open), `once` (words shown at
  that moment and kept nowhere: an invite link). Without it the chat says "했어요.".
- Keys are `<domain>.<verb>`: `app.finish`, `app.purge`, `benefit.state`, `stocks.trend`, `prefs.theme`.
- Test each action twice: through its screen route and through `actions.run(..., source="chat")`.

## 5. The report (`life.core.report`): one shape for every app

An app does not draw its part of the home, the briefing or a push. Its `report.py` returns a `Report`
and the assistant's pages draw every app alike (`assistant/briefing/ui/report.tsx`) (chapter 40 has the table of what each field
becomes): `tiles` (its numbers; the first is its headline), `coming` (dates; `remind` = said in the
morning push), `notices` (`style`: `row`, `callout`, `note`, `banner`), `count`, `note`, `facts`,
`summary`, `empty`, `progress`, `next`, `badge`, `digest` (its own part of the morning push),
`weekly` (its line of the weekly push). An app counts its days from `ctx.today`. The apps a member
made are reported by `life.tools.appkit.report`. A new app shows on the home, in the briefing and in
the pushes by returning a `Report`: it adds no template and the briefing gets no line of code.

## 6. Events (`life.core.events`)

`events.publish("profile.changed", member_id=1, keys=[...])`, `events.on(kind, fn)`. In this process
only; for one domain to *do* something when another changed, without importing it. What the pages show
does not depend on it: the live refresh watches the databases (chapter 12).

## 7. Pages

- **Every page is React** (chapter 12). A domain's page is one component in its `ui/<x>.page.tsx`,
  registered with `definePage("<name>", Component, {live?, start?})`; the server draws it with
  `server.page(request, "<name>", data, title=..., tab=...)`, which sends `react.html` (it extends
  `base.html`) with `data` as JSON. The page's name is on `<main id="main" data-page="name">`. All
  sources are built into one file, `/static/life-react.js` (`npm run build`, committed;
  `tests/web/test_react_build.py` fails when the build is older than the sources).
- **The page's JSON carries what the page draws**, nothing more (no raw values it does not show, no
  secrets). Dates and numbers are formatted on the page (`core/web/ui/fmt.ts`, the same words as the
  server's `fmt`).
- Parts other domains bring are registered by name the same way: a frame around a page
  (`defineFrame` in a `*.frame.tsx`; `<Framed>`), the cards of 설정 (`defineSection` in a
  `*.section.tsx`). A page never imports another domain's part: it names it.
- **No inline script or style** (CSP `default-src 'self'`). The templates left (`base.html`,
  `react.html`, and the pages outside a member's session: `login.html`, `setup.html`, `error.html`,
  `join.html`) run no script of their own.
- After a change: `refresh()`, never `location.reload()`. To another page: `go(url)`, never
  `location.assign()` (both from `core/web/ui/life.ts`). Pages are swapped in without a full load, and
  a page follows the data by itself: when anything changes the member's data (another device, the
  chat's worker, the nightly run), the open page gets its new data and React draws the difference
  (chapter 12). Typed text and open panels stay. Give the rows of a list `data-key="<id>"` (and a
  React `key`). `live: false` for a page that keeps itself current (it polls: `core/web/ui/wait.ts`);
  `live` as a function when that depends on what the page shows now.
- **Asking the server**: `api(method, url, body)` and `act(key, args)` of `core/web/ui/life.ts` (they
  add the `X-Life` header and throw with the server's message); `useBusy()` and `BusyButton` for a
  button that waits, `ErrorLine` for the error under it (`core/web/ui/page.tsx`); `toast`, `confirm`;
  `openSheet` (`core/web/ui/sheet.tsx`) for a sheet whose body React draws. Components and their
  classes: the UI kit (chapter 20, `/settings/ui`). What a page binds outside its own tree (a listener
  on `window` or `document`, an interval) it takes off when it goes.
  `tests/web/test_page_scripts.py` holds every domain to this, and `tests/test_layers.py` holds the
  React imports to the layers.
- A link that must load a document (a download, a page outside the app): `data-full-load`.
- **A GET changes nothing in a database** (`tests/web/test_reading.py`): a page is fetched a moment
  before its link is clicked and again whenever the data changes, so a GET that wrote would count
  as seen what nobody saw and would refresh the page for ever. What a page must note about being
  looked at, it posts once it is on screen (an effect).
- Tests draw the pages: `tests/support/web.py` `RenderingClient` runs each page in Chromium, so
  `client.get(url).text` is the page as drawn; `client.use(url, work)` presses it (Playwright).
- CSS: shared rules are in `core/web/static/style.css` and the kit's `life-ui.css`. A domain's own
  rules go in its `static/<domain>.css`, added with `server.add_stylesheet("<domain>.css")` in its
  `routes.py`. Move a block out of `style.css` only when you change it.
- User-facing text is Korean. Identifiers, comments and logs are English.

## 8. Code

- Python 3.12, type hints, stdlib `sqlite3` (no ORM), `pathlib`. Windows 11; the repository path has
  spaces and Korean characters: never build shell strings, pass argument lists to `subprocess`.
- UTF-8 everywhere: `encoding="utf-8"` on every text `open`, `read_text`, `write_text`, `subprocess`.
- Runtime data is never in the repository: everything is under `LIFE_HOME` (default
  `%USERPROFILE%\.life`). Never write test data into the real home.
- Timestamps are UTC ISO-8601 with `Z` (`config.now_iso()`); dates `YYYY-MM-DD`; today is the local
  date in Asia/Seoul (`config.today_local()`).
- Dependencies are those in `requirements.txt`. Need another: say so, do not add it.
- Prompt texts change model behaviour: move them freely, reword them only on purpose.
- Secrets live only in `<life home>\secrets\`: never in chat, URLs, logs, prompts, docs or tests.

## 9. Tests

- `tests/` mirrors `src/life/`: `tests/core`, `tests/tools/appkit`, `tests/apps/benefits/pipeline`,
  `tests/assistant/chat`, ... `tests/web` checks every domain's pages and API together and belongs to
  the shell. Fixtures used by more than one domain are plugins in `tests/support/` (`web.py`: `client`,
  `seeded`; `pipeline.py`: `mk_doc`, `put_item`; `collect.py`: file factories), loaded by
  `tests/conftest.py`. Import helpers as `from tests.support.web import XLIFE`.
- No network and no real model: `FakeProvider` and saved fixtures. Each test gets its own `LIFE_HOME`.
- Run: `python scripts/partest.py -n 10` (every test, about two minutes; arguments go to pytest),
  or `python -m pytest tests/apps/benefits -q`. `python scripts/names.py` lists names used but never
  bound (after moving code); `python scripts/docnames.py` lists names a chapter mentions that the
  code no longer has (after renaming). The venv has no pip; run with `%USERPROFILE%\.life\venv\Scripts\python.exe`.
- `pyproject.toml` holds only pytest's settings: `pythonpath = ["src", "."]`, and
  `--import-mode=importlib`, so test files in different folders may share a base name. Test modules
  do not import each other: what two of them need is a fixture in a `conftest.py` or `tests/support/`.
- A change is done when the whole suite passes, not only the domain's.

## 10. Running and deploying

- The package is not installed (a `.pth` file breaks on the Korean path): `PYTHONPATH=src`,
  `python -X utf8 -m life <command>`. `scripts\life.ps1` does that with the venv's Python and
  `PYTHONDONTWRITEBYTECODE=1`, and ends with Python's exit code.
  `life serve` is the web app (`life.boot:create_app`), `life run-daily` the daily job.
- The real server runs from the `main` checkout's `src` (scheduled task "Life Server", port 8054).
  Work happens on a branch in a worktree; `main` changes only at deploy.
- Deploy: (1) no `chat_turns` row is queued or running; (2) back up the databases when a migration is
  included; (3) stop the python processes whose command line has `-m life serve`; (4) merge into `main`;
  (5) `Start-ScheduledTask 'Life Server'`; (6) `GET http://127.0.0.1:8054/healthz` answers 200.
- Trying a change: a scratch server with its own `LIFE_HOME` and port. Never the real home.

## 11. Leave alone

- `docs/BUILD_PROMPT.md` (brought up to date only when the user asks).
- GANT (`TradingAgents-V4`) code: life only reads its API.
- Scheduled tasks, the Cloudflare tunnel, global installs: the user's.
- Another domain's files. Needing a change there: write it down in your report; the shell's owner fits it.

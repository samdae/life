# 12. Core: the web shell

Code: `life/core/web/`, `life/boot.py`, `life/cli_web.py` · Tests: `tests/web/`, `tests/core/test_live.py`,
`tests/core/test_auth.py`

What every domain's pages stand in: the gate, one way to answer, pages, templates and static files
found by name, `base.html` with the tab bar, `app.js` (`Life.*`), the shell that swaps pages in and
keeps a page in step with the data without loading it again, and the React pages' own library
(`core/web/ui/`, section 5).

```
server.py     folders of every domain, static_url, render, the answers, the gate, install()
routes.py     core's own addresses: /healthz, login and logout, POST /api/actions/{key},
              GET /api/events, the push devices, sw.js, the icons
live.py       the watch on the database files behind GET /api/events
fmt.py        template filters: kdate, dday, dday_class, kdatetime, kstamp, safe_url, emph,
              ktokens (token counts: 4,500 / 12.3만 / 1.2억), group_int (ui/fmt.ts says the same)
templates/    base.html, react.html (a React page), login.html, setup.html, error.html
static/       app.js, motion.js, sw.js, life-react.js (the built pages), style.css, icons/,
              manifest.webmanifest
ui/           the React pages' library: page.tsx, life.ts, fmt.ts, frame.tsx, sections.tsx,
              sheet.tsx, wait.ts, badge.tsx (section 5)
```

## 1. Assembly (`life/boot.py`)

`DOMAINS` names every domain's `routes.py`, bottom layer first. `load()` imports them (each registers
what it offers: its app and report, actions, workers, start-up steps, sections of 설정, style sheets);
`create_app()` then checks that no template or static name exists twice (`server.check_unique`),
installs the shell (`server.install`) and includes each module's `router`. On start-up: `init_all()`,
`registry.run_startup()`, and `registry.start_workers()` unless `LIFE_DISABLE_WORKER=1`.

Anything that reads the registry outside the server (a script, a test) calls `boot.load()` first;
`tests/conftest.py` does it once per session.

`cli_web.py` adds three commands (`register(subparsers)`): `serve [--host 127.0.0.1] [--port N]`
runs `create_app()` under uvicorn (the port from the settings unless given); `set-password
[--member N]` sets a member's password (the first member unless given; asked twice without echo,
"<name>의 새 비밀번호 (N자 이상)"; exit 1 for no active member of that id or two different entries; the
member's sessions end: this is how a forgotten password is reset); `push-test` sends a test push to
every member's devices.

## 2. `server.py`

- **Folders.** `TEMPLATE_DIRS` and `STATIC_DIRS` are every `<domain>/templates` and
  `<domain>/static` under `life/`, the shell's own first. `render(request, "login.html")` and
  `/static/life-ui.css` therefore need no folder, and a name used twice is an error at start-up.
  A page is named by its `definePage` (`ui/*.page.tsx` of any domain); a name used twice fails
  `tests/web/test_page_scripts.py`.
- `static_url(name)` → `/static/<name>?v=<10 hex of the content>`; `/static/` answers
  `Cache-Control: no-cache`. A changed file gets a new address at once; the shell reads these
  addresses to tell a newer build (section 5).
- `add_stylesheet(name)`: a domain's own CSS, linked on every page after `life-ui.css` and
  `style.css`. `template_globals(**values)`: names a domain's templates use everywhere.
- Dependencies: `policy_db`, `me_db` (the logged-in member's file with the family's attached),
  `family_db`; `member_of(request)`.
- Answers: `page(request, name, data, *, title="life", status=200, tab=None, **frame)` (a React
  page, section 5; `frame`: `bare`, `app_mode`; `tab="chat"` is the chat's mode); `render(request, name, *, status=200,
  tab=None, **context)` for the templates left (adds `page_name` = the template's name, `theme`,
  `member`); `error_page(request, status, message, detail=None)`;
  `json_error(status, message)` → `{"error": message}`; `bad_request(message)`; `as_dict(payload)`,
  `values_of(payload)`; `setup_page(request)` (503 until a password is set).
- **The gate** (`security_middleware`, on every request), in this order:
  1. an API write (`/api/…`, not GET/HEAD/OPTIONS) without the header `X-Life: 1` → 403;
  2. public paths pass (`/login`, `/healthz`, `/sw.js`, the manifest, the favicon, `/static/`, `/join/`);
  3. no password set → 503 (the setup page, or JSON for an API);
  4. no session → 401 JSON for an API, else 303 to `/login?next=…`; with one, `request.state.member`.
  Every response gets `Content-Security-Policy: default-src 'self'; frame-ancestors 'none'` (unless
  the route set a stricter one: an app's frame), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin`. An unhandled error is logged and answered as the usual 500.
- `install(app)` adds the gate, `/static`, and the error handlers: 404/405 pages or JSON,
  `ActionError` → its status and message in the usual shape, a request FastAPI could not read → 400.

## 3. `routes.py`: core's own addresses

| | |
|---|---|
| `GET /healthz` | `{ok: true}` |
| `GET /login`, `POST /login`, `POST /logout` | chapter 10 (auth) |
| `POST /api/actions/{key}` `{args, typed?}` | runs a registered action for the member (`life.core.actions`): `{ok, result}`; what `Life.act` calls |
| `GET /api/events` | the live stream of an open page (section 6) |
| `GET /api/push/key` | the VAPID public key |
| `POST /api/push/subscribe` `{endpoint, keys}` | action `push.on` (this device; not offered to the chat) |
| `POST /api/push/unsubscribe` `{endpoint}` | action `push.off` (this device) |
| `POST /api/push/test` | action `push.test` → `{sent, removed, failed}`. Its `outcome` (`_test_told`) gives the chat the four sentences the 알림 card shows: sent, an expired device removed, a failure, no device. The three push actions name `/settings#push` (the 알림 card) as their screen |
| `GET /sw.js`, `/manifest.webmanifest`, `/favicon.ico` | files |

## 4. `base.html` and what a page is

Every page extends `base.html`: blocks `title`, `content` (inside `<main>`), `scripts`. A React page
is `react.html` (section 5); the others are the pages outside a member's session (login, setup, the
error page, an invitation).

- `<html data-theme? data-nav="tab|deep" data-tab-index>`: the theme chosen in 설정 (absent = follow
  the phone), and where the page sits for the motion (tab pages: 홈 0, 브리핑 1, 설정 2).
- `<body data-app>` on every page of the app (absent on login and setup: `bare`); class `app-mode`
  (an app's full screen, no tab bar) or `chat-mode`.
- `<main id="main" data-page="<page name>" class="shell …">`: the page. Its component registers
  under that name (`definePage`, which calls `Life.page`).
- The tab bar `nav.tabbar` (홈, 브리핑, 설정, and the round chat button) on tab pages.
- Scripts, all `defer`: `life-ui.js`, `app.js`, `life-react.js` (every page and part). `motion.js` is
  in `<head>` without defer. No inline script or style (CSP).

## 5. `app.js`: `Life.*` and the shell

```js
Life.page(name, {mount(root), unmount(), update(root)?, start(root)?, live?})   // what definePage calls (below)
Life.go(url, {replace}?)        // to another page of life: swapped in
Life.refresh()                  // this page again with the server's data: Promise<changed>
Life.act(key, args, typed)      // run an action (POST /api/actions/{key})
Life.api(method, url, body)     // fetch with X-Life; throws Error(message) with .status and .data; 401 → login
Life.busy(button, work, label?) // disabled and .is-busy while work() runs
Life.showError(box, text); Life.errorBox(el); Life.toast(message, opts); Life.confirm(message, opts)
Life.push.{supported, current, subscribe, unsubscribe}
Life.patch(live, was, now)      // the shell's own; exposed for tests
```

### Pages

A page (what `definePage` registered) keeps nothing between showings. `mount(root)` runs when its page is on screen
(`root` is `<main>`), `unmount()` before it leaves: stop timers and streams, remove listeners put
outside `root`. Several scripts may name the same page (설정 is made of the sections of many
domains): each is mounted.

`start(root)` (optional) places the page's own scroll when the page is drawn anew: after a full
load (on `DOMContentLoaded`, after the mounts) and after a swap that is not back/forward. It returns
true when it placed the page; the shell then neither scrolls to the address's `#id` nor to the top.
It is not called on back/forward: the page comes back where it was left. The chat uses it to start
at its end (chapter 41).

### Swapping pages

A click on a link to another page of life does not load a document. The shell fetches the page,
loads the scripts it names that are not loaded yet, and inside a view transition replaces `<main>`,
the tab bar, `<title>`, the theme and motion attributes of `<html>` and the class of `<body>`; then
the old page's parts are unmounted and the new page's mounted. History and scroll are the shell's:
`pushState` per page, the scroll position kept in the entry's state and put back on back/forward
(and after a full load); a page with `start` places itself instead, except on back/forward.

- Taken: same-origin links without `target`, `download` or `data-full-load`, to a path that is not
  a file or one of `/static`, `/api`, `/files`, `/login`, `/logout`, `/setup`. A link to the page
  on screen scrolls to its top and refreshes it; a `#jump` inside the page is the browser's.
- Loaded whole instead (always correct, only slower): an answer that is not a page of the app (a
  file, the login after the session ended), and **a newer build**: a script or style sheet the page
  names with another `?v=` than the one loaded. So after a deploy an open app picks up the new
  files at its next step.
- A press on a link (`pointerdown`) starts the fetch; the click a moment later uses it.
- An open sheet or dialog is closed first (`LifeUI.closeLayers`, with the history step it added);
  the kit's own history steps (same address) are left to the kit.
- Motion: `motion.js` gives the kind (`tab-next`, `tab-prev`, `push`, `back`) from where the two
  pages sit; `style.css` "moving between pages" animates only `<main>`. A slow fetch shows
  `.go-bar` after 200 ms. A full load moves the same way (the browser's own transition).

### Refreshing: only what changed

`Life.refresh()` fetches the page again and compares the server's `<main>` with the one the page was
drawn from (`motion.js` keeps the first, before any script touches it). Nothing different: nothing
happens. Otherwise:

- **In place** when every mounted part has `update` (a page without a script counts): `patch` walks
  the server's old and new trees together and changes the live elements only where the two differ.
  What did not change stays the same node, with its listeners, focus, scroll, typed text, open
  `<details>`. Children are followed by `id` or one of `data-key`, `data-coming`, `data-app-key`,
  `data-item-id`, `data-question`, `data-turn`, `data-id` (**give the rows of a list `data-key`**),
  the rest by kind and order. Where the page itself changed a part since (the kit drew a picker, a
  script added or moved rows), that part takes the server's children as they are. Then each part's
  `update(root)` runs: a script that listens on `root` leaves it empty; one that listens on elements
  binds the new ones.
- **Anew** otherwise: unmount, a new `<main>`, mount; the scroll stays.

`refresh` never reloads unless the page is no longer the app's (logged out, a newer build).

### React pages (`core/web/ui/`, `life/boot.tsx`)

Every page of life is a React component. The shell above stays what it was (swap, history, live
refresh); a React page is a page part of it.

```
life/boot.tsx            the bundle's entry: loads every *.frame.tsx and *.section.tsx, then every
                         *.page.tsx under life/ (import.meta.glob), and counts the pages drawn
core/web/ui/page.tsx     definePage(name, Component, {live?, start?, updated?}); usePage();
                         has, cx, ErrorLine, useBusy, BusyButton, messageOf
core/web/ui/life.ts      typed doors to the shell and the kit: api, act, refresh, go, toast, confirm,
                         ui() (LifeUI), push() (Life.push)
core/web/ui/fmt.ts       what fmt.py's filters do, for the pages: kdate, kdatetime, kstamp, dday,
                         ddayClass, safeUrl, emph, ktokens, groupInt, truncate, todayIso, weekday
core/web/ui/frame.tsx    defineFrame(name, Frame); <Framed frame={data.frame}>: an app's frame around
                         another domain's page, by name (registry.frame)
core/web/ui/sections.tsx defineSection(page, key, Part); <Sections>: a page made of other domains'
                         parts (설정); useChoice: a choice saved at once that follows the server
core/web/ui/sheet.tsx    openSheet(title, body(sheet), {focus}): a LifeUI sheet whose body React draws;
                         <sheet.Foot> for its row of buttons
core/web/ui/wait.ts      useWaiting(waits, onRow?): polls background work, then refresh()
core/web/ui/badge.tsx    <Badge text kind>
package.json, vite.config.ts, tsconfig.json   the build (npm run build → static/life-react.js)
```

- **Drawing.** `server.page(request, name, data, title=, tab=, **frame)` renders `react.html`: in
  `<main data-page="name">` a `<script type="application/json" data-page-data>` with
  `{today, tz, data}` (`page_json`: nothing in it can end the element) and an empty
  `<div data-react-root data-native>` (`data-native`: the kit leaves the fields inside alone; the
  pages call its pickers themselves). `definePage` registers `{mount, update, unmount}` with
  `Life.page`: `mount` reads the JSON and draws into the root (synchronously, `flushSync`, so the
  shell places the page right after), `update` draws again with the JSON of a refresh, `unmount`
  takes the React tree away. `today` and `tz` set the clock `fmt.ts` counts days from.
- **Refreshing.** The server's `<main>` of a React page is its JSON and an empty root. A refresh
  that brings other JSON puts it in place and calls `update`: React changes only what differs, so
  focus, typed text, an open fold and the scroll stay. A component's own state (what is typed, a
  choice not saved yet) is kept across a redraw; `useChoice` follows the server's value once nothing
  is pending.
- **Building.** `npm run build` (vite) writes `core/web/static/life-react.js`, whose first line names
  the hash of the sources (`tests/web/test_react_build.py` fails when the committed build is older
  than the sources). `tsc` runs first: an unused import fails the build. The file is committed: the
  server needs no Node.
- **Removed `/static/*.js`.** The page scripts went as their pages turned React (these addresses now
  answer 404; nothing outside life named them): `benefits.js`, `questions.js` (30), `stocks.js` (35),
  `coming.js`, `home.js`, `home-prefs.js` (40), `browse.js` (47), `chat.js`, `chat-cards.js`,
  `chat-nudges.js`, `ask.js` (41), `family.js` (45), `profile.js` (44), `settings.js` (46),
  `suggest.js` (43), `fields.js` (10), `apps.js`, `appframe.js`, `apps-settings.js` (22),
  `gallery.js` (20). Left in `static/`: `app.js`, `motion.js`, `sw.js`, `life-ui.js`, `life-react.js`.

## 6. Live: the page follows the data (`live.py`)

`GET /api/events` is an event stream. It says `hello`, then `change` whenever the member's data
changed, and a comment every 20 s so nothing in between closes it.

- What is watched is the database files: `PRAGMA data_version` moves when another connection
  commits. A change counts whoever made it (a request, the chat's worker, the nightly run in another
  process); nobody has to announce it. One thread (`life-live`) looks once a second at the files of
  the members with an open page (their own, the family's, the policy database); a stream only
  waits for its member's number, so it costs the event loop nothing. Pages of one member share a
  `Watch`; it closes with the last page.
- `app.js` on `change`: refresh, unless the page says `live: false` (it keeps itself current; a
  part may give `live` as a getter, which is asked at every change: the benefits pages are not live
  while a card shows its 되돌리기 note) or
  the member is in the middle of something: a sheet or dialog is open, a text field has the focus,
  something is `.is-busy` or `.is-editing`. Then it tries again shortly. A change that changed
  nothing on this page makes the next ones wait longer (2 s up to 60 s) until the member does
  something or the page really changes.
- Hidden, the page closes its stream; shown again after more than 3 s it refreshes once. After the
  stream breaks (the server restarted) the browser reconnects and the page refreshes once.

```python
POLL_SECONDS = 1.0; TICK_SECONDS = 0.5; PING_SECONDS = 20.0; RETRY_MS = 3000
class Watch: look() -> bool; version; streams; close()
def open_watch(member_id) -> Watch; close_watch(watch); stop()
async def stream(member_id, gone, ...) -> AsyncIterator[str]
```

## 7. The rest of `static/`

- `motion.js`: `LifeMotion.here(doc?)`, `LifeMotion.type(from, now, traverse)`, `LifeMotion.served`;
  sets the transition's type on a full load (`pagereveal`).
- `sw.js`: web push only (shows the notice; a tap focuses or opens the app at the notice's `url`;
  `quiet_on` skips a notice about a page that is open in front). It caches nothing. `GET /sw.js`
  answers with `Service-Worker-Allowed: /` and `Cache-Control: no-cache`.
- `manifest.webmanifest`: name `life`, `display: standalone`, `start_url: /`, the icons (`icon-192`,
  `icon-512` with `purpose: any`; `maskable-192`, `maskable-512` full bleed; `favicon.svg`) and three
  shortcuts shown on a long press of the app icon (채팅 `/chat`, 내 혜택 `/wallet`, 브리핑 `/briefing`).
  `base.html` links it with `crossorigin="use-credentials"` (it is behind the same login).
  `GET /manifest.webmanifest` (`routes.manifest`, 2026-12-11) answers the file with `theme_color` and
  `background_color` set to the page's bottom edge in the member's scheme (`EDGE_BOTTOM`: `#0e1719` dark,
  `#e9f1ee` light = life-ui.css `--edge-bottom`), because Chrome paints Android's gesture bar under the
  installed app (and the splash) with the manifest's `theme_color`, not with the page: a light one left a
  white strip under the dark page. The scheme (`manifest_scheme`): the member's 화면 테마 (the session is
  read here, the path being public), for 폰 설정 따르기 the phone's `Sec-CH-Prefers-Color-Scheme` (every
  response sends `Accept-CH: Sec-CH-Prefers-Color-Scheme`), else dark; `Vary: Cookie,
  Sec-CH-Prefers-Color-Scheme`. It also carries `color_scheme_dark` (w3c/manifest #1207) for a browser
  that switches by itself. An installed app takes new colours only when Chrome updates its WebAPK (all its
  windows closed, charging, on Wi-Fi) or when it is installed again.
- `icons/`: every file is written by `scripts/make_icons.py` (standard library only) and committed:
  the app icons above, `apple-touch-icon.png` (180), `favicon-32.png`, `favicon.ico` (16/32/48) and
  `badge-96.png` (white on transparent: the small icon of a notification).
- `style.css`: the shared rules (shell, tab bar, cards, rows, motion). A domain's own rules go in its
  own file (`server.add_stylesheet`).
- `app.js` is the shell alone. It holds no page's and no app's buttons: 다가오는 일 ✓ is the
  briefing's `ui/coming.tsx` (chapter 40), the benefit cards' buttons are `ui/parts.tsx` of 정부 혜택
  (chapter 30).

## 8. Tests

`tests/web/` (every domain's pages and API together; `test_reading.py`: no GET writes;
`test_page_scripts.py`: every page keeps to the contract above, every page the server draws is
registered once; `test_react_build.py`: the build is from the sources as they are),
`tests/core/test_live.py` (the watch across connections, the stream's lines),
`tests/core/test_auth.py` (the gate).

The pages are drawn in the tests: `tests/support/web.py` `RenderingClient` is a `TestClient` whose
`get` of a page runs it in Chromium (Playwright) and gives back the document as drawn; a page error
or a console error fails the test. `client.raw(url)` is the document as the server sent it,
`page_data(client, url)` its JSON, `client.use(url, work, expected_error=None)` opens the page and
runs `work(page)` (pressing, typing), then gives back the page as drawn then. The shell's swap, back
and scroll are checked by hand on a scratch server (its own `LIFE_HOME` and port).

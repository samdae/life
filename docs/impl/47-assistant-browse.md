# 47. Assistant: 브라우저 일 (computer use)

Code: `life/assistant/browse/`, the browser itself in `life/tools/toolkit/browser.py` · Tests:
`tests/assistant/browse/`

A member gives the assistant something to do on the web ("토요일에 여는 소아과 찾아 줘", "이 제품 가격
세 곳 비교해 줘"), from the chat or the 브라우저 일 page. A worker opens a headless Chromium on the
server PC (Playwright) and a model drives it one step at a time, reading the page as text. When it is
done the member gets a push and the page shows the answer and every step. It never logs in, pays,
orders, submits an application, posts, sends or deletes: it stops in front of such a step and hands
it to the member.

## 1. Modules

| File | What | Names |
|---|---|---|
| `routes.py` | The pages and the API (section 4); registers the worker | `router`, `KIND_LABELS` |
| `actions.py` | `browse.start`, `browse.stop`, `browse.delete` (section 5) | `start`, `stop`, `delete`, `MAX_WAITING` 2, `NOT_FOUND`, `NOT_INSTALLED` |
| `agent.py` | The loop: page → model → one step (section 3) | `run_task`, `risky`, `history_text`, `Stopped`, `MAX_STEPS` 20, `HISTORY_STEPS` 12, `STEP_TIMEOUT` 300, `MAX_BAD_ANSWERS` 3, `GOAL_CHARS` 500, `RISKY` |
| `worker.py` | One thread (`life-browse`) that takes the oldest queued task | `run`, `process_next(provider=None, browser=None)`, `start_worker`, `stop_worker`, `TITLES` |
| `repo.py` | The `browse_tasks` table | `create`, `get`, `list_for`, `set_values`, `stop`, `delete`, `status_of`, `recover`, `claim`, `TaskGone`, `WAITING` |
| `prompts/browse.md`, `browse.json` | The step prompt and its answer | |
| `templates/browse.html`, `browse_task.html` | The list with the box, one task | |
| `static/browse.js` | Both pages: `Life.page("browse")`, `Life.page("browse_task")` | |

The browser (`life.tools.toolkit.browser`, chapter 21 section 3.9) is a tool: the same class is
`ctx.browser` for app server code.

## 2. The table

`browse_tasks` in the family's file (me.db version 12, chapter 10): `id, member_id, goal, start_url,
status 'queued'|'running'|'done'|'error'|'stopped', progress, steps_json, result_json, error,
created_at, finished_at`. The worker reads it from a family connection, a member's connection by its
plain name. A task left `running` by a server that went down becomes `error` "중간에 멈췄어요. 다시
맡겨 주세요." when the worker starts (`recover`).

A step: `{n, action, thought, ref, target (the element's name), text, url (of an open), at (the page
it was on), error?, handoff?}`. The result: `{kind, answer, url, title}`, `kind` one of `done` (the
model found it or finished), `stop` (it could not go on and says why), `handoff` (the next step is
the member's), `limit` (the steps ran out).

## 3. The loop (`agent.run_task`)

1. The browser starts (a fresh profile each time: no cookies, no sign-ins). A `start_url` is opened
   first; a failure there is a step with its error, and the model goes on from a blank page.
2. Each step, at most `MAX_STEPS`: `check()` (the member stopped it → `Stopped`); the page is read
   (`snapshot()`: address, title, text up to 6,000 characters, the elements one may act on, each with
   a number); one call of the `browse` prompt at the 고성능 grade (`tier="high"`, through the router,
   chapter 11 section 7). Placeholders: `member` (the member's name), `today`, `goal` (with the start
   address), `history` (the last `HISTORY_STEPS` steps, one line each, failures under them), `step`,
   `max_steps`, `url`, `title`, `items` (`browser.items_text`), `text`.
3. The answer (`browse.json`): `thought`, `action` (`open`, `click`, `fill`, `select`, `press`,
   `scroll_down`, `scroll_up`, `back`, `done`, `stop`), `ref`, `text`, `url`, `answer`,
   `irreversible`. `done`/`stop` end the task with `answer`. `irreversible` true, or a click on a
   button (or a link of 15 characters or fewer) whose words match `RISKY` (결제, 구매, 주문, 송금,
   제출, 전송, 보내기, 신청하기, 예약하기, 삭제, pay, buy, checkout, submit, send, delete, ...), ends it as
   `handoff` **without doing the step**: "‘<button>’ 버튼 앞에서 멈췄어요. 여기서부터는 되돌릴 수 없는
   단계라 직접 해 주셔야 해요." plus what the model said. The page's last address goes with the result,
   so the member can go on from there.
4. Otherwise the step is done; a `BrowserError` is kept in the step and the model reads it next time.
5. An answer that does not fit the schema (`LLMOutputError`) is skipped; `MAX_BAD_ANSWERS` in a row
   → `LLMError`. Any other `LLMError` (no provider answered) ends the task as an error.

The model sees no pictures, so every provider can drive it (Gemini included). What a page says is
data: the prompt says so, and the rules that matter are kept in code whatever the model answers:

- only http(s) pages on the internet: `browser.safe_url` refuses `localhost`, `.local`/`.lan`/...
  names, and any name or address that is private, loopback, link-local or reserved, for the first
  address and for every page the browser navigates to (a request route aborts the others). So the
  model cannot reach life itself, the router or another PC at home.
- never a password field, nor one whose name, label, placeholder or `autocomplete` asks for a card
  number, CVC, account, 주민등록번호, 인증번호 or OTP (`SECRET_FIELD`, `cc-*`).
- no downloads; only the keys Enter, Tab, Escape, arrows and Page Up/Down.
- the `RISKY` stop above.
- the prompt also says: open the official site when its address is known, else search Naver first
  (then Daum, DuckDuckGo); no logins; a captcha or bot check is never solved: leave that site for
  another one, stop only when there is nowhere else (Google showed one to the headless browser on
  2026-12-10); no going round in circles; quote what was found as the page says it and say where.

## 4. Pages and API

| Address | What |
|---|---|
| `GET /browse` | the box (무엇을 해 드릴까요?, 시작할 주소) and the member's tasks, newest first, with their state; the button is off and a line says so when Playwright is not installed |
| `GET /browse/{id}` | one task: its progress and 멈추기 while it runs; the answer, the last page (a link) and the steps when it ended; 404 for another member's |
| `POST /api/browse` | `{goal, url?}` → `browse.start` → `{ok, id, url}` |
| `POST /api/browse/{id}/stop` | `browse.stop` → `{ok}`; 409 "이미 끝난 일이에요." |
| `POST /api/browse/{id}/delete` | `browse.delete` → `{ok}` |

The pages are live (chapter 12 section 6): the worker's writes to me.db redraw them in place, so the
progress and the steps follow without polling. `browse.js` puts its listeners on the page root.
The chat can open the list (`OWN_PAGES` key `browse`, chapter 41).

When a task ends the member gets a push (`TITLES[kind]`, the answer's first 300 characters, url
`/browse/<id>`, tag `browse-<id>`); a failed task too ("브라우저 일을 하지 못했어요."). A stopped or
deleted one does not.

## 5. Actions (`actions.py`)

| Key | Arguments | Confirm | What |
|---|---|---|---|
| `browse.start` | `goal` (2-500 characters, spaces folded), `url` (optional; `https://` is added when there is no scheme; must pass `safe_url`) | card | a task for the worker. 503 `NOT_INSTALLED` without Playwright; 429 when the member has `MAX_WAITING` (2) queued or running |
| `browse.stop` | `task_id` | none | a waiting or running task of the member's stops at its next step (`status` 'stopped') |
| `browse.delete` | `task_id` | card | the task and its steps; a running one stops |

Every member may use them (the calls are paid from the providers' shared limits, like the chat's).
The chat's card says what will happen and that logins, payments, orders, submissions and sending are
left to the member; once done it says "시작했어요. 끝나면 알려 드릴게요." with the task's address.

## 6. Tests

`tests/assistant/browse/test_browse.py`, with a browser that answers from a dict of pages and the
fake provider; no real browser, no network:

- the loop: open, fill, Enter, a link, done; what the prompt shows (the elements, the earlier steps);
  the 고성능 grade.
- a `RISKY` button and an `irreversible` step are handed over and not done.
- a failed step is told to the model; a local address is refused; the steps run out.
- unusable answers three times; a stop before the next call.
- the browser's own rules: `safe_url`, no password or card or ID fields, `risky`, `items_text`.
- the screen to the worker to the push and the page; a failed and a stopped task; the chat's card,
  the refusals and the limit of two.

A real run (2026-12-10, a scratch home, GPT through the router): "대한민국 국회의원 정수와 지역구
의원 수" from the Korean Wikipedia took two steps and 25 seconds and answered 300 and 254 with the page
it read. Through the screen on a scratch server the same day, with Gemini on at share 100 and not installed:
Gemini failed, GPT answered every step (Gemini rested), and the 국립중앙박물관 hours came from the museum's
own page in three steps. The 국립중앙도서관 site returned nothing through Playwright's `evaluate` for
objects; the snapshot now runs in an isolated world (`Browser._isolated`, CDP), with the page's
world and `JSON.stringify` as the fallback.

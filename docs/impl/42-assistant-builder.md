# 42. Assistant: the app builder

Code: `life/assistant/builder/`

Making and changing an app: rounds of questions, the 기획서, writing the server code and test-running it, writing the screen, the preview.

The builder turns a request ("육아일기 앱 만들어줘", "가계부에 결제수단 칸 넣어줘") into an app: a spec
(collections and fields, and optionally jobs, actions and accounts), starter records, server code
(`app.py`) and a screen (one HTML document). It is a library: it has no routes, no tables and no
worker, and it knows nothing of the chat. The chat (chapter 41) calls it from a turn, passes a
function that says where the build is, keeps what comes back on the turn and makes the app only when
the member presses 이대로 만들기. Design: `docs/APP_CONTAINER.md` section 5; the app kit that checks
specs, screens and code and runs them is chapter 22.

## 1. Modules

| Module | Job | Public names |
|---|---|---|
| `plan.py` | The design call: questions in rounds, then the settled design (the 기획서 of a new app) | `design(me_conn, request, app, history, ask, provider, *, round_no=1) -> dict`, `card(request, settled) -> dict`, `may_ask(app, replies, message) -> (bool, round_no)`, `rounds_asked(replies) -> (rounds, planned)`, `clean_questions(raw)`, `family_text(me_conn)`, `money_fields_text()`, `MAX_QUESTIONS` 4, `MAX_ROUNDS` 3, `SKIP_QUESTIONS`, `PLAN_CONFIRM`, `TOOLKIT_SHORT_CHARS` 3000 |
| `code.py` | The app's server code: written, test-run, written again with what failed | `write(me_conn, request, spec, code_brief, seed, app, history, provider, *, progress) -> dict`, `run_summary(key, kind, label, result)`, `problem_text(tests, results)`, `CODE_TRIES` 3, `TEST_LOG_LINES` 15, `CODE_IN_PROMPT_CHARS` 60,000 |
| `screen.py` | The app's screen: written, checked, written once more when it breaks a rule | `write(request, spec, brief, sample, app, history, provider, *, progress) -> (screen, error)`, `ask_model(...)`, `SCREEN_TRIES` 2, `SCREEN_IN_PROMPT_CHARS` 150,000, `NO_SCREEN` |
| `make.py` | What one request comes to; the app from a settled design | `for_request(me_conn, request, app, history, ask, provider, *, round_no=1, progress) -> dict`, `from_plan(me_conn, card, history, provider, *, progress) -> dict`, `build(me_conn, request, spec, seed, brief, code_brief, app, history, shared, provider, *, progress) -> dict`, `dropped(old, new)`, `NO_CODE`, `MADE_FROM_PLAN`, `MADE_WITH_FAILED_TESTS` |
| `stages.py` | Where a build is, for the member who waits; the words of the push when it is done | `Progress` (`Callable[[str], None]`), `quiet(text)`, `PROGRESS_AGENT_PLAN`, `PROGRESS_AGENT_BUILD`, `PROGRESS_AGENT_FIX`, `PROGRESS_AGENT_CHECK`, `DETAIL`, `stage_of(text)`, `with_detail(progress, stage)`, `PROGRESS_PLAN`, `PROGRESS_CODE`, `PROGRESS_CODE_FIX`, `PROGRESS_SCREEN`, `PROGRESS_FIX`, `BUILD_STEPS`, `BUILD_STAGES`, `build_stage(turn, now=None)`, `elapsed_text(seconds)`, `done_words(build, plan, error)` |
| `engine.py` | Claude Code: one turn in a container (`life-dev`), its sign-in, its image, the guides it reads | `run_turn(draft, *, prompt, mode, session, progress, append, model, timeout) -> {session, say, ask, plan, error, cost, turns}`, `use_engine()`, `why_not()`, `warm()`, `auth_env()`, `image()`, `build_image()`, `prepare()`, `guides()`, `write_guides()`, `new_draft()`, `draft_path(name)`, `claude_dir()`, `TOKEN_FILE`, `TURN_SECONDS` 1800, `DEFAULT_MODEL` |
| `heal.py` | An app whose job stopped, fixed by Claude Code and tried for real | `heal(app_id, job_key, member_id) -> str`, `start()`, `MAX_PER_DAY` 2, `HEAL_FILE` |
| `session.py` | Making and changing an app with Claude Code: the cards, life's own check, the fix loop | `change(me_conn, app, prompt, *, request, progress)`, `for_request(me_conn, request, app, history, message, replies, *, progress)`, `from_plan(me_conn, card, *, progress)`, `check(me_conn, folder, app, shared) -> {build, problem}`, `wanted(app, replies, message)`, `open_card(replies, app_id)`, `continues(card, message)`, `questions_of(raw)`, `plan_of(me_conn, text)`, `app_session(app_id)`, `remember(app_id, build)`, `ENGINE` "claude-code", `MAX_FIXES` 2, `PLAN_TRIES` 2, `GO_BUILD`, `GO_FIX` |
| `material.py` | What the prompts get besides the request | `toolkit_text()`, `data_sample(seed, records)`, `SEED_IN_SCREEN_PROMPT` 8 |

Imports go down only: `life.tools.appkit` (spec, screen, code, runner, repo), `life.core`. A test
checks that no module of the builder imports the chat or an app
(`test_the_builder_does_not_know_the_chat_or_any_app`).

**The caller's side.** Everything the builder needs comes in as arguments: the member's connection,
the request, the app being changed (or None), the talk so far as text (`history`), whether it may
ask, and `progress`, a function called with one of the `PROGRESS_*` texts whenever a long step starts
(`stages.quiet` when nobody waits). Nothing is stored here; LLM cancellation (`LLMCancelled`) always
passes through, so 멈추기 cuts a build off.

## 2. One request: `make.for_request`

```
for_request(...) -> {"build": dict | None, "plan": dict | None, "questions": dict | None,
                     "error": str | None, "reply": str}
```

1. `progress(PROGRESS_PLAN)`, then `plan.design(...)`.
2. Questions (`questions`): the request is answered with questions and nothing else.
3. An error (`error`): the spec did not pass `spec.validate_spec`; its message.
4. A new app (`app is None`): stops at the 기획서, `plan` = `plan.card(request, design)`. The member's
   만들기 goes on with `from_plan`.
5. A change to an app: `build(...)` right away, `build` is the app itself (section 5).

`from_plan(me_conn, card, history, provider, *, progress) -> {"build", "reply"}` makes the app a
stored 기획서 describes, with no design call: the spec is validated again, then `build`. `reply` is
`MADE_FROM_PLAN`, with `MADE_WITH_FAILED_TESTS` added when a test run still failed.

## 3. The design call: `plan.design`

One call of the `build` prompt, `tier="high"`. Placeholders: `today`, `request`, `current_spec` (the
app's spec as JSON, or `없음`), `money_fields` (one `- key: label` line per profile field of type
money, for links), `history`, `may_ask` (`예` / `아니오`), `round`, `max_rounds`, `family`
(`family_text`: "가족 1명. 혼자 쓰는 life다." or "가족 N명: <names>. 지금 요청한 사람: <name>."),
`toolkit_short` (the head of the toolkit's guide, up to its "## 도구", at most 3000 characters: what
server code can and cannot do). The answer (`build.json`): `reply`, `questions`, `spec`, `seed`,
`screen_brief`, `shared`, `features`, `code_brief`.

```
design(...) -> {"reply": str, "questions": {...} | None, "error": str | None, "design": {...} | None}
```

- **Questions.** Only when the caller allows (`ask`) and at least one survives `clean_questions`
  (text 1–100 characters; `multi` / `single` with 2–8 distinct options of at most 40 characters;
  `text`; at most `MAX_QUESTIONS` 4): `questions` = `{request, questions: [{text, kind, options}],
  round, rounds}`.
- **Who may be asked** (`may_ask`): only a new app, up to `MAX_ROUNDS` 3 rounds in a row
  (`rounds_asked` counts the turns just before that ended in questions), not after its 기획서 (a
  request right after a plan changes the plan without asking again), and not when the message has
  `SKIP_QUESTIONS` "이대로 만들어 줘" (the form's 그만 묻고 기획하기). A change to an app is never asked
  about. `replies` are what the earlier turns kept, oldest first: questions under `build_questions`,
  a plan under `build_plan`, a build under `build`.
- **The settled design**: `{spec, seed, brief, code_brief, shared, features}`. `spec` passed
  `validate_spec`; `seed` is what `spec.clean_seed` keeps of the starter records; `brief` is
  `screen_brief`; `shared` is, for a new app, the model's `shared` when the family has more than one
  member, and for a change the app's present value (a change never moves an app between private and
  shared); `features` at most 12 lines of at most 80 characters.

`plan.card(request, settled)` is the 기획서 as the caller keeps it: `{request, spec, summary
(spec.describe), features, seed, brief, code_brief, shared}`.

## 4. The app's code: `code.write`

Only when the spec has code (`spec.has_code`: jobs, actions or accounts). Up to `CODE_TRIES` 3 times:

1. The `build_code` prompt, `tier="normal"`: `today`, `request`, `history`, `spec` (indented JSON),
   `code_brief`, `seed_sample` (`material.data_sample`), `toolkit` (the whole guide,
   `life/tools/toolkit/toolkit.md`), `current_code` (the last attempt, else the app's code, else
   `없음`; cut at 60,000 characters), `problem` (what failed last time, or `없음`). The answer
   (`build_code.json`): `{code, notes}`.
2. `compile(code, "app.py", "exec")`. A syntax error is the problem of the next try.
3. Every job and every action of the spec is run as a test (`life.tools.appkit.runner.run(..., test=True,
   code=code, seed=seed)`: its own process, records in memory starting from the starter records,
   notifications collected instead of pushed, no accounts).
4. All passed: done. Else `problem_text` (per failed run its error, the end of the traceback, the
   last log lines) goes into the next try, with `progress(PROGRESS_CODE_FIX)`.

```
write(...) -> {"code": str | None, "tests": [run_summary...], "error": str | None, "tries": int}
run_summary -> {key, kind "자동 작업" | "기능" | "코드", label, ok, error, seconds,
                notifications: [title] (5), records: {collection: count}, result: JSON text (300), logs (15)}
```

The last code is kept even when a test still fails (`error` "시험 실행에서 다 되지 않았어요: …"): the
member sees which runs failed and decides.

## 5. The app itself: `make.build`

1. With code: `progress(PROGRESS_CODE)`, `code.write`. An exception leaves the build standing with
   `code_error` `NO_CODE`.
2. What the test runs returned is added to the screen's brief ("시험 실행에서 앱 코드가 돌려준 값…"), so
   the screen knows the shape `life.call` gives it.
3. `progress(PROGRESS_SCREEN)`, `screen.write`.

```
build(...) -> {"app_id": int | None, "spec", "summary", "seed", "screen": str | None,
               "screen_error": str | None, "dropped": [str], "code": str | None,
               "code_tests": [...], "code_error": str | None, "code_brief": str, "shared": bool}
```

`dropped` lists the collections and fields (`"<묶음>의 <칸>"`) of the current spec that the new one
leaves out, for a change. The chat keeps this dict as the turn's `build`; applying it (chapter 41,
section 5) checks the spec, the screen and the code again and writes them with the app kit.

## 6. The screen: `screen.write`

The `build_screen` prompt, `tier="high"`: `today`, `request`, `history`, `spec` (indented JSON),
`brief`, `seed_sample` (up to 8 existing records and 8 starter records as `- <collection>: <JSON>`),
`current_screen` (the app's screen when changing one, cut at 150,000 characters, or `없음`),
`problem`. The answer (`build_screen.json`): `{html}`. It must pass
`life.tools.appkit.screen.check_screen`; when it does not, `progress(PROGRESS_FIX)` and one more
call with `problem` set to the rule it broke (`SCREEN_TRIES` 2). When the second one fails too, or
the call raises, the build stands without a screen: `(None, <the rule's message or NO_SCREEN>)`; the
app kit's basic screen shows such an app.

## 7. Progress and the push: `stages.py`

`BUILD_STEPS = ("설계", "만들기", "시험")`. `BUILD_STAGES` rows are `(progress text, step, start
%, end %, seconds to go about 63% of the way)`:

| Text | Step | From | To | Pace |
|---|---|---|---|---|
| `PROGRESS_PLAN` "앱을 설계하는 중이에요." | 0 | 3 | 20 | 50 |
| `PROGRESS_CODE` "앱 서버 코드를 짜고 시험으로 돌려 보는 중이에요. 몇 분 걸릴 수 있어요." | 1 | 20 | 45 | 120 |
| `PROGRESS_CODE_FIX` "시험 실행에서 고칠 곳이 있어 코드를 다시 짜는 중이에요." | 1 | 35 | 50 | 120 |
| `PROGRESS_SCREEN` "앱 화면을 짜는 중이에요. 2~5분 걸릴 수 있어요." | 1 | 50 | 90 | 150 |
| `PROGRESS_FIX` "화면에서 고칠 곳이 있어 다시 짜는 중이에요." | 1 | 80 | 97 | 120 |
| `PROGRESS_AGENT_PLAN` "요청을 살펴보고 계획을 세우는 중이에요." | 0 | 3 | 25 | 120 |
| `PROGRESS_AGENT_BUILD` "앱을 만드는 중이에요. 몇 분 걸릴 수 있어요." | 1 | 25 | 80 | 360 |
| `PROGRESS_AGENT_FIX` "시험에서 고칠 곳이 있어 고치는 중이에요." | 1 | 50 | 85 | 240 |
| `PROGRESS_AGENT_CHECK` "만든 앱을 시험으로 돌려 보는 중이에요." | 2 | 85 | 97 | 60 |

Claude Code's progress is `<stage>` + `DETAIL` (" · ") + a few words on the tool it is using (`with_detail`: "screen.html 쓰는 중", "웹: <주소>", "실행: <설명>"); `stage_of` keeps the stage, and only the stage moves the bar (the chat keeps `progress_at` while only the words change).

`build_stage(turn, now=None)` takes a row with `status`, `progress`, `progress_at`, `created_at` and
gives `{step, steps, percent, elapsed, elapsed_text}` for a waiting turn whose progress is one of the
texts, else None: `percent = start + (end - start) * (1 - exp(-seconds since progress_at / pace))`, so
a stage creeps toward its end and never reaches it. `elapsed_text`: "3분 20초째", "40초째".

`done_words(build, plan, error) -> (title, body) | None`: the push when a build has finished.
"기획서가 준비됐어요" (a plan), "새 앱 미리보기가 준비됐어요" / "고친 앱 미리보기가 준비됐어요" (a build; the
body says when the screen could not be written or a test run failed), "앱을 만들지 못했어요" with the
error cut to 80 characters. None when nothing was built. The chat's worker sends it.

## 8. Prompts and models

In `prompts/`: `build.md` / `build.json` (the design), `build_code.md` / `build_code.json`,
`build_screen.md` / `build_screen.json`. Which model runs a task is configuration
(`settings().claude_tasks`, chapter 11): the build tasks may run on Claude while everything else
runs on the default provider. The roles the design gives them are in `docs/APP_CONTAINER.md` 5.1.

## 9. What is built and what is not yet

With Claude Code (section 10) the steps the classic builder lacks are its own: looking at the site
before the plan, trying the code on the real site, and life's check handing failures back.

Built (APP_CONTAINER 5.2): rounds of questions (step 1), the 기획서 card with 만들기 / 고칠 점 말하기
(step 3), the design (4), writing the code with test runs handed back (5, three tries), writing the
screen with one retry on a broken rule (6), the preview card with the test runs' results (8). Not
built: looking at the outside site before the 기획서 (2), checking the screen in a headless browser
(6), the review call (7), the agent loop with tools (5.4). A change to an app goes straight to the
build without a 기획서 (5.3 asks for one on a large change).

## 10. Claude Code: `engine.py` and `session.py`

The default way to make and change an app (settings `app_builder`, chapter 10: `auto` uses it when it
can, `claude` always, `classic` never). When it cannot run (no sign-in, the Docker engine off, its image
still being built), `auto` falls back to the classic builder of sections 2–7, so an install without
Docker or a Claude sign-in still makes apps. Design: `docs/WORKPLAN.md` D.

**One turn = one container.** `engine.run_turn` runs `docker run --rm -i` of the `life-dev:<hash>`
image (`docker/dev.Dockerfile`: the app image of chapter 22, git, ripgrep, the Claude Agent SDK with
its bundled Claude Code, and `docker/dev/drive.py`). Mounted: the draft (`<life home>/dev/drafts/<name>`)
at `/work/app`, and `<life home>/dev/claude` at the container's `~/.claude`. The request goes in on
stdin (`{prompt, mode: plan | build, session, model, append, max_turns}`); each stdout line is one event
(`session`, `progress {kind, text}`, `say`, `ask {questions}`, `plan {text}`, and always last `end
{session, cost, turns, error}`). No container waits between turns: the next one resumes the session
from `~/.claude` (same cwd, so the same project folder). Caps: 4 GB, 2 CPUs, 1024 processes, no
capabilities, `no-new-privileges`, `TURN_SECONDS` 1800, and life's container labels (chapter 22 section 6,
"A restart": one a stopped life left is removed). The chat's 멈추기 kills the container.

**The driver** (`drive.py`): `ClaudeSDKClient` with the `claude_code` system prompt plus `append`,
`setting_sources=["user", "project"]` (without it CLAUDE.md and skills are not read),
`permission_mode` plan or default, and a `can_use_tool` that allows every tool but two:
AskUserQuestion and ExitPlanMode are denied with `interrupt`, and what they carried is the turn's
`ask` / `plan`. So the member answers in the chat, and the answer is the next turn.

**Sign-in** (`auth_env`, read at every turn, so a new token needs no restart):
`<life home>/secrets/claude-code.token` (made by the member with `claude setup-token`; the
subscription; on Windows `scripts\claude-token.ps1` runs it and saves what the member pastes, hidden)
→ `CLAUDE_CODE_OAUTH_TOKEN`; else the Claude API key life has
(chapter 11) → `ANTHROPIC_API_KEY`. The value reaches docker only through the environment (`-e NAME`),
never a command line, a file the container sees, or a log. `model` is `settings().app_builder_model`
(`opus`).

**The guides** (`guides`, written into `~/.claude` before every turn): `CLAUDE.md` (who it talks to,
the work folder, asking, what life checks, what not to do) and the skill `skills/life-app/` with
`SKILL.md` (the files of an app, the plan turn, the build turn), and three references taken from the
classic prompts so the rules have one source: `spec.md` (from `build.md`), `screen.md` (from
`build_screen.md`), `toolkit.md` (chapter 21's guide). Sources: `builder/guide/`.

**The files of a draft**: `spec.json`, `screen.html`, `app.py` (when the spec has jobs or actions),
`seed.json` (`[{collection, values}]`). In the container `python -m life_app.trial <function> [--args
JSON]` runs one function of `app.py` on `seed.json` (records in memory, notifications collected, no AI,
no accounts): Claude Code tries its code before it says it is done.

**`session.for_request(me_conn, request, app, history, message, replies, *, progress)`** answers like
`make.for_request` (`{build, plan, questions, error, reply}`), so the chat's cards stay as they are.
Every card it makes carries `engine` "claude-code", `session`, `draft` and `app_id`.

- A new app: plan mode. The first prompt has the request, today, the family (`plan.family_text`), the
  profile's money fields and the talk; it reads the skill, may open the sites the app is about, and
  either asks (→ `build_questions`, AskUserQuestion's questions as `{text, kind, options}`: multi /
  single, text when it gave fewer than two options), only talks (→ `build_questions` with no questions:
  what it said is the reply, the card's free field takes the answer), or shows its plan. The plan ends
  with a JSON block `{spec, features, shared}`; `plan_of` validates the spec (a missing or broken block
  goes back, `PLAN_TRIES` 2) and the card is `plan.card(...)` with the plan's words as `brief`.
- The member's next message goes on with that card (`open_card`: looking back `LOOK_BACK` 6 turns,
  stopping at a build) when `continues` says so: anything after questions; after a plan only words
  about it (기획서, or the app's name), so a request for another app starts a new session. "이대로
  만들어 줘", or `MAX_ROUNDS` rounds asked, adds "더 묻지 말고 … 계획을 세워".
- A change: build mode at once, on a new draft filled with the app as it is (`spec.json`,
  `screen.html`, `app.py`), resuming the app's own session (`dev.json` in the app's folder) when it
  has one; the prompt has the request, a sample of its records and the talk. A resume whose session is
  gone starts again from the full prompt.

**`from_plan(me_conn, card, *, progress)`**: 만들기 on its 기획서 resumes the session in build mode
with `GO_BUILD`. The chat's `build_from_plan` picks it when the card's `engine` is "claude-code".

**life's own check** (`check(me_conn, folder, app, shared)`): what it says it did is not trusted. The
spec (`validate_spec`), the starter records (`clean_seed`, a new app only), the screen
(`check_screen`), and with code: `compile`, then every job and action as a test run
(`code.test_runs`, the same as the classic builder's). Anything that fails goes back into the same
session (`GO_FIX` with the problems, at most `MAX_FIXES` 2 times); then the build stands as
`make.build` would give it, with `engine`, `session`, `draft` and `report` (its last words, which are
also the reply) added. A spec that never passes is an error. Applying it (chapter 41) writes the files
as for the classic builder and `remember`s the session in the app's `dev.json`.

## 11. An app that fixes itself: `heal.py`

`heal.start` (a worker of the chat's front door) listens for `app.job_stopped` (chapter 22: a job failed
three times in a row). In a thread of its own, `heal(app_id, job_key, member_id) -> fixed | not_fixed |
skipped`:

1. Skipped when the app is not in use, Claude Code cannot run, or the app was tried `MAX_PER_DAY` 2
   times today (`heal.json` in the app's folder).
2. `session.change(me_conn, app, prompt, request=...)`: a draft of the app as it is, the app's own
   session (or a new one), build mode, with `PROMPT` (the job, the last `RUNS_SHOWN` 3 failed runs with
   their errors and log tails, "open the real site, fix app.py, try it with trial, keep the spec's keys"),
   then life's check and its fix loop (section 10).
3. Only a build with code, no failed test run, no screen error and nothing dropped is taken: the app's
   spec and screen are updated, the source saved as "스스로 고침: <job>", the session remembered, and
   the job runs once for real (`jobs.run_job`). Ok: the owner's push "<app>: '<job>'을 고쳤어요" with
   its own words on what it fixed and "바로 전으로 되돌리기" (the app kit's `app.undo`, which takes the
   code back too). Not ok: the app goes back (`undo_app_spec`, the code of the version before, saved as
   "되돌림: …").
4. Anything else: the app stays as it was and the push says it could not be fixed ("채팅에서 \"<app>
   고쳐줘\"라고 말해 주세요").

`engine.warm` (a worker too) builds Claude Code's image in the background at start-up when it will be
wanted, so the first app does not wait for it.

## 12. Tests

`tests/assistant/builder/test_builder.py` with fakes in `helpers.py` (`ledger_spec`, `wedding_spec`,
`SCREEN`, `for_model(spec)`, `plan(spec, ...)`): the builder imports neither the chat nor an app;
questions are cleaned; a new app is asked about for a few rounds only; questions, then the plan; a
spec that does not pass is an error; a plan is made into code and a screen (with the progress texts
in order); code that never passes is kept with what failed; a change is designed and made in one go;
the bar creeps through the steps; the words of the push. The same paths through a chat turn are in
`tests/assistant/chat/test_chat_build.py`.

`tests/assistant/builder/test_engine.py` runs Claude Code's turns against `fake_drive.py` (steps
from a JSON file: files written into the draft, events printed) with the chat, the check and apply
real: a new app asks, is answered in the same session, plans, builds, gets a broken screen rule back
and fixes it, and is applied with its session kept; a change resumes the app's session on a draft of
its files; a plan without its JSON block is asked again, and a failed sign-in ends the turn with an
error; the bar follows the stage, not the words after it; no sign-in, no engine.
`tests/tools/appkit/test_app_trial.py`: `life_app.trial` runs a function on the seed, collects its
notifications and has no AI. `tests/assistant/builder/test_heal.py`: a stopped job publishes its event,
is fixed in the app's session, run for real and taken back by `app.undo` with its code; a fix that never
passes leaves the app as it was, says so, and is tried at most `MAX_PER_DAY` times a day.

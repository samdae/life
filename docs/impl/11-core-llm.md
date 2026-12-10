# 11. Core: model calls

Code: `life/core/llm/` · Tests: `tests/core/llm/`

Every model call of life goes through one interface: a task name, a prompt, a JSON schema for the
answer, a tier. Which model answers (the Codex subscription, the Claude API, the fake of the
tests) is a setting, and a caller never knows.

```
provider.py     the interface, the errors, the budget, routing, prompts and schemas by name
codex_cli.py    the Codex CLI (the ChatGPT subscription): one call at a time
claude_api.py   the Claude API
fake.py         the provider of the tests
usage.py        what every run used (logs/llm-usage.jsonl)
cancel.py       stopping a call that is running
```

**Prompts and schemas** live with the domain that uses them: `<domain>/prompts/<task>.md` and
`<task>.json` (`apps/benefits/prompts/judge.md`, `assistant/chat/prompts/chat.md`, ...). They are
found by file name across every `prompts/` folder under `life/` (`prompt_files()`), so
`render_prompt("judge", ...)` and `load_schema("judge")` need no folder, and a name used twice is
an error. A prompt's text changes model behaviour: move it freely, reword it only on purpose.

A caller that needs a model: `budget.spend()`, then
`provider.run(task, render_prompt(task, ...), schema=load_schema(task), tier=...)`. A function
that calls a model takes the provider as an argument (`provider or get_provider()`), so a test
passes a `FakeProvider`.

## 1. `provider.py`

```python
class LLMError(Exception): ...          # the run itself failed (login, network, no executable, timeout)
class LLMQuotaError(LLMError): ...      # plan or rate limit reached
class LLMOutputError(LLMError): ...     # the model ran but gave no usable output, twice
class LLMCancelled(LLMError): ...       # the member stopped the work the call belonged to (below)
class BudgetExhausted(Exception): ...
# Callers: LLMOutputError is a problem of that one input (skip it and go on). LLMQuotaError and
# any other LLMError mean nothing else will work either: stop LLM work for this run and leave
# the remaining inputs pending.

AUTO = -1

@dataclass
class Budget:
    max_calls: int
    used: int = 0
    max_tokens: int | None = AUTO
        # AUTO: what is left of settings().max_llm_tokens_per_day when the budget is made
        # (None when that cap is 0). None: no token limit.
    def spend(self, n: int = 1) -> None
        # raises BudgetExhausted when used + n > max_calls, or when tokens_used >= max_tokens
    @property
    def remaining(self) -> int
    @property
    def tokens_used(self) -> int          # usage.tokens_since(day made) now minus when it was made
    @property
    def tokens_left(self) -> int | None

Tier = Literal["fast", "mid", "smart"]

@dataclass
class LLMResult:
    data: dict
    tier: str
    model: str
    seconds: float
    tokens: int | None
    workdir: Path | None

class LLMProvider(Protocol):
    def run(self, task: str, prompt: str, *, schema: dict, tier: Tier = "mid",
            files: dict[str, str] | None = None, timeout: int = 900,
            images: list[Path] | None = None) -> LLMResult: ...
    # images: pictures sent with the prompt (only the chat passes them, chapter 41 "Attachments").
    # Codex gets one `-i <absolute path>` per picture placed before `-s` (the option takes
    # several values and would swallow the final "-"); Claude gets base64 image blocks before
    # the text (media type from the file's first bytes; another kind raises LLMError); the fake
    # provider records them in `calls[i]["images"]`. Checked on 2026-12-08: Codex in lean mode
    # (`view_image` off) still sees a picture given with `-i` (fast tier, about 4,800 tokens).

def get_provider() -> LLMProvider        # by settings().llm_provider, routed by claude_tasks (below)
def claude_tasks() -> frozenset[str]     # settings().claude_tasks split on commas and spaces
class RoutedProvider:                    # main provider, with some tasks on the Claude API
    def __init__(self, main: LLMProvider, tasks: frozenset[str], claude: LLMProvider | None = None)
    def provider_for(self, task: str) -> LLMProvider   # the Claude one (made on first use) for tasks
    def run(self, task, prompt, **kwargs) -> LLMResult # provider_for(task).run(...)
def prompt_files() -> dict[str, Path]    # every prompt (.md) and schema (.json) of every domain, by file name
def load_schema(name: str) -> dict       # <name>.json from whichever domain's prompts/ has it
def render_prompt(name: str, **values: str) -> str
    # <name>.md, found the same way; replaces every {{key}} in one regex pass over the
    # template (text inside a value is never treated as a placeholder); raises KeyError when
    # a placeholder in the template has no value, ValueError when a value is not a str
def inline_files(prompt: str, files: dict[str, str] | None) -> str
```

`files` maps a short name (forward slashes, e.g. `sources/1.txt`) to text. The model never
opens files itself: with the verified command below every shell command of the model is
rejected, and we keep it that way because collected documents are untrusted input. The
provider sends `inline_files(prompt, files)`, and the prompts refer to the files by name.

`inline_files` returns `prompt` unchanged when `files` is empty. Otherwise it appends, in
insertion order, one block per file:

```
\n\n=== 파일 시작: <name> ===\n<text>\n=== 파일 끝: <name> ===
```

The caller, not the provider, calls `budget.spend()` before each `run`.

Routing (2026-12-09): with `claude_tasks` set and `llm_provider` neither `claude` nor `fake`,
`get_provider()` returns a `RoutedProvider`: the named tasks go to `ClaudeApiProvider` (section 5),
every other task to the main provider. The real server runs `llm_provider = "codex"` with
`claude_tasks = "build,build_screen"`: the app builder (plan and screen, chapter 42) is on
Claude Opus (smart tier), everything else, the chat itself included, on the Codex subscription.
The Codex lock (one call at a time) applies only to Codex calls; a build on Claude does not wait
for it. Since settings are re-read on every call, a change to `life.toml` applies to the next
call without a restart.

Stopping a call (2026-12-09), `cancel.py`: a worker runs its calls inside
`cancel.watching(event)` (a thread-local `threading.Event`). `cancel.check()` raises
`LLMCancelled("멈췄어요.")` when the event is set; `cancel.on_cancel(stop)` runs `stop` from a
watcher thread (polling every `POLL_SECONDS = 0.5`) if the event is set while its block runs.
Every provider calls `check()` before a call; Codex kills the process tree (`_kill_tree`, as on a
timeout) and checks again after it, also while waiting for the Codex lock, with no second attempt;
Claude, only when watched, reads the stream event by event and closes it from the watcher; the
fake provider checks before each call. Calls outside `watching` (every worker but the chat's)
behave as before. The chat's 멈추기 uses it (chapter 41 "Stop, send now, progress").

## 2. `codex_cli.py`: `CodexCliProvider`

Finds the executable in this order and caches it in memory (re-resolve when the cached path
no longer exists):

1. `settings().codex_exe`
2. `shutil.which("codex")`
3. `<InstallLocation>\app\resources\codex.exe`, where InstallLocation comes from
   `powershell.exe -NoProfile -NonInteractive -Command "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation"`
   (fall back to `pwsh` when `powershell.exe` is missing)

If none exists raise `LLMError` with a Korean message saying the Codex app or CLI is needed.

Command (argument list, prompt on stdin as UTF-8):

```
<exe> exec --json --ignore-user-config --ignore-rules --ephemeral --skip-git-repo-check
      -s read-only -m <model> -c model_reasoning_effort=<effort> -c web_search=disabled
      -C <workdir> --output-schema <workdir>/schema.json --color never -
```

No `-o <file>`: the Codex app from the Microsoft Store could not write files under the home of
that time, `%LOCALAPPDATA%\Life` (Windows redirects a packaged app's AppData writes, and Codex stops with
"path contains a reparse point"; found on 2026-12-07 in the first real run, the earlier checks
ran in a folder under `%TEMP%`, where it works). The answer is the `text` of the last
`item.completed` event whose item type is `agent_message` (`final_message(events)`). The code
writes that text to `workdir/out.json` itself, only for reading a run later. Reading files from
the work folder (`schema.json`, the lean instructions file) works.

**Lean mode** (`settings().codex_lean` = 1, the default). Codex sends its own agent
instructions, tool definitions and workspace notes before every prompt (about 91,000
characters, about 13,000 tokens). This app only wants one JSON answer about text inside the
prompt, so `lean_args()` adds, between the common options and `-C`:

- `-c model_instructions_file="<work_dir()/codex-instructions.md>"`, a file holding the short
  `LEAN_INSTRUCTIONS` (answer with one JSON object; everything needed is in the request; no
  commands, files or tools);
- `-c` for each of `LEAN_CONFIG` (permissions, environment, skills and collaboration
  instructions off, `features.multi_agent=false`);
- `--disable <name>` for each of `LEAN_FEATURES_OFF` (apps, plugins, shell, browser and the
  other tools).

Checked with `codex debug prompt-input`: about 4,200 characters are left. If a lean attempt
exits non-zero before any `turn.completed` event, lean mode is switched off for the rest of the
process (an option may not exist in another Codex version) and the retry runs plain.

Every attempt that got as far as the model is recorded with `usage.record` (section 4).

This exact form was verified on this machine with Codex CLI 0.171 on 2026-12-03. With
`--json`, stdout carries one JSON event per line, stderr stays empty and the prompt is not
echoed anywhere. A good run and a failed run (exit code 1) look like this:

```
{"type":"thread.started","thread_id":"..."}
{"type":"turn.started"}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"{...}"}}
{"type":"turn.completed","usage":{"input_tokens":21665,"cached_input_tokens":0,"output_tokens":803,"reasoning_output_tokens":88}}

{"type":"item.completed","item":{"id":"item_0","type":"error","message":"..."}}
{"type":"error","message":"..."}
{"type":"turn.failed","error":{"message":"..."}}
```

**Error messages** of an attempt = `message` of `error` events, `error.message` of
`turn.failed` events and `item.message` of `item.completed` events whose item type is `error`.
Stdout lines that are not JSON objects are ignored.

- `workdir` = `work_dir()/<task>-<UTC yyyymmddHHMMSS>-<6 hex>`; write `schema.json` and
  `prompt.md` there. `prompt.md` is the final prompt after `inline_files`, the same text that
  goes to stdin.
- Capture stdout and stderr and append both to `workdir/run.log` for every attempt.
  Environment: inherited plus `NO_COLOR=1`.
- Success = exit code 0, and the final agent message exists, parses as a JSON object and
  validates against `schema` with `jsonschema`. Check the exit code first: a failed run can
  still carry an agent message. An `error` item next to a good answer (for example "Code Mode
  is unavailable" in lean mode) does not make the run fail.
- Not successful, and `(?i)usage limit|rate limit|quota|too many requests|\b429\b` matches the
  error messages or stderr → `LLMQuotaError` at once, no retry. The pattern is applied to
  nothing else (collected documents may contain such words).
- At most two attempts in total. After a failed attempt try once more; if the last attempt
  ended with a non-zero exit code raise `LLMError` (with the exit code and the error messages,
  cut to 500 characters), and if it ended with exit code 0 but no usable output raise
  `LLMOutputError` (with the reason).
- Exception messages are Korean and never contain prompt, document or model text.
- `tokens` = the sum of `usage.input_tokens + usage.output_tokens` over the `turn.completed`
  events of the successful attempt, `None` when there is none.
- Only one Codex call at a time across processes: hold an exclusive lock on
  `home()/llm.lock` for the duration of the run (`msvcrt.locking` on Windows; poll every
  second, give up with `LLMError` after `timeout` seconds).
- On `subprocess.TimeoutExpired` kill the process tree and raise `LLMError` at once (a hang
  is treated as a failure of the run, not of the input).
- `cleanup_workdirs(max_age_days: int = 3) -> int` removes old working directories;
  the provider calls it once per process.

## 3. `fake.py`: `FakeProvider`

```python
class FakeProvider:
    def __init__(self, responses: dict[str, dict | list | Callable[..., dict]] | None = None)
    calls: list[dict]     # each: task, prompt, schema, tier, files
```

`responses[task]` is a dict (returned every time), a list (popped from the front, the last
element repeats), or a callable `(prompt, files) -> dict`. Every response is validated
against the schema, and a violation raises `LLMOutputError` (so tests catch contract drift).
A missing task raises `LLMError`. `responses[task]` may also be an exception instance, which
is raised.

## 4. `usage.py`

Every model run appends one JSON line to `logs_dir()/llm-usage.jsonl`:
`{at, day (local date), task, tier, model, seconds, ok, input, cached, output, reasoning, usd?}`.
`input` is everything sent, cached tokens included; `usd` is there for runs billed per token
(the Claude API).

```python
def record(*, task, tier, model, seconds, usage: dict | None, ok: bool,
           usd: float | None = None) -> None                 # never raises
def entries(*, since: date | None = None) -> list[dict]     # bad lines are skipped
def total(row: dict) -> int                                  # input + output
def tokens_today(day: date | None = None) -> int
def tokens_since(day: date) -> int                           # that day and every later day
def by_day(days: int = 7, *, today: date | None = None) -> list[dict]
    # [{day, calls, input, cached, output, reasoning, total, usd}], newest first
def provider_of(model: str) -> str                           # 'claude' for claude-*, else 'codex'
PERIODS = (("오늘", 0), ("최근 7일", 6), ("이번 달", None))
def summary(today: date | None = None) -> list[dict]
    # [{key: 'codex'|'claude', periods: [{label, calls, tokens, usd}], models: [names]}], one per
    # provider in the log; the settings card "모델 사용량" (chapter 46) shows it
```

`Budget` reads the usage log so a budget also counts runs made by a sub-budget. Its cap is what
is left of today's cap when it is made (`tokens_today()`), and it counts with
`tokens_since(<the day it was made>)`, so a run that goes on past midnight keeps its limit
(counting only today's entries made the used tokens drop to zero at midnight). `life
status` prints today's calls and tokens against the cap, and the cost when there is one.

## 5. `claude_api.py`: `ClaudeApiProvider`

`llm_provider = "claude"` runs every task on the Claude API through the official `anthropic`
Python SDK, paid from the Console organization's API credits (a claude.ai Max, Ultra or Team
plan can link monthly credits to one Console organization).

- **Credentials.** `api_key()` = `settings().claude_api_key`, else `secrets_dir()/anthropic.key`
  (BOM and quotes stripped). Without either, the SDK's own lookup runs (`ANTHROPIC_API_KEY`,
  then an `ant auth login` profile). No credential at all → `LLMError` with a Korean message
  saying where the key goes. The key is never logged.
- **Which key.** Create the key in the Console with its Scope set to one workspace. A key whose
  Scope is the whole organization is refused on every call with a 400 ("not scoped to a
  workspace … must include the anthropic-workspace-id header"); life sends no such header.
  (On 2026-12-09 a temporary 설정 > AI 모델 paste box put the first working key in place from a
  phone; it was removed the same day at the user's request.)
- **Models.** `claude_model_<tier>` and `claude_effort_<tier>`: Haiku 5.5 at low effort for
  triage, Sonnet 5.5 at high effort for extraction and resolving, Opus 5.5 at high effort for
  judging, POINT and asks. Thinking is left to the model (adaptive is the default on all three).
- **Request.** One user message: `inline_files(prompt, files)`. `max_tokens` 128,000 (the most
  Opus, Sonnet and Haiku 5.5 write, per the Models API; it was 64,000 until 2026-12-10, when Opus
  screen designs at high effort were cut there twice, thinking included),
  `output_config = {effort, format: {type: json_schema, schema: api_schema(schema)}}`, streamed
  (`messages.stream(...).get_final_message()`), `timeout` passed through. `api_schema` drops
  the keywords structured outputs do not take (`minimum`, `maxLength`, `pattern`, ...); the full
  schema is checked with `jsonschema` after the answer, as for Codex.
- **A schema too large for structured outputs.** The API compiles a schema into a grammar and
  refuses one that is too large with a 400 ("The compiled grammar is too large", or "Schema is too
  complex for compilation"). The app builder's design schema (`build.json`) is one: from
  2026-12-10, when it gained the rounds of questions and the server code, every design call on
  Claude was refused, and the tests (fake provider) did not see it. On that 400 the same request
  goes again without `format`, with `PLAIN_SCHEMA_NOTE` and the schema (JSON) after the prompt; this
  does not use up an attempt. The schema is remembered (`_PLAIN_SCHEMAS`, for the process), so
  later calls with it go that way at once. The answer is read with `_json_of` (the whole text, or
  the outermost `{...}` when the model wrapped it) and checked against the full schema as always.
- **Refusal fallbacks.** For the models in `FALLBACK_MODELS` (Opus 5.5, Sonnet 5.5 and others
  that take it) the request goes through `client.beta.messages.stream` with
  `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"`: when the model declines
  for policy reasons, the API runs the same request on a fallback model in the same call. The
  answer is the text after the last `fallback` block, and the model recorded is the one that
  served (`message.model`).
- **Attempts.** At most two. `stop_reason` `refusal` (after any fallback) or `max_tokens` →
  `LLMOutputError` at once; JSON that does not parse or does not match the schema → one more
  attempt, then `LLMOutputError`. The SDK itself retries rate limits, overload and connection
  errors (`max_retries=3`).
- **Errors.** Rate limit after the SDK's retries, payment or spend-limit errors, and a 400 that
  says the credit balance is too low → `LLMQuotaError`. Request too large → `LLMOutputError`.
  Authentication, other 400s (a wrong model name; not the schema-too-large 400 above), timeouts,
  connection and server errors →
  `LLMError`. Messages are Korean and carry no prompt or model text.
- **Records.** The final prompt goes to `work_dir()/<task>-<stamp>-<hex>/prompt.md` like Codex;
  `run.log` there gets one line per attempt (served model, stop reason, token counts, request
  id). Every attempt that got an answer is recorded with `usage.record`, `input` = fresh +
  cache read + cache write tokens, `cached` = cache read, `usd` from `PRICES` (USD per million:
  Opus 5.5 4/20, Sonnet 5.5 2/10, Haiku 5.5 0.10/0.50; cache reads at their own rate, cache writes
  at 1.25 x input). `LLMResult.tokens` = input + output.
- No cross-process lock: unlike the Codex CLI, API calls do not share a local process.


## 6. Tests

`tests/core/llm/`: `test_provider.py` (budget, routing, prompts by name, `inline_files`),
`test_codex.py` (the command, the events, the errors, the lock; no Codex is run),
`test_claude.py` (requests and errors against a stand-in client; no network), `test_fake.py`,
`test_cancel.py`. No test calls a real model: `tests/conftest.py` sets `LIFE_LLM_PROVIDER=fake`.

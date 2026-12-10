# 41. Assistant: the chat

Code: `life/assistant/chat/`

A turn from message to reply, the proposals and applying them, actions through the chat, attachments, looking up records, 물어보기 (ask), the chat page.

The chat is the master's front door. A member writes one message (with photos or documents); one
model call reads it together with the profile, the open questions, the apps and their records, and
answers with words and with **proposals**: profile values, answers to open questions, records to
add, change or remove, an app to make or change (the builder, chapter 42), a project to finish, a
screen to open, a question for the sources (물어보기), a search through every record (lookup), and
anything else life can do (action cards, `life.core.actions`). Nothing is changed by the model:
every proposal is checked by code, shown on a card with a tick, and done only when the member
presses 적용.

## 1. Modules

Each module has one job. `chat.py` is only a facade that re-exports the names below, so callers
written before the split (`from life.assistant.chat import chat`; `chat.reply_to`, `chat.apply_turn`,
`chat.process_next`, `chat.BUILD_STAGES`, ...) keep working. New code imports the module that owns
the name.

| Module | Job | Public names |
|---|---|---|
| `turn.py` | A turn from message to kept reply | `submit_message(message, member_id=OWNER_ID, attachments=None, *, skip_wait=False) -> int`, `reply_to(me_conn, turn, provider) -> dict`, `build_from_plan(me_conn, turn, provider)`, `empty_reply(reply)`, `MAX_MESSAGE_CHARS` 2000, `PROGRESS_FINISH`, `LOOKUP_FAILED`, `NO_PLAN` |
| `material.py` | What the prompt is made of besides the profile and the active apps | `wanted(questions, profile)`, `past_apps_text(me_conn, apps, talk)`, `app_notes(reports)`, `coming_text(ctx, reports)`, `targets()`, `targets_text()`, `history(turns)`, `earlier_turns(me_conn, turn_id)`, `PRIORITY_FIELDS`, `OWN_PAGES`, `COMING_ROWS` 30 |
| `clean.py` | What is kept of the model's answers, records and screen to open | `answers(data, me_conn, said, photos=False)`, `records(data, apps, said, me_conn, photos=False)`, `open_target(target, targets, apps)`, `MAX_ANSWER_CHARS` 2000, `MAX_RECORDS` 30, `RECORD_ACTIONS` |
| `cards.py` | Action cards: the catalog for the prompt, a card for each pick, running the ticked ones | `ctx_of(me_conn, member_id=None) -> Ctx`, `catalog_text(ctx)`, `from_picks(ctx, picks) -> (cards, errors)`, `run(ctx, cards, chosen) -> list[dict]`, `MAX_CARDS` 3, `SCREEN_ONLY`, `FAILED` |
| `apply.py` | Applying what was ticked; dropping a proposed app | `apply_turn(me_conn, turn_id, *, field_keys, question_ids, record_indexes, build, seed=True, finish=False, shared=None, actions=None) -> dict`, `ticked(data)` (the body of an apply request as `apply_turn`'s arguments, or None), `discard_build(me_conn, turn_id) -> dict`, `ChatStateError` |
| `worker.py` | The threads that answer turns; 멈추기; the push when a build is done | `process_next(provider=None) -> bool`, `start_worker(poll_seconds=1.0, workers=CHAT_WORKERS)`, `stop_worker(timeout=5.0)`, `stop_turn(me_conn, turn_id) -> bool`, `requeue_stale()`, `CHAT_WORKERS` 2 |
| `waiting.py` | What the apps wait to hear from the member, as far as a turn goes | `of_reports(reports) -> list[dict]`, `open_questions(ctx)`, `answer(ctx, question_id, text, questions=None) -> bool` |
| `page.py` | What the chat page (`ui/chat.page.tsx`) is drawn from | `view(me, open_questions=0) -> dict`, `nudges_among(me, turns)`, `CHAT_TURNS_SHOWN` 20 |
| `attach.py` | Files sent with a message | section 6 |
| `lookup.py` | Searching every record of every app | section 7 |
| `ask.py` | 물어보기: a question answered from the collected sources | section 8 |
| `repo.py` | The tables `chat_turns` and `asks` | section 2 |
| `routes.py` | Pages and API; registers the workers | section 10 |
| `ui/` | The pages: `chat.page.tsx`, `turn.tsx`, `cards.tsx`, `nudges.tsx`, `context.ts`, `ask.page.tsx` | section 11 |
| `cli.py` | `life ask "질문" [--item ID]` | `register(subparsers)` |

What other folders use today: `routes` (the router, loaded
by `boot`; the shell's tests replace `routes._submit_question`), `cli.register` (`life.cli`), `repo`
(the rows, in other domains' tests), and through the facade `chat.submit_message`,
`chat.process_next`, `chat._empty_reply`; `ask.submit_question`, `ask.process_next`. The facade also
keeps the names that moved out of the folder: `MAX_QUESTIONS`, `MAX_ROUNDS`, `PLAN_CONFIRM`,
`SKIP_QUESTIONS`, `family_text`, `BUILD_STEPS`, `BUILD_STAGES`, `PROGRESS_*`, `build_stage`,
`elapsed_text` (`life.assistant.builder`), `apps_text`, `APP_TEXT_CHARS`, `RECORDS_IN_PROMPT`
(`life.tools.appkit.describe`), `dictionary_text`, `display_value` (`life.core.profile.text`).

Imports go down only: the chat uses the builder (`life.assistant.builder`), the app kit
(`life.tools.appkit`), core, the briefing's `hub` (the header counts, 다가오는 일) and the assistant's
own messages (`life.assistant.suggest.nudge`). It imports no app: what it takes from the apps comes
through the registry (section 13).

## 2. Tables and files

`repo.py` reads and writes both tables. Tables and migrations are core's (`life/core/db/`).

`chat_turns`, in the family's database (`me.db`; a member's connection reaches it through the
attached `family` database, and `repo.py` narrows every read and write to the connection's member,
`db_util.member_of(conn)`; a family connection sees every member's): one row per message. `id`, `member_id`, `message`, `status` (`queued`, `running`,
`done`, `error`), `reply_json` (the kept reply, section 3), `applied_json` (what applying did, section
5; null until applied), `error`, `created_at`, `finished_at`, `progress` and `progress_at` (what a
long step is doing, and since when), `attachments_json`, `stopped_at` (멈추기), `skip_wait` (지금
보내기), `plan_turn` (the turn whose 기획서 this turn builds).

```python
create_chat_turn(conn, message, attachments=None, *, skip_wait=False, plan_turn=None) -> int
claim_next_chat_turn(conn) -> dict | None      # oldest queued turn that may start -> 'running'
finish_chat_turn(conn, turn_id, *, reply=None, error=None) -> bool   # False: the member stopped it
set_chat_progress(conn, turn_id, progress)     # also stamps progress_at
stop_chat_turn(conn, turn_id) -> bool          # 'error' with stopped_at; only the member's own
set_chat_reply(conn, turn_id, reply)           # 만들기 취소 rewrites the reply
get_chat_turn(conn, turn_id) / list_chat_turns(conn, *, limit=20)
mark_chat_applied(conn, turn_id, applied)
requeue_stale_chat_turns(conn, *, older_than_minutes=30) -> int
```

A turn may start when it skips the wait or no earlier turn of its member is unfinished, so 답 받고
보내기 (the default) is answered after the answer before it and sees it in the history.

`asks`, in each member's own file (`schema_member.sql`): one row per 물어보기 question. `id`, `question`, `item_id` (the benefit it is about, or null),
`status`, `answer_json`, `error`, `created_at`, `finished_at`. `create_ask`, `claim_next_ask`,
`finish_ask`, `get_ask`, `list_asks(conn, *, limit=30)`, `requeue_stale_asks`.

Uploads are files: `data/uploads/<member id>/<16 random hex>.<ext>`, a document's text beside it as
`.txt` (section 6).

## 3. A turn

`submit_message` queues a turn on the member's own connection. `worker.process_next` claims the
oldest turn of any member that may start (`connect_family`; the row carries `member_id`) and answers
it on that member's connection, so the prompt sees that member's profile, questions and the apps
they can see (their own and the shared ones). `turn.reply_to` makes the reply:

- A turn with `plan_turn` is 만들기 on a 기획서 card: `build_from_plan` hands the stored plan to the
  builder (`make.from_plan`, or `session.from_plan` when the card's `engine` is "claude-code": chapter 42
  section 10) and keeps `{build, reply}` (and `build_questions` / `build_error` when Claude Code asked or
  failed). No chat call.
- Otherwise one `chat` call, `tier="normal"`, with the turn's photos as `images`. Placeholders of
  `prompts/chat.md`:

| Placeholder | From | What |
|---|---|---|
| `today` | `config.today_local()` | |
| `dictionary` | `life.core.profile.text.dictionary_text()` | one line per input field: `- key (type): label \| 선택지 \| 단위 \| help` |
| `profile_lines` | `profile_lines(profile)` | the known values, `- key: value`, or `없음` |
| `wanted` | `material.wanted(questions, profile)` | the apps' open questions (`waiting.of_reports`) oldest first (`- [질문 <id>] (필드 <key>) <text>`), then the `PRIORITY_FIELDS` the profile lacks |
| `apps` | `life.tools.appkit.describe.apps_text(active, records)` | one block per active app: head, collections and fields, totals counted in code, the newest `RECORDS_IN_PROMPT` records as `· #<id> <JSON>`; a block is cut at `APP_TEXT_CHARS` |
| `past_apps` | `material.past_apps_text` | archived, finished and deleted apps with their stored summary; their records only when the talk names the app (`project.mentions`), else a line saying a lookup finds them |
| `app_notes` | `material.app_notes(reports)` | what each app tells of itself (`Report.context`), under `### <the app's name>`; `없음` when none does (section 13) |
| `coming` | `material.coming_text(ctx, reports)` | 다가오는 일 as the home lists it, the rows the member hid too: `- [<key> \| <date>] <오늘, D-n or n일 지남> <title> · <source>[ (숨김)]`, at most `COMING_ROWS`; the key and the date are what the action `coming.seen` takes |
| `targets` | `material.targets_text` | one `- <name>: <hint>` line per screen: the assistant's `OWN_PAGES`, then the apps' (`registry.pages()`) |
| `actions` | `cards.catalog_text(ctx)` | what else can be done, one line an action (section 4) |
| `history` | `material.history(earlier_turns)` | the last `settings().chat_context_turns` finished turns, `사용자: …` / `봇: …`, with file names; before it what the assistant said first (`nudge.history_text`) |
| `message` | the turn | `(글 없이 파일만 보냄)` when only files came |
| `attachments` | `attach.prompt_text(files)` | section 6 |

The reports are read once a turn (`registry.reports(ctx)`): the open questions, the apps' notes and
다가오는 일 all come from them.

The answer follows `prompts/chat.json` (`load_schema("chat")`): `reply`, `values`, `answers`, `ask`,
`open`, `build`, `records`, `finish`, `lookup`, `actions`. Every key is required (a real model's
structured output needs that), whichever provider answers: a scripted reply in a test carries
`"actions": []`.

What the code keeps of the answer, in this order:

1. `ask`: a non-empty question is queued for the ask worker (`chat_repo.create_ask`); the turn keeps
   `ask_id` and the page shows that ask's answer under the reply.
2. `lookup`: when `lookup.clean_request` keeps it, the lookup runs and its reply takes the place of
   the chat's "찾아볼게요" (section 7). An exception leaves the turn standing with `LOOKUP_FAILED`.
3. `build`: `{app_id, request}`. An unknown `app_id` is `build_error` "고칠 앱을 찾지 못했어요.". Else
   `plan.may_ask(app, earlier replies, message)` says whether this request may be answered with
   questions and which round it is, and `make.for_request(..., progress=...)` runs the build calls
   (chapter 42), or `session.for_request(..., message, replies, progress=...)` when Claude Code takes
   it (`session.wanted`: it can run, or a card of its session waits for this message; chapter 42
   section 10). Its `build`, `questions`, `plan` and `error` are kept as `build`, `build_questions`,
   `build_plan` and `build_error`; its reply is appended to the chat's. `progress` is a function that
   puts the builder's text on the turn (`set_chat_progress`): the builder knows nothing of the chat.
   An exception leaves the turn standing with `build_error` "설계도를 만들지 못했어요. …".
4. `finish`: the id of an active app → `PROGRESS_FINISH` on the turn, then
   `life.tools.appkit.finish.draft` (the summary, the facts counted in code, the profile values the
   end of the project changes). An unknown id is `finish_error` "마무리할 앱을 찾지 못했어요."; an
   exception "정리하지 못했어요. …".
5. `values`: `life.core.profile.text.clean_values`: an input field, a value that passes
   `fields.validate_value`, different from the profile's, with a quote found in what the member wrote
   or sent as documents; one per field. A finish's values join them and win for the same field.
   Kept as `{field, label, value, display, current, quote[, source][, from_photo]}`.
6. `answers` (`clean.answers`): answers to open questions without a field key, at most 2000
   characters, with a found quote: `{question_id, question, answer, quote}`.
7. `open` (`clean.open_target`): a name of `material.targets()` or `app:<id>` of an active app →
   `{url, label}`.
8. `records` (`clean.records`): per entry an active app, a known `action` and a found quote; at most
   `MAX_RECORDS`. `add`: values pass `spec.clean_record`; `change`: only the fields that change, the
   record it leaves must still pass and differ; `remove`: the record exists. Kept as `{app_id,
   app_name, action, collection, collection_label, record_id, title, values, display, quote}`.
9. `actions` (`cards.from_picks`): section 4.

A quote is checked with `evidence.quote_in_text` against the member's words (this message, the
earlier messages, the text of the documents sent). When it is not found but the turn has photos, the
proposal is kept with `from_photo: true` (the model read it in a picture, which code cannot check);
the card marks it 사진에서 읽음. Without photos it is dropped.

The kept reply (`reply_json`):

```
{reply, values, answers, ask_id, open, records, build, build_error, build_questions, build_plan,
 finish, finish_error, lookup, actions, action_errors}
```

`empty_reply(words)` gives the same keys with nothing in them. 만들기 취소 replaces `build` with
`build_discarded: {name, icon, app_id}`. Any exception in `reply_to` finishes the turn with a Korean
error message. Chat turns do not count against the daily budget; their tokens are in the usage log.

## 4. Actions through the chat

Rule (chapter 00, section 4): whatever a button does, a sentence can do. A domain registers the thing
once with `@action(...)` (`life.core.actions`); a screen's API route runs it, and so does the chat.

**In the prompt.** `cards.catalog_text(ctx)` writes `actions.catalog(ctx)` one line an action, in the
section "그 밖에 할 수 있는 일" of `chat.md`:

```
- <key>: <label> | 값: <name> (<type>[, 다음 중 하나: a / b][, 없어도 됨])[: <description>]; … | <help>
- <key>: <label> | 값 없음 | <help>
- <key>: <label> | 화면에서만[ | 값: <the arguments that say which screen>]
```

Types are written as `정수`, `숫자`, `글자`, `true/false`, `YYYY-MM-DD`, `목록`, `객체`. An action that is
not for the chat (`secret`, or `chat=False`: it needs the member's own device) is listed as `화면에서만`;
of its arguments only those that say which screen it is done on are listed (`Param(where=True)`: the
app whose account it is), never a value it would store. An admin-only action is not listed for a
member who is not an admin. `없음`
when nothing is registered. The section tells the model to pick one only when the member asks for
that very thing, never for what proposals 1 to 8 cover, at most three, to put the arguments in
`args_json` (a JSON object as text) only when they are clear from the talk, that 9번 (앱 지우기:
"use the app's menu") holds only while no such action is listed, and that for a `화면에서만` action it
gives the key with only the values its line lists (no password, no account value): life shows the
way to the screen.

The numbers an action takes are in the prompt where the member's things are: an app's number in "내
앱", `[질문 N]` in "알고 싶은 것", `메시지 N` and `항목 N` in what the assistant said first, `[혜택 N]`
and `[동향 N]` in "앱이 알려 준 것" (each app's own lines, section 13), `[키 | 날짜]` in "다가오는 일".

**Who.** `cards.ctx_of(me_conn, member_id)` makes the `Ctx` of a turn: the member's connection, the
member's id, `is_admin` from `life.core.family`. Its policy connection opens on first use, so the
caller closes the Ctx (`with cards.ctx_of(...) as ctx:`); the member's connection stays the caller's.

**From picks to cards.** `cards.from_picks(ctx, data.get("actions") or [])`. Per pick
`{key, args_json}`:

- no such key: left out without a word (the model made it up);
- admin-only and the member is not an admin: left out, reason "관리자만 할 수 있어요.";
- not for the chat: a link card (`cards._link_card`). Of what the model sent only the arguments
  that say which screen are read (`actions.describe` drops the rest unread, so a value is never
  kept). Left out with `SCREEN_ONLY` when the action names no screen (`where`), when the model did
  not say which (a required `where` argument is missing or wrong), or when the link is no path of
  life; with the action's own message when it refuses for another reason (the app is not there);
- else `actions.describe(ctx, key, args)`: an `ActionError` (wrong arguments, the thing is not there)
  leaves it out with the error's own message; any other exception with `FAILED`.

The same card is kept once, at most `MAX_CARDS` (3) a turn. A card, exactly as `actions.describe`
gives it:

```
{"key": "app.purge", "label": "앱 완전히 지우기", "args": {"app_id": 3},
 "confirm": "none" | "card" | "type_name", "text": "<one line on what will happen>",
 "type": "<what must be typed>",        # only with confirm == "type_name"
 "url": "/apps/3"}                      # only when the action names a screen
```

and a link card:

```
{"key": "app.account_set", "label": "앱 계정 넣기", "args": {"app_id": 3}, "confirm": "card",
 "text": "<the label, or the action's line from those arguments>", "url": "/apps/3#accounts",
 "screen_only": true}
```

The turn keeps the cards under `actions` and the reasons for the ones left out under `action_errors`
(a list of sentences, each once; the page shows them in an error bubble).

**Nothing runs before the member applies it**, whatever the action's `confirm` says (also `"none"`).

**Applying.** `apply_turn(..., actions=[{"index": <place of the card in reply.actions>, "typed":
<the name typed, or null>}])` runs the ticked cards last, in the cards' order, each once:
`actions.run(ctx, key, card["args"], typed=typed, source="chat")`, so the action's own checks (who
may, the state, the typed name) are the ones the screen's button goes through. A link card is never
run (`SCREEN_ONLY`), an `ActionError` is that card's own (`error` is its message), any other exception
is logged and gives `FAILED`; none of them undoes the rest of the turn. An index that names no card
is ignored. Each row:

```
{"index": 0, "key": "app.purge", "label": "앱 완전히 지우기", "ok": true}
{"index": 1, "key": "app.archive", "label": "앱 보관하기", "ok": false, "error": "그 앱을 찾을 수 없어요."}
{"index": 2, "key": "stocks.trend", "label": "티커 동향 찾기", "ok": true,
 "text": "찾기 시작했어요. 3분쯤 뒤에 볼 수 있어요.", "url": "/stocks/ticker/12"}
{"index": 0, "key": "family.invite", "label": "가족 초대 링크 만들기", "ok": true,
 "text": "초대 링크를 만들었어요. …", "once": "/join/<token>"}      # `once`: in the API's answer only
```

A row that went well carries what the action says once it is done (`actions.outcome`, chapter 10):
`text` (shown in place of "했어요."), `url` (a 열어 보기 link beside it) and `once`. The rows are in
the API's answer and, without `once`, in the turn's applied record (`apply.py`), both under
`actions`: words meant for one moment (an invite link, which works as a key) are in the answer of
the apply request and nowhere else, so neither the page drawn later nor the next turn's prompt has
them.

**On the page.** A runnable card is a row of the turn's proposal card: a tick (`data-kind="action"`,
`value` = the card's index), the label (in the danger colour for `type_name`) and the text. A
`type_name` card adds a text input (`data-action-typed`, `data-type-name`) with "하려면 <이름>을(를)
그대로 적어 주세요"; the page sends a ticked one only when the typed name matches (otherwise it
says so and sends nothing), and the server checks again. A link card is drawn outside the form, with
no tick: label, text, "이 일은 채팅으로 대신 할 수 없어요. 화면에서 직접 해 주세요." and a 화면에서 하기
link to `url`; it stays after the turn is applied. After applying, the turn says "그 밖의 일 N건" in
its 적용했어요 line and, for each runnable card, `<label>: 했어요.` (or the row's `text`, with a 열어
보기 link when it has a `url`) / `하지 못했어요. <why>` / `고르지 않아서 하지 않았어요.`. A row with `once`
opens a sheet before the page is drawn again (`ui/cards.tsx`, `showOnce`): the label, "지금 한 번만
보여 드려요. 닫으면 다시 볼 수 없으니 복사해 두세요.", the words in a read-only box (a path of life is
made a whole address with `location.origin`) and 복사 / 닫기; the page goes on when the sheet is closed.

## 5. Applying

`POST /api/chat/{id}/apply` checks the body with `apply.ticked` (400 when it is not in shape) and
calls `apply_turn`. A turn is applied once: `KeyError` for an unknown turn (404), `ChatStateError`
when it is not done or was applied before (409). Only what was ticked is done, in this order:

1. profile values: `set_profile_values(source="chat")`, each checked again;
2. answers: the chosen questions that are still open (`judging.answer`);
3. records: the app must still be active and the values must pass its spec of now. `add` →
   `store.add`, `change` → `store.update(..., merge=True)` (`null` drops a field), `remove` →
   `delete_record`; a change or removal whose record is gone is skipped;
4. `finish`: `life.tools.appkit.finish.apply` archives the app and keeps the summary;
5. `build`: the stored spec, screen and code (each checked again) make the app or change it; with
   `seed` the starter records are added; `shared` (a new app only) is what the box says, else the
   plan's guess;
6. the action cards (section 4).

It records `{fields, questions, records, changed, removed, app_id, seeded, finished, actions}` with
`mark_chat_applied` and returns `{saved, answered, recorded, changed, removed, app_id, seeded,
finished, actions, profile_hash}`.

`discard_build` (만들기 취소) replaces the reply's `build` with `build_discarded`, so the preview is
gone and applying makes no app; the turn's other proposals stay.

## 6. Attachments (`attach.py`)

A message can carry up to `MAX_FILES` 4 photos or documents. `attach.save(member_id, [(name,
bytes)])` checks all of them before it writes any, so a refused upload leaves nothing:

- the kind comes from the first bytes (`sniff`): JPEG, PNG, WEBP, GIF are photos; `%PDF-` is PDF; an
  OLE file is HWP; a zip with `word/document.xml` is DOCX, with `Contents/section*` HWPX; a name
  ending `.txt .csv .md .tsv` without NUL bytes is text. Anything else: `UNSUPPORTED`;
- sizes: a photo `MAX_IMAGE_BYTES` 10 MB, a document `MAX_DOCUMENT_BYTES` 20 MB, all together
  `MAX_TOTAL_BYTES` 30 MB (the route refuses a larger body by its Content-Length first, 413);
- a document is read into text (`document_text`: `life.core.doctext` for PDF, HWP, HWPX and text in
  UTF-8 or CP949; `docx_to_text` for DOCX). A PDF with fewer than `MIN_TEXT_CHARS` 20 readable
  characters is a scan and is refused with the advice to send a photo; each message starts with the
  file's name (`AttachmentError`);
- names are cleaned (`clean_name`: the last path part, NFC, no control characters, at most
  `NAME_CHARS` 80 with the extension kept).

Before it is sent, the chat page draws a photo again (not a GIF) at most `PHOTO_SIDE` 1600 px on its
longest side as JPEG 0.85, turned as the camera held it: smaller to send and to read, and the
phone's location data is gone. A browser that cannot draw it sends the original.

The turn keeps `attachments: [{n, kind 'image'|'document', format, name, size, file, text_file,
chars}]` (paths relative to the data folder). `path_of` / `text_of` read only files inside
`data/uploads` (a stored path that leads elsewhere gives None). `image_paths` are the photos still
kept; `prompt_text` lists every file for the prompt (`[첨부 n] 사진 <name>: …`, a document's text
between `=== 첨부 n 글자 시작/끝 ===` lines, cut at `TEXT_CHARS_PER_FILE` 20,000 and `TEXT_CHARS_TOTAL`
40,000); `words_of` is the documents' text that quotes may come from; `history_note` the names for
the history. The chat worker deletes uploads older than `KEEP_DAYS` 30 once an hour
(`attach.cleanup`); the turn keeps the names and the page shows them struck through.

## 7. Lookup (`lookup.py`)

The prompt holds only the newest records of each collection and totals counted in code. When a
question needs more, the model sets `lookup: {app_ids, words, date_from, date_to}`.

```python
clean_request(raw) -> dict | None     # ints only, at most MAX_WORDS 8 words, dates as YYYY-MM-DD in order
search(me_conn, app_ids, words, start, end) -> dict   # {apps, scanned, groups, matched}
totals_text(found) -> str
run(me_conn, request, *, question, history, provider, progress=None) -> dict
    # {reply, found, matched, scanned, apps, wide, calls}
```

`search` goes over every app the connection sees in any state (`list_apps(status=None,
deleted=None)`: a member never searches another member's private app) and every record of each. A
record matches when its day is in the period and, when there are words, one of them is in its values,
collection or app name (compared without spaces and case, NFKC).

`run` tries up to three plans and stops at the first whose reading says `found`: as asked; every app
with the same words and period; every record of every app. So the member is asked where it was only
after every record was read (`NO_RECORDS`, `NOT_FOUND`). The matches go to the `lookup` prompt
(`tier="normal"`; placeholders `today`, `mode` `답하기` | `메모하기`, `question`, `history`, `scope`,
`totals`, `part`, `material`): one call when the record lines fit in `CHUNK_CHARS` 60,000, else a
`메모하기` call per part (notes of at most `NOTES_CHARS` 4,000), condensed again when needed, then one
`답하기` call (`MAX_PARTS` 100 is a safety stop). The answer (`lookup.json`): `reply`, `found`,
`notes`. Progress texts: `PROGRESS_SEARCH`, `PROGRESS_WIDE`, `PROGRESS_ALL`, `PROGRESS_JOIN`.

`material` is one line per record (`record_line`), at most `LINE_CHARS` 600: `#<id> [<app> ·
<collection>] <label> <value> · … (적은 날 <day>, 적은 사람 <name>)`, the writer only for a shared
app. `totals` (`totals_text`) is counted in code, never by the model: per app and collection the
matching records out of all, the sums of the money and number fields, and the same per month and per
value of the first `CHOICE_GROUPS` 3 choice fields.

## 8. 물어보기 (`ask.py`)

A question answered from the documents the apps hold, with quotes of the source. The asking is the
chat's (the queue, the model call, checking the quotes, the page); what there is to read is the
apps' (`registry.answer_contexts`), and the chat does not know which app a source is from. Today
정부 혜택 is the one app that hands something over (chapter 30: the ranked items, each with its
source text).

```python
submit_question(question, item_id=None, member_id=OWNER_ID) -> int
process_next(provider=None) -> bool     # False when no member has a queued ask
start_worker(poll_seconds=2.0) / stop_worker(timeout=5.0)
subject_of(ask) -> dict | None          # what a question was asked about, as the apps take it ({"item_id": n})
subjects(ctx, ids) -> dict              # {id: {"title", "url"}}, from the app that knows each (registry.subjects)
```

`process_next` tries the members in order and answers the first queued ask on that member's
connection (`Ctx.for_member`). `registry.answer_contexts(ctx, question, subject)` gives one dict an
app: `{"focus": <a line on the thing the question is about, or None>, "sources": [Source, …]}`
(`life.core.report.Source`). The sources become `files`: `items.json` (each source's `row`) and
`sources/<n>.txt` (its `text`), with an index line `- <source.key>: sources/<n>.txt` each. It runs
the `ask` prompt with `tier="high"` (placeholders `today`, `question`, `focus_item`, `profile_json`,
`source_index`), checks every citation against the whole text behind the file it names
(`source.full`, or `text`) and asks the source for the document a quote is from (`source.doc_of`),
and stores `{answer, citations: [{file, quote, verified, doc_title, doc_url}], uncertain, missing,
followups}`. Any exception finishes the ask with a Korean error message. Asks do not count against
the daily budget.

The page (`GET /ask`, page `ask`) is drawn inside the frame of the app that takes it
(`registry.frame("ask", request, me)`: the tabs of 정부 혜택), or plainly when no app does. `POST /api/ask` refuses an `item_id` no app knows (`ask.subjects`).

## 9. The worker: stop, send now, progress, push

`start_worker` starts `CHAT_WORKERS` 2 daemon threads `life-chat-worker-<n>` (idempotent); the first
also deletes old uploads once an hour. `stop_worker` stops them and the turns in flight (left
`running`, so the next start-up queues them again: `requeue_stale`, registered with
`registry.on_startup`).

- **멈추기.** `stop_turn` stops a queued or running turn of the member (`'error'` with `stopped_at`),
  then sets the turn's event in `_running`. `process_next` answers inside `cancel.watching(event)`, so
  the call in flight is cut off and no later call starts; the catch-alls of the lookup, build and
  finish calls let `LLMCancelled` through, and `finish_chat_turn` never writes over a stop.
- **지금 보내기.** `skip_wait` answers a turn at once, alongside the member's unfinished one and
  without its answer.
- **Progress.** A long step puts a text on the turn (`set_chat_progress`; `progress_at` moves only when
  the stage does, not when only Claude Code's words after `stages.DETAIL` change). For a build the texts are
  the builder's (`stages.PROGRESS_*`) and `stages.build_stage(turn)` turns the text and the time since
  into the bar's step and percent (chapter 42); `GET /api/chat/{id}` carries it as `stage`.
- **Push.** When a turn with a `build`, a `build_plan` or a `build_error` is stored, `_push_build`
  sends the member `stages.done_words(...)` as `{title, body, url: "/chat#turn-<id>", tag:
  "build-<id>", quiet_on: "/chat"}` (`life.core.push.send_push`). A failed push is logged.

## 10. Pages and API

Registered in `routes.py` (also `registry.add_worker(ask.start_worker)`,
`registry.add_worker(worker.start_worker)`).

| Address | Body | Answer |
|---|---|---|
| `GET /chat` | `?say=` fills the input (200 characters) | the chat page (page `chat`: `page.view(me)`, the header counts of `hub.gather`) |
| `GET /chat/{id}/frame` | | the screen of that turn's proposed app, for the preview frame; 404 without one |
| `POST /api/chat` | `{message, now?}` | `{id}`; at most 2000 characters; `now` answers without waiting |
| `POST /api/chat/files` | multipart `message`, `files` (1–4), `now` ("1") | `{id, files}`; 400 naming the refused file, 413 past `MAX_TOTAL_BYTES` |
| `GET /api/chat/{id}/files/{n}` | | the file `n` of one of the member's own turns; 404 with "보관 기간(30일)이 지나 지운 파일이에요." when deleted |
| `GET /api/chat/{id}` | | the turn row, with `stage` |
| `POST /api/chat/{id}/stop` | | `{ok}`; 409 when finished, 404 when unknown |
| `POST /api/chat/{id}/discard` | | `{ok, discarded: {name, icon, app_id}}`; 409 without a build to drop |
| `POST /api/chat/{id}/plan/build` | | `{ok, turn_id}`: the new turn that makes the 기획서's app (message `PLAN_CONFIRM`, `plan_turn` = `{id}`); 404 without a 기획서, 400 when it was started before |
| `POST /api/chat/{id}/apply` | `{fields: [key], questions: [id], records: [index], build: bool, seed?: bool, finish?: bool, shared?: bool, actions?: [{index: int, typed?: str \| null}]}` | `{ok, saved, answered, recorded, changed, removed, finished, app_id, seeded, actions: [{index, key, label, ok, error?}], profile_hash}`; 400 for a body out of shape, 409 when not finished or applied before |
| `POST /api/chat/{id}/check` | `{collection, values}` | `{values}` cleaned against the turn's proposed spec; nothing is stored |
| `POST /api/chat/{id}/call/{func}` | `{args}` | `{ok, result}`: a test run of the proposed app's code with its starter records (the preview's `life.call`); 404 without code, 500 with the run's error |
| `GET /ask` | `?item=` | the 물어보기 page (page `ask`, inside the frame of the app that takes it: section 8) |
| `POST /api/ask` | `{question, item_id?}` | `{id}`; at most 2000 characters |
| `GET /api/ask/{id}` | | the ask row |

## 11. The page

The chat is a React page (`ui/chat.page.tsx`, page name `chat`, no tab bar; chapter 12), drawn from
`page.view(me)` with the header counts, `say` and `frame_sandbox` (the preview frames' sandbox): a
floating header with the day's counts, the last 20 turns oldest first with the assistant's own
messages among them by time (`NudgeBubble`), then the composer. Per turn (`ui/turn.tsx`): the files
and the message; while queued or running a waiting box (`#turn-<id>`, `data-turn-wait`: the progress
line, for a build the bar and its steps, 멈추기); when done the reply, the screen to open, the ask's
answer (or a waiting line), error bubbles (`build_error`, `finish_error`, `action_errors`), link
cards; then the cards (`ui/cards.tsx`): on the last turn the questions asked before an app is made
(`ClarifyCard`, `data-clarify`); a 기획서 card (`PlanCard`, `.plan-card`, 만들기 / 고칠 점 말하기); and,
while not applied, one proposal card (`ProposalCard`, `form[data-apply]`, `#turn-<id>`) with a tick
for every value, answer, record, the finish, the app (with its preview frame, `data-build`) and every
runnable action card. An applied turn says what was done (`AppliedNotes`).

Rows come and go as turns are answered and applied, so every element directly under `#chat` carries
a `data-key` no other element of the page has (and the same React `key`): `hello`, `nudge-<id>`, and
for a turn `turn-<id>-files`, `-me`, `-error`, `-reply`, `-ask`, `-build-error`, `-finish-error`,
`-discarded`, `-action-error-<n>`, `-action-link-<n>`, `-clarify`, `-applied`, `-action-done-<n>`,
`plan-<id>` and `turn-<id>` itself (the waiting box, the stopped box or the proposal card, whichever
the turn has); `chat-end` last. An element with an `id` has the same value as its key. The notice of
open questions above the talk is `open-questions`.

`definePage("chat", ChatPage, {live: false, start})`: the page polls its own turns, so the shell does
not redraw it underneath. What its parts share is in `ui/context.ts` (`useChat()`: `say(text, now)`
puts words in the input or sends them; `refreshAtEnd()`).

- **Where it starts** (`start`, called by the shell on a full load and on a swap, not on
  back/forward): the row the address names (`#turn-N` from a build's push, `#nudge-N` from the
  assistant's push and the notice on the home); else, when the last turn's questions before an app is
  made (`[data-clarify]`) wait, those questions at the top under the floating header (with the reply
  that asks them above, when it is at most 160 px tall); else the end, the last message just above
  the composer. That place is kept for 2.5 seconds while photos and previews still grow (a
  `ResizeObserver` on `#chat`) unless the member scrolls, touches or types first. Rows under `#chat`
  have `scroll-margin-top` clear of the header.
- **The composer**: Ctrl/⌘+Enter sends; the paperclip, up to 4 files; 답 받고 보내기 / 지금 보내기
  while an answer is on its way; `data-say` and `data-resend` buttons. Before it is sent a photo (not
  a GIF) is drawn again at most `PHOTO_SIDE` 1600 px on its longest side as JPEG 0.85, turned as the
  camera held it: smaller to send and to read, and the phone's location data is gone. A browser that
  cannot draw it sends the original. What is typed and the picked files stay on a page redrawn in
  place; a sent message empties them itself.
- **Waiting**: while a turn or an ask waits, `GET /api/chat/{id}` and `GET /api/ask/{id}` are asked
  every 2 seconds (`POLL_MS`) and the progress line and bar follow; when one is done the page is asked
  for again, then waited for (`REDRAW_MS`, 10 seconds) before asking again; the interval stops when
  nothing waits or the page goes. 멈추기 posts `/stop`.
- **`refreshAtEnd()`**, after something changed: the address becomes `/chat#chat-end`
  (`history.replaceState`, so neither `?say=` nor `#turn-N` comes back) and `refresh()` draws the
  page again; the conversation is then placed again: at the questions when an answer asks them, else
  at the end. It is called once the button is free, never inside its work.
- **The cards**: 적용 collects the ticks and the action cards with what was typed (a `type_name` card
  is sent only when the typed name matches), posts `/apply`, shows the `once` rows (section 4), then
  goes to the app (`go(url)`, with `#accounts` when the new app needs accounts) after a build or a
  finish, else `refreshAtEnd()`. The questions before an app is made go back as one message; 만들기
  on a 기획서 posts `/plan/build`; 만들기 취소 posts `/discard`.
- **The assistant's own messages** (`ui/nudges.tsx`): 해 줘 / 열기, 좋아요, 관심 없어요, 덜 자주, the
  three levels of its first message. `GET /chat` marks nothing seen (a page is fetched ahead of a
  click and again under a change); a message not seen yet is drawn with `data-unseen`, and the page
  posts those ids to `POST /api/nudges/seen` (chapter 43) once it shows them, each once.
- **The preview frames** of a proposed app are the app kit's `PreviewFrame` (`tools/appkit/ui/frames.tsx`,
  chapter 22): the proposed spec's starter records in memory, nothing stored.

**물어보기** (`ui/ask.page.tsx`, `definePage("ask", Ask, {live: false, start})`): inside the frame the
server names (`<Framed>`: 정부 혜택's tabs), or in a plain sheet. The question box (with the item it is
about, `?item=`), the past asks with their citations (each `article#ask-<id>` with the same
`data-key`; `start` scrolls to the one the address names, 인용 보기 in the chat), a follow-up chip
puts its words in the box; the asks being answered are polled (`core/web/ui/wait.ts`) and the page is
drawn again when one is done.

Tests: `tests/assistant/chat/test_chat_scripts.py` (the page's sources: no page scripts, polls and
leaves nothing behind, the row keys); `test_chat_apps_web.py` and `test_chat_files_web.py` (the pages
as drawn).

## 12. Prompts

In `prompts/`: `chat.md` / `chat.json` (the turn), `lookup.md` / `lookup.json`, `ask.md` /
`ask.json`. The finish prompt is the app kit's, the build prompts are the builder's. Prompt texts
change model behaviour, so the refactor changed `chat.md` in three places only: the section "그 밖에 할
수 있는 일" with `{{actions}}` (and the field `actions` in `chat.json`); the section "앱이 알려 준 것"
with `{{app_notes}}`, in place of the one that named 주식칼럼 (its usage line is now the app's own:
`trend.CHAT_HEAD`, chapter 35); and the section "다가오는 일" with `{{coming}}`.

## 13. What the chat takes from the apps

Nothing by name: the chat imports no app (`tests/test_layers.py`), and a new app needs no change
here. Everything comes through the registry (chapter 10):

| What | From | Used for |
|---|---|---|
| open questions | `Report.questions` (`Question(id, text, field_key, action)`) | "알고 싶은 것" in the prompt; an answer the member ticks runs the question's `action` (`waiting.answer`); the count above the talk |
| the app's own lines | `Report.context` | "앱이 알려 준 것": under the app's name, the app's own words on how to use what it holds, then its rows with the numbers its actions take (정부 혜택: `[혜택 N]` for `benefit.state`; 주식칼럼: `[동향 N]` for `stocks.trend_delete`). An app with nothing to tell gives `None` |
| dates | `Report.coming` | "다가오는 일" (`hub.coming_rows`, as the home draws it) with the key and date `coming.seen` takes |
| screens | `App.pages` (`registry.Page(key, url, label, hint)`) | "열 수 있는 화면" and the `open` proposal |
| actions | `life.core.actions` | "그 밖에 할 수 있는 일" and the action cards (section 4) |
| sources for a question | `App.answer_context`, `App.subjects`, `App.frame` | 물어보기 (section 8) |

A report that fails is left out by `registry.reports` (logged); the turn goes on without that app.

## 14. Tests

`tests/assistant/chat/` (helpers in `helpers.py`: `answer(**over)`, `value(...)`, `run_turn(me_conn,
message, fp)`; the builder's fakes come from `tests/assistant/builder/helpers.py`):

| File | Checks |
|---|---|
| `test_chat.py` | values need the member's words, applying once and only what was ticked, answers, ask and open, records, a failed call |
| `test_chat_records.py` | changing and removing records, finishing a project, finished apps in the prompt |
| `test_chat_build.py` | a build through a turn: rounds of questions, the 기획서, the screen, the code and its test runs, changing an app, progress, 만들기 취소 |
| `test_chat_actions.py` | a pick becomes a card; a bad pick is dropped; applying runs the action once with `source="chat"`; a refused card does not undo the rest; `type_name`; a secret action is only a link, to the screen the model named, and none of its values is kept; an admin-only action is not offered to a member; the schema asks for every key; what an action says after is on its row and words for once are not kept; the page and the API |
| `test_waiting.py` | the open questions come from the reports and are answered through the asking app's action; the apps' notes under their names; 다가오는 일 with the key and date `coming.seen` takes; the screens to open |
| `test_chat_worker.py` | stopping, waiting for the earlier turn, the push of a finished build |
| `test_chat_scripts.py` | the page scripts keep to the page rules (registered for their page, `update` and `live: false`, listeners on `root` and taken off, no redraw inside a busy work), the pages load them, every row of the talk carries its key |
| `test_chat_apps_web.py`, `test_chat_files_web.py` | the pages and the API |
| `test_attach.py`, `test_lookup.py`, `test_ask.py` | sections 6, 7, 8 |

Actions in tests are registered into a registry of the test's own
(`monkeypatch.setattr(actions, "_actions", {})`, after `boot.load()` so that no domain registers into
it later).

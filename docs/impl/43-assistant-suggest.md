# 43. Assistant: suggestions

Code: `life/assistant/suggest/` · Tests: `tests/assistant/suggest/`

먼저 말 거는 비서 (PRODUCT 3.6): the assistant writes to a member first, in their chat and as a push,
about something it looked up for them. A server worker looks every 10 minutes whether a member's
message is due; at most one message a day goes out, holding 1 to 3 items.

## 1. What it brings, and what it no longer brings

Three kinds (`prefs.KINDS`, labels in `prefs.KIND_LABELS`), all on until the member chooses:

| Kind | Label | Found by | The item |
|---|---|---|---|
| `app_idea` | 새 앱 아이디어 | the model, from what the member keeps asking in the chat | `say` (sent to the chat on 해 줘), topic `app:<name>`, never twice |
| `shared_app` | 가족이 만든 앱 | code: a shared app another member made in the last 14 days | `url` `/apps/<id>`, topic `shared:<id>`, told once |
| `interest_news` | 관심 소식 | code: the freshest article on each of the member's strongest interests | `url` the article, topic `news:<interest>` |

**Removed on 2026-12-10** (PRODUCT 9장 9): `benefit` (안 본 정부 혜택) and `app_care` (앱 챙기기: an
app not used for two weeks, an app nearly done). Only what the owner should know is a suggestion. A
benefit nobody looked at is a standing notice, and those are the briefing tab's (chapter 40). That an
app is idle or nearly done is the state of work the assistant took on, not news for its owner; an
app's progress is shown in the briefing tab as before. With them went the candidate functions, their
labels and choices in 설정, and the import of `life.apps.benefits` (the assistant no longer reaches
into an app here; the `KNOWN` line in `tests/test_layers.py` is deleted).

What may still name them is read as nothing, never as an error (`prefs.REMOVED_KINDS`):

- a choice saved in `kv` `nudge_kinds` before: `prefs.kinds_of` leaves the names out;
- a page opened before, still sending their boxes: `prefs.set_prefs` and the action `prefs.nudge` drop
  them (any other unknown name is refused);
- old rows of `nudge_items`: the chat draws an item by its `say` or `url`, not by its kind, so old
  cards still draw and their buttons still answer; where a label is needed (the prompt's history of
  reactions) `prefs.kind_label` says the plain "제안".

## 2. Modules

| Module | What | Names |
|---|---|---|
| `nudge.py` | The run for one member, the run for everyone, the worker. The door of the domain: other domains use the names below through it | `run(conn, now, provider=None, *, force=False)`, `check_now(provider=None)`, `start_worker`, `stop_worker`, `INTRO_TEXT`, `MAX_ITEMS`, `POLL_SECONDS` |
| `prefs.py` | The member's choice (`kv`) and how often a message may go | `KINDS`, `KIND_LABELS`, `REMOVED_KINDS`, `kind_label`, `LEVELS`, `LEVEL_LABELS`, `level_of`, `kinds_of`, `set_prefs`, `less_steps`, `step_less`, `step_back`, `mark_decided`, `ignored_streak`, `backoff`, `weekly_cap`, `threshold`, `send_slot`, `due` |
| `repo.py` | The tables, and the member's answers | `REACTIONS`, `list_nudges`, `get_nudge`, `get_item`, `any_sent`, `unseen`, `mark_seen`, `save`, `mark_pushed`, `history_text`, `react`, `less_often`, `answer_intro`, `muted_topics`, `recent_topics`, `ever_topics`, `interests`, `replace_interests` |
| `candidates.py` | What code finds before the model looks | `shared_apps`, `gather(conn, today, kinds)` |
| `news.py` | 관심 소식 | `fetch(query, days)` (the only network call; tests replace it), `interest_news` |
| `pick.py` | The one model call of a message | `said`, `save_interests`, `feedback_text`, `apps_text`, `pick(conn, provider, today, name, kinds, found)` |
| `util.py` | `clip`, `days_since` | |
| `actions.py` | What a member can do about it (section 7) | |
| `routes.py` | The API, the 설정 section, the worker's registration | `router` |

**What other domains may call** is on `life.assistant.suggest.nudge` (each name lives in the module
that owns it and is re-exported there): `unseen` (the briefing's home notice, chapter 40),
`list_nudges`, `mark_seen`, `history_text` (the chat, chapter 41), `start_worker`, `stop_worker`,
`run`, `check_now`, `get_nudge`, `react`, `less_often`, `answer_intro`, `interests`, `level_of`,
`kinds_of`, `set_prefs`, `weekly_cap`, `due`, `threshold`, `ignored_streak`, `kind_label`, `KINDS`,
`KIND_LABELS`, `REMOVED_KINDS`, `LEVELS`, `LEVEL_LABELS`, `REACTIONS`, `THRESHOLD`. Today the
briefing and the chat use the first four and boot starts the worker through the registry; the rest
is there for a caller that seeds or reads a message (tests do). Inside the domain a call goes through
the module that owns the name
(`prefs.due(...)`, `repo.save(...)`, `news.fetch(...)`), so a test replaces one attribute; `nudge.run`
finds `_push`, and `check_now` finds `run`, on `nudge` itself.

## 3. How often (`prefs.py`)

How often matters most (the user, 2026-12-10). From ChatGPT Pulse and Google CC (one bundle a day at
most) and the studies on proactive assistants (too often and people stop liking it; adapt per person,
back off when ignored):

- `due(conn, now)` answers `'intro'` (nothing was ever sent), `'bundle'`, or `None`: when the level is
  off; when today is already decided (`nudge_day`: one model call a day at most); outside 08:00 to
  21:00; before the member's `send_slot` (the hour they chat most in the last 30 days among 8 to 20,
  with 5 turns or more, else 08:30); when the last 7 days hold `weekly_cap` messages; when the last
  message is fewer than `round(7 / cap)` days old; when the member takes no kind.
- `weekly_cap`: the level's number (off 0, 가끔 2, 보통 4 (default), 자주 7), at most 3 in the first 14
  days after the first message, halved per `backoff` step, at least 1.
- `backoff`: `less_steps` (덜 자주 pressed, at most 2; an acted or liked answer takes one back with
  `step_back`; choosing a level starts again from 0) plus one per three messages in a row left
  unanswered (`ignored_streak`; a message of today does not count yet), at most 2 together.
- `threshold`: 0.6, minus 0.02 per acted or liked, plus 0.03 per dismissed and 0.02 per unanswered
  bundle in the last 30 days, kept within 0.5 to 0.8. An item must reach it.
- 관심 없어요 rests the item's topic for 30 days (`repo.muted_topics`); a topic is not brought up again
  within 7 days (`repo.recent_topics`).
- Urgent things (deadlines) are not here: the reminders send those on their own (chapter 40).

## 4. A message (`nudge.run`)

1. `prefs.due`; with `force=True` (by hand, tests) whenever the level is not off. `prefs.mark_decided`:
   the day is done whether or not something goes.
2. **The intro** (the first message, no model call): `INTRO_TEXT` asks whether the member wants this.
   Its buttons 좋아요 / 가끔만 / 안 받을래요 set the level (`repo.answer_intro`).
3. **A bundle**: `candidates.gather(conn, today, kinds)` gives `shared_app` and `interest_news`
   candidates, without topics that rest (dismissed in 30 days, brought up in 7, a shared app already
   told). `news.interest_news`: interests with strength of 0.6 or more (3 at most) are looked up with
   `life.tools.toolkit.sources.google_news` (the last 2 days, 5 articles); the freshest article is the
   candidate, score 0.5 + 0.2 × strength; a failed lookup is skipped quietly. Its `facts` name only that
   article (and how many more there are): given three titles, the model wrote about another article
   than the one 열기 opens (2026-12-10).
4. `pick.pick`: one call, task `nudge` (Codex, tier mid). The prompt gets the member's profile lines,
   their apps (`apps_text`; an app another member made reads "<name>님이 만들어 같이 쓰는 앱":
   listed like the member's own, and with no word in the prompt on that kind, the model dropped the
   가족이 만든 앱 candidate every time; the prompt now says to bring it up once,
   2026-12-10), what they wrote in the chat in the last 30 days (60 messages at most, 200 characters
   each), their interests, how they answered the last bundles, the topics that rest and the
   candidates. The answer: `interests` (the whole list anew; each kept only with a quote found in
   those messages, 8 at most; an empty result leaves the old list), `ideas` (app ideas from asks that
   keep coming back, quote checked, 2 at most, only when the member takes `app_idea`), `picks` (refs
   `c1..` to candidates and `i1..` to ideas, reworded) and `intro`.
5. An item's score is the mean of the model's and the code's. Items under `prefs.threshold` go; the
   best 3 stay. When the call fails the candidates go with the code's own words. Nothing left: no
   message.
6. `repo.save`, then `_push`: a push "life 비서" with the intro and the item titles, opening
   `/chat#nudge-<id>` (tag `nudge`); `repo.mark_pushed` when a device got it.

`check_now` runs every active member (one member's failure does not hold the others back). The worker
(`start_worker`, registered with `registry.add_worker`) calls it every `POLL_SECONDS` (600).

## 5. Tables and settings

In the member's own file (`core/db/schema_member.sql`; an older file gets them with the migration to
version 2, `core/db/conn.py`):

- `nudges(id, day, kind 'intro'|'bundle', intro, created_at, pushed, seen_at, answered_at)`
- `nudge_items(id, nudge_id, kind, topic, title, body, why, say, url, score, reaction
  'acted'|'liked'|'dismissed', reacted_at)`. `kind` has no check, so rows of removed kinds stay valid.
- `member_interests(topic, strength, quote, updated_at)`

In the member's `kv`: `nudge_level`, `nudge_kinds` (a JSON list), `nudge_less`, `nudge_day`.

## 6. Pages and API

- 설정 > 비서 (`#assistant`, order 50): `templates/_settings_assistant.html` with `static/suggest.js`
  (a part of `Life.page("settings")` with `mount`, `update`, `unmount`; chapter 46): the level as a
  segmented choice, the kinds as chips, the week's cap as it stands; each change is saved at once. The
  one listener (`change`) sits on the page's root, so the card drawn again needs no binding. The
  script asks for no redraw: the shell shows the page again by itself once the choice is saved, and
  the week's cap in the card follows.
- The message itself is drawn by the chat (`nudge_bubble` in `chat.html`, chapter 41) from
  `nudge.list_nudges`. Drawing it marks nothing (a GET changes no database): a message not seen yet
  carries `data-unseen`, and the chat's script posts those ids once the page is on screen
  (`POST /api/nudges/seen`). The home and the briefing show a notice for `nudge.unseen` (chapter 40)
  until then.

| Address | Body | Answer |
|---|---|---|
| `POST /api/prefs/nudge` | `{level?, kinds?, nudge_id?}` | `{ok, level, kinds}`. With `nudge_id` and `level` it answers that intro. 400 "바꿀 것이 없어요." with neither, 400 "비서 설정을 알 수 없어요." for an unknown level or kind |
| `POST /api/nudges/items/{id}/react` | `{reaction: acted\|liked\|dismissed}` | `{ok, reaction}`. 400 "반응을 알 수 없어요.", 404 "찾지 못했어요." |
| `POST /api/nudges/{id}/less` | | `{ok, cap}`: 덜 자주, the week's cap after it. 404 "찾지 못했어요." |
| `POST /api/nudges/seen` | `{ids: [message id]}` (1 to `repo.MAX_SEEN` 100 numbers) | `{ok}`: those messages of the member count as seen (`repo.mark_seen`; one seen before keeps its time, an unknown id is ignored). 400 "요청 내용을 확인해 주세요." Not an action: nobody asks for it, the chat page says it of itself |

Each address calls its action and answers with the action's result. A route checks only what would
otherwise be refused in the general words of `life.core.actions` ("요청 내용을 확인해 주세요.") rather
than its own.

## 7. Actions (`actions.py`)

| Key | Arguments | Confirm | What |
|---|---|---|---|
| `prefs.nudge` | `level?` (off, sometimes, normal, often), `kinds?` (the whole list), `add?`, `remove?` (one or two kinds, for a sentence in the chat), `nudge_id?` (the intro answered) | card | How often and what. Everything is checked before anything is saved |
| `nudge.react` | `item_id`, `reaction` (acted, liked, dismissed) | card | The member's answer to one item |
| `nudge.less` | `nudge_id?` | card | 덜 자주; with `nudge_id` that message counts as answered |

The chat's model learns the numbers from `repo.history_text`, which the chat puts before its history:
each message is headed "비서(먼저 보냄, <day>, 메시지 N)" and each item starts with "(항목 N)". An item
the member already answered ends with "[이미 답함: 해 줘를 누름]" (or 좋아요, 관심 없어요): 해 줘 answers
and then sends its words, and without the mark the reply offered a `nudge.react` card for the same
answer (2026-12-10).

## 8. Prompt

`prompts/nudge.md` with `prompts/nudge.json`. Placeholders: `member`, `today`, `kinds` (the labels of
the kinds the member takes), `profile_lines`, `apps`, `said`, `interests`, `feedback`, `muted`,
`candidates` (`- cN: [label] facts`). The text does not name the removed kinds and was not changed.

## 9. Tests

- `test_nudge.py`: the rules of how often, a run with the model and without, the answers, that the two
  removed kinds are gone and that what still names them does no harm, the door's names, the worker.
- `test_nudge_news.py`: 관심 소식 (`news.fetch` replaced).
- `test_nudge_web.py`: the chat bubble, its buttons, 설정, old rows of the removed kinds on the pages.
- `test_nudge_actions.py`: each action through its address and through `actions.run(..., source="chat")`.

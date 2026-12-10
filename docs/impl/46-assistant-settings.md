# 46. Assistant: 설정

Code: `life/assistant/settings/` · Tests: `tests/assistant/settings/`

One page, `/settings`, drawn from the cards every domain brings. This domain draws the page and owns
four of the cards: 화면 테마, 알림, 모델 사용량 and life 정보.

## 1. Modules

| File | What | Names |
|---|---|---|
| `routes.py` | `GET /settings`, `POST /api/prefs/theme`, this domain's four sections | `router` |
| `actions.py` | `prefs.theme` (section 5) | `set_theme`, `CHOOSE_THEME` |
| `views.py` | What 모델 사용량 shows; no HTTP | `model_usage_view()`, `TASK_LABELS` |
| `templates/settings.html` | The page: a heading, then each section's partial | |
| `templates/_settings_theme.html`, `_settings_push.html`, `_settings_usage.html`, `_settings_about.html` | The four cards | |
| `static/settings.js` | 화면 테마 and 알림, a part of `Life.page("settings")` | |

No other domain calls into this one. The UI 모음 (`/settings/ui`) is the UI kit's (chapter 20).

## 2. How the page is put together

A domain brings a card when its `routes.py` is imported:

```python
registry.add_settings_section(key, order, template, context=None, script=None)
```

- `template`: a partial of that domain, found by name (`_settings_<key>.html`), holding one
  `<section class="card">`.
- `context(ctx, request)` returns the names the partial uses. `None` means the card is not for this
  member: it is left out, with its script. Without `context` the partial needs no names of its own.
- `script`: the card's JS file, found by name. Each script registers `Life.page("settings", {mount})`,
  so the page has as many parts as scripts; a file named by several cards is loaded once.

`GET /settings` (`settings_page`) makes one `Ctx`, walks `registry.settings_sections()` (by `order`,
then `key`), merges every card's names into one template context and renders `settings.html`, which
includes the partials in that order and then the scripts. Names are shared: a later card may read
what an earlier one gave (계정 reads `family.me`), so a domain keeps its names apart from the others'.

The cards today:

| Order | Key | Card | Brought by | Script |
|---|---|---|---|---|
| 10 | `me` | 내 정보 | profile (44) | |
| 20 | `family` | 가족 | family (45) | `family.js` |
| 30 | `home` | 첫 화면 | briefing (40) | `home-prefs.js` |
| 40 | `theme` | 화면 테마 | settings | `settings.js` |
| 50 | `assistant` | 비서 | suggest (43) | `suggest.js` |
| 60 | `push` | 알림 | settings | `settings.js` |
| 70 | `runs` | 최근 실행 | benefits (30) | |
| 80 | `usage` | 모델 사용량 (the admin) | settings | |
| 90 | `kinds` | 참고로만 보는 종류 | benefits (30) | |
| 100 | `archived` | 보관한 앱 | app kit (22) | |
| 110 | `deleted` | 지운 앱 | app kit (22) | `apps-settings.js` |
| 120 | `account` | 계정 | family (45) | `family.js` |
| 130 | `about` | life 정보 | settings | |

A new card needs no change here: pick an order between two others.

## 3. This domain's cards

- **화면 테마** (`#theme`): a segmented 시스템 / 밝게 / 어둡게. `settings.js` applies a change at once
  (`data-theme` on `<html>`, the `color-scheme` meta, the `theme-color` metas) and posts it. The
  choice is kept in the member's `kv` `theme`: one for every device, and the app screens follow it.
  The shell reads it for every page (`server.theme_of`, `KV_THEME`, `THEME_CHOICES`; chapter 12).
- **알림**: whether this device gets pushes, with 알림 켜기 / 알림 끄기 / 테스트 보내기. The names:
  `subscriptions` (how many devices the member has). `settings.js` uses `Life.push` and the shell's
  `/api/push/*` (chapter 12).
- **모델 사용량** (`#usage`, the admin only; for anyone else the partial draws nothing):
  `views.model_usage_view()` over `life.core.llm.usage.summary()`: a row per provider with
  its role ("Codex · 그 밖의 전부", "Claude · 앱 만들기"; "전부" or "쓰지 않음" by `llm_provider` and
  `claude_tasks`, task names through `TASK_LABELS`), the calls and tokens of 오늘, 최근 7일 and 이번 달
  (Claude adds the cost), who pays (the ChatGPT subscription's weekly limit shared with TradingAgents;
  the Claude API credits) and the models used.
- **life 정보**: a link to the UI 모음.

## 4. API

| Address | Body | Answer |
|---|---|---|
| `GET /settings` | | the page |
| `POST /api/prefs/theme` | `{value: 'system'\|'light'\|'dark'}` | `{ok, value}`; 400 "화면 테마는 시스템, 밝게, 어둡게 중에서 골라 주세요." for anything else |

## 5. Actions (`actions.py`)

| Key | Arguments | Confirm | What |
|---|---|---|---|
| `prefs.theme` | `value` (choices: system, light, dark) | card | 화면 테마 |

The route calls it and answers with its result. It checks the value first only to refuse in its own
words; the action's argument has the same three choices and refuses in the general ones.

The other cards' actions come with their domains: `prefs.nudge` (43), the family's (45). Turning
pushes on needs the member's own device and stays with the shell.

## 6. Tests

- `test_settings_page.py`: the cards in order, a card drawn at its place and left out with its script
  when its context answers `None`, what 모델 사용량 says, that only the admin gets it.
- `test_settings_actions.py`: `prefs.theme` through its address and through
  `actions.run(..., source="chat")`.
- The shell's `tests/web/test_pages.py` checks that the page loads each card's script once.

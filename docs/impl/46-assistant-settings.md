# 46. Assistant: 설정

Code: `life/assistant/settings/` · Tests: `tests/assistant/settings/`

One page, `/settings`, drawn from the cards every domain brings. This domain draws the page and owns
five of the cards: 화면 테마, 알림, AI 모델, 모델 사용량 and life 정보.

## 1. Modules

| File | What | Names |
|---|---|---|
| `routes.py` | `GET /settings`, `POST /api/prefs/theme`, `POST /api/settings/models`, this domain's five sections | `router` |
| `actions.py` | `prefs.theme`, `models.set`, `models.even` (section 5) | `set_theme`, `set_models`, `even_models`, `CHOOSE_THEME`, `LAST_ONE` |
| `views.py` | What AI 모델 and 모델 사용량 show; no HTTP | `model_setup_view()`, `model_usage_view()`, `roles()`, `PAID_BY`, `HOW_TO` |
| `ui/settings.page.tsx` | The page (React, page `settings`): a heading, then each section's card | |
| `ui/settings.section.tsx` | This domain's five cards: 화면 테마, 알림, AI 모델, 모델 사용량, life 정보 | |

No other domain calls into this one. The UI 모음 (`/settings/ui`) is the UI kit's (chapter 20).

## 2. How the page is put together

A domain brings a card when its `routes.py` is imported:

```python
registry.add_settings_section(key, order, context=None)       # on the server (routes.py)
defineSection("settings", key, Card)                           # in its ui/<x>.section.tsx
```

- `context(ctx, request)` returns what the card draws from. `None` means the card is not for this
  member: it is left out. Without `context` the card needs nothing of its own.
- The card is a React component of that domain (`core/web/ui/sections.tsx`), registered under the
  same key; it gets the page's whole data.

`GET /settings` (`settings_page`) makes one `Ctx`, walks `registry.settings_sections()` (by `order`,
then `key`), merges every card's data into one and draws the page `settings` with `sections` (the
keys for this member, in order) and `theme`. The page (`ui/settings.page.tsx`) draws `<Sections>`:
each key's card, in that order. Names are shared: a later card may read what an earlier one gave
(계정 reads `family.me`), so a domain keeps its names apart from the others'.

**A card** keeps the page rules (ground rules, section 7): it asks the server through `api`, asks
for the page again with `refresh()` once its button is free, keeps in its own state what the server
does not know (this device's push state, the invitation link just made: a redraw keeps it), and
gives rows that come and go a `data-key`. A choice saved at once (`useChoice`) shows at once and
follows the server's value afterwards.

The cards today:

| Order | Key | Card | Brought by (`ui/`) |
|---|---|---|---|
| 10 | `me` | 내 정보 | profile (44), `me.section.tsx` |
| 20 | `family` | 가족 | family (45), `family.section.tsx` |
| 30 | `home` | 첫 화면 | briefing (40), `home.section.tsx` |
| 40 | `theme` | 화면 테마 | settings, `settings.section.tsx` |
| 50 | `assistant` | 비서 | suggest (43), `assistant.section.tsx` |
| 60 | `push` | 알림 | settings, `settings.section.tsx` |
| 70 | `runs` | 최근 실행 | benefits (30), `settings.section.tsx` |
| 75 | `models` | AI 모델 (the admin) | settings, `settings.section.tsx` |
| 80 | `usage` | 모델 사용량 (the admin) | settings, `settings.section.tsx` |
| 90 | `kinds` | 참고로만 보는 종류 | benefits (30), `settings.section.tsx` |
| 100 | `archived` | 보관한 앱 | app kit (22), `apps.section.tsx` |
| 110 | `deleted` | 지운 앱 | app kit (22), `apps.section.tsx` |
| 120 | `account` | 계정 | family (45), `family.section.tsx` |
| 130 | `about` | life 정보 | settings, `settings.section.tsx` |

A new card needs no change here: pick an order between two others.

## 3. This domain's cards

- **화면 테마** (`#theme`): a segmented 시스템 / 밝게 / 어둡게. The card posts a change and, once
  it is saved, calls `refresh()`: the shell brings the new look over (`data-theme` on `<html>`,
  the `theme-color` metas). The card touches nothing outside the page. The choice is kept in the
  member's `kv` `theme`: one for every device, and the app screens follow it. The shell reads it for
  every page (`server.theme_of`, `KV_THEME`, `THEME_CHOICES`; chapter 12).
- **알림**: whether this device gets pushes, with 알림 켜기 / 알림 끄기 / 테스트 보내기. The names:
  `subscriptions` (how many devices the member has). The card uses the shell's `Life.push` (through
  `push()` of `core/web/ui/life.ts`) and `/api/push/*` (chapter 12). Whether this device gets pushes
  is asked of the browser once when the card is shown and after each button; the card keeps the
  answer (none, denied, on, off) in its own state, so a redraw keeps it ("상태를 확인하는 중이에요."
  only until the first answer).
- **AI 모델** (`#models`, the admin only; `_models()` answers `None` for anyone else, so the card is
  left out): `views.model_setup_view()`, one row per provider (`data-model-provider="<key>"`,
  `data-key="models-<key>"`): GPT, Claude and Gemini, how each is paid (`VIA`), 켜기 (`model_on`), its
  share 0-100 (`model_weight`), and for 고성능 and 일반 a model (`<grade>_model`: the one set, then
  `KNOWN_MODELS`) and, but for Gemini, an effort (`<grade>_effort`). Under it: its role now
  (`roles()`: "호출의 N%" of the shares of the providers that are on, "다른 곳이 실패할 때만" for share
  0, "번갈아" when every share is 0, "쓰지 않음" when off; Claude adds " · 앱 만들기 먼저" while
  `claude_tasks` is set), how to set it up (`HOW_TO`) while it is not ready (no Codex, no Claude key,
  no agy; Gemini's text says Google may suspend the account), and the last success, failure and
  rest from `llm-state.json`. 고르게 (`[data-models-even]`) gives the providers that are on equal
  shares. A change of any field posts that row (`POST /api/settings/models`), toasts "바꿨어요." and
  refreshes; a refusal shows its message in the card and does not refresh. How the router uses all
  this: chapter 11 section 7.
- **모델 사용량** (`#usage`, the admin only; for anyone else `model_usage` is null and the card draws nothing):
  `views.model_usage_view()` over `life.core.llm.usage.summary()`: a row per provider (GPT and
  Claude always, Gemini once it was used) with its role (`roles()`, as above: "GPT · 호출의 100%"),
  the calls and tokens of 오늘, 최근 7일 and 이번 달 (Claude adds the cost), who pays (`PAID_BY`: the
  ChatGPT subscription's limit, shared with TradingAgents; the Claude API credits; the Antigravity
  plan's limit) and the models used. Each row has `data-key="usage-<provider>"`.
- **life 정보**: a link to the UI 모음.

## 4. API

| Address | Body | Answer |
|---|---|---|
| `GET /settings` | | the page |
| `POST /api/prefs/theme` | `{value: 'system'\|'light'\|'dark'}` | `{ok, value}`; 400 "화면 테마는 시스템, 밝게, 어둡게 중에서 골라 주세요." for anything else |
| `POST /api/settings/models` | `{provider, on?, weight?, high_model?, high_effort?, normal_model?, normal_effort?}`, or `{even: true}` | `models.set` or `models.even`; the admin only |

## 5. Actions (`actions.py`)

| Key | Arguments | Confirm | What |
|---|---|---|---|
| `prefs.theme` | `value` (choices: system, light, dark) | card | 화면 테마 |
| `models.set` | `provider` (codex, claude, gemini), `on`, `weight` (0-100), `high_model`, `high_effort`, `normal_model`, `normal_effort` | card, the admin | one provider's row of AI 모델: `{ok, provider, on, weight, models}`. A model name must look like one (letters, digits, `._:/-`); an effort must be the provider's (Gemini has none); turning off the last one on is refused with `LAST_ONE` "적어도 하나는 켜 둬야 해요." |
| `models.even` | | card, the admin | equal shares (`100 // n`) for the providers that are on: `{ok, weights}` |

The route calls it and answers with its result. It checks the value first only to refuse in its own
words; the action's argument has the same three choices and refuses in the general ones.

The other cards' actions come with their domains: `prefs.nudge` (43), the family's (45). Turning
pushes on needs the member's own device and stays with the shell.

## 6. Tests

- `test_settings_page.py`: the cards in order, a card drawn at its place and left out when its
  context answers `None`, what AI 모델 and 모델 사용량 say (the roles by shares), that only the
  admin gets them.
- `test_settings_actions.py`: `prefs.theme`, `models.set` and `models.even` through their addresses
  and through `actions.run(..., source="chat")`; the refusals (an effort Gemini lacks, a bad model
  name, the last one off, someone not the admin).
- The shell's `tests/web/test_pages.py` checks that the page is drawn by React with no page script.
  The rules every page and part keeps are in `tests/web/test_page_scripts.py`.

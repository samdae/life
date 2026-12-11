# Implementation: the index

One chapter per domain, one file per chapter. To change something, read
[00 Ground rules](impl/00-ground-rules.md) and then only the chapter of the folder you work in.
What life is: [PRODUCT.md](PRODUCT.md). Why it is this way: [DESIGN.md](DESIGN.md).
Moving it to a Linux home server: [HOMESERVER.md](HOMESERVER.md) (Korean runbook; files: chapter 10 section 13).

| Chapter | What | Code |
|---|---|---|
| [00](impl/00-ground-rules.md) | Ground rules | everything |
| [10](impl/10-core.md) | Core: config, databases, family, profile data, login, push | `life/core/` (config, db, family, profile, auth, push, evidence, http, doctext, context, registry, actions, report, events, backup) |
| [11](impl/11-core-llm.md) | Core: model calls | `life/core/llm/` |
| [12](impl/12-core-web.md) | Core: the web shell | `life/core/web/`, `life/boot.py`, `life/cli_web.py` |
| [20](impl/20-tools-ui.md) | Tools: the UI kit | `life/tools/ui/` |
| [21](impl/21-tools-toolkit.md) | Tools: the server-code toolkit | `life/tools/toolkit/`, `life/toolkit.py` |
| [22](impl/22-tools-appkit.md) | Tools: the app kit | `life/tools/appkit/` |
| [30](impl/30-apps-benefits.md) | App: 정부 혜택 | `life/apps/benefits/` (app, views, routes, repo, templates, static, report, actions) |
| [31](impl/31-apps-benefits-collect.md) | App: 정부 혜택, collecting | `life/apps/benefits/collect/` |
| [32](impl/32-apps-benefits-pipeline.md) | App: 정부 혜택, the pipeline | `life/apps/benefits/pipeline/` |
| [35](impl/35-apps-stocks.md) | App: 주식칼럼 | `life/apps/stocks/` |
| [40](impl/40-assistant-briefing.md) | Assistant: the briefing | `life/assistant/briefing/` |
| [41](impl/41-assistant-chat.md) | Assistant: the chat | `life/assistant/chat/` |
| [42](impl/42-assistant-builder.md) | Assistant: the app builder (Claude Code in a container, the classic builder, self-heal) | `life/assistant/builder/`, `docker/dev*` |
| [43](impl/43-assistant-suggest.md) | Assistant: suggestions | `life/assistant/suggest/` |
| [44](impl/44-assistant-profile.md) | Assistant: the profile page | `life/assistant/profile/` |
| [45](impl/45-assistant-family.md) | Assistant: the family | `life/assistant/family/` |
| [46](impl/46-assistant-settings.md) | Assistant: 설정 | `life/assistant/settings/` |
| [47](impl/47-assistant-browse.md) | Assistant: 브라우저 일 (computer use) | `life/assistant/browse/` |

The numbers follow the layers, bottom first: 1x core, 2x tools, 3x apps, 4x the assistant.

- A chapter says what its domain does, its public names (what other domains may call), its tables,
  pages, API, prompts and tests. Keep it in step with the code in the same change.
- The single file this replaced (old module names, to 2026-12-10) is in the history:
  `git show 8a4e646:docs/IMPLEMENTATION.md`.
- [REFACTOR.md](REFACTOR.md): the plan of the 2026-12-10 refactor and how far it is.
  [APP_CONTAINER.md](APP_CONTAINER.md): the design of apps with server code (moving into chapters 21, 22, 42).
  [BUILD_PROMPT.md](BUILD_PROMPT.md): brought up to date only when asked.

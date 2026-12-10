"""설정: what the sections this domain owns show. No HTTP here.

docs/impl/46-assistant-settings.md
"""

from __future__ import annotations

from life.core import config
from life.core.llm import provider, usage

TASK_LABELS = {"build": "앱 만들기", "build_screen": "앱 만들기", "chat": "채팅", "judge": "판정"}


def model_usage_view() -> list[dict]:
    """설정 > 모델 사용량 (the admin): Codex and Claude, what each runs and how much it used."""
    cfg = config.settings()
    tasks = provider.claude_tasks() if cfg.llm_provider == "codex" else frozenset()
    claude_role = ("전부" if cfg.llm_provider == "claude" else
                   ", ".join(dict.fromkeys(TASK_LABELS.get(t, t) for t in sorted(tasks))) or "쓰지 않음")
    codex_role = "쓰지 않음" if cfg.llm_provider != "codex" else ("그 밖의 전부" if tasks else "전부")
    roles = {"codex": ("Codex", codex_role, "ChatGPT 구독 한도(주간, TradingAgents와 같이 씀)"),
             "claude": ("Claude", claude_role, "Claude API 크레딧(월 $200)")}
    return [{**row, "label": roles[row["key"]][0], "role": roles[row["key"]][1], "paid_by": roles[row["key"]][2]}
            for row in usage.summary()]

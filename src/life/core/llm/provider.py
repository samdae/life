"""LLM provider interface and shared helpers. See docs/IMPLEMENTATION.md section 6.1."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, Protocol

from life.core import config as life_config
from life.core.config import settings
from life.core.llm import usage

_LLM_DIR = Path(__file__).resolve().parent


# Callers: LLMOutputError is a problem of that one input (skip it and go on). LLMQuotaError and
# any other LLMError mean nothing else will work either: stop LLM work for this run and leave
# the remaining inputs pending.
class LLMError(Exception):
    """The run itself failed (login, network, no executable, timeout)."""


class LLMQuotaError(LLMError):
    """Plan or rate limit reached."""


class LLMOutputError(LLMError):
    """The model ran but gave no usable output, twice."""


class LLMCancelled(LLMError):
    """The member stopped the work this call belonged to (life.core.llm.cancel)."""


class BudgetExhausted(Exception):
    pass


AUTO = -1  # Budget.max_tokens: what is left of today's cap (settings.max_llm_tokens_per_day)


@dataclass
class Budget:
    """Calls and tokens one run may still use.

    Tokens are read from the usage log (life.core.llm.usage), so a budget sees every model run made
    while it is alive, also those of a sub-budget. `max_tokens=None` means no token limit.
    A run that goes on past midnight keeps counting from the day it started.
    """

    max_calls: int
    used: int = 0
    max_tokens: int | None = AUTO
    _start: int = field(default=0, init=False, repr=False)
    _day: date | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._day = life_config.today_local()
        self._start = usage.tokens_since(self._day)
        if self.max_tokens == AUTO:
            cap = settings().max_llm_tokens_per_day
            self.max_tokens = max(0, cap - self._start) if cap > 0 else None

    @property
    def tokens_used(self) -> int:
        return max(0, usage.tokens_since(self._day) - self._start)

    @property
    def tokens_left(self) -> int | None:
        return None if self.max_tokens is None else max(0, self.max_tokens - self.tokens_used)

    def spend(self, n: int = 1) -> None:
        if self.used + n > self.max_calls:
            raise BudgetExhausted(f"LLM call budget exhausted ({self.used}/{self.max_calls})")
        if self.max_tokens is not None and self.tokens_used >= self.max_tokens:
            raise BudgetExhausted(f"LLM token budget exhausted ({self.tokens_used}/{self.max_tokens})")
        self.used += n

    @property
    def remaining(self) -> int:
        return max(0, self.max_calls - self.used)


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
    def run(
        self,
        task: str,
        prompt: str,
        *,
        schema: dict,
        tier: Tier = "mid",
        files: dict[str, str] | None = None,
        timeout: int = 900,
        images: list[Path] | None = None,  # pictures sent with the prompt (chat attachments)
    ) -> LLMResult: ...


def claude_tasks() -> frozenset[str]:
    return frozenset(t for t in re.split(r"[,\s]+", settings().claude_tasks) if t)


class RoutedProvider:
    """Tasks named in settings.claude_tasks run on the Claude API, every other task on the main
    provider (2026-12-09: the app builder on Opus, the rest on the Codex subscription)."""

    def __init__(self, main: LLMProvider, tasks: frozenset[str], claude: LLMProvider | None = None):
        self.main, self.tasks, self._claude = main, tasks, claude

    def provider_for(self, task: str) -> LLMProvider:
        if task not in self.tasks:
            return self.main
        if self._claude is None:
            from life.core.llm.claude_api import ClaudeApiProvider

            self._claude = ClaudeApiProvider()
        return self._claude

    def run(self, task: str, prompt: str, **kwargs) -> LLMResult:
        return self.provider_for(task).run(task, prompt, **kwargs)


def get_provider() -> LLMProvider:
    main = _named_provider(settings().llm_provider)
    tasks = claude_tasks()
    if tasks and settings().llm_provider not in ("claude", "fake"):
        return RoutedProvider(main, tasks)
    return main


def _named_provider(name: str) -> LLMProvider:
    if name == "codex":
        from life.core.llm.codex_cli import CodexCliProvider

        return CodexCliProvider()
    if name == "claude":
        from life.core.llm.claude_api import ClaudeApiProvider

        return ClaudeApiProvider()
    if name == "fake":
        from life.core.llm.fake import FakeProvider

        return FakeProvider()
    raise LLMError(f"알 수 없는 LLM 제공자입니다: {name!r} (codex, claude 또는 fake)")


_LIFE_DIR = _LLM_DIR.parents[1]  # src/life
_prompt_index: dict[str, Path] | None = None


def prompt_files() -> dict[str, Path]:
    """Every prompt (.md) and schema (.json) by file name. Each domain keeps its own in its prompts/
    folder; a name used twice is an error, as they are found by name."""
    global _prompt_index
    if _prompt_index is None:
        index: dict[str, Path] = {}
        for path in sorted(_LIFE_DIR.rglob("prompts/*")):
            if path.suffix not in (".md", ".json") or not path.is_file():
                continue
            if path.name in index:
                raise LLMError(f"프롬프트 이름이 겹칩니다: {index[path.name]} 와 {path}")
            index[path.name] = path
        _prompt_index = index
    return _prompt_index


def _prompt_file(name: str, suffix: str) -> Path:
    try:
        return prompt_files()[f"{name}{suffix}"]
    except KeyError:
        raise FileNotFoundError(f"no prompt file named {name}{suffix} in any prompts/ folder") from None


def load_schema(name: str) -> dict:
    return json.loads(_prompt_file(name, ".json").read_text(encoding="utf-8"))


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def render_prompt(name: str, **values: str) -> str:
    for key, value in values.items():
        if not isinstance(value, str):
            raise ValueError(f"prompt value {key!r} must be a str, got {type(value).__name__}")
    template = _prompt_file(name, ".md").read_text(encoding="utf-8")

    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise KeyError(key)
        return values[key]

    return _PLACEHOLDER.sub(sub, template)


def inline_files(prompt: str, files: dict[str, str] | None) -> str:
    if not files:
        return prompt
    parts = [prompt]
    for name, text in files.items():
        parts.append(f"\n\n=== 파일 시작: {name} ===\n{text}\n=== 파일 끝: {name} ===")
    return "".join(parts)

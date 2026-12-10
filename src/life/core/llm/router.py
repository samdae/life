"""The provider every caller gets: it picks GPT, Claude or Gemini for each call by the shares the
admin set, and when a call fails it tries the next one. See docs/impl/11-core-llm.md section 7."""

from __future__ import annotations

import logging
from pathlib import Path

from life.core.llm import cancel, models
from life.core.llm.provider import LLMCancelled, LLMError, LLMOutputError, LLMProvider, LLMQuotaError, LLMResult

log = logging.getLogger("life.llm.router")

NONE_ON = "켜 둔 AI 모델이 없어요. 설정 > AI 모델에서 하나 이상 켜 주세요."
NO_IMAGES = {"gemini"}  # Antigravity CLI takes text only


def make(key: str) -> LLMProvider:
    if key == "codex":
        from life.core.llm.codex_cli import CodexCliProvider

        return CodexCliProvider()
    if key == "claude":
        from life.core.llm.claude_api import ClaudeApiProvider

        return ClaudeApiProvider()
    if key == "gemini":
        from life.core.llm.agy_cli import AntigravityCliProvider

        return AntigravityCliProvider()
    raise LLMError(f"알 수 없는 LLM 제공자입니다: {key!r}")


class RouterProvider:
    """Every call: the provider whose turn it is first, then the others (by share) when it fails."""

    def __init__(self, providers: dict[str, LLMProvider] | None = None):
        self._made: dict[str, LLMProvider] = dict(providers or {})

    def provider(self, key: str) -> LLMProvider:
        if key not in self._made:
            self._made[key] = make(key)
        return self._made[key]

    def order(self, task: str, tier: str, *, images: bool = False) -> list[str]:
        """The providers to try, in order. Off ones never; resting ones last; ones that cannot take
        the call's pictures never. The first is a task's own (claude_tasks) or whose turn it is."""
        setups = models.load()
        state = models.read_state()
        usable = [k for k in models.PROVIDERS if setups[k].on and not (images and k in NO_IMAGES)]
        if not usable:
            raise LLMError(NONE_ON)
        awake = [k for k in usable if not models.resting(k, state)]
        tired = [k for k in usable if k not in awake]
        pool = awake or tired
        first: str | None = None
        if "claude" in pool and task in models.claude_tasks():
            first = "claude"
        else:
            weights = {k: setups[k].weight for k in pool if setups[k].weight > 0}
            if not weights:  # every share is 0: take turns evenly
                weights = {k: 1 for k in pool}
            first = models.next_turn(tier, weights) if len(weights) > 1 else next(iter(weights))
        rest = sorted((k for k in pool if k != first), key=lambda k: (-setups[k].weight, models.PROVIDERS.index(k)))
        return [first, *rest, *(k for k in tired if k not in pool)]

    def run(self, task: str, prompt: str, *, schema: dict, tier: str = "normal",
            files: dict[str, str] | None = None, timeout: int = 900,
            images: list[Path] | None = None) -> LLMResult:
        tier = models.normalize_tier(tier)
        failures: list[tuple[str, LLMError]] = []
        for key in self.order(task, tier, images=bool(images)):
            cancel.check()
            kwargs = {"schema": schema, "tier": tier, "files": files, "timeout": timeout}
            if images:
                kwargs["images"] = images
            try:
                result = self.provider(key).run(task, prompt, **kwargs)
            except LLMCancelled:
                raise
            except LLMError as exc:
                rest = (None if isinstance(exc, LLMOutputError) else
                        models.REST_QUOTA if isinstance(exc, LLMQuotaError) else models.REST_ERROR)
                models.note_result(key, ok=False, error=str(exc), rest=rest)
                failures.append((key, exc))
                log.warning("%s on %s failed (%s); trying the next provider", task, key, type(exc).__name__)
                continue
            models.note_result(key, ok=True)
            if failures:
                log.info("%s answered by %s after %s failed", task, key, ", ".join(k for k, _ in failures))
            return result
        raise _combined(failures)


def _combined(failures: list[tuple[str, LLMError]]) -> LLMError:
    """Every provider failed. Callers read the kind: output only → skip this input; quota only →
    the limits; anything else → stop the run."""
    said = " / ".join(f"{models.LABELS[k]}: {e}" for k, e in failures)[:900]
    kinds = {type(e) for _, e in failures}
    if kinds == {LLMOutputError}:
        return LLMOutputError(said)
    if kinds == {LLMQuotaError}:
        return LLMQuotaError(said)
    return LLMError(said)

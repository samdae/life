from __future__ import annotations

import pytest

from life.core.llm import provider
from life.core.llm.codex_cli import CodexCliProvider
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import (
    Budget,
    BudgetExhausted,
    LLMError,
    LLMOutputError,
    LLMQuotaError,
    get_provider,
    inline_files,
    load_schema,
    render_prompt,
)


def test_exception_hierarchy():
    assert issubclass(LLMQuotaError, LLMError)
    assert issubclass(LLMOutputError, LLMError)
    assert not issubclass(BudgetExhausted, LLMError)


def test_budget_spend_and_remaining():
    b = Budget(3)
    assert b.remaining == 3
    b.spend()
    b.spend(2)
    assert (b.used, b.remaining) == (3, 0)


def test_budget_exhausted_does_not_change_used():
    b = Budget(3, used=2)
    with pytest.raises(BudgetExhausted):
        b.spend(2)
    assert b.used == 2
    b.spend()
    with pytest.raises(BudgetExhausted):
        b.spend()
    assert b.used == 3


def _log_tokens(n: int) -> None:
    from life.core.llm import usage

    usage.record(task="t", tier="fast", model="m", seconds=1, usage={"input": n, "output": 0}, ok=True)


def test_budget_stops_when_its_tokens_are_used(monkeypatch):
    monkeypatch.setenv("LIFE_MAX_LLM_TOKENS_PER_DAY", "0")
    b = Budget(10, max_tokens=100)
    b.spend()
    _log_tokens(60)
    b.spend()
    _log_tokens(40)
    assert (b.tokens_used, b.tokens_left) == (100, 0)
    with pytest.raises(BudgetExhausted):
        b.spend()
    assert b.used == 2


def test_budget_takes_what_is_left_of_the_daily_cap(monkeypatch):
    monkeypatch.setenv("LIFE_MAX_LLM_TOKENS_PER_DAY", "1000")
    _log_tokens(700)  # spent earlier today
    b = Budget(10)
    assert b.max_tokens == 300
    _log_tokens(300)
    with pytest.raises(BudgetExhausted):
        b.spend()


def test_budget_keeps_counting_past_midnight(monkeypatch):
    from datetime import date

    from life.core import config

    monkeypatch.setenv("LIFE_MAX_LLM_TOKENS_PER_DAY", "1000")
    monkeypatch.setattr(config, "today_local", lambda: date(2026, 12, 7))
    _log_tokens(700)  # spent earlier that day
    b = Budget(10)
    assert b.max_tokens == 300
    _log_tokens(200)
    monkeypatch.setattr(config, "today_local", lambda: date(2026, 12, 8))  # the run goes on past midnight
    _log_tokens(150)
    assert b.tokens_used == 350
    with pytest.raises(BudgetExhausted):
        b.spend()
    # a run started after midnight counts the new day only
    assert Budget(10).max_tokens == 1000 - 150


def test_budget_without_daily_cap_has_no_token_limit(monkeypatch):
    monkeypatch.setenv("LIFE_MAX_LLM_TOKENS_PER_DAY", "0")
    _log_tokens(10**9)
    b = Budget(1)
    assert b.max_tokens is None and b.tokens_left is None
    b.spend()


def test_get_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("LIFE_HOME", str(tmp_path))
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "codex")
    assert isinstance(get_provider(), CodexCliProvider)
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "fake")
    p = get_provider()
    assert isinstance(p, FakeProvider)
    with pytest.raises(LLMError):
        p.run("anything", "x", schema={"type": "object"})
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "nope")
    with pytest.raises(LLMError):
        get_provider()


@pytest.mark.parametrize("name", ["ask", "extract", "judge", "point", "resolve"])
def test_load_schema(name):
    schema = load_schema(name)
    assert schema["type"] == "object"
    assert "properties" in schema


def test_load_schema_missing():
    with pytest.raises(FileNotFoundError):
        load_schema("does-not-exist")


def test_render_prompt_substitutes_all_placeholders():
    text = render_prompt("resolve", pairs_json='[{"new_index": 0}]')
    assert '[{"new_index": 0}]' in text
    assert "{{pairs_json}}" not in text
    assert "같은 제도" in text  # the file is read as UTF-8


def test_render_prompt_does_not_substitute_inside_values():
    text = render_prompt("resolve", pairs_json="{{pairs_json}} {{other}}")
    assert "{{pairs_json}} {{other}}" in text


def test_render_prompt_missing_value_raises_keyerror():
    with pytest.raises(KeyError):
        render_prompt("resolve")


def test_render_prompt_non_str_value_raises_valueerror():
    with pytest.raises(ValueError):
        render_prompt("resolve", pairs_json=[1, 2])  # type: ignore[arg-type]


def test_render_prompt_extra_values_are_ignored():
    assert "x" in render_prompt("resolve", pairs_json="x", unused="y")


def test_every_prompt_renders_with_its_placeholders():
    import re
    from pathlib import Path

    prompts = [path for name, path in provider.prompt_files().items() if name.endswith(".md")]
    assert len(prompts) >= 16
    for path in prompts:
        keys = set(re.findall(r"\{\{(\w+)\}\}", path.read_text(encoding="utf-8")))
        out = render_prompt(path.stem, **{k: f"<{k}>" for k in keys})
        assert "{{" not in out


def test_inline_files_empty_returns_prompt_unchanged():
    assert inline_files("hello", None) == "hello"
    assert inline_files("hello", {}) == "hello"


def test_inline_files_block_format_and_order():
    out = inline_files("P", {"sources/1.txt": "하나", "items.json": "{}"})
    assert out == (
        "P"
        "\n\n=== 파일 시작: sources/1.txt ===\n하나\n=== 파일 끝: sources/1.txt ==="
        "\n\n=== 파일 시작: items.json ===\n{}\n=== 파일 끝: items.json ==="
    )

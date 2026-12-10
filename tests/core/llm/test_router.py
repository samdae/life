"""The router: three providers, two grades, shares of calls and failover (fake providers, no model)."""

from __future__ import annotations

import threading
from collections import Counter

import pytest

from life.core.llm import cancel, models
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMCancelled, LLMError, LLMOutputError, LLMQuotaError
from life.core.llm.router import NONE_ON, RouterProvider

SCHEMA = {"type": "object"}


@pytest.fixture
def home(life_home, monkeypatch):
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "codex")
    return life_home


def fakes(**over):
    out = {k: FakeProvider({"t": {"who": k}}) for k in models.PROVIDERS}
    for k, v in over.items():
        out[k] = FakeProvider({"t": v})
    return out


def set_up(**shares):
    setups = models.load()
    for k in models.PROVIDERS:
        setups[k].on = k in shares
        setups[k].weight = shares.get(k, 0)
    models.save(setups)


def test_without_models_json_life_toml_decides(home, monkeypatch):
    setups = models.load()
    assert [(k, s.on, s.weight) for k, s in setups.items()] == [
        ("codex", True, 100), ("claude", False, 0), ("gemini", False, 0)]
    assert setups["codex"].model("high") == ("gpt-6.2-astra", "medium")
    assert setups["claude"].model("smart") == ("claude-opus-5-5", "high")  # an old grade name
    assert setups["gemini"].model("normal") == ("gemini-4-hydrogen-medium", "")
    monkeypatch.setenv("LIFE_CLAUDE_TASKS", "build")  # the app builder on Opus, as before
    assert models.load()["claude"].on and models.load()["claude"].weight == 0
    assert RouterProvider(fakes()).order("build", "high") == ["claude", "codex"]
    assert RouterProvider(fakes()).order("chat", "normal") == ["codex", "claude"]


def test_shares_hold_over_calls(home):
    set_up(codex=50, claude=20, gemini=30)
    router = RouterProvider(fakes())
    firsts = Counter(router.run("t", "p", schema=SCHEMA, tier="normal").data["who"] for _ in range(10))
    assert firsts == {"codex": 5, "gemini": 3, "claude": 2}
    # the grades keep their own turns, and the order after the first is by share
    assert router.order("t", "high") == ["codex", "gemini", "claude"]


def test_equal_shares_take_turns_and_share_zero_only_helps(home):
    set_up(codex=1, claude=1, gemini=0)
    router = RouterProvider(fakes())
    assert [router.order("t", "normal")[0] for _ in range(4)] == ["codex", "claude", "codex", "claude"]
    assert router.order("t", "normal")[-1] == "gemini"
    set_up(codex=0, gemini=0)  # every share 0: turns, evenly
    assert {router.order("t", "normal")[0] for _ in range(4)} == {"codex", "gemini"}


def test_a_failed_call_goes_to_the_next_provider_and_the_failed_one_rests(home):
    set_up(codex=100, claude=50)
    router = RouterProvider(fakes(codex=LLMError("로그인이 필요해요")))
    result = router.run("t", "p", schema=SCHEMA)
    assert result.data == {"who": "claude"}
    state = models.read_state()["providers"]
    assert state["codex"]["last_error"] == "로그인이 필요해요" and "rest_until" in state["codex"]
    assert "last_ok" in state["claude"] and models.resting("codex")
    assert router.order("t", "normal") == ["claude", "codex"]  # the resting one comes last


def test_rests_by_kind_and_the_error_when_all_fail(home):
    set_up(codex=100, claude=50)
    router = RouterProvider(fakes(codex=LLMOutputError("이상한 답"), claude=LLMOutputError("또 이상한 답")))
    with pytest.raises(LLMOutputError) as caught:
        router.run("t", "p", schema=SCHEMA)
    assert "GPT: 이상한 답" in str(caught.value) and "Claude: 또 이상한 답" in str(caught.value)
    assert not models.resting("codex") and not models.resting("claude")  # a bad answer is about the input
    router = RouterProvider(fakes(codex=LLMQuotaError("한도"), claude=LLMQuotaError("한도")))
    with pytest.raises(LLMQuotaError):
        router.run("t", "p", schema=SCHEMA)
    assert models.resting("codex") and models.resting("claude")
    router = RouterProvider(fakes(codex=LLMQuotaError("한도"), claude=LLMError("네트워크")))
    with pytest.raises(LLMError) as caught:
        router.run("t", "p", schema=SCHEMA)
    assert type(caught.value) is LLMError


def test_a_stopped_call_is_not_tried_elsewhere(home):
    set_up(codex=100, claude=50)
    shared = fakes(codex=LLMCancelled("멈췄어요."))
    with pytest.raises(LLMCancelled):
        RouterProvider(shared).run("t", "p", schema=SCHEMA)
    assert shared["claude"].calls == []
    stop = threading.Event()
    stop.set()
    with cancel.watching(stop), pytest.raises(LLMCancelled):
        RouterProvider(fakes()).run("t", "p", schema=SCHEMA)


def test_pictures_never_go_to_gemini_and_none_on_is_said(home, tmp_path):
    set_up(gemini=100, claude=10)
    router = RouterProvider(fakes())
    assert router.order("t", "normal", images=True) == ["claude"]
    picture = tmp_path / "a.jpg"
    picture.write_bytes(b"\xff\xd8\xff")
    assert router.run("t", "p", schema=SCHEMA, images=[picture]).data == {"who": "claude"}
    set_up()
    with pytest.raises(LLMError, match=NONE_ON):
        router.order("t", "normal")


def test_models_json_keeps_what_was_chosen_and_drops_what_is_wrong(home):
    setups = models.load()
    setups["gemini"].on, setups["gemini"].weight = True, 30
    setups["gemini"].models["high"] = ("gemini-4-carbon-high", "")
    models.save(setups)
    again = models.load()
    assert again["gemini"].on and again["gemini"].weight == 30
    assert again["gemini"].model("high") == ("gemini-4-carbon-high", "")
    models.config_path().write_text('{"providers": {"codex": {"on": true, "weight": 500, '
                                    '"high": {"model": "bad model!", "effort": "huge"}}}}', encoding="utf-8")
    broken = models.load()
    assert broken["codex"].weight == 100 and broken["codex"].model("high") == models.DEFAULT_MODELS["codex"]["high"]
    assert not broken["claude"].on

"""Claude API provider, with a scripted client in place of the SDK's (no network)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from life.core.llm import claude_api, usage
from life.core.llm.claude_api import ClaudeApiProvider
from life.core.llm.provider import LLMError, LLMOutputError, LLMQuotaError, get_provider, load_schema

SCHEMA = {
    "type": "object",
    "properties": {"n": {"type": "integer", "minimum": 0}, "word": {"type": "string", "maxLength": 5}},
    "required": ["n", "word"],
    "additionalProperties": False,
}


def msg(text=None, *, stop="end_turn", model="claude-opus-5-5", blocks=None, tokens=(1000, 200, 0, 0)):
    if blocks is None:
        blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
    fresh, out, read, write = tokens
    return SimpleNamespace(
        content=blocks, stop_reason=stop, model=model, stop_details=None,
        usage=SimpleNamespace(input_tokens=fresh, output_tokens=out, cache_read_input_tokens=read,
                              cache_creation_input_tokens=write))


class _Stream:
    def __init__(self, reply):
        self.reply = reply

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


class _Messages:
    def __init__(self, client, beta):
        self.client, self.beta = client, beta

    def stream(self, **params):
        self.client.calls.append({"beta": self.beta, **params})
        return _Stream(self.client.replies.pop(0))


class FakeClient:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.messages = _Messages(self, False)
        self.beta = SimpleNamespace(messages=_Messages(self, True))


def api_error(cls, status, message):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls(message, response=httpx2.Response(status, request=request), body=None)


@pytest.fixture
def home(life_home, monkeypatch):
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "claude")
    monkeypatch.setattr(claude_api, "_PLAIN_SCHEMAS", set())
    return life_home


GRAMMAR_ERROR = ("The compiled grammar is too large, which would cause performance issues. Simplify your "
                 "tool schemas or reduce the number of strict tools.")


def test_a_schema_too_large_for_structured_outputs_goes_in_the_prompt(home):
    """The app builder's design schema is more than the API compiles (400 on 2026-12-10)."""
    client = FakeClient(api_error(anthropic.BadRequestError, 400, GRAMMAR_ERROR),
                        msg('설계예요.\n```json\n{"n": 1, "word": "a"}\n```'),
                        msg('{"n": 2, "word": "b"}'))
    provider = ClaudeApiProvider(client=client)
    first = provider.run("build", "설계해 줘", schema=SCHEMA, tier="smart")
    assert first.data == {"n": 1, "word": "a"}
    refused, plain = client.calls[0], client.calls[1]
    assert "format" in refused["output_config"]
    assert "format" not in plain["output_config"] and plain["output_config"]["effort"]
    asked = plain["messages"][0]["content"]
    assert asked.startswith("설계해 줘") and '"maxLength": 5' in asked and "JSON 객체 하나만" in asked
    # remembered: the next call with that schema goes without structured outputs at once
    assert provider.run("build", "또", schema=SCHEMA, tier="smart").data == {"n": 2, "word": "b"}
    assert len(client.calls) == 3 and "format" not in client.calls[2]["output_config"]
    assert [r["ok"] for r in usage.entries()] == [True, True]


def test_without_structured_outputs_the_answer_is_still_checked_and_tried_once_more(home):
    client = FakeClient(api_error(anthropic.BadRequestError, 400, "Schema is too complex for compilation."),
                        msg('{"n": -1, "word": "a"}'), msg("답이 없어요"))
    with pytest.raises(LLMOutputError):
        ClaudeApiProvider(client=client).run("build", "p", schema=SCHEMA, tier="smart")
    assert len(client.calls) == 3


def test_other_bad_requests_are_not_asked_again(home):
    client = FakeClient(api_error(anthropic.BadRequestError, 400, "model: not a valid model"))
    with pytest.raises(LLMError):
        ClaudeApiProvider(client=client).run("build", "p", schema=SCHEMA, tier="smart")
    assert len(client.calls) == 1 and not claude_api._PLAIN_SCHEMAS


def test_tiers_pick_the_claude_models_and_ask_for_the_schema(home):
    client = FakeClient(msg('{"n": 1, "word": "a"}'),
                        msg('{"n": 2, "word": "b"}', model="claude-haiku-5-5"))
    p = ClaudeApiProvider(client)
    result = p.run("judge", "판정해 주세요", schema=SCHEMA, tier="smart", files={"sources/1.txt": "원문"})
    assert result.data == {"n": 1, "word": "a"} and result.model == "claude-opus-5-5"
    smart = client.calls[0]
    assert smart["beta"] and smart["model"] == "claude-opus-5-5"
    assert smart["betas"] == [claude_api.FALLBACK_BETA] and smart["fallbacks"] == "default"
    assert smart["output_config"]["effort"] == "high"
    assert smart["output_config"]["format"] == {"type": "json_schema", "schema": claude_api.api_schema(SCHEMA)}
    content = smart["messages"][0]["content"]
    assert content.startswith("판정해 주세요") and "=== 파일 시작: sources/1.txt ===\n원문" in content

    p.run("triage", "골라 주세요", schema=SCHEMA, tier="fast")
    fast = client.calls[1]
    assert not fast["beta"] and "fallbacks" not in fast
    assert fast["model"] == "claude-haiku-5-5" and fast["output_config"]["effort"] == "low"


def test_models_and_effort_follow_the_settings(home, monkeypatch):
    monkeypatch.setenv("LIFE_CLAUDE_MODEL_MID", "claude-opus-5-5")
    monkeypatch.setenv("LIFE_CLAUDE_EFFORT_MID", "medium")
    client = FakeClient(msg('{"n": 1, "word": "a"}'))
    ClaudeApiProvider(client).run("extract", "x", schema=SCHEMA, tier="mid")
    assert client.calls[0]["model"] == "claude-opus-5-5" and client.calls[0]["output_config"]["effort"] == "medium"


def test_keywords_structured_outputs_reject_are_left_out_of_the_request():
    sent = claude_api.api_schema(SCHEMA)
    assert sent["properties"] == {"n": {"type": "integer"}, "word": {"type": "string"}}
    assert SCHEMA["properties"]["n"]["minimum"] == 0  # the original is untouched
    for name in ("ask", "extract", "judge", "point", "resolve", "triage"):
        claude_api.api_schema(load_schema(name))


def test_a_bad_answer_is_tried_once_more(home):
    client = FakeClient(msg("not json"), msg('{"n": 3, "word": "c"}'))
    assert ClaudeApiProvider(client).run("t", "x", schema=SCHEMA).data["n"] == 3
    assert len(client.calls) == 2


def test_the_full_schema_is_checked_after_the_answer(home):
    # minimum and maxLength are not sent to the API but still hold
    client = FakeClient(msg('{"n": -1, "word": "a"}'), msg('{"n": 1, "word": "toolong"}'))
    with pytest.raises(LLMOutputError, match="스키마"):
        ClaudeApiProvider(client).run("t", "x", schema=SCHEMA)
    assert len(client.calls) == 2


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_and_cut_answers_are_not_retried(home, stop):
    client = FakeClient(msg('{"n": 1', stop=stop))
    with pytest.raises(LLMOutputError):
        ClaudeApiProvider(client).run("t", "x", schema=SCHEMA)
    assert len(client.calls) == 1


def test_the_answer_after_a_fallback_switch_counts(home):
    blocks = [SimpleNamespace(type="text", text='{"n": 1, "wo'),
              SimpleNamespace(type="fallback"),
              SimpleNamespace(type="text", text='{"n": 9, "word": "z"}')]
    client = FakeClient(msg(blocks=blocks, model="claude-opus-5"))
    result = ClaudeApiProvider(client).run("t", "x", schema=SCHEMA, tier="smart")
    assert result.data == {"n": 9, "word": "z"} and result.model == "claude-opus-5"


@pytest.mark.parametrize("error, expected", [
    (api_error(anthropic.RateLimitError, 429, "rate limited"), LLMQuotaError),
    (api_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API"),
     LLMQuotaError),
    (api_error(anthropic.BadRequestError, 400, "model: not a valid model"), LLMError),
    (api_error(anthropic.AuthenticationError, 401, "invalid x-api-key"), LLMError),
    (api_error(anthropic.InternalServerError, 500, "oops"), LLMError),
    (TypeError("Could not resolve authentication method. Expected one of api_key"), LLMError),
])
def test_api_errors_become_llm_errors(home, error, expected):
    with pytest.raises(expected) as caught:
        ClaudeApiProvider(FakeClient(error)).run("t", "x", schema=SCHEMA)
    if expected is LLMError:
        assert not isinstance(caught.value, (LLMQuotaError, LLMOutputError))


def test_every_attempt_is_logged_with_its_cost(home):
    client = FakeClient(msg("nope", tokens=(500, 50, 0, 0)), msg('{"n": 1, "word": "a"}', tokens=(1000, 200, 3000, 0)))
    ClaudeApiProvider(client).run("judge", "x", schema=SCHEMA, tier="smart")
    rows = usage.entries()
    assert [r["ok"] for r in rows] == [False, True]
    assert rows[1]["model"] == "claude-opus-5-5" and rows[1]["input"] == 4000 and rows[1]["cached"] == 3000
    # 1,000 fresh x $4 + 3,000 cached x $0.20 + 200 out x $20, per million
    assert rows[1]["usd"] == pytest.approx((1000 * 4 + 3000 * 0.2 + 200 * 20) / 1e6)
    today = usage.by_day(1)[0]
    assert today["calls"] == 2 and today["usd"] == pytest.approx(rows[0]["usd"] + rows[1]["usd"])


def test_key_comes_from_the_settings_or_the_secrets_file(home, monkeypatch):
    from life.core import config

    assert claude_api.api_key() is None
    (config.secrets_dir() / claude_api.KEY_FILE).write_text('"sk-ant-test"\n', encoding="utf-8")
    assert claude_api.api_key() == "sk-ant-test"
    monkeypatch.setenv("LIFE_CLAUDE_API_KEY", "sk-ant-other")
    assert claude_api.api_key() == "sk-ant-other"


def test_claude_tasks_run_on_claude_and_the_rest_on_the_main_provider(life_home, monkeypatch):
    from life.core.llm.codex_cli import CodexCliProvider
    from life.core.llm.provider import RoutedProvider

    monkeypatch.setenv("LIFE_LLM_PROVIDER", "codex")
    assert isinstance(get_provider(), CodexCliProvider)  # nothing named: no routing
    monkeypatch.setenv("LIFE_CLAUDE_TASKS", "build, build_screen")
    routed = get_provider()
    assert isinstance(routed, RoutedProvider) and isinstance(routed.main, CodexCliProvider)
    assert isinstance(routed.provider_for("build"), ClaudeApiProvider)
    assert isinstance(routed.provider_for("build_screen"), ClaudeApiProvider)
    assert routed.provider_for("chat") is routed.main and routed.provider_for("judge") is routed.main
    client = FakeClient(msg('{"n": 1, "word": "a"}'))
    routed = RoutedProvider(routed.main, routed.tasks, ClaudeApiProvider(client))
    assert routed.run("build", "앱", schema=SCHEMA, tier="smart").model == "claude-opus-5-5"
    monkeypatch.setenv("LIFE_LLM_PROVIDER", "claude")
    assert isinstance(get_provider(), ClaudeApiProvider)


def test_get_provider_returns_the_claude_provider(home):
    assert isinstance(get_provider(), ClaudeApiProvider)


def test_prompt_is_kept_in_the_work_folder_and_never_in_the_log(home):
    client = FakeClient(msg('{"n": 1, "word": "a"}'))
    result = ClaudeApiProvider(client).run("t", "비밀 같은 원문", schema=SCHEMA)
    assert (result.workdir / "prompt.md").read_text(encoding="utf-8") == "비밀 같은 원문"
    assert "비밀" not in (result.workdir / "run.log").read_text(encoding="utf-8")
    assert "비밀" not in json.dumps(usage.entries(), ensure_ascii=False)


def test_pictures_go_first_as_base64_blocks_then_the_prompt(home, tmp_path):
    jpg, webp = tmp_path / "a.jpg", tmp_path / "b.webp"
    jpg.write_bytes(b"\xff\xd8\xff\xe0data")
    webp.write_bytes(b"RIFF\x00\x00\x00\x00WEBPdata")
    client = FakeClient(msg('{"n": 1, "word": "a"}'))
    ClaudeApiProvider(client).run("chat", "이 사진 봐줘", schema=SCHEMA, tier="mid", images=[jpg, webp])
    content = client.calls[0]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["image", "image", "text"]
    assert content[0]["source"]["media_type"] == "image/jpeg" and content[1]["source"]["media_type"] == "image/webp"
    import base64
    assert base64.b64decode(content[0]["source"]["data"]) == b"\xff\xd8\xff\xe0data"
    assert content[2] == {"type": "text", "text": "이 사진 봐줘"}
    other = tmp_path / "c.bmp"
    other.write_bytes(b"BM....")
    with pytest.raises(LLMError, match="그림 형식"):
        ClaudeApiProvider(FakeClient()).run("chat", "x", schema=SCHEMA, images=[other])
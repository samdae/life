"""Gemini through the Antigravity CLI, with a stand-in for the agy process (no Gemini is run)."""

from __future__ import annotations

import json

import pytest

from life.core.llm import agy_cli, usage
from life.core.llm.agy_cli import AntigravityCliProvider
from life.core.llm.provider import LLMError, LLMOutputError, LLMQuotaError

SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}


def result_line(status="SUCCESS", response="", structured=None, error="", tokens=(900, 50)):
    payload = {"conversation_id": "c1", "status": status, "response": response, "duration_seconds": 3,
               "num_turns": 1, "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1],
                                          "thinking_tokens": 7, "cache_read_tokens": 100, "total_tokens": 1}}
    if structured is not None:
        payload["structured_output"] = structured
    if error:
        payload["error"] = error
    return json.dumps({"event": "result", "result": payload})


class Proc:
    def __init__(self, script, args, kw):
        self.args, self.kw = args, kw
        self.code, self.out, self.err = script.steps.pop(0)
        self.returncode = self.code
        script.launches.append(self)

    def communicate(self, input=None, timeout=None):
        self.stdin = input
        return self.out.encode("utf-8"), self.err.encode("utf-8")


class Script:
    def __init__(self):
        self.steps, self.launches = [], []


@pytest.fixture
def agy(life_home, monkeypatch, tmp_path):
    exe = tmp_path / "agy.exe"
    exe.write_text("x", encoding="utf-8")
    monkeypatch.setenv("LIFE_AGY_EXE", str(exe))
    script = Script()
    monkeypatch.setattr(agy_cli.subprocess, "Popen", lambda args, **kw: Proc(script, args, kw))
    script.exe = exe
    return script


def test_the_prompt_goes_in_as_one_stream_event_and_the_schema_answer_comes_back(agy):
    agy.steps = [(0, '{"event":"init"}\n' + result_line(response='{"n": 3}', structured={"n": 3}), "")]
    r = AntigravityCliProvider().run("judge", "판정해 주세요", schema=SCHEMA, tier="high",
                                     files={"sources/1.txt": "원문"})
    assert r.data == {"n": 3} and r.model == "gemini-4-neon-high" and r.tier == "high" and r.tokens == 950
    launch = agy.launches[0]
    assert launch.args == [str(agy.exe), "--input-format", "stream-json", "--output-format", "stream-json",
                           "--mode", "default", "--model", "gemini-4-neon-high",
                           "--json-schema", str(r.workdir / "schema.json"), "--print-timeout", "900s"]
    assert launch.kw["cwd"] == str(r.workdir)
    sent = json.loads(launch.stdin.decode("utf-8"))
    assert sent["event"] == "user" and sent["message"]["content"].startswith(agy_cli.INSTRUCTIONS)
    assert sent["message"]["content"].endswith("=== 파일 시작: sources/1.txt ===\n원문\n=== 파일 끝: sources/1.txt ===")
    assert json.loads((r.workdir / "schema.json").read_text(encoding="utf-8")) == SCHEMA
    row = usage.entries()[0]
    assert (row["model"], row["input"], row["cached"], row["output"], row["reasoning"], row["ok"]) == (
        "gemini-4-neon-high", 900, 100, 50, 7, True)
    assert usage.provider_of(row["model"]) == "gemini"


def test_an_answer_in_text_is_read_and_checked(agy):
    agy.steps = [(0, result_line(response='```json\n{"n": "x"}\n```'), ""),
                 (0, result_line(response='답: {"n": 5}'), "")]
    assert AntigravityCliProvider().run("t", "p", schema=SCHEMA).data == {"n": 5}
    assert len(agy.launches) == 2 and agy.launches[0].args[agy.launches[0].args.index("--model") + 1] == \
        "gemini-4-hydrogen-medium"


def test_two_bad_answers_are_an_output_error(agy):
    agy.steps = [(0, result_line(response="모르겠어요"), "")] * 2
    with pytest.raises(LLMOutputError):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)


def test_limits_sign_in_and_unknown_models_are_said_in_korean(agy):
    agy.steps = [(1, result_line(status="ERROR", error="RESOURCE_EXHAUSTED: quota exceeded"), "")]
    with pytest.raises(LLMQuotaError):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)
    agy.steps = [(1, "", "Please sign in to continue")]
    with pytest.raises(LLMError, match="로그인"):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)
    agy.steps = [(1, result_line(status="ERROR", error='model x is not recognized as a known model'), "")]
    with pytest.raises(LLMError, match="모델 이름"):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)
    agy.steps = [(1, result_line(status="ERROR", error="boom"), "")] * 2
    with pytest.raises(LLMError) as caught:
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)
    assert type(caught.value) is LLMError


def test_pictures_and_a_missing_cli(agy, monkeypatch, tmp_path):
    with pytest.raises(LLMError, match="사진"):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA, images=[tmp_path / "a.jpg"])
    monkeypatch.setenv("LIFE_AGY_EXE", str(tmp_path / "none.exe"))
    monkeypatch.setattr(agy_cli.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert not agy_cli.installed()
    with pytest.raises(LLMError, match="Antigravity CLI"):
        AntigravityCliProvider().run("t", "p", schema=SCHEMA)

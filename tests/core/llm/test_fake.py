from __future__ import annotations

import pytest

from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError, LLMOutputError, LLMQuotaError, LLMResult, load_schema

SCHEMA = {
    "type": "object",
    "properties": {"n": {"type": "integer"}},
    "required": ["n"],
    "additionalProperties": False,
}


def run(p, task="t", prompt="p", **kw):
    return p.run(task, prompt, schema=SCHEMA, **kw)


def test_dict_response_repeats_and_records_calls():
    p = FakeProvider({"t": {"n": 1}})
    r1 = run(p, tier="fast", files={"a.txt": "x"})
    r2 = run(p)
    assert isinstance(r1, LLMResult)
    assert r1.data == {"n": 1} and r2.data == {"n": 1}
    assert (r1.tier, r1.model, r1.tokens, r1.workdir) == ("fast", "fake", None, None)
    assert [c["tier"] for c in p.calls] == ["fast", "normal"]
    assert p.calls[0] == {"task": "t", "prompt": "p", "schema": SCHEMA, "tier": "fast", "files": {"a.txt": "x"},
                          "images": []}


def test_returned_data_is_a_copy():
    p = FakeProvider({"t": {"n": 1}})
    run(p).data["n"] = 99
    assert run(p).data == {"n": 1}


def test_list_pops_from_front_and_last_repeats():
    p = FakeProvider({"t": [{"n": 1}, {"n": 2}]})
    assert [run(p).data["n"] for _ in range(4)] == [1, 2, 2, 2]


def test_list_does_not_mutate_callers_list():
    responses = [{"n": 1}, {"n": 2}]
    p = FakeProvider({"t": responses})
    run(p)
    assert responses == [{"n": 1}, {"n": 2}]


def test_callable_gets_prompt_and_files():
    seen = []

    def fn(prompt, files):
        seen.append((prompt, files))
        return {"n": len(prompt)}

    p = FakeProvider({"t": fn})
    assert run(p, prompt="abc", files={"f": "x"}).data == {"n": 3}
    assert seen == [("abc", {"f": "x"})]


def test_exception_instance_is_raised_and_call_recorded():
    p = FakeProvider({"t": LLMQuotaError("limit")})
    with pytest.raises(LLMQuotaError):
        run(p)
    assert len(p.calls) == 1


def test_exception_inside_list():
    p = FakeProvider({"t": [LLMOutputError("bad"), {"n": 1}]})
    with pytest.raises(LLMOutputError):
        run(p)
    assert run(p).data == {"n": 1}


def test_callable_may_raise():
    def fn(prompt, files):
        raise LLMError("boom")

    with pytest.raises(LLMError):
        run(FakeProvider({"t": fn}))


def test_missing_task_raises_llm_error():
    p = FakeProvider()
    with pytest.raises(LLMError):
        run(p, task="other")
    assert len(p.calls) == 1


def test_schema_violation_raises_output_error():
    for bad in ({"n": "x"}, {}, {"n": 1, "extra": 2}):
        with pytest.raises(LLMOutputError):
            run(FakeProvider({"t": bad}))


def test_validates_against_the_schema_of_the_call():
    schema = load_schema("resolve")
    p = FakeProvider({"resolve": {"decisions": []}})
    assert p.run("resolve", "x", schema=schema).data == {"decisions": []}
    with pytest.raises(LLMOutputError):
        FakeProvider({"resolve": {"nope": 1}}).run("resolve", "x", schema=schema)


def test_empty_list_raises_llm_error():
    with pytest.raises(LLMError):
        run(FakeProvider({"t": []}))

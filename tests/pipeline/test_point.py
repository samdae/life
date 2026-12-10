from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import Budget, LLMQuotaError
from life.apps.benefits.pipeline.point import ensure_point


def test_empty_profile(me_conn):
    fp = FakeProvider()
    assert ensure_point(me_conn, fp, budget=Budget(3)) == "" and fp.calls == []


def test_generate_and_reuse(me_conn):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990})
    fp = FakeProvider({"point": {"point_md": "# 메모"}})
    b = Budget(3)
    assert ensure_point(me_conn, fp, budget=b) == "# 메모" and b.used == 1
    assert fp.calls[0]["tier"] == "smart" and "birth_year" in fp.calls[0]["prompt"]
    assert ensure_point(me_conn, fp, budget=b) == "# 메모" and len(fp.calls) == 1
    profile_repo.set_profile_values(me_conn, {"birth_year": 1991})
    assert benefit_repo.get_point(me_conn, profile_repo.profile_hash(me_conn)) is None


def test_fallback_not_saved(me_conn):
    profile_repo.set_profile_values(me_conn, {"birth_year": 1990, "isa_account": True})
    for fp, budget in ((FakeProvider({"point": LLMQuotaError("q")}), Budget(3)), (FakeProvider(), Budget(0))):
        text = ensure_point(me_conn, fp, budget=budget)
        assert "- 출생연도: 1990" in text and "- ISA 가입 여부: 예" in text
        assert benefit_repo.get_point(me_conn, profile_repo.profile_hash(me_conn)) is None

from __future__ import annotations

import json
from datetime import date

import pytest

from life.core.profile.eval import EvalResult, deps_unchanged, evaluate_conditions, snapshot_deps

AS_OF = date(2026, 12, 3)


def cond(field, op, value=None, *, raw=None, hard=True, verified=True, **extra):
    c = {
        "field": field,
        "op": op,
        "value_json": raw if raw is not None else (None if value is None else json.dumps(value, ensure_ascii=False)),
        "text": f"{field} {op}",
        "hard": hard,
        "quote": "q",
    }
    if verified is not None:
        c["quote_verified"] = verified
    c.update(extra)
    return c


def ev(conditions, profile, **kw):
    return evaluate_conditions(conditions, profile, as_of=AS_OF, **kw)


def check(c, profile):
    """Returns 'pass' / 'fail' / 'skip' / 'unknown' for a single condition."""
    r = ev([c], profile)
    if r.result == "unknown" and r.skipped:
        return "skip"
    return r.result


@pytest.mark.parametrize(
    "op,value,profile_value,expected",
    [
        ("eq", 3, 3, "pass"),
        ("eq", 3, 4, "fail"),
        ("eq", "미혼", "미혼", "pass"),
        ("ne", 3, 4, "pass"),
        ("ne", 3, 3, "fail"),
        ("lt", 100, 99, "pass"),
        ("lt", 100, 100, "fail"),
        ("le", 100, 100, "pass"),
        ("le", 100, 101, "fail"),
        ("gt", 100, 101, "pass"),
        ("gt", 100, 100, "fail"),
        ("ge", 100, 100, "pass"),
        ("ge", 100, 99, "fail"),
        ("gt", 1.5, 2, "pass"),
    ],
)
def test_scalar_ops(op, value, profile_value, expected):
    assert check(cond("household_size", op, value), {"household_size": profile_value}) == expected


def test_lists_compare_as_sets_for_eq_and_ne():
    p = {"employment_types": ["정규직 근로자", "학생"]}
    assert check(cond("employment_types", "eq", ["학생", "정규직 근로자"]), p) == "pass"
    assert check(cond("employment_types", "eq", ["학생"]), p) == "fail"
    assert check(cond("employment_types", "ne", ["학생", "정규직 근로자"]), p) == "fail"
    assert check(cond("employment_types", "ne", ["학생"]), p) == "pass"


def test_date_strings_compare_as_strings():
    p = {"job_start_date": "2025-03-01"}
    assert check(cond("job_start_date", "lt", "2026-01-01"), p) == "pass"
    assert check(cond("job_start_date", "ge", "2026-01-01"), p) == "fail"
    assert check(cond("job_start_date", "lt", "not a date"), p) == "skip"


def test_in_and_not_in_with_scalar_profile_value():
    p = {"housing_type": "월세"}
    assert check(cond("housing_type", "in", ["월세", "전세"]), p) == "pass"
    assert check(cond("housing_type", "in", ["자가"]), p) == "fail"
    assert check(cond("housing_type", "not_in", ["자가"]), p) == "pass"
    assert check(cond("housing_type", "not_in", ["월세"]), p) == "fail"


def test_in_and_not_in_with_list_profile_value():
    p = {"employment_types": ["학생", "은퇴"]}
    assert check(cond("employment_types", "in", ["학생", "개인사업자"]), p) == "pass"
    assert check(cond("employment_types", "in", ["개인사업자"]), p) == "fail"
    assert check(cond("employment_types", "not_in", ["개인사업자"]), p) == "pass"
    assert check(cond("employment_types", "not_in", ["은퇴"]), p) == "fail"


def test_in_with_non_list_value_is_skipped():
    assert check(cond("housing_type", "in", "월세"), {"housing_type": "월세"}) == "skip"


def test_contains():
    p = {"employment_types": ["학생", "은퇴"]}
    assert check(cond("employment_types", "contains", "학생"), p) == "pass"
    assert check(cond("employment_types", "contains", "개인사업자"), p) == "fail"
    assert check(cond("housing_type", "contains", "월세"), {"housing_type": "월세"}) == "pass"
    assert check(cond("housing_type", "contains", "전세"), {"housing_type": "월세"}) == "fail"


def test_is_true_and_is_false():
    assert check(cond("isa_account", "is_true"), {"isa_account": True}) == "pass"
    assert check(cond("isa_account", "is_true"), {"isa_account": False}) == "fail"
    assert check(cond("isa_account", "is_false"), {"isa_account": False}) == "pass"
    assert check(cond("isa_account", "is_false"), {"isa_account": True}) == "fail"


def test_is_true_on_non_bool_is_skipped():
    r = ev([cond("household_size", "is_true")], {"household_size": 1})
    assert (r.result, r.skipped, r.failed) == ("unknown", 1, [])
    assert ev([cond("household_size", "is_false")], {"household_size": 0}).skipped == 1


def test_type_mismatch_is_skipped():
    r = ev([cond("household_size", "lt", "많음")], {"household_size": 2})
    assert (r.result, r.skipped) == ("unknown", 1)
    r = ev([cond("housing_type", "gt", 3)], {"housing_type": "월세"})
    assert r.skipped == 1
    # a bool is not a number
    assert ev([cond("isa_account", "eq", 1)], {"isa_account": True}).skipped == 1


def test_unknown_profile_value_goes_to_unknown_fields():
    r = ev([cond("household_size", "ge", 2), cond("household_size", "le", 5)], {})
    assert r.result == "unknown"
    assert r.unknown_fields == ["household_size"]
    assert r.skipped == 0
    assert r.failed == []


def test_unknown_with_failed_condition_still_fails():
    r = ev([cond("household_size", "ge", 2), cond("isa_account", "is_true")], {"isa_account": False})
    assert r.result == "fail"
    assert r.unknown_fields == ["household_size"]
    assert len(r.failed) == 1 and r.failed[0]["field"] == "isa_account"


def test_only_hard_verified_filters_conditions():
    profile = {"household_size": 1}
    soft = cond("household_size", "ge", 3, hard=False)
    unverified = cond("household_size", "ge", 3, verified=False)
    missing_flag = cond("household_size", "ge", 3, verified=None)
    assert "quote_verified" not in missing_flag
    r = ev([soft, unverified, missing_flag], profile)
    # nothing was looked at: not a pass, but nothing failed and nothing was skipped
    assert (r.result, r.failed, r.unknown_fields, r.skipped) == ("unknown", [], [], 0)
    r = ev([soft, unverified, missing_flag], profile, only_hard_verified=False)
    assert r.result == "fail" and len(r.failed) == 3


def test_only_hard_verified_ignores_skippable_unverified_conditions():
    r = ev([cond("x", "text", verified=False), cond("isa_account", "is_true")], {"isa_account": True})
    assert (r.result, r.skipped) == ("pass", 0)


def test_text_op_unknown_field_and_bad_json_are_skipped():
    p = {"household_size": 2}
    assert ev([cond("household_size", "text")], p).skipped == 1
    assert ev([cond("no_such_key", "eq", 1)], p).skipped == 1
    assert ev([cond(None, "eq", 1)], p).skipped == 1
    assert ev([cond("household_size", "eq", raw="{not json")], p).skipped == 1
    assert ev([cond("household_size", "eq", raw=None)], p).skipped == 1
    assert ev([cond("household_size", "weird_op", 1)], p).skipped == 1
    # unparsable value is skipped even when the profile value is unknown
    r = ev([cond("household_size", "eq", raw="{bad")], {})
    assert r.skipped == 1 and r.unknown_fields == []


def test_value_json_literal_forms():
    p = {"household_size": 2, "housing_type": "월세"}
    assert check(cond("household_size", "eq", raw="2"), p) == "pass"
    assert check(cond("housing_type", "eq", raw='"월세"'), p) == "pass"
    assert check(cond("housing_type", "eq", raw="월세"), p) == "skip"


def test_result_pass_fail_unknown():
    p = {"household_size": 2, "isa_account": True}
    passing = [cond("household_size", "ge", 2), cond("isa_account", "is_true")]
    r = ev(passing, p)
    assert (r.result, r.failed, r.unknown_fields, r.skipped) == ("pass", [], [], 0)
    assert isinstance(r, EvalResult)

    r = ev(passing + [cond("household_size", "gt", 5)], p)
    assert r.result == "fail" and len(r.failed) == 1

    assert ev(passing + [cond("loans", "contains", "신용대출")], p).result == "unknown"
    assert ev(passing + [cond("household_size", "text")], p).result == "unknown"
    assert ev([], p).result == "unknown"


def test_derived_field_age():
    p = {"birth_year": 1990}  # age 36 at the end of 2026
    assert check(cond("age", "ge", 19), p) == "pass"
    assert check(cond("age", "lt", 35), p) == "fail"
    assert check(cond("age", "eq", 36), p) == "pass"
    r = ev([cond("age", "ge", 19)], {})
    assert r.unknown_fields == ["age"]


def test_derived_children_ages_list():
    p = {"children_birth_years": [2020, 2025]}
    assert check(cond("children_ages", "contains", 1), p) == "pass"
    assert check(cond("children_ages", "contains", 9), p) == "fail"
    assert check(cond("youngest_child_age", "lt", 3), p) == "pass"
    assert check(cond("has_spouse", "is_true"), {"marital_status": "기혼"}) == "pass"


def test_profile_is_not_modified():
    p = {"birth_year": 1990}
    ev([cond("age", "ge", 19)], p)
    assert p == {"birth_year": 1990}


def test_snapshot_deps_drops_unknown_keys_and_stores_none():
    p = {"birth_year": 1990, "household_size": 2}
    snap = snapshot_deps(["age", "household_size", "isa_account", "no_such_key"], p, as_of=AS_OF)
    assert snap == {"age": 36, "household_size": 2, "isa_account": None}
    assert snapshot_deps([], p, as_of=AS_OF) == {}
    assert snapshot_deps(iter(["age"]), p, as_of=AS_OF) == {"age": 36}


def test_deps_unchanged():
    p = {"birth_year": 1990, "household_size": 2}
    deps = snapshot_deps(["age", "household_size", "isa_account"], p, as_of=AS_OF)
    assert deps_unchanged(deps, p, as_of=AS_OF)
    assert not deps_unchanged(deps, {**p, "household_size": 3}, as_of=AS_OF)
    assert not deps_unchanged(deps, {**p, "isa_account": False}, as_of=AS_OF)  # None -> known
    assert not deps_unchanged(deps, {"household_size": 2}, as_of=AS_OF)  # known -> unknown
    assert not deps_unchanged(deps, p, as_of=date(2027, 1, 1))  # age moved
    assert deps_unchanged({"isa_account": None}, p, as_of=AS_OF)
    assert deps_unchanged({}, p, as_of=AS_OF)
    assert deps_unchanged({}, {}, as_of=AS_OF)

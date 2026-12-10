"""정부24 catalog: the screen. Whether a service may apply to the household, from the service's facts
(catalog_facts.py) and the household (catalog_household.py), and which profile values that rests on.
It is lenient on purpose: a service fails only when the profile shows for certain that nobody in the household
fits. No database, no LLM.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from life.apps.benefits.pipeline import catalog_facts
from life.apps.benefits.pipeline.catalog_facts import (BUSINESS, CODE_LABELS, FAMILY, GENDER, INCOME, NONE_OF_THESE,
                                                       PERSONAL_KINDS, TARGET)
from life.apps.benefits.pipeline.catalog_household import AGE_DEPS, CODE_FIELDS, Household


@dataclass
class Screen:
    result: str                                       # pass | fail | unknown | skip
    reasons: list[str] = field(default_factory=list)  # Korean, why it failed
    deps: list[str] = field(default_factory=list)     # profile keys a fail rests on
    missing: list[str] = field(default_factory=list)  # input fields that would settle an unknown


def _group(f: dict, codes: tuple[str, ...], house: Household, label: str) -> Screen:
    marked = [k for k in codes if k in f["codes"]]
    if not marked or len(marked) == len(codes) or any(k in NONE_OF_THESE for k in marked):
        return Screen("pass")
    values = [house.traits.get(k, (True, (), ())) for k in marked]
    if any(v is True for v, _, _ in values):
        return Screen("pass")
    missing = sorted({a for v, ask, _ in values if v is None for a in ask})
    if any(v is None for v, _, _ in values):
        return Screen("unknown", missing=missing)
    names = ", ".join(CODE_LABELS.get(k, k) for k in marked)
    deps = sorted({d for _, _, dep in values for d in dep})
    return Screen("fail", [f"{label}({names})에 해당하지 않습니다"], deps)


def _age(f: dict, house: Household) -> Screen:
    lo, hi = f.get("age_from"), f.get("age_to")
    lo = lo if lo and lo > 0 else None
    hi = hi if hi and 0 < hi < 120 else None
    if lo is None and hi is None:
        return Screen("pass")
    missing: list[str] = []
    for span, ask in house.ages():
        if span is None:
            missing.append(ask)
            continue
        if (lo is None or span[1] >= lo) and (hi is None or span[0] <= hi):
            return Screen("pass")
    if missing:
        return Screen("unknown", missing=sorted(set(missing)))
    text = f"{lo or 0}~{hi}세" if hi is not None else f"{lo}세 이상"
    return Screen("fail", [f"대상 나이({text})인 가구원이 없습니다"], list(AGE_DEPS))


def _region(f: dict, profile: dict) -> Screen:
    if not f.get("local"):
        return Screen("pass")
    if not f.get("region_known"):
        return Screen("skip", ["어느 지역 혜택인지 알 수 없습니다"])
    mine = catalog_facts.sido_key(profile.get("region_sido"))
    if mine is None:
        return Screen("unknown", missing=["region_sido"])
    if f["sido"] != mine:
        return Screen("fail", [f"다른 지역({f.get('agency')}) 혜택입니다"], ["region_sido"])
    if not f.get("sigungu"):
        return Screen("pass")
    sgg = catalog_facts.squash(profile.get("region_sigungu"))
    if not sgg:
        return Screen("unknown", missing=["region_sigungu"])
    theirs = f["sigungu"]
    if sgg == theirs or sgg.startswith(theirs) or theirs.startswith(sgg):
        return Screen("pass")
    return Screen("fail", [f"다른 지역({f.get('agency')}) 혜택입니다"], ["region_sido", "region_sigungu"])


def _business(f: dict, house: Household) -> Screen:
    kinds = set(f.get("kinds") or [])
    by_kind = bool(kinds) and not (kinds & set(PERSONAL_KINDS))
    personal = [k for k in f["codes"] if k in GENDER + INCOME + TARGET + FAMILY]
    by_code = not personal and any(k in BUSINESS for k in f["codes"])
    if not (by_kind or by_code):
        return Screen("pass")
    value, ask, deps = house.traits["business"]
    if value:
        return Screen("pass")
    if value is None:
        return Screen("unknown", missing=list(ask))
    return Screen("fail", ["사업자·법인·단체 대상입니다"], list(deps))


def screen(f: dict, profile: dict, as_of: date, *, house: Household | None = None) -> Screen:
    """Whether a service may apply to the household. A fail anywhere wins over an unknown."""
    house = house or Household(profile, as_of)
    parts = [
        _region(f, profile),
        _business(f, house),
        _age(f, house),
        _group(f, GENDER, house, "성별"),
        _group(f, INCOME, house, "소득 구간"),
        _group(f, TARGET, house, "대상"),
        _group(f, FAMILY, house, "가구 유형"),
    ]
    fails = [s for s in parts if s.result == "fail"]
    if fails:
        return Screen("fail", [r for s in fails for r in s.reasons],
                      sorted({d for s in fails for d in s.deps}))
    skips = [s for s in parts if s.result == "skip"]
    if skips:
        return Screen("skip", skips[0].reasons)
    unknown = sorted({m for s in parts if s.result == "unknown" for m in s.missing})
    if unknown:
        return Screen("unknown", missing=unknown)
    return Screen("pass")


def dep_keys(f: dict) -> set[str]:
    """Every profile value the screen of this service reads. A verdict on a catalog item rests
    on these too, so a change in any of them has it judged again."""
    keys: set[str] = set()
    if f.get("local"):
        keys.update(("region_sido", "region_sigungu"))
    if f.get("age_from") or f.get("age_to"):
        keys.update(AGE_DEPS)
    kinds = set(f.get("kinds") or [])
    if (kinds and not kinds & set(PERSONAL_KINDS)) or any(k in BUSINESS for k in f.get("codes") or []):
        keys.update(("employment_types", "planned_events"))
    for code in f.get("codes") or []:
        keys.update(CODE_FIELDS.get(code, ()))
    return keys

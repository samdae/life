"""정부24 catalog: screen services by their condition codes and turn the ones that may apply into
items. See docs/IMPLEMENTATION.md section 8.11. No LLM.

The screen is lenient on purpose: it rules a service out only when the profile shows for certain
that nobody in the household fits a code the service is marked with. What it cannot tell (a
student in the family, a newly moved household) it lets through, and the cheap triage and the
judge decide later. When a service hangs on a profile value that is still unknown, the service
waits, and the values that many services wait on are asked first ("decisive questions").
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from life.core import config
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.evidence import quote_in_text
from life.core.profile import fields as profile_fields
from life.core.profile.eval import snapshot_deps

log = logging.getLogger("life.pipeline")

# --- regions ---------------------------------------------------------------------------------

# Canonical key and the names a province or metropolitan city goes by (old names included).
SIDO: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("서울", ("서울특별시", "서울시", "서울")),
    ("부산", ("부산광역시", "부산시", "부산")),
    ("대구", ("대구광역시", "대구시", "대구")),
    ("인천", ("인천광역시", "인천시", "인천")),
    ("광주", ("광주광역시", "광주")),
    ("대전", ("대전광역시", "대전시", "대전")),
    ("울산", ("울산광역시", "울산시", "울산")),
    ("세종", ("세종특별자치시", "세종시", "세종")),
    ("경기", ("경기도", "경기")),
    ("강원", ("강원특별자치도", "강원도", "강원")),
    ("충북", ("충청북도", "충북")),
    ("충남", ("충청남도", "충남")),
    ("전북", ("전북특별자치도", "전라북도", "전북")),
    ("전남", ("전라남도", "전남")),
    ("경북", ("경상북도", "경북")),
    ("경남", ("경상남도", "경남")),
    ("제주", ("제주특별자치도", "제주도", "제주")),
)
_SIDO_NAMES = sorted(((name, key) for key, names in SIDO for name in names), key=lambda p: -len(p[0]))
LOCAL_TYPES = ("광역시도", "시군구", "교육청", "지방공기업", "지방출자_출연기관")


def _squash(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def sido_key(text: str | None) -> str | None:
    """Canonical key of the province a name starts with ('경기도 고양시' -> '경기')."""
    s = _squash(text)
    for name, key in _SIDO_NAMES:
        if s.startswith(name):
            return key
    return None


def _split_sigungu(agency: str) -> tuple[str | None, str | None]:
    parts = (agency or "").split(maxsplit=1)
    if len(parts) < 2:
        return sido_key(agency), None
    return sido_key(parts[0]), _squash(parts[1]) or None


def region_map(entries: list[dict]) -> dict[str, tuple[str, str | None]]:
    """agency_code -> (province key, city/county/district or None), from the governments in the
    catalog. Local corporations and foundations carry their government's code."""
    out: dict[str, tuple[str, str | None]] = {}
    for e in entries:
        code = str(e.get("agency_code") or "").strip()
        if not code:
            continue
        if e.get("agency_type") == "광역시도":
            key = sido_key(e.get("agency"))
            if key:
                out.setdefault(code, (key, None))
        elif e.get("agency_type") == "시군구":
            key, sgg = _split_sigungu(e.get("agency") or "")
            if key:
                out[code] = (key, sgg)
    return out


def _entry_region(entry: dict, regions: dict) -> tuple[str | None, str | None, bool]:
    """(province, sigungu, known) of a local service."""
    kind = entry.get("agency_type")
    agency = entry.get("agency") or ""
    if kind == "광역시도":
        key = sido_key(agency)
        return key, None, key is not None
    if kind == "교육청":
        key = sido_key(agency)
        return key, None, key is not None
    if kind == "시군구":
        key, sgg = _split_sigungu(agency)
        return key, sgg, key is not None
    code = str(entry.get("agency_code") or "").strip()
    if code in regions:
        key, sgg = regions[code]
        return key, sgg, True
    key = sido_key(agency)
    return key, None, key is not None


# --- facts of one service --------------------------------------------------------------------

GENDER = ("JA0101", "JA0102")
INCOME = ("JA0201", "JA0202", "JA0203", "JA0204", "JA0205")
TARGET = ("JA0301", "JA0302", "JA0303", "JA0313", "JA0314", "JA0315", "JA0316", "JA0317", "JA0318",
          "JA0319", "JA0320", "JA0322", "JA0326", "JA0327", "JA0328", "JA0329", "JA0330")
FAMILY = ("JA0401", "JA0402", "JA0403", "JA0404", "JA0410", "JA0411", "JA0412", "JA0413", "JA0414")
BUSINESS = ("JA1101", "JA1102", "JA1103", "JA1201", "JA1202", "JA1299",
            "JA2101", "JA2102", "JA2103", "JA2201", "JA2202", "JA2203", "JA2299")
NONE_OF_THESE = ("JA0322", "JA0410")  # "해당사항없음": the service is open to everyone else too
CODE_LABELS = {
    "JA0101": "남성", "JA0102": "여성",
    "JA0201": "중위소득 50% 이하", "JA0202": "중위소득 51~75%", "JA0203": "중위소득 76~100%",
    "JA0204": "중위소득 101~200%", "JA0205": "중위소득 200% 초과",
    "JA0301": "예비부모·난임", "JA0302": "임산부", "JA0303": "출산·입양", "JA0313": "농업인",
    "JA0314": "어업인", "JA0315": "축산업인", "JA0316": "임업인", "JA0317": "초등학생",
    "JA0318": "중학생", "JA0319": "고등학생", "JA0320": "대학생·대학원생", "JA0326": "근로자·직장인",
    "JA0327": "구직자·실업자", "JA0328": "장애인", "JA0329": "국가보훈대상자", "JA0330": "질병·질환자",
    "JA0401": "다문화가족", "JA0402": "북한이탈주민", "JA0403": "한부모·조손가정", "JA0404": "1인가구",
    "JA0411": "다자녀가구", "JA0412": "무주택세대", "JA0413": "신규전입", "JA0414": "확대가족",
}
PERSONAL_KINDS = ("개인", "가구")


def _yes(value) -> bool:
    return str(value).strip().upper() == "Y"


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def split_kinds(value) -> list[str]:
    return [p.strip() for p in re.split(r"\|\||,", str(value or "")) if p.strip()]


def facts(entry: dict, regions: dict) -> dict:
    """What the screen needs of a service, small enough to keep in the item body."""
    conds = entry.get("conds") or {}
    local = entry.get("agency_type") in LOCAL_TYPES
    sido = sigungu = None
    known = True
    if local:
        sido, sigungu, known = _entry_region(entry, regions)
    marked = sorted(k for k, v in conds.items() if k.startswith("JA") and k not in ("JA0110", "JA0111") and _yes(v))
    return {
        "local": local, "sido": sido, "sigungu": sigungu, "region_known": known,
        "agency": entry.get("agency"), "kinds": split_kinds(entry.get("user_kinds")), "codes": marked,
        "age_from": _int(conds.get("JA0110")), "age_to": _int(conds.get("JA0111")),
    }


# --- the household seen through the profile --------------------------------------------------

Trait = tuple[bool | None, tuple[str, ...], tuple[str, ...]]  # (value, fields to ask, deps)


def _has(values, option: str) -> bool | None:
    return None if values is None else option in values


def _school(ages: list[int] | None, lo: int, hi: int) -> bool | None:
    if ages is None:
        return None
    return any(lo <= a <= hi for a in ages)


class Household:
    """The owner's household as the codes see it. A trait is True when someone in the household
    has it or may have it, False when the profile rules it out, and None when it is unknown."""

    def __init__(self, profile: dict, as_of: date):
        self.p = profile
        self.d = profile_fields.derive(profile, as_of=as_of)
        self.traits: dict[str, Trait] = {}
        self._build()

    # Each trait: (value, ask, deps). `ask` are input fields that would settle an unknown value,
    # `deps` the (derived) values a "no" rests on.
    def _build(self) -> None:
        p, d = self.p, self.d
        t = self.traits
        special = p.get("special_status")
        events = p.get("planned_events")
        employment = p.get("employment_types")
        kids = d.get("children_ages")
        has_spouse = d.get("has_spouse")

        alone = self.alone()
        gender = p.get("gender")
        for code, own in (("JA0101", "남성"), ("JA0102", "여성")):
            if alone is False:
                t[code] = (True, (), ())
            elif gender is None:
                t[code] = (None, ("gender",), ("gender",))
            elif gender == own:
                t[code] = (True, (), ())
            elif alone:
                t[code] = (False, (), ("gender", "household_size", "has_spouse", "children_count"))
            else:
                t[code] = (None, ("household_size",), ("gender", "household_size"))

        band = p.get("income_band")
        for i, code in enumerate(INCOME):
            if band is None:
                t[code] = (None, ("income_band",), ("income_band",))
            else:
                t[code] = (profile_fields.INCOME_BANDS.index(band) == i, (), ("income_band",))

        expecting = p.get("expecting_child")
        birth_planned = _has(events, "출산")
        if expecting or birth_planned or _has(events, "결혼"):
            t["JA0301"] = (True, (), ())
        elif has_spouse and (d.get("age") or 99) <= 45:
            t["JA0301"] = (True, (), ())  # 난임 is not in the profile: married and young may
        elif expecting is None and events is None:
            t["JA0301"] = (None, ("expecting_child",), ("expecting_child", "planned_events"))
        else:
            t["JA0301"] = (False, (), ("expecting_child", "planned_events", "has_spouse", "age"))

        if expecting or birth_planned:
            t["JA0302"] = (True, (), ())
        elif expecting is None:
            t["JA0302"] = (None, ("expecting_child",), ("expecting_child",))
        else:
            t["JA0302"] = (False, (), ("expecting_child", "planned_events"))

        if expecting or birth_planned or (kids is not None and any(a <= 2 for a in kids)):
            t["JA0303"] = (True, (), ())
        elif kids is None or expecting is None:
            ask = tuple(k for k, v in (("children_birth_years", kids), ("expecting_child", expecting)) if v is None)
            t["JA0303"] = (None, ask, ("children_ages", "expecting_child"))
        else:
            t["JA0303"] = (False, (), ("children_ages", "expecting_child", "planned_events"))

        for code, option in (("JA0313", "농업인"), ("JA0314", "어업인"), ("JA0315", "축산업인"),
                             ("JA0316", "임업인"), ("JA0329", "국가보훈대상자"), ("JA0330", "질병·질환자"),
                             ("JA0401", "다문화가족"), ("JA0402", "북한이탈주민")):
            value = _has(special, option)
            t[code] = (value, ("special_status",) if value is None else (), ("special_status",))

        for code, lo, hi in (("JA0317", 6, 13), ("JA0318", 12, 16), ("JA0319", 15, 19)):
            value = _school(kids, lo, hi)
            t[code] = (value, ("children_birth_years",) if value is None else (), ("children_ages",))

        student = _has(employment, "학생")
        older_kid = _school(kids, 18, 30)
        if student or older_kid:
            t["JA0320"] = (True, (), ())
        elif student is None or older_kid is None:
            ask = tuple(k for k, v in (("employment_types", student), ("children_birth_years", older_kid)) if v is None)
            t["JA0320"] = (None, ask, ("employment_types", "children_ages"))
        else:
            t["JA0320"] = (False, (), ("employment_types", "children_ages"))

        spouse_income = p.get("spouse_has_income")
        employee = d.get("is_employee")
        if employee or (has_spouse and spouse_income):
            t["JA0326"] = (True, (), ())
        elif employee is None:
            t["JA0326"] = (None, ("employment_types",), ("employment_types",))
        elif has_spouse and spouse_income is None:
            t["JA0326"] = (None, ("spouse_has_income",), ("employment_types", "spouse_has_income"))
        else:
            t["JA0326"] = (False, (), ("employment_types", "has_spouse", "spouse_has_income"))

        seeking = (_has(employment, "무직·구직 중") or p.get("job_changed_this_year") is True
                   or _has(events, "이직·퇴사") or (has_spouse and spouse_income is False))
        if seeking:
            t["JA0327"] = (True, (), ())
        elif employment is None:
            t["JA0327"] = (None, ("employment_types",), ("employment_types",))
        else:
            t["JA0327"] = (False, (), ("employment_types", "job_changed_this_year", "planned_events",
                                       "has_spouse", "spouse_has_income"))

        disabled = (p.get("disabled_self"), p.get("disabled_family"))
        if any(disabled):
            t["JA0328"] = (True, (), ())
        elif None in disabled:
            ask = tuple(k for k, v in zip(("disabled_self", "disabled_family"), disabled) if v is None)
            t["JA0328"] = (None, ask, ("disabled_self", "disabled_family"))
        else:
            t["JA0328"] = (False, (), ("disabled_self", "disabled_family"))

        single_parent = _has(special, "한부모·조손가정")
        if single_parent or (p.get("marital_status") in ("미혼", "이혼", "사별") and (d.get("children_count") or 0) > 0):
            t["JA0403"] = (True, (), ())
        elif single_parent is None:
            t["JA0403"] = (None, ("special_status",), ("special_status",))
        else:
            t["JA0403"] = (False, (), ("special_status", "marital_status", "children_count"))

        t["JA0404"] = (alone, ("household_size",) if alone is None else (), ("household_size", "has_spouse",
                                                                             "children_count"))
        count = d.get("children_count")
        if count is not None and (count >= 2 or (count == 1 and expecting)):
            t["JA0411"] = (True, (), ())
        elif count is None:
            t["JA0411"] = (None, ("children_birth_years",), ("children_count",))
        else:
            t["JA0411"] = (False, (), ("children_count", "expecting_child"))

        homeless = d.get("is_homeless")
        t["JA0412"] = (homeless, ("houses_owned",) if homeless is None else (), ("is_homeless",))
        t["JA0413"] = (True, (), ())  # 신규전입: not in the profile, let through
        parents = p.get("dependent_parents_count")
        if isinstance(parents, int):
            t["JA0414"] = (parents > 0, (), ("dependent_parents_count",))
        else:
            t["JA0414"] = (None, ("dependent_parents_count",), ("dependent_parents_count",))

        owner = d.get("is_business_owner")
        if owner or _has(events, "창업"):
            t["business"] = (True, (), ())
        elif owner is None:
            t["business"] = (None, ("employment_types",), ("employment_types",))
        else:
            t["business"] = (False, (), ("employment_types", "planned_events"))

    def alone(self) -> bool | None:
        p, d = self.p, self.d
        size = p.get("household_size")
        if isinstance(size, int):
            return size <= 1
        others = (d.get("has_spouse"), d.get("children_count"), p.get("dependent_parents_count"))
        if others[0] or (others[1] or 0) > 0 or (others[2] or 0) > 0:
            return False
        if others == (False, 0, 0):
            return True
        return None

    def ages(self) -> list[tuple[tuple[int, int] | None, str | None]]:
        """Age span of each household member ((age, age) for a known age), with the input field
        that would tell an unknown one."""
        p, d = self.p, self.d
        out: list[tuple[tuple[int, int] | None, str | None]] = []
        age = d.get("age")
        out.append(((age, age), None) if age is not None else (None, "birth_year"))
        has_spouse = d.get("has_spouse")
        if has_spouse is None:
            out.append((None, "marital_status"))
        elif has_spouse:
            spouse = d.get("spouse_age")
            out.append(((spouse, spouse), None) if spouse is not None else (None, "spouse_birth_year"))
        kids = d.get("children_ages")
        if kids is None:
            out.append((None, "children_birth_years"))
        else:
            out += [((a, a), None) for a in kids]
        if p.get("expecting_child") or _has(p.get("planned_events"), "출산"):
            out.append(((0, 0), None))
        parents = p.get("dependent_parents_count")
        if parents is None:
            out.append((None, "dependent_parents_count"))
        elif parents > 0:
            out.append((((age or 20) + 18, 110), None))
        return out


AGE_DEPS = ("age", "has_spouse", "spouse_age", "children_ages", "expecting_child", "dependent_parents_count")
_HOUSEHOLD = ("household_size", "has_spouse", "children_count", "dependent_parents_count")
# Profile values each code is read from, whatever the answer was.
CODE_FIELDS: dict[str, tuple[str, ...]] = {
    "JA0101": ("gender", *_HOUSEHOLD), "JA0102": ("gender", *_HOUSEHOLD),
    **{code: ("income_band",) for code in INCOME},
    "JA0301": ("expecting_child", "planned_events", "has_spouse", "age"),
    "JA0302": ("expecting_child", "planned_events"),
    "JA0303": ("expecting_child", "planned_events", "children_ages"),
    **{code: ("special_status",) for code in ("JA0313", "JA0314", "JA0315", "JA0316", "JA0329", "JA0330",
                                              "JA0401", "JA0402")},
    "JA0317": ("children_ages",), "JA0318": ("children_ages",), "JA0319": ("children_ages",),
    "JA0320": ("employment_types", "children_ages"),
    "JA0326": ("employment_types", "has_spouse", "spouse_has_income"),
    "JA0327": ("employment_types", "job_changed_this_year", "planned_events", "has_spouse", "spouse_has_income"),
    "JA0328": ("disabled_self", "disabled_family"),
    "JA0403": ("special_status", "marital_status", "children_count"),
    "JA0404": _HOUSEHOLD,
    "JA0411": ("children_count", "expecting_child"),
    "JA0412": ("is_homeless",),
    "JA0414": ("dependent_parents_count",),
}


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


# --- the screen ------------------------------------------------------------------------------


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
    mine = sido_key(profile.get("region_sido"))
    if mine is None:
        return Screen("unknown", missing=["region_sido"])
    if f["sido"] != mine:
        return Screen("fail", [f"다른 지역({f.get('agency')}) 혜택입니다"], ["region_sido"])
    if not f.get("sigungu"):
        return Screen("pass")
    sgg = _squash(profile.get("region_sigungu"))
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


# --- services as items -----------------------------------------------------------------------

TEXT_PARTS = (("서비스목적요약", "서비스 목적"), ("지원대상", "지원 대상"), ("선정기준", "선정 기준"),
              ("지원내용", "지원 내용"), ("신청방법", "신청 방법"), ("신청기한", "신청 기한"),
              ("접수기관", "접수 기관"), ("전화문의", "문의"))
DETAIL_URL = "https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcId={}"
ENDED_REASON = "정부24 서비스 목록에서 빠졌습니다."


def _clean(value) -> str:
    return str(value or "").replace("\r\n", "\n").strip()


def render_text(entry: dict) -> str:
    """The service as plain text: what the judge reads and quotes are checked against."""
    f = entry.get("fields") or {}
    head = [f"서비스명: {entry['title']}",
            f"소관기관: {_clean(f.get('소관기관명'))} ({_clean(f.get('소관기관유형'))})"]
    for key, label in (("지원유형", "지원 유형"), ("서비스분야", "분야"), ("사용자구분", "대상 구분")):
        if _clean(f.get(key)):
            head.append(f"{label}: {_clean(f.get(key))}")
    parts = ["\n".join(head)]
    for key, label in TEXT_PARTS:
        text = _clean(f.get(key))
        if text:
            parts.append(f"[{label}]\n{text}")
    return "\n\n".join(parts) + "\n"


def detail_url(entry: dict) -> str:
    url = _clean((entry.get("fields") or {}).get("상세조회URL"))
    return url if url.startswith("http") else DETAIL_URL.format(entry["ext_id"])


def _first_line(text: str, limit: int = 160) -> str | None:
    for line in text.splitlines():
        line = line.strip(" ○●-·\t")
        if len(line) >= 6:
            return line[:limit]
    return None


def _as_of(entry: dict) -> str:
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", str((entry.get("fields") or {}).get("수정일시") or ""))
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return (entry.get("changed_at") or entry.get("first_seen_at") or "")[:10]


def _digest(entry: dict) -> dict:
    f = entry.get("fields") or {}
    return {key: hashlib.sha1(_clean(f.get(key)).encode("utf-8")).hexdigest()[:10]
            for key, _ in TEXT_PARTS}


def change_summary(old_digest: dict | None, entry: dict) -> str:
    new = _digest(entry)
    changed = [label for key, label in TEXT_PARTS if (old_digest or {}).get(key) != new[key]]
    if not old_digest or not changed:
        return "정부24 서비스 정보가 갱신되었습니다."
    return "정부24에서 " + ", ".join(changed) + "이(가) 바뀌었습니다."


def _domain(f: dict) -> str:
    kinds = set(f.get("kinds") or [])
    return "business" if kinds and not (kinds & set(PERSONAL_KINDS)) else "benefit"


def _body(entry: dict, text: str, f: dict, document: dict, section_id: int, as_of: str) -> dict:
    fl = entry.get("fields") or {}
    support = _clean(fl.get("지원내용"))
    criteria = _clean(fl.get("선정기준"))
    method = _clean(fl.get("신청방법"))

    def quoted(quote: str | None) -> tuple[str | None, bool]:
        return quote, bool(quote) and quote_in_text(quote, text)

    benefit_q, benefit_ok = quoted(_first_line(support))
    method_q, method_ok = quoted(_first_line(method))
    conditions = []
    if criteria:
        crit_q, crit_ok = quoted(_first_line(criteria))
        conditions.append({"field": None, "op": "text", "value_json": None, "text": criteria, "hard": False,
                           "quote": crit_q, "quote_verified": crit_ok})
    actions = []
    if method or _clean(fl.get("신청기한")):
        reception = _clean(fl.get("접수기관"))
        action_text = f"신청: {method or '접수기관에 문의'}" + (f" (접수: {reception})" if reception else "")
        actions.append({"text": action_text, "due": None, "due_text": _clean(fl.get("신청기한")) or None,
                        "documents": [], "quote": method_q, "quote_verified": method_ok})
    return {
        "audience": _clean(fl.get("지원대상")),
        "conditions": conditions,
        "benefit": {"text": support, "rate_text": None, "limit_text": None, "quote": benefit_q,
                    "quote_verified": benefit_ok},
        "actions": actions,
        "changes": [],
        "source_note": "정부24 공공서비스 목록",
        "catalog": {
            "source": "gov24", "service_id": entry["ext_id"], "agency": entry.get("agency"),
            "agency_type": entry.get("agency_type"), "support_type": _clean(fl.get("지원유형")) or None,
            "field": _clean(fl.get("서비스분야")) or None, "url": detail_url(entry),
            "views": entry.get("views") or 0, "facts": f, "digest": _digest(entry),
        },
        "base": {"document_id": document["id"], "section_id": section_id, "source_id": document["source_id"],
                 "doc_url": document["url"], "as_of": as_of},
        "amendments": [],
    }


def _evidence(body: dict) -> list[dict]:
    base = body["base"]
    rows = []

    def add(name: str, claim: str, element: dict) -> None:
        if element.get("quote"):
            rows.append({"field": name, "claim": claim[:300] or element["quote"], "quote": element["quote"],
                         "document_id": base["document_id"], "section_id": base["section_id"],
                         "verified": bool(element.get("quote_verified"))})

    for i, c in enumerate(body["conditions"]):
        add(f"conditions[{i}]", c["text"], c)
    add("benefit", body["benefit"]["text"], body["benefit"])
    for i, a in enumerate(body["actions"]):
        add(f"actions[{i}]", a["text"], a)
    return rows


def _store_document(conn, entry: dict, text: str, as_of: str) -> tuple[dict, int]:
    """The service text as a document with one section, already marked extracted."""
    url = detail_url(entry)
    digest = entry["content_hash"]
    existing = policy_repo.find_document(conn, url, digest)
    if existing is not None:
        sections = policy_repo.list_sections(conn, document_id=existing["id"])
        if sections:
            return existing, sections[0]["id"]
    source = policy_repo.get_source(conn, entry["source_id"])
    rel = f"raw/{source['key'] if source else 'catalog'}/{digest[:2]}/{digest}.txt"
    path = config.data_path(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    if existing is None:
        doc_id = policy_repo.insert_document(
            conn, source_id=entry["source_id"], url=url, title=entry["title"], format="txt",
            content_hash=digest, raw_path=rel, publisher=entry.get("agency"), published_at=as_of,
            meta={"catalog": "gov24", "service_id": entry["ext_id"], "as_of": as_of})
    else:
        doc_id = existing["id"]
    policy_repo.set_document_text(conn, doc_id, text_path=rel, text_chars=len(text))
    [section_id] = policy_repo.replace_sections(
        conn, doc_id, [{"seq": 1, "heading": entry["title"], "text_path": rel, "text_chars": len(text)}])
    policy_repo.set_section_status(conn, section_id, "extracted", "정부24 목록에서 코드로 항목화")
    policy_repo.set_document_status(conn, doc_id, "extracted", "정부24 목록에서 코드로 항목화")
    return policy_repo.get_document(conn, doc_id), section_id


def _summary(entry: dict) -> str:
    fl = entry.get("fields") or {}
    text = _clean(fl.get("서비스목적요약")) or _first_line(_clean(fl.get("지원내용")), 300) or entry["title"]
    return text[:300]


def materialize(conn, entry: dict, f: dict) -> str:
    """Create or refresh the item of one catalog entry. Returns 'new', 'updated' or 'same'."""
    item = policy_repo.get_item(conn, entry["item_id"]) if entry.get("item_id") else None
    if item is not None and entry.get("item_hash") == entry["content_hash"] and item["status"] != "종료":
        return "same"
    text = render_text(entry)
    as_of = _as_of(entry)
    document, section_id = _store_document(conn, entry, text, as_of)
    body = _body(entry, text, f, document, section_id, as_of)
    if item is None:
        item_id = policy_repo.insert_item(
            conn, key=policy_repo.unique_item_key(conn, _domain(f), entry["title"]), domain=_domain(f),
            kind="benefit", title=entry["title"], aliases=[], summary=_summary(entry), status="시행중",
            confirmed=True, effective_from=None, effective_to=None, tax_year=None, basis_note=None,
            as_of=as_of, body=body, document_id=document["id"], section_id=section_id)
        policy_repo.add_evidence(conn, item_id, 1, _evidence(body))
        policy_repo.link_catalog_item(conn, entry["id"], item_id, entry["content_hash"])
        return "new"
    # Later documents about the service that are newer than this listing stay beside it.
    body["amendments"] = [a for a in item["body"].get("amendments") or [] if (a.get("as_of") or "") > as_of]
    old_digest = (item["body"].get("catalog") or {}).get("digest")
    summary = "정부24 목록에 다시 올라왔습니다." if item["status"] == "종료" else change_summary(old_digest, entry)
    version = policy_repo.update_item(
        conn, item["id"], title=entry["title"], aliases=item["aliases"], summary=_summary(entry),
        kind="benefit", status="시행중", confirmed=True, effective_from=None, effective_to=None, tax_year=None,
        basis_note=None, as_of=as_of, body=body, document_id=document["id"], section_id=section_id,
        change_summary=summary)
    policy_repo.add_evidence(conn, item["id"], version, _evidence(body))
    policy_repo.link_catalog_item(conn, entry["id"], item["id"], entry["content_hash"])
    return "updated"


# --- decisive questions ----------------------------------------------------------------------

QUESTION_TEXT = {
    "region_sido": "어느 시·도에 사나요? (예: 경기도)",
    "region_sigungu": "어느 시·군·구에 사나요? (예: 고양시 일산동구)",
    "birth_year": "태어난 해가 언제인가요?",
    "gender": "성별을 알려 주세요.",
    "marital_status": "혼인 상태를 알려 주세요.",
    "household_size": "본인을 포함해 가구원이 몇 명인가요?",
    "spouse_birth_year": "배우자는 몇 년생인가요?",
    "children_birth_years": "자녀가 있나요? 있다면 출생연도를 알려 주세요.",
    "dependent_parents_count": "부양하는 부모·조부모가 몇 분인가요? (없으면 0)",
    "income_band": "가구 소득이 기준 중위소득의 어느 구간인가요? 모르면 건너뛰어도 돼요.",
    "special_status": "가구에 해당하는 것이 있나요? (농어업인, 국가보훈대상자, 다문화가족, 한부모가정 등)",
    "expecting_child": "임신 중이거나 출산 예정인가요?",
    "employment_types": "지금 어떤 형태로 일하고 있나요?",
    "spouse_has_income": "배우자에게 소득이 있나요?",
    "disabled_self": "장애인으로 등록되어 있나요?",
    "disabled_family": "부양가족 중 장애인이 있나요?",
    "houses_owned": "세대가 가진 주택이 몇 채인가요? (없으면 0)",
}
QUESTION_WHY = "정부24 혜택 {n:,}건이 이 답에 따라 갈려요"


def _declined(me_conn) -> set[str]:
    return {q["field_key"] for q in benefit_repo.list_questions(me_conn, status="dismissed") if q["field_key"]}


def _ask(me_conn, blocking: Counter, profile: dict, declined: set[str]) -> tuple[set[str], int]:
    """Open questions for the values the most services wait on. Returns (fields being asked,
    questions opened now)."""
    min_count = config.settings().catalog_question_min
    wanted = {k: n for k, n in blocking.items()
              if n >= min_count and k in QUESTION_TEXT and k not in profile and k not in declined}
    open_now = benefit_repo.list_questions(me_conn, status="open")
    for q in open_now:  # an item-less question nothing waits on any more is taken back
        if q["item_id"] is None and q["field_key"] and q["field_key"] not in wanted:
            benefit_repo.delete_question(me_conn, q["id"])
    open_now = benefit_repo.list_questions(me_conn, status="open")
    asked = {q["field_key"] for q in open_now if q["field_key"]}
    room = config.settings().max_open_questions - len(open_now)
    opened = 0
    for key, n in sorted(wanted.items(), key=lambda p: (-p[1], p[0])):
        if key in asked:
            continue  # already waiting for an answer
        if opened >= room:
            break
        if benefit_repo.open_question(me_conn, text=QUESTION_TEXT[key], field_key=key,
                                 why=QUESTION_WHY.format(n=n)) is not None:
            opened += 1
    return set(wanted), opened


# --- the whole catalog -----------------------------------------------------------------------


def refresh(policy_conn, me_conn, *, as_of: date | None = None) -> dict:
    """Screen every service for the current profile, keep the items of those that may apply up
    to date, end the items of services that left the catalog, and ask what many services wait on.
    """
    as_of = as_of or config.today_local()
    stats = {"entries": 0, "pass": 0, "fail": 0, "unknown": 0, "waiting": 0, "skip": 0,
             "new_items": 0, "updated_items": 0, "ended_items": 0, "questions": 0}
    for entry in policy_repo.gone_catalog_entries_with_items(policy_conn):
        item = policy_repo.get_item(policy_conn, entry["item_id"])
        if item is not None and item["status"] != "종료":
            policy_repo.end_item(policy_conn, item["id"], ended_at=as_of.isoformat(), reason=ENDED_REASON)
            stats["ended_items"] += 1
    profile = profile_repo.get_profile(me_conn)
    entries = policy_repo.list_catalog_entries(policy_conn)
    stats["entries"] = len(entries)
    if not entries:
        return stats
    regions = region_map(entries)
    house = Household(profile, as_of)
    declined = _declined(me_conn)

    screened: list[tuple[dict, dict, Screen]] = []
    blocking: Counter = Counter()
    for entry in entries:
        f = facts(entry, regions)
        s = screen(f, profile, as_of, house=house)
        if s.result == "unknown":
            s.missing = [m for m in s.missing if m not in declined]
            if not s.missing:
                s = Screen("pass")
            else:
                blocking.update(s.missing)
        screened.append((entry, f, s))
    asked, stats["questions"] = _ask(me_conn, blocking, profile, declined)

    for entry, f, s in screened:
        result = s.result
        if result == "unknown" and not set(s.missing) & asked:
            result = "pass"  # waits on nothing worth a question: the triage looks at it
        stats["waiting" if result == "unknown" else result] += 1
        # An existing item is kept current even when it does not apply now: the match step
        # marks it not applicable from the same facts, and a change of profile may bring it back.
        if result == "pass" or entry.get("item_id"):
            outcome = materialize(policy_conn, entry, f)
            if outcome == "new":
                stats["new_items"] += 1
            elif outcome == "updated":
                stats["updated_items"] += 1
    log.info("catalog: %s", stats)
    return stats


def prefilter(item: dict, profile: dict, as_of: date, *,
              house: Household | None = None) -> tuple[str, dict] | None:
    """(why, deps) when the facts of a catalog item rule it out for this profile."""
    f = ((item.get("body") or {}).get("catalog") or {}).get("facts")
    if not f:
        return None
    s = screen(f, profile, as_of, house=house)
    if s.result != "fail":
        return None
    return " / ".join(s.reasons), snapshot_deps(s.deps, profile, as_of=as_of)


def blocking_report(policy_conn, me_conn, *, as_of: date | None = None) -> dict:
    """Counts only, for the status command: how the catalog screens for the current profile."""
    as_of = as_of or config.today_local()
    profile = profile_repo.get_profile(me_conn)
    entries = policy_repo.list_catalog_entries(policy_conn)
    regions = region_map(entries)
    house = Household(profile, as_of)
    results: Counter = Counter()
    blocking: Counter = Counter()
    for entry in entries:
        s = screen(facts(entry, regions), profile, as_of, house=house)
        results[s.result] += 1
        blocking.update(s.missing)
    return {"results": dict(results), "blocking": dict(blocking.most_common())}

"""Profile field dictionary.

This file is the single source of truth for what the app knows about the user.
The profile form, the condition evaluator and the LLM prompts are all generated from it.

A missing value always means "unknown", never "no". To say "none", the user picks an explicit
value: ``False`` for a bool, ``0`` for a count, the option "없음" for a multichoice, and an
explicit empty list for ``children_birth_years``.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Field:
    key: str
    label: str            # Korean label shown in the form and given to the LLM
    group: str            # key of GROUPS
    type: str             # one of TYPES
    options: tuple[str, ...] = ()
    help: str = ""
    unit: str = ""
    derived: bool = False  # computed by derive(); never stored, never shown in the form


TYPES = frozenset(
    {"int", "money", "bool", "choice", "multichoice", "year", "date", "month", "yearlist", "intlist", "text"}
)

GROUPS: tuple[tuple[str, str], ...] = (
    ("basic", "기본"),
    ("household", "가구"),
    ("housing", "거주·주택"),
    ("work", "일·소득"),
    ("business", "사업자"),
    ("finance", "금융·지출"),
    ("events", "예정된 일"),
    ("focus", "관심사"),
)

SPECIAL_STATUS_OPTIONS = ("농업인", "어업인", "축산업인", "임업인", "국가보훈대상자", "질병·질환자",
                          "다문화가족", "북한이탈주민", "한부모·조손가정")
INCOME_BANDS = ("기준 중위소득 50% 이하", "51~75%", "76~100%", "101~200%", "200% 초과")
EMPLOYEE_TYPES = ("정규직 근로자", "계약직·일용직 근로자")
FREELANCER_TYPE = "프리랜서(3.3% 원천징수)"
BUSINESS_OWNER_TYPES = ("개인사업자", "법인 대표")
# What the member cares about, picked from a list (the benefits app ties them to its categories)
FOCUS_AREAS = ("일자리·취업", "창업·사업", "주거·내 집 마련", "결혼·임신·출산", "육아·보육", "교육·자기계발",
               "건강·의료", "부모님·가족 돌봄", "노후·연금", "생활비 지원", "세금·절세", "금융·저축·대출",
               "문화·여가", "환경·에너지", "안전·법률", "농어촌·귀농", "없음")

FIELDS: tuple[Field, ...] = (
    # --- basic ---
    Field("birth_year", "출생연도", "basic", "year"),
    Field("gender", "성별", "basic", "choice", ("남성", "여성")),
    Field("marital_status", "혼인 상태", "basic", "choice", ("미혼", "기혼", "사실혼", "이혼", "사별")),
    Field("disabled_self", "본인 장애 등록 여부", "basic", "bool"),
    Field("military", "병역", "basic", "choice", ("해당 없음", "미필", "복무 중", "군필", "면제")),
    Field(
        "special_status",
        "가구에 해당하는 것",
        "basic",
        "multichoice",
        (*SPECIAL_STATUS_OPTIONS, "없음"),
        help="본인이나 가족 중 해당하는 것을 모두 선택. 없으면 '없음'",
    ),
    # --- household ---
    Field("householder", "세대주 여부", "household", "choice", ("세대주", "세대원")),
    Field("household_size", "가구원 수", "household", "int", help="본인을 포함한 수", unit="명"),
    Field("spouse_birth_year", "배우자 출생연도", "household", "year"),
    Field("spouse_has_income", "배우자 소득 여부", "household", "bool", help="배우자에게 근로·사업 등 소득이 있는지"),
    Field("spouse_annual_income", "배우자 연 소득(세전)", "household", "money", unit="원"),
    Field(
        "children_birth_years",
        "자녀 출생연도",
        "household",
        "yearlist",
        help="쉼표로 구분. 자녀가 없으면 '자녀 없음'을 선택",
    ),
    Field(
        "dependent_parents_count",
        "부양하는 부모·조부모 수",
        "household",
        "int",
        help="생계를 같이하거나 실제로 부양 중인 직계존속",
        unit="명",
    ),
    Field("disabled_family", "부양가족 중 장애인 여부", "household", "bool"),
    Field("dependents_note", "그 밖의 부양가족 메모", "household", "text", help="나이, 소득, 동거 여부 등"),
    Field(
        "income_band",
        "가구 소득 수준",
        "household",
        "choice",
        INCOME_BANDS,
        help="가구 월소득 합계를 그해 기준 중위소득과 비교한 구간. 모르면 비워 두세요",
    ),
    Field("expecting_child", "임신 중이거나 출산 예정", "household", "bool"),
    Field("expected_birth_month", "출산 예정 월", "household", "month"),
    # --- housing ---
    Field("region_sido", "사는 곳(시·도)", "housing", "text", help="예: 경기도"),
    Field("region_sigungu", "사는 곳(시·군·구)", "housing", "text", help="예: 고양시 일산동구"),
    Field(
        "housing_type",
        "주거 형태",
        "housing",
        "choice",
        ("자가", "전세", "월세", "가족 소유 주택 무상 거주", "기숙사·기타"),
        help="보증금이 있는 월세는 월세",
    ),
    Field("houses_owned", "세대가 보유한 주택 수", "housing", "int", help="무주택이면 0", unit="채"),
    Field("homeless_years", "무주택 기간", "housing", "int", unit="년"),
    Field("monthly_rent", "월세액(월)", "housing", "money", unit="원"),
    Field("lease_deposit", "임차 보증금", "housing", "money", unit="원"),
    Field("rent_address_registered", "임차 주택 전입신고 여부", "housing", "bool"),
    Field("housing_subscription_account", "주택청약종합저축 가입 여부", "housing", "bool"),
    Field("housing_subscription_paid", "올해 주택청약 납입액", "housing", "money", unit="원"),
    # --- work ---
    Field(
        "employment_types",
        "일하는 형태",
        "work",
        "multichoice",
        (*EMPLOYEE_TYPES, FREELANCER_TYPE, *BUSINESS_OWNER_TYPES, "무직·구직 중", "학생", "은퇴"),
        help="해당하는 것을 모두 선택",
    ),
    Field("total_salary", "올해 총급여", "work", "money", help="세전 연봉에서 비과세 소득을 뺀 금액", unit="원"),
    Field("business_revenue", "올해 예상 사업 매출", "work", "money", help="수입금액", unit="원"),
    Field("business_income", "올해 예상 사업소득금액", "work", "money", help="매출에서 경비를 뺀 금액", unit="원"),
    Field("other_income_note", "그 밖의 소득 메모", "work", "text", help="금융, 임대, 연금, 기타소득"),
    Field("sme_employee", "중소기업 재직 여부", "work", "bool"),
    Field("job_start_date", "현 직장 입사일", "work", "date"),
    Field("job_changed_this_year", "올해 이직·퇴사 여부", "work", "bool"),
    # --- business ---
    Field("biz_type", "업종", "business", "text"),
    Field("biz_tax_type", "과세 유형", "business", "choice", ("일반과세자", "간이과세자", "면세사업자")),
    Field("biz_open_date", "개업일", "business", "date"),
    Field("biz_employees", "상시근로자 수", "business", "int", help="없으면 0", unit="명"),
    Field("biz_bookkeeping", "장부 방식", "business", "choice", ("복식부기", "간편장부", "장부 없음(추계)", "모름")),
    # --- finance ---
    Field(
        "loans",
        "보유 대출",
        "finance",
        "multichoice",
        ("주택담보대출", "전세자금대출", "신용대출", "학자금대출", "사업자대출", "없음"),
    ),
    Field("mortgage_interest_paid", "올해 주택담보대출 이자 상환액", "finance", "money", unit="원"),
    Field("lease_loan_repaid", "올해 전세자금대출 원리금 상환액", "finance", "money", unit="원"),
    Field("pension_savings_paid", "올해 연금저축 납입액", "finance", "money", unit="원"),
    Field("irp_paid", "올해 IRP 납입액", "finance", "money", help="퇴직연금 계좌에 본인이 넣은 금액", unit="원"),
    Field("isa_account", "ISA 가입 여부", "finance", "bool"),
    Field("yellow_umbrella", "노란우산공제 가입 여부", "finance", "bool"),
    Field("yellow_umbrella_paid", "올해 노란우산공제 납입액", "finance", "money", unit="원"),
    Field(
        "card_spend_total",
        "올해 카드 등 사용액",
        "finance",
        "money",
        help="신용카드, 체크카드, 현금영수증 합계",
        unit="원",
    ),
    Field("medical_expenses", "올해 의료비 본인 부담액", "finance", "money", unit="원"),
    Field("education_expenses", "올해 교육비", "finance", "money", unit="원"),
    Field("protection_insurance_paid", "올해 보장성 보험료", "finance", "money", unit="원"),
    Field("donations_paid", "올해 기부금", "finance", "money", help="고향사랑기부금 제외", unit="원"),
    Field("hometown_donation_paid", "올해 고향사랑기부금", "finance", "money", unit="원"),
    # --- events ---
    Field(
        "planned_events",
        "예정된 일",
        "events",
        "multichoice",
        ("결혼", "출산", "이사", "주택 구입", "전세·월세 계약", "이직·퇴사", "창업", "폐업", "은퇴", "없음"),
        help="앞으로 1~2년 안에 예정된 것",
    ),
    Field("planned_events_note", "시기와 내용 메모", "events", "text"),
    # --- focus ---
    Field("focus_areas", "관심 분야", "focus", "multichoice", FOCUS_AREAS, help="여러 개 골라도 돼요"),
    Field("focus_note", "그 밖의 관심사", "focus", "text", help="목록에 없는 것을 자유롭게 적기"),
    # --- derived (computed by derive) ---
    Field("age", "연말 기준 만 나이", "basic", "int", derived=True),
    Field("has_spouse", "배우자 유무", "household", "bool", derived=True),
    Field("spouse_age", "배우자 나이(연말 기준)", "household", "int", derived=True),
    Field("children_count", "자녀 수", "household", "int", derived=True),
    Field("children_ages", "자녀 나이(연말 기준)", "household", "intlist", derived=True),
    Field("youngest_child_age", "막내 자녀 나이(연말 기준)", "household", "int", derived=True),
    Field("is_employee", "근로소득자 여부", "work", "bool", derived=True),
    Field("is_freelancer", "프리랜서 여부", "work", "bool", derived=True),
    Field("is_business_owner", "사업자 여부", "work", "bool", derived=True),
    Field("is_homeless", "무주택 세대 여부", "housing", "bool", derived=True),
    Field("is_householder", "세대주 여부(참/거짓)", "household", "bool", derived=True),
    Field("pays_monthly_rent", "월세 거주 여부", "housing", "bool", derived=True),
)

FIELD_BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}
INPUT_FIELDS: tuple[Field, ...] = tuple(f for f in FIELDS if not f.derived)

# The family's fields (DESIGN 4 "가족"): one answer for everyone in the household, stored once in
# the family's database and part of every member's profile. Fields whose answer depends on whose
# view it is (spouse, dependants, years without a house, a subscription account) stay personal.
HOUSEHOLD_KEYS: frozenset[str] = frozenset({
    "special_status", "household_size", "children_birth_years", "income_band", "expecting_child",
    "expected_birth_month", "region_sido", "region_sigungu", "housing_type", "houses_owned",
    "monthly_rent", "lease_deposit", "rent_address_registered",
})
PERSONAL_FIELDS: tuple[Field, ...] = tuple(f for f in INPUT_FIELDS if f.key not in HOUSEHOLD_KEYS)
# A member's benefits are searched only from this share of their personal fields on (the owner's
# rule of 2026-12-08: "30프로 이상 입력되지 않으면 혜택찾기는 하지마", for anyone in the family).
BENEFIT_MIN_SHARE = 0.3

assert len(FIELD_BY_KEY) == len(FIELDS), "duplicate profile field key"
assert HOUSEHOLD_KEYS <= {f.key for f in INPUT_FIELDS}, "unknown household field"
assert all(f.type in TYPES for f in FIELDS), "unknown profile field type"
assert all(f.group in dict(GROUPS) for f in FIELDS), "unknown profile field group"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_INT_RE = re.compile(r"^-?\d+$")
_TRUE_WORDS = {"true", "1", "yes", "y", "예", "네", "있음"}
_FALSE_WORDS = {"false", "0", "no", "n", "아니오", "아니요", "없음"}
MAX_TEXT_CHARS = 2000


def _to_int(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("숫자를 입력하세요")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != int(value):
            raise ValueError("정수를 입력하세요")
        return int(value)
    if isinstance(value, str):
        s = value.replace(",", "").replace("_", "").replace(" ", "")
        if not _INT_RE.match(s):
            raise ValueError("숫자를 입력하세요")
        return int(s)
    raise ValueError("숫자를 입력하세요")


def _to_year(value: Any) -> int:
    n = _to_int(value)
    if not 1900 <= n <= 2100:
        raise ValueError("연도를 네 자리로 입력하세요")
    return n


def validate_value(key: str, value: Any) -> Any:
    """Coerce and validate one input value. Returns None when the value means "unknown".

    Raises KeyError for an unknown key and ValueError (Korean message) for a bad value.
    """
    f = FIELD_BY_KEY[key]
    if f.derived:
        raise ValueError("직접 입력할 수 없는 값입니다")
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None

    t = f.type
    if t in ("int", "money"):
        n = _to_int(value)
        if n < 0:
            raise ValueError("0 이상의 숫자를 입력하세요")
        return n
    if t == "year":
        return _to_year(value)
    if t == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            s = value.strip().lower()
            if s in _TRUE_WORDS:
                return True
            if s in _FALSE_WORDS:
                return False
        raise ValueError("예 또는 아니오를 선택하세요")
    if t == "choice":
        if value not in f.options:
            raise ValueError("목록에 있는 값을 선택하세요")
        return value
    if t == "multichoice":
        if isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
        if not isinstance(value, (list, tuple)):
            raise ValueError("목록에 있는 값을 선택하세요")
        if any(v not in f.options for v in value):
            raise ValueError("목록에 있는 값을 선택하세요")
        picked = [o for o in f.options if o in value]
        return picked or None
    if t == "date":
        if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
            raise ValueError("날짜를 YYYY-MM-DD 형식으로 입력하세요")
        try:
            date.fromisoformat(value.strip())
        except ValueError as e:
            raise ValueError("없는 날짜입니다") from e
        return value.strip()
    if t == "month":
        if not isinstance(value, str) or not _MONTH_RE.match(value.strip()):
            raise ValueError("월을 YYYY-MM 형식으로 입력하세요")
        return value.strip()
    if t == "yearlist":
        # An explicit empty list is a real value: "none". Only None or "" mean unknown.
        if isinstance(value, str):
            value = [v for v in re.split(r"[,\s]+", value.strip()) if v]
        if not isinstance(value, (list, tuple)):
            raise ValueError("연도를 쉼표로 구분해 입력하세요")
        return sorted(_to_year(v) for v in value)
    if t == "text":
        if not isinstance(value, str):
            raise ValueError("글자를 입력하세요")
        s = value.strip()
        if len(s) > MAX_TEXT_CHARS:
            raise ValueError(f"{MAX_TEXT_CHARS}자 이내로 입력하세요")
        return s
    raise ValueError("지원하지 않는 형식입니다")


def derive(profile: dict[str, Any], *, as_of: date) -> dict[str, Any]:
    """Return the profile plus derived fields. A derived field is added only when its inputs are known.

    Ages are "age at the end of the as_of year", which is how Korean tax rules count them.
    """
    out = dict(profile)

    birth_year = profile.get("birth_year")
    if isinstance(birth_year, int):
        out["age"] = as_of.year - birth_year

    marital = profile.get("marital_status")
    if marital is not None:
        out["has_spouse"] = marital in ("기혼", "사실혼")

    spouse_birth_year = profile.get("spouse_birth_year")
    if isinstance(spouse_birth_year, int) and out.get("has_spouse") is not False:
        out["spouse_age"] = as_of.year - spouse_birth_year

    kids = profile.get("children_birth_years")
    if kids is not None:
        ages = sorted(as_of.year - y for y in kids)
        out["children_count"] = len(ages)
        out["children_ages"] = ages
        if ages:
            out["youngest_child_age"] = ages[0]

    employment = profile.get("employment_types")
    if employment is not None:
        kinds = set(employment)
        out["is_employee"] = bool(kinds & set(EMPLOYEE_TYPES))
        out["is_freelancer"] = FREELANCER_TYPE in kinds
        out["is_business_owner"] = bool(kinds & set(BUSINESS_OWNER_TYPES))

    houses = profile.get("houses_owned")
    if isinstance(houses, int):
        out["is_homeless"] = houses == 0

    householder = profile.get("householder")
    if householder is not None:
        out["is_householder"] = householder == "세대주"

    housing = profile.get("housing_type")
    if housing is not None:
        out["pays_monthly_rent"] = housing == "월세"

    return out


def completeness(profile: dict[str, Any]) -> dict[str, Any]:
    """How much of the personal part of a profile is filled: {filled, total, percent, enough}.
    The household fields do not count (someone else may have filled them)."""
    total = len(PERSONAL_FIELDS)
    filled = sum(1 for f in PERSONAL_FIELDS if profile.get(f.key) is not None)
    least = math.ceil(BENEFIT_MIN_SHARE * total - 1e-9)  # fields needed for 30%
    return {"filled": filled, "total": total, "percent": int(100 * filled / total) if total else 0,
            "least": least, "enough": total > 0 and filled >= least, "needed": max(0, least - filled)}


def unknown_keys(profile: dict[str, Any]) -> list[str]:
    """Input fields the user has not filled in."""
    return [f.key for f in INPUT_FIELDS if f.key not in profile]


def describe_for_llm() -> str:
    """One line per field, used inside prompts so the model only uses known keys."""
    lines = []
    for f in FIELDS:
        parts = [f"- {f.key} ({f.type}): {f.label}"]
        if f.options:
            parts.append("선택지: " + ", ".join(f.options))
        if f.unit:
            parts.append("단위: " + f.unit)
        if f.derived:
            parts.append("파생값")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def profile_for_llm(profile: dict[str, Any], *, as_of: date) -> list[dict[str, Any]]:
    """Known values (input and derived) as [{key, label, value}], in dictionary order."""
    full = derive(profile, as_of=as_of)
    return [{"key": f.key, "label": f.label, "value": full[f.key]} for f in FIELDS if f.key in full]

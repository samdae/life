"""정부24 catalog: the facts of one service that the screen reads. Which province and city a local service
is for (from its agency) and which condition codes it is marked with. No database, no LLM.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import re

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


def squash(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def sido_key(text: str | None) -> str | None:
    """Canonical key of the province a name starts with ('경기도 고양시' -> '경기')."""
    s = squash(text)
    for name, key in _SIDO_NAMES:
        if s.startswith(name):
            return key
    return None


def _split_sigungu(agency: str) -> tuple[str | None, str | None]:
    parts = (agency or "").split(maxsplit=1)
    if len(parts) < 2:
        return sido_key(agency), None
    return sido_key(parts[0]), squash(parts[1]) or None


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

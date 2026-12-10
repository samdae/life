"""How shown items are laid out, and which are left out. Pure code: no LLM, no database.

Lists read in two levels. First how useful an item is (a tier, from the verdict and the grade),
then what it is about (a category: the 정부24 서비스분야, or the domain for items that have none,
such as tax rules). Two kinds of item are not shown at all: ones whose content is not settled
yet (a government proposal, an item marked unconfirmed) and 정부24 services whose application
period names a year and has ended. Both come back by themselves when the item changes, because
a new version is judged again.

Used by the app's pages (views.py and routes.py; no LLM client behind it) and by brief.py.

docs/impl/32-apps-benefits-pipeline.md
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Callable, Iterable

# --- categories ----------------------------------------------------------------------------------

# 정부24 서비스분야, in the order 정부24 lists them.
FIELDS = ("생활안정", "주거·자립", "보육·교육", "고용·창업", "보건·의료", "행정·안전", "임신·출산",
          "보호·돌봄", "문화·환경", "농림축산어업")
DOMAIN_CATEGORIES = {"tax": "세금", "realestate": "부동산·대출", "business": "사업자"}
OTHER_CATEGORY = "기타"
CATEGORY_ORDER = tuple(DOMAIN_CATEGORIES.values()) + FIELDS + (OTHER_CATEGORY,)


def category_of(item: dict | None) -> str:
    """세금 (and the other domains) by domain; a 정부24 service by its 서비스분야."""
    if not item:
        return OTHER_CATEGORY
    if item.get("domain") in DOMAIN_CATEGORIES:
        return DOMAIN_CATEGORIES[item["domain"]]
    field = (((item.get("body") or {}).get("catalog") or {}).get("field") or "").strip()
    return field or OTHER_CATEGORY


def _category_rank(name: str) -> int:
    return CATEGORY_ORDER.index(name) if name in CATEGORY_ORDER else len(CATEGORY_ORDER)


def group_by_category(rows: Iterable, category: Callable[[object], str]) -> list[dict]:
    """[{'name', 'rows'}], the biggest category first (ties in CATEGORY_ORDER). Rows keep their
    order inside a category."""
    groups: dict[str, list] = {}
    for row in rows:
        groups.setdefault(category(row), []).append(row)
    names = sorted(groups, key=lambda n: (-len(groups[n]), _category_rank(n), n))
    return [{"name": n, "rows": groups[n]} for n in names]


# --- tiers ---------------------------------------------------------------------------------------

TIERS = (
    {"id": "mine", "title": "나한테 해당하는 것", "hint": "", "folded": False},
    {"id": "maybe", "title": "해당할 수도 있는 것", "hint": "조건이 애매해서 직접 확인해 봐야 해요",
     "folded": False},
    {"id": "worth", "title": "챙겨볼 만한 것", "hint": "내 조건에 맞거나, 돈·건강·관심사와 닿는 것",
     "folded": False},
    {"id": "reference", "title": "참고", "hint": "누구나 받는 것, 지금 내 상황과 덜 맞는 것",
     "folded": True},
)
TIER_IDS = tuple(t["id"] for t in TIERS)


def tier_of(verdict: str | None, grade: int | None) -> str:
    """Grade 3 is 참고 whatever the verdict. Otherwise 불확실 is 'maybe', and 해당 is 'mine' at
    grade 1 (or not graded yet, which the notify count also treats as grade 1), else 'worth'."""
    if grade == 3:
        return "reference"
    if verdict == "불확실":
        return "maybe"
    if grade in (1, None):
        return "mine"
    return "worth"


# --- left out ------------------------------------------------------------------------------------

UNSETTLED = "확정 안 됨"
PERIOD_ENDED = "신청 기한 지남"
LEFT_OUT_REASONS = (PERIOD_ENDED, UNSETTLED)


def unsettled(item: dict) -> bool:
    """The content itself is not decided: a proposal (예고) or an item marked unconfirmed."""
    return item.get("status") == "예고" or not item.get("confirmed", True)


# A date that names its year: 2026.3.31 / 2026-03-31 / 2026년 3월 31일 / 2026. 3월 / 2026.03
_DATE = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})(?:\s*[.\-/월]\s*(?:(\d{1,2})\s*(?:일|\.)?)?)?")
# What may stand around the dates of a plain period. Anything else (a condition, an event to
# count from) means the text is not a period we can read.
_FILLER = re.compile(r"부터|까지|마감|신청|접수|기간|모집|중순|초순|하순|[\s~∼\-–—.,:()]")
_OPEN_END = re.compile(r"(~|∼|부터|-)\s*$")


def period_end(text: str | None) -> str | None:
    """The last day of an application period written with its year ('2026.01.01~2026.12.31',
    '2026. 3월'), or None when the text is not such a period ('상시신청', '11월', '사업공고에 따름',
    '2026.1.1부터', '채취일로부터 6개월 (2025.1.1. 이후 채취한 자)')."""
    s = (text or "").strip()
    dates = list(_DATE.finditer(s))
    if not dates or _FILLER.sub("", _DATE.sub(" ", s)):
        return None
    if len(dates) == 1 and ("부터" in s or _OPEN_END.search(s)):
        return None  # a start with no end
    ends = []
    for m in dates:
        year, month = int(m.group(1)), int(m.group(2))
        if not 1 <= month <= 12:
            return None
        last = calendar.monthrange(year, month)[1]
        day = int(m.group(3)) if m.group(3) else last
        if not 1 <= day <= last:
            return None
        ends.append(date(year, month, day).isoformat())
    return max(ends)


def period_ended(item: dict, day: str) -> bool:
    """A step's application period (the 정부24 신청기한 text) names its year and is over. Dated
    steps are left to lifecycle.py, which knows when a past date still matters."""
    body = item.get("body") or {}
    texts = [a.get("due_text") for a in body.get("actions") or [] if not a.get("due") and a.get("due_text")]
    if not texts:
        return False
    ends = [period_end(t) for t in texts]
    if any(e is None for e in ends):
        return False
    return max(ends) < day


def left_out_reason(item: dict | None, day: str) -> str | None:
    if not item:
        return None
    if period_ended(item, day):
        return PERIOD_ENDED
    if unsettled(item):
        return UNSETTLED
    return None


# --- the first state button ----------------------------------------------------------------------


def use_action(tags: dict | None) -> dict:
    """The first button on a card: {'state', 'label', 'again', 'note'}. 'again' means it comes
    back a year later. What the item is (classify.py kind) decides the word, how it is used
    (pattern) decides the state."""
    tags = tags or {}
    kind, pattern = tags.get("kind"), tags.get("pattern")
    yearly = pattern == "yearly"
    if kind == "other":  # a rule or notice to know: nothing to apply for
        note = "확인했다고 표시했어요." + (" 내년 이맘때 다시 보여드려요." if yearly else "")
        return {"state": "done", "label": "확인함", "again": yearly, "note": note}
    if kind == "duty":
        if yearly:
            return {"state": "done", "label": "올해 함", "again": True, "note": None}
        if pattern == "ongoing":
            return {"state": "done", "label": "하고 있어요", "again": False,
                    "note": "하고 있다고 표시했어요."}
        return {"state": "done", "label": "했어요", "again": False, "note": "했다고 표시했어요."}
    if pattern == "repeat":
        return {"state": "using", "label": "쓰는 중", "again": False, "note": None}
    if pattern == "ongoing":
        return {"state": "using", "label": "받는 중", "again": False, "note": None}
    if yearly:
        return {"state": "done", "label": "올해 함", "again": True, "note": None}
    return {"state": "done", "label": "신청함", "again": False, "note": "신청했다고 표시했어요."}

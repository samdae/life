"""Grade facts and use pattern of a shown benefit. docs/impl/32-apps-benefits-pipeline.md

About half of what the judge shows is the same for everybody, and job programs pass on age
alone. The fast model marks facts only (why the person gets it, money, health, kind, interest)
and the code computes the grade from them: asking a model "is this important" drifts from call
to call, facts drift less. The same call gives the use pattern ("applied" fits a one-off step,
not a benefit used again and again for a while). The judge prompt and its output stay as they
are, so verdicts made before this existed need no new judging.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date
from typing import Iterable

from life.core import config
from life.core.db import kv
from life.apps.benefits.repo import member as benefit_repo
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import (Budget, BudgetExhausted, LLMError, LLMOutputError, LLMProvider,
                               LLMQuotaError, load_schema, render_prompt)
from life.apps.benefits.pipeline.match import is_valid
from life.apps.benefits.pipeline.triage import _cut, profile_lines

log = logging.getLogger("life.pipeline")

PATTERNS = ("once", "repeat", "yearly", "ongoing")
BASES = ("mine", "anyone")
HEALTH = ("benefit", "desk", "none")
KINDS = ("support", "duty", "job", "program", "counsel", "facility", "other")
KIND_LABELS = {"support": "받는 혜택", "duty": "해야 할 일", "job": "일자리", "program": "교육·체험",
               "counsel": "상담·안내", "facility": "시설 이용", "other": "그 밖"}
HIDEABLE_KINDS = ("job", "program", "counsel", "facility", "other")
SHOWN_VERDICTS = ("해당", "불확실")
SUMMARY_CHARS = 160
AUDIENCE_CHARS = 160
BENEFIT_CHARS = 400
APPLY_CHARS = 300
INTEREST_CHARS = 300
SEEKING_WORK = "무직·구직 중"
LEAVING_JOB = "이직·퇴사"
_HIDDEN_KEY = "hidden_kinds"

_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def normalize_until(value: str | None) -> str | None:
    """'YYYY-MM-DD' when it is a real date, 'YYYY-MM' as the last day of that month, else None."""
    s = (value or "").strip()
    m = _DAY_RE.match(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    m = _MONTH_RE.match(s)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12 and 1900 <= year <= 2100:
            return date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    return None


# --- grade (pure code) -------------------------------------------------------------------------


def job_seeking(profile: dict) -> bool | None:
    """Whether the person looks for work. None when how they work is unknown."""
    planned = profile.get("planned_events") or []
    work = profile.get("employment_types")
    if SEEKING_WORK in (work or []) or LEAVING_JOB in planned:
        return True
    if work is None:
        return None
    return False


# The profile's 관심 분야 (fields.FOCUS_AREAS) and the benefit categories (arrange.category_of) they
# take in: a benefit in one of them is of interest, whatever the model said.
FOCUS_CATEGORIES = {
    "일자리·취업": ("고용·창업",), "창업·사업": ("고용·창업", "사업자"),
    "주거·내 집 마련": ("주거·자립", "부동산·대출"), "결혼·임신·출산": ("임신·출산",),
    "육아·보육": ("보육·교육",), "교육·자기계발": ("보육·교육",), "건강·의료": ("보건·의료",),
    "부모님·가족 돌봄": ("보호·돌봄",), "생활비 지원": ("생활안정",), "세금·절세": ("세금",),
    "금융·저축·대출": ("부동산·대출",), "문화·여가": ("문화·환경",), "환경·에너지": ("문화·환경",),
    "안전·법률": ("행정·안전",), "농어촌·귀농": ("농림축산어업",),
}


def focus_categories(profile: dict) -> set[str]:
    return {c for area in profile.get("focus_areas") or [] for c in FOCUS_CATEGORIES.get(area, ())}


def interest_of(tags: dict, profile: dict | None, category: str | None) -> bool:
    """The model tied it to what the member cares about, or it is in a 관심 분야 they picked."""
    return bool(tags.get("interest")) or bool(category and profile and category in focus_categories(profile))


def grade_of(tags: dict | None, profile: dict, hidden: Iterable[str] = (),
             category: str | None = None) -> int | None:
    """1 (mine and money/health/interest), 2 (one of them), 3 (the rest); None without tags.
    `category`: the benefit's (arrange.category_of), for the profile's 관심 분야."""
    if not tags:
        return None
    kind = tags.get("kind")
    if kind in set(hidden):
        return 3
    if kind == "job" and job_seeking(profile) is False:
        return 3
    mine = tags.get("basis") == "mine"
    strong = (bool(tags.get("money")) or tags.get("health") == "benefit"
              or interest_of(tags, profile, category))
    if mine and strong:
        return 1
    if mine or strong:
        return 2
    return 3


def chips_of(tags: dict | None, profile: dict | None = None, category: str | None = None) -> list[str]:
    if not tags:
        return []
    out = []
    if tags.get("basis") == "mine":
        out.append("내 조건")
    if tags.get("money"):
        out.append("돈")
    if tags.get("health") == "benefit":
        out.append("건강")
    if interest_of(tags, profile, category):
        out.append("관심사")
    return out


def hidden_kinds(me_conn) -> list[str]:
    raw = kv.get(me_conn, _HIDDEN_KEY)
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        value = []
    if not isinstance(value, list):
        return []
    return [k for k in HIDEABLE_KINDS if k in value]


def set_kind_hidden(me_conn, kind: str, hidden: bool) -> list[str]:
    if kind not in HIDEABLE_KINDS:
        raise ValueError(f"unknown kind: {kind}")
    now = set(hidden_kinds(me_conn))
    if hidden:
        now.add(kind)
    else:
        now.discard(kind)
    out = [k for k in HIDEABLE_KINDS if k in now]
    kv.set(me_conn, _HIDDEN_KEY, json.dumps(out))
    return out


# --- the fast-model pass -----------------------------------------------------------------------


def card_of(item: dict, match: dict) -> dict:
    """What the fast model sees of one item."""
    body = item["body"]
    out = {"key": item["key"], "title": item["title"]}
    cat = body.get("catalog") or {}
    if cat.get("support_type"):
        out["type"] = cat["support_type"]
    if cat.get("agency"):
        out["agency"] = cat["agency"]
    out["summary"] = _cut(item["summary"], SUMMARY_CHARS)
    audience = _cut(body.get("audience"), AUDIENCE_CHARS)
    if audience and audience != out["summary"]:
        out["for"] = audience
    benefit = _cut((body.get("benefit") or {}).get("text"), BENEFIT_CHARS)
    if benefit:
        out["benefit"] = benefit
    steps = []
    for action in body.get("actions") or []:
        text = (action.get("text") or "").strip()
        if action.get("due_text"):
            text += f" ({action['due_text']})"
        if text:
            steps.append(text)
    apply = _cut(" / ".join(steps), APPLY_CHARS)
    if apply:
        out["apply"] = apply
    if match.get("headline"):
        out["mine"] = match["headline"]
    return out


def interests_text(profile: dict) -> str:
    parts = []
    areas = [a for a in profile.get("focus_areas") or [] if a != "없음"]
    if areas:
        parts.append(f"- 관심 분야: {', '.join(areas)}")
    if profile.get("focus_note"):
        parts.append(f"- 그 밖의 관심사: {_cut(profile['focus_note'], INTEREST_CHARS)}")
    planned = [p for p in profile.get("planned_events") or [] if p != "없음"]
    if planned:
        parts.append(f"- 예정된 일: {', '.join(planned)}")
    if profile.get("planned_events_note"):
        parts.append(f"- 예정된 일 메모: {_cut(profile['planned_events_note'], INTEREST_CHARS)}")
    return "\n".join(parts) if parts else "없음"


def _candidates(policy_conn, me_conn, profile: dict, as_of: date) -> list[tuple[dict, dict]]:
    out = []
    for item in policy_repo.list_items(policy_conn):
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        if (match is None or match["verdict"] not in SHOWN_VERDICTS or match.get("tags")
                or not is_valid(match, profile, as_of)):
            continue
        out.append((item, match))
    out.sort(key=lambda pair: (pair[1]["importance"], pair[0]["id"]))
    return out


def _clean(res: dict) -> dict | None:
    if (res.get("pattern") not in PATTERNS or res.get("basis") not in BASES
            or res.get("health") not in HEALTH or res.get("kind") not in KINDS):
        return None
    return {"pattern": res["pattern"], "how": (res.get("how") or "").strip(),
            "until": normalize_until(res.get("until")),
            "until_text": (res.get("until_text") or "").strip(),
            "basis": res["basis"], "money": bool(res.get("money")), "health": res["health"],
            "kind": res["kind"], "interest": bool(res.get("interest"))}


def classify_shown(policy_conn, me_conn, provider: LLMProvider, *, budget: Budget,
                   as_of: date | None = None, stats: dict | None = None) -> int:
    """Give the shown verdicts that have none their tags. Returns the number tagged."""
    as_of = as_of or config.today_local()
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        return 0
    todo = _candidates(policy_conn, me_conn, profile, as_of)
    if not todo:
        return 0
    size = max(1, config.settings().classify_batch)
    schema = load_schema("classify")
    lines = profile_lines(profile, as_of)
    interests = interests_text(profile)
    tagged = 0
    for start in range(0, len(todo), size):
        batch = todo[start:start + size]
        prompt = render_prompt("classify", today=as_of.isoformat(), profile_lines=lines,
                               interests=interests,
                               items_json=json.dumps([card_of(i, m) for i, m in batch], ensure_ascii=False))
        stop = None
        try:
            budget.spend()
            result = provider.run("classify", prompt, schema=schema, tier="normal")
        except BudgetExhausted:
            stop = "budget"
        except LLMQuotaError:
            stop = "quota"
        except LLMOutputError:
            log.warning("classify batch gave no usable output; skipped")
            continue
        except LLMError:
            log.warning("classify: LLM run failed; stopping")
            stop = "llm_error"
        if stop is not None:
            if stats is not None:
                stats["stopped"] = stats.get("stopped") or stop
            break
        by_key = {item["key"]: match for item, match in batch}
        for res in result.data.get("results", []):
            match = by_key.get(res.get("item_key"))
            tags = _clean(res) if match is not None else None
            if tags is None:
                continue
            by_key.pop(res["item_key"], None)
            benefit_repo.set_match_tags(me_conn, match["id"], tags)
            tagged += 1
    return tagged

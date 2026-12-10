"""The profile as the templates draw it: one input per field, the groups of the form and how far it is filled.
Used by the profile page (assistant/profile), the judging questions (apps/benefits) and 설정."""

from __future__ import annotations

import json
from typing import Any

from life.core.profile import fields
from life.core.profile import repo as profile_repo
from life.core.web import fmt


def field_view(f: fields.Field, value: Any) -> dict:
    """Everything a template needs to draw one input and to tell later whether it changed."""
    display = ""
    if value is not None:
        if f.type == "money":
            display = fmt.group_int(value)
        elif f.type in ("yearlist", "intlist"):
            display = ", ".join(str(v) for v in value)
        elif f.type not in ("multichoice", "bool"):
            display = str(value)
    return {
        "key": f.key, "label": f.label, "type": f.type, "options": list(f.options),
        "help": f.help, "unit": f.unit, "value": value, "display": display,
        # as the page's script writes the value it reads (JSON.stringify), so an untouched input compares equal
        "initial_json": json.dumps(value, ensure_ascii=False, separators=(",", ":")),
        "bool_choice": "" if value is None else ("true" if value else "false"),
        "none_checked": f.type == "yearlist" and value == [],
        "children_toggle": f.key == "children_birth_years",
        "household": f.key in fields.HOUSEHOLD_KEYS,
    }


def share_of(me_conn) -> dict:
    """fields.completeness() of the member's profile, with the 30% as a whole number."""
    return {**fields.completeness(profile_repo.get_profile(me_conn)),
            "least_percent": round(fields.BENEFIT_MIN_SHARE * 100)}


def share_text(share: dict) -> str:
    """One line on the 30% rule (DESIGN 4 "가족") for a fields.completeness() result."""
    least = round(fields.BENEFIT_MIN_SHARE * 100)
    if share["enough"]:
        return "혜택을 찾고 있어요. 더 채울수록 판정이 정확해져요."
    return f"{least}%부터 혜택을 찾아요. {share['needed']}개만 더 채우면 돼요."


def profile_groups(profile: dict) -> list[dict]:
    groups = []
    for key, label in fields.GROUPS:
        views = [field_view(f, profile.get(f.key)) for f in fields.INPUT_FIELDS if f.group == key]
        if views:
            filled = sum(1 for v in views if v["value"] is not None)
            groups.append({"key": key, "label": label, "fields": views,
                           "filled": filled, "total": len(views)})
    return groups

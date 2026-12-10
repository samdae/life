"""POINT: the watch memo the judge reads. See docs/IMPLEMENTATION.md section 8.4."""

from __future__ import annotations

import json
import logging
from typing import Any

from life.core import config
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.core.llm.provider import (Budget, BudgetExhausted, LLMError, LLMProvider, load_schema,
                               render_prompt)
from life.core.profile import fields

log = logging.getLogger("life.pipeline")


def unknown_fields_text(profile: dict[str, Any]) -> str:
    lines = [f"- {key}: {fields.FIELD_BY_KEY[key].label}" for key in fields.unknown_keys(profile)]
    return "\n".join(lines) if lines else "없음"


def profile_json_text(profile: dict[str, Any]) -> str:
    return json.dumps(fields.profile_for_llm(profile, as_of=config.today_local()),
                      ensure_ascii=False)


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "없음"
    return str(value)


def plain_profile_list(profile: dict[str, Any]) -> str:
    lines = [f"- {f.label}: {_format_value(profile[f.key])}"
             for f in fields.INPUT_FIELDS if f.key in profile]
    return "\n".join(lines)


def ensure_point(me_conn, provider: LLMProvider, *, budget: Budget) -> str:
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        return ""
    phash = profile_repo.profile_hash(me_conn)
    stored = benefit_repo.get_point(me_conn, phash)
    if stored is not None:
        return stored
    try:
        budget.spend()
        prompt = render_prompt("point", today=config.today_local().isoformat(),
                               profile_json=profile_json_text(profile),
                               unknown_fields=unknown_fields_text(profile))
        result = provider.run("point", prompt, schema=load_schema("point"), tier="smart")
        text = (result.data.get("point_md") or "").strip()
        if not text:
            raise LLMError("empty point")
    except (LLMError, BudgetExhausted) as exc:
        log.warning("point generation failed (%s); using a plain list", type(exc).__name__)
        return plain_profile_list(profile)
    benefit_repo.save_point(me_conn, phash, text)
    return text

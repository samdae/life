"""First look at catalog items with the fast model. docs/impl/32-apps-benefits-pipeline.md

The code screen (pipeline/catalog_screen.py) leaves a few hundred services for a household. Reading
every one of them in full with the smart model would cost more than a day's tokens, so the fast
model first sees only the title, the agency and a line on who it is for, many at a time, and
drops what plainly does not concern the household. What it keeps goes on to the judge.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date

from life.core import config
from life.apps.benefits.repo import member as benefit_repo
from life.core.llm.provider import (Budget, BudgetExhausted, LLMError, LLMOutputError, LLMProvider,
                               LLMQuotaError, load_schema, render_prompt)
from life.apps.benefits.pipeline import catalog_screen
from life.core.profile import fields
from life.core.profile.eval import deps_unchanged, snapshot_deps

log = logging.getLogger("life.pipeline")

SUMMARY_CHARS = 120
AUDIENCE_CHARS = 160


def _cut(text: str | None, limit: int) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"[○●◦▪■□※]", " ", text or "")).strip()
    return s if len(s) <= limit else s[:limit - 1] + "…"


def brief_of(item: dict) -> dict:
    """What the fast model sees of one catalog item."""
    cat = item["body"].get("catalog") or {}
    out = {"key": item["key"], "title": item["title"], "agency": cat.get("agency")}
    if cat.get("support_type"):
        out["type"] = cat["support_type"]
    out["summary"] = _cut(item["summary"], SUMMARY_CHARS)
    audience = _cut(item["body"].get("audience"), AUDIENCE_CHARS)
    if audience and audience != out["summary"]:
        out["for"] = audience
    return out


def _value(value) -> str:
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "없음"
    return str(value)


def profile_lines(profile: dict, as_of: date) -> str:
    """Known values only, one short line each: the prompt is paid for on every call."""
    rows = fields.profile_for_llm(profile, as_of=as_of)
    # what the member cares about is not a condition of any benefit: classify reads it (interests_text)
    skip = {"dependents_note", "planned_events_note", "focus_areas", "focus_note", "other_income_note"}
    lines = [f"- {r['key']}: {_value(r['value'])}" for r in rows if r["key"] not in skip]
    return "\n".join(lines) if lines else "없음"


def views(item: dict) -> int:
    return int((item["body"].get("catalog") or {}).get("views") or 0)


def triage(me_conn, provider: LLMProvider, items: list[dict], profile: dict, phash: str, as_of: date,
           budget: Budget, stats: dict, *, force: bool = False) -> list[dict]:
    """The catalog items worth judging, most viewed first. Items the fast model rules out get a
    not-applicable verdict at stage 'triage'. Items not looked at yet (budget, errors) are left
    out and wait for the next run. `force` looks at every item again."""
    kept: list[dict] = []
    todo: list[dict] = []
    for item in items:
        t = None if force else benefit_repo.get_triage(me_conn, item["id"], item["current_version"])
        if t is None or not deps_unchanged(t["deps"], profile, as_of=as_of):
            todo.append(item)
        elif t["keep"]:
            kept.append(item)
        else:  # the verdict was cleared (an answer to a question) but the triage still stands
            _drop(me_conn, item, t["why"], t["deps"], phash, stats)
    todo.sort(key=lambda i: (-views(i), i["id"]))
    size = max(1, config.settings().triage_batch)
    schema = load_schema("triage")
    lines = profile_lines(profile, as_of)
    for start in range(0, len(todo), size):
        batch = todo[start:start + size]
        prompt = render_prompt("triage", today=as_of.isoformat(), profile_lines=lines,
                               items_json=json.dumps([brief_of(i) for i in batch], ensure_ascii=False))
        try:
            budget.spend()
        except BudgetExhausted:
            stats["stopped"] = "budget"
            break
        try:
            result = provider.run("triage", prompt, schema=schema, tier="normal")
        except LLMQuotaError:
            stats["stopped"] = "quota"
            break
        except LLMOutputError:
            log.warning("triage batch gave no usable output; skipped")
            continue
        except LLMError:
            log.warning("triage: LLM run failed; stopping")
            stats["stopped"] = "llm_error"
            break
        by_key = {i["key"]: i for i in batch}
        for res in result.data.get("results", []):
            item = by_key.pop(res["item_key"], None)
            if item is None:
                continue
            keys = {k for k in res["used_fields"] if k in fields.FIELD_BY_KEY}
            keys |= catalog_screen.dep_keys((item["body"].get("catalog") or {}).get("facts") or {})
            deps = snapshot_deps(sorted(keys), profile, as_of=as_of)
            why = res["why"].strip() or "간단 검토에서 제외"
            benefit_repo.save_triage(me_conn, item_id=item["id"], item_version=item["current_version"],
                                keep=res["keep"], why=why, deps=deps)
            stats["triaged"] += 1
            if res["keep"]:
                kept.append(item)
            else:
                _drop(me_conn, item, why, deps, phash, stats)
    kept.sort(key=lambda i: (-views(i), i["id"]))
    return kept


def _drop(me_conn, item: dict, why: str, deps: dict, phash: str, stats: dict) -> None:
    benefit_repo.save_match(me_conn, item_id=item["id"], item_version=item["current_version"], profile_hash=phash,
                       verdict="비해당", stage="triage", why=f"간단 검토: {why}", deps=deps, importance=3)
    stats["triaged_out"] += 1

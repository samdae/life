"""Which stored item an extracted item is. Stored items with a like name are the candidates; an exact name
with the same content is the same item without asking, and for the rest one fast-model run (the resolve prompt)
says same, update or different. Nothing is written here.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import json
import logging
from typing import Any

from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import Budget, LLMOutputError, LLMProvider, load_schema, render_prompt

log = logging.getLogger("life.pipeline")

MATCH_THRESHOLD = 0.35
MAX_CANDIDATES = 3


# --- comparison and descriptions -------------------------------------------------------------


def _s(value: Any) -> str:
    return "" if value is None else str(value)


def _comparable(item: dict) -> tuple:
    """Comparable content of an extracted item or a stored item (columns plus body)."""
    body = item.get("body") if isinstance(item.get("body"), dict) else item
    benefit = body.get("benefit") or {}
    conditions = sorted((_s(c.get("field")), _s(c.get("op")), _s(c.get("value_json")), _s(c.get("text")))
                        for c in body.get("conditions") or [])
    actions = sorted((_s(a.get("text")), _s(a.get("due"))) for a in body.get("actions") or [])
    return (_s(item.get("status")), bool(item.get("confirmed")), _s(item.get("effective_from")),
            _s(item.get("effective_to")), _s(item.get("tax_year")), _s(benefit.get("text")),
            _s(benefit.get("rate_text")), _s(benefit.get("limit_text")), tuple(conditions),
            tuple(actions))


def _describe(item: dict, body: dict) -> dict:
    benefit = body.get("benefit") or {}
    return {
        "title": item.get("title"),
        "aliases": list(item.get("aliases") or []),
        "kind": item.get("kind"),
        "summary": item.get("summary"),
        "status": item.get("status"),
        "confirmed": bool(item.get("confirmed")),
        "effective_from": item.get("effective_from"),
        "effective_to": item.get("effective_to"),
        "tax_year": item.get("tax_year"),
        "benefit": {"text": benefit.get("text"), "rate_text": benefit.get("rate_text"),
                    "limit_text": benefit.get("limit_text")},
        "conditions": [{"text": c.get("text"), "field": c.get("field"), "op": c.get("op"),
                        "value_json": c.get("value_json")} for c in body.get("conditions") or []],
        "actions": [{"text": a.get("text"), "due": a.get("due")} for a in body.get("actions") or []],
    }


def _describe_candidate(item: dict) -> dict:
    out = {"key": item["key"], **_describe(item, item["body"])}
    amendments = item["body"].get("amendments") or []
    if amendments:
        out["amendments"] = [{"as_of": a.get("as_of"), "change_summary": a.get("change_summary")}
                             for a in amendments]
    return out


def fallback_change_summary(old: dict, new: dict) -> str:
    """A short Korean line naming what differs; used when the resolve run gave none."""
    parts: list[str] = []
    if old.get("status") != new.get("status"):
        parts.append(f"상태 {old.get('status')} → {new.get('status')}")
    if bool(old.get("confirmed")) != bool(new.get("confirmed")):
        parts.append("확정 여부 " + ("확정" if new.get("confirmed") else "미확정"))
    if old.get("effective_from") != new.get("effective_from"):
        parts.append(f"시행일 {old.get('effective_from') or '없음'} → {new.get('effective_from') or '없음'}")
    if old.get("effective_to") != new.get("effective_to"):
        parts.append(f"종료일 {old.get('effective_to') or '없음'} → {new.get('effective_to') or '없음'}")
    if old.get("tax_year") != new.get("tax_year"):
        parts.append(f"귀속연도 {old.get('tax_year') or '없음'} → {new.get('tax_year') or '없음'}")
    ob = (old.get("body") or old).get("benefit") or {}
    nb = new.get("benefit") or {}
    for label, key in (("혜택", "text"), ("공제율", "rate_text"), ("한도", "limit_text")):
        if _s(ob.get(key)) != _s(nb.get(key)):
            parts.append(f"{label} {_s(ob.get(key)) or '없음'} → {_s(nb.get(key)) or '없음'}")
    if not parts:
        return "조건이나 세부 내용이 보완되었습니다."
    return ", ".join(parts)


# --- the decision ---------------------------------------------------------------------------


def _candidates_for(policy_conn, item: dict, domain: str) -> list[tuple[dict, float]]:
    best: dict[int, tuple[dict, float]] = {}
    for name in [item.get("title") or "", *(item.get("aliases") or [])]:
        if not name.strip():
            continue
        for cand, score in policy_repo.search_items(policy_conn, name, domain=domain, limit=5,
                                                    statuses=None):
            if cand["id"] not in best or score > best[cand["id"]][1]:
                best[cand["id"]] = (cand, score)
    ranked = sorted(best.values(), key=lambda p: (-p[1], p[0]["id"]))
    return [p for p in ranked if p[1] >= MATCH_THRESHOLD]


def resolve(policy_conn, provider: LLMProvider, items: list[dict], domain: str,
            budget: Budget) -> list[dict]:
    """One decision per extracted item: {'kind': new|same|update|different, 'cand', 'summary'}."""
    decisions: list[dict | None] = [None] * len(items)
    pairs: list[dict] = []
    pair_cands: dict[int, list[dict]] = {}
    for index, item in enumerate(items):
        cands = _candidates_for(policy_conn, item, domain)
        if not cands:
            decisions[index] = {"kind": "new", "cand": None, "summary": None}
            continue
        extracted_cmp = _comparable(item)
        exact = next((c for c, score in cands
                      if score >= 1.0 and _comparable(c) == extracted_cmp), None)
        if exact is not None:
            decisions[index] = {"kind": "same", "cand": exact, "summary": None}
            continue
        top = [c for c, _ in cands[:MAX_CANDIDATES]]
        pair_cands[index] = top
        pairs.append({"new_index": index, "new": _describe(item, item),
                      "candidates": [_describe_candidate(c) for c in top]})

    if pairs:
        budget.spend()  # BudgetExhausted propagates: nothing has been applied yet
        prompt = render_prompt("resolve", pairs_json=json.dumps(pairs, ensure_ascii=False))
        by_index: dict[int, dict] = {}
        try:
            result = provider.run("resolve", prompt, schema=load_schema("resolve"), tier="normal")
            for d in result.data.get("decisions", []):
                by_index[d["new_index"]] = d
        except LLMOutputError:
            log.warning("resolve run gave no usable output; treating %d items as different", len(pairs))
        for index, cands in pair_cands.items():
            d = by_index.get(index)
            chosen = None
            if d is not None and d["relation"] in ("same", "update"):
                chosen = next((c for c in cands if c["key"] == d.get("match_key")), None)
            if chosen is None:
                decisions[index] = {"kind": "different", "cand": None, "summary": None}
            else:
                decisions[index] = {"kind": d["relation"], "cand": chosen,
                                    "summary": (d.get("change_summary") or None)}
    return [d for d in decisions if d is not None]

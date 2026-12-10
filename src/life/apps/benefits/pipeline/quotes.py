"""The quotes an item rests on: each quote of an extracted item checked against the text it was read from,
and the quotes of a stored item's body as evidence rows.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import copy

from life.core.evidence import quote_in_text


def verified_copy(item: dict, section_text: str) -> dict:
    """A deep copy of the extracted item with quote_verified on every element."""
    out = copy.deepcopy(item)
    for cond in out.get("conditions") or []:
        cond["quote_verified"] = quote_in_text(cond.get("quote"), section_text)
        if not cond["quote_verified"]:
            cond["hard"] = False
    benefit = out.get("benefit")
    if isinstance(benefit, dict):
        benefit["quote_verified"] = quote_in_text(benefit.get("quote"), section_text)
    for key in ("actions", "changes"):
        for element in out.get(key) or []:
            element["quote_verified"] = quote_in_text(element.get("quote"), section_text)
    return out


def _element_rows(prefix: str, content: dict, document_id: int, section_id: int | None) -> list[dict]:
    rows: list[dict] = []
    if document_id is None:  # a body without a base (not written by this module)
        return rows

    def add(field: str, claim: str, element: dict) -> None:
        quote = element.get("quote")
        if quote:
            rows.append({"field": field, "claim": claim or quote, "quote": quote,
                         "document_id": document_id, "section_id": section_id,
                         "verified": bool(element.get("quote_verified"))})

    for i, c in enumerate(content.get("conditions") or []):
        add(f"{prefix}conditions[{i}]", c.get("text") or "", c)
    benefit = content.get("benefit")
    if isinstance(benefit, dict):
        claim = benefit.get("text") or " ".join(
            x for x in (benefit.get("rate_text"), benefit.get("limit_text")) if x)
        add(f"{prefix}benefit", claim, benefit)
    for i, a in enumerate(content.get("actions") or []):
        add(f"{prefix}actions[{i}]", a.get("text") or "", a)
    for i, ch in enumerate(content.get("changes") or []):
        add(f"{prefix}changes[{i}]", ch.get("text") or "", ch)
    return rows


def evidence_rows(body: dict) -> list[dict]:
    base = body.get("base") or {}
    rows = _element_rows("", body, base.get("document_id"), base.get("section_id"))
    for i, am in enumerate(body.get("amendments") or []):
        rows += _element_rows(f"amendments[{i}].", am, am["document_id"], am.get("section_id"))
    return rows

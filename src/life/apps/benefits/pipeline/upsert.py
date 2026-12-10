"""Turn extracted items into stored items.

An item has a base (the body extracted from one document) and amendments (what later
documents said about it). Resolution (pipeline/resolve.py) runs before anything is applied, so a
quota or budget stop leaves the database untouched for the whole call.

docs/impl/32-apps-benefits-pipeline.md
"""

from __future__ import annotations

import copy
import unicodedata

from life.apps.benefits.pipeline.quotes import evidence_rows, verified_copy
from life.apps.benefits.pipeline.resolve import fallback_change_summary, resolve
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import Budget, LLMProvider

MAX_AMENDMENTS = 10
OTHER_PART_NOTE = "같은 문서의 다른 부분에 나온 내용입니다."

_BODY_KEYS = ("audience", "conditions", "benefit", "actions", "changes", "source_note")


def _basis_note(document: dict, tax_year: int | None) -> str | None:
    meta = document.get("meta") or {}
    if meta.get("basis") != "previous_year":
        return None
    year = tax_year or meta.get("tax_year")
    head = f"{year}년 귀속 자료 기준입니다." if year else "전년도 자료 기준입니다."
    return head + " 올해 개정 여부는 확인이 필요합니다."


def _base_body(item: dict, document: dict, section_id: int | None, source_id: int,
               doc_as_of: str) -> dict:
    body = {k: item.get(k) for k in _BODY_KEYS}
    body["base"] = {"document_id": document["id"], "section_id": section_id, "source_id": source_id,
                    "doc_url": document["url"], "as_of": doc_as_of}
    body["amendments"] = []
    return body


def _weight(content: dict) -> int:
    """How much a body says about who qualifies, what they get and what to do. Among the parts
    of one document the heaviest carries the base. What changed this year (`changes`) is left
    out: a list of changes is short on the rule itself."""
    benefit = content.get("benefit") or {}
    texts = [c.get("text") for c in content.get("conditions") or []]
    texts += [a.get("text") for a in content.get("actions") or []]
    texts += [benefit.get("text"), benefit.get("rate_text"), benefit.get("limit_text")]
    return sum(len(t) for t in texts if t)


def _title_family(title: str | None) -> str:
    """Title reduced to Hangul and ASCII letters, so editions of one document share a family."""
    folded = unicodedata.normalize("NFKC", title or "").lower()
    return "".join(ch for ch in folded if "가" <= ch <= "힣" or ("a" <= ch <= "z"))


def _is_restatement(policy_conn, stored: dict, document: dict, source_kind: str) -> bool:
    base = (stored["body"].get("base") or {})
    if base.get("doc_url") and base.get("doc_url") == document["url"]:
        return True
    if not (base.get("source_id") is not None and base.get("source_id") == document["source_id"]
            and source_kind in ("page", "file")):
        return False
    # One page source can carry several different files (a booklet, leaflets, a summary of
    # changes); only a new edition of the same kind of document replaces the base.
    if base.get("document_id") is None:
        return False
    base_doc = policy_repo.get_document(policy_conn, base["document_id"])
    if base_doc is None:
        return False
    return _title_family(base_doc["title"]) == _title_family(document["title"])


def upsert_extracted(policy_conn, provider: LLMProvider, extracted_items: list[dict], *,
                     document: dict, section: dict | None, section_text: str, domain: str,
                     budget: Budget, partial: bool = False) -> dict:
    """`partial`: the section was read as its new lines only (pipeline/gate.py). What it says is
    then added beside an item, never put in place of the item's base: the base came from the
    whole text, the new lines alone would lose the rest."""
    stats = {"new": 0, "updated": 0, "verified": 0, "stale": 0}
    if not extracted_items:
        return stats
    items = [verified_copy(it, section_text) for it in extracted_items]
    if (document.get("meta") or {}).get("proposal"):
        # What a government proposal says is never final, whatever wording the model picked.
        for it in items:
            it["confirmed"] = False
            if it.get("status") in ("시행중", "시행예정"):
                it["status"] = "예고"
    decisions = resolve(policy_conn, provider, items, domain, budget)

    section_id = section["id"] if section else None
    doc_as_of = (document.get("meta") or {}).get("as_of") or document.get("published_at") \
        or (document.get("fetched_at") or "")[:10]
    source = policy_repo.get_source(policy_conn, document["source_id"])
    source_kind = source["kind"] if source else ""

    for item, decision in zip(items, decisions):
        kind = decision["kind"]
        if kind in ("new", "different"):
            _apply_new(policy_conn, item, domain, document, section_id, doc_as_of)
            stats["new"] += 1
            continue
        stored = policy_repo.get_item(policy_conn, decision["cand"]["id"])
        # An ended item that a document describes as current again (next year's deadline, a
        # scheme that reopened) starts over from that document, whichever source it came from.
        revived = stored["status"] == "종료" and item["status"] != "종료"
        if kind == "same" and not revived:
            stale = doc_as_of < (stored["as_of"] or "")
            policy_repo.touch_item_verified(policy_conn, stored["id"], document_id=document["id"],
                                            section_id=section_id, stale=stale)
            stats["stale" if stale else "verified"] += 1
            continue
        summary = decision["summary"] or fallback_change_summary(stored, item)
        base = stored["body"].get("base") or {}
        if partial and not revived:
            _apply_amendment(policy_conn, stored, item, document, section_id, doc_as_of, summary)
            stats["updated"] += 1
        elif (not revived and base.get("document_id") == document["id"]
                and base.get("section_id") != section_id):
            # Another part of the document the base came from (a booklet names a deduction in
            # its list of changes, in the chapter about it and again among the questions).
            # Nothing is thrown away: the part that says more carries the base, the other is
            # kept beside it.
            if _weight(item) > _weight(stored["body"]):
                _apply_base_swap(policy_conn, stored, item, document, section_id, doc_as_of, summary)
            else:
                _apply_amendment(policy_conn, stored, item, document, section_id, doc_as_of, summary)
            stats["updated"] += 1
        elif revived or _is_restatement(policy_conn, stored, document, source_kind):
            if doc_as_of >= (stored["as_of"] or ""):
                _apply_restatement(policy_conn, stored, item, document, section_id, doc_as_of,
                                   summary)
                stats["updated"] += 1
            else:
                policy_repo.touch_item_verified(policy_conn, stored["id"], document_id=document["id"],
                                                section_id=section_id, stale=True)
                stats["stale"] += 1
        else:
            _apply_amendment(policy_conn, stored, item, document, section_id, doc_as_of, summary)
            stats["updated"] += 1
    return stats


def _apply_new(conn, item: dict, domain: str, document: dict, section_id: int | None,
               doc_as_of: str) -> None:
    body = _base_body(item, document, section_id, document["source_id"], doc_as_of)
    key = policy_repo.unique_item_key(conn, domain, item["title"])
    item_id = policy_repo.insert_item(
        conn, key=key, domain=domain, kind=item["kind"], title=item["title"],
        aliases=list(item.get("aliases") or []), summary=item["summary"], status=item["status"],
        confirmed=bool(item["confirmed"]), effective_from=item.get("effective_from"),
        effective_to=item.get("effective_to"), tax_year=item.get("tax_year"),
        basis_note=_basis_note(document, item.get("tax_year")), as_of=doc_as_of, body=body,
        document_id=document["id"], section_id=section_id)
    policy_repo.add_evidence(conn, item_id, 1, evidence_rows(body))


def _apply_restatement(conn, stored: dict, item: dict, document: dict, section_id: int | None,
                       doc_as_of: str, change_summary: str) -> None:
    body = _base_body(item, document, section_id, document["source_id"], doc_as_of)
    body["amendments"] = [a for a in stored["body"].get("amendments") or []
                          if (a.get("as_of") or "") > doc_as_of]
    version = policy_repo.update_item(
        conn, stored["id"], title=item["title"], aliases=list(item.get("aliases") or []),
        summary=item["summary"], kind=item["kind"], status=item["status"],
        confirmed=bool(item["confirmed"]), effective_from=item.get("effective_from"),
        effective_to=item.get("effective_to"), tax_year=item.get("tax_year"),
        basis_note=_basis_note(document, item.get("tax_year")), as_of=doc_as_of, body=body,
        document_id=document["id"], section_id=section_id, change_summary=change_summary)
    policy_repo.add_evidence(conn, stored["id"], version, evidence_rows(body))


def _apply_base_swap(conn, stored: dict, item: dict, document: dict, section_id: int | None,
                     doc_as_of: str, change_summary: str) -> None:
    """A fuller part of the same document becomes the base; what the base said until now stays
    as an amendment."""
    old = stored["body"]
    old_base = old.get("base") or {}
    former = {
        "document_id": old_base.get("document_id"), "section_id": old_base.get("section_id"),
        "doc_url": old_base.get("doc_url"), "doc_title": document["title"],
        "as_of": old_base.get("as_of") or stored["as_of"], "change_summary": OTHER_PART_NOTE,
        "summary": stored["summary"], "status": stored["status"],
        "confirmed": bool(stored["confirmed"]), "effective_from": stored["effective_from"],
        "effective_to": stored["effective_to"], "tax_year": stored["tax_year"],
        "conditions": old.get("conditions") or [], "benefit": old.get("benefit"),
        "actions": old.get("actions") or [], "changes": old.get("changes") or [],
    }
    body = _base_body(item, document, section_id, document["source_id"], doc_as_of)
    amendments = [a for a in old.get("amendments") or []
                  if not (a.get("document_id") == document["id"] and a.get("section_id") == section_id)]
    amendments.append(former)
    amendments.sort(key=lambda a: a.get("as_of") or "")
    body["amendments"] = amendments[-MAX_AMENDMENTS:]
    version = policy_repo.update_item(
        conn, stored["id"], title=item["title"], aliases=list(item.get("aliases") or []),
        summary=item["summary"], kind=item["kind"], status=item["status"],
        confirmed=bool(item["confirmed"]), effective_from=item.get("effective_from"),
        effective_to=item.get("effective_to"), tax_year=item.get("tax_year"),
        basis_note=_basis_note(document, item.get("tax_year")), as_of=doc_as_of, body=body,
        document_id=document["id"], section_id=section_id, change_summary=change_summary)
    policy_repo.add_evidence(conn, stored["id"], version, evidence_rows(body))


def _apply_amendment(conn, stored: dict, item: dict, document: dict, section_id: int | None,
                     doc_as_of: str, change_summary: str) -> None:
    body = copy.deepcopy(stored["body"])
    amendment = {
        "document_id": document["id"], "section_id": section_id, "doc_url": document["url"],
        "doc_title": document["title"], "as_of": doc_as_of, "change_summary": change_summary,
        "summary": item["summary"], "status": item["status"], "confirmed": bool(item["confirmed"]),
        "effective_from": item.get("effective_from"), "effective_to": item.get("effective_to"),
        "tax_year": item.get("tax_year"), "conditions": item.get("conditions") or [],
        "benefit": item.get("benefit"), "actions": item.get("actions") or [],
        "changes": item.get("changes") or [],
    }

    def replaced(old: dict) -> bool:
        # The same section read again, or an older version of the same URL. Other sections of
        # the same document keep their own amendment.
        if old.get("doc_url") != document["url"]:
            return False
        return old.get("document_id") != document["id"] or old.get("section_id") == section_id

    amendments = [a for a in body.get("amendments") or [] if not replaced(a)]
    amendments.append(amendment)
    amendments.sort(key=lambda a: a.get("as_of") or "")
    body["amendments"] = amendments[-MAX_AMENDMENTS:]
    version = policy_repo.update_item(
        conn, stored["id"], title=stored["title"], aliases=stored["aliases"],
        summary=stored["summary"], kind=stored["kind"], status=stored["status"],
        confirmed=stored["confirmed"], effective_from=stored["effective_from"],
        effective_to=stored["effective_to"], tax_year=stored["tax_year"],
        basis_note=stored["basis_note"], as_of=stored["as_of"], body=body,
        document_id=document["id"], section_id=section_id, change_summary=change_summary)
    policy_repo.add_evidence(conn, stored["id"], version, evidence_rows(body))

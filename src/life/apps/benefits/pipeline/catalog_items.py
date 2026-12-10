"""정부24 catalog: a service as an item. The service's text is rendered by code and kept as a document with
one section; the item's body, quotes and evidence come from the service's fields. No LLM.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import hashlib
import re

from life.apps.benefits.pipeline.catalog_facts import PERSONAL_KINDS
from life.apps.benefits.repo import policy as policy_repo
from life.core import config
from life.core.evidence import quote_in_text

TEXT_PARTS = (("서비스목적요약", "서비스 목적"), ("지원대상", "지원 대상"), ("선정기준", "선정 기준"),
              ("지원내용", "지원 내용"), ("신청방법", "신청 방법"), ("신청기한", "신청 기한"),
              ("접수기관", "접수 기관"), ("전화문의", "문의"))
DETAIL_URL = "https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcId={}"


def _clean(value) -> str:
    return str(value or "").replace("\r\n", "\n").strip()


def render_text(entry: dict) -> str:
    """The service as plain text: what the judge reads and quotes are checked against."""
    f = entry.get("fields") or {}
    head = [f"서비스명: {entry['title']}",
            f"소관기관: {_clean(f.get('소관기관명'))} ({_clean(f.get('소관기관유형'))})"]
    for key, label in (("지원유형", "지원 유형"), ("서비스분야", "분야"), ("사용자구분", "대상 구분")):
        if _clean(f.get(key)):
            head.append(f"{label}: {_clean(f.get(key))}")
    parts = ["\n".join(head)]
    for key, label in TEXT_PARTS:
        text = _clean(f.get(key))
        if text:
            parts.append(f"[{label}]\n{text}")
    return "\n\n".join(parts) + "\n"


def detail_url(entry: dict) -> str:
    url = _clean((entry.get("fields") or {}).get("상세조회URL"))
    return url if url.startswith("http") else DETAIL_URL.format(entry["ext_id"])


def _first_line(text: str, limit: int = 160) -> str | None:
    for line in text.splitlines():
        line = line.strip(" ○●-·\t")
        if len(line) >= 6:
            return line[:limit]
    return None


def _as_of(entry: dict) -> str:
    m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", str((entry.get("fields") or {}).get("수정일시") or ""))
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return (entry.get("changed_at") or entry.get("first_seen_at") or "")[:10]


def _digest(entry: dict) -> dict:
    f = entry.get("fields") or {}
    return {key: hashlib.sha1(_clean(f.get(key)).encode("utf-8")).hexdigest()[:10]
            for key, _ in TEXT_PARTS}


def change_summary(old_digest: dict | None, entry: dict) -> str:
    new = _digest(entry)
    changed = [label for key, label in TEXT_PARTS if (old_digest or {}).get(key) != new[key]]
    if not old_digest or not changed:
        return "정부24 서비스 정보가 갱신되었습니다."
    return "정부24에서 " + ", ".join(changed) + "이(가) 바뀌었습니다."


def _domain(f: dict) -> str:
    kinds = set(f.get("kinds") or [])
    return "business" if kinds and not (kinds & set(PERSONAL_KINDS)) else "benefit"


def _body(entry: dict, text: str, f: dict, document: dict, section_id: int, as_of: str) -> dict:
    fl = entry.get("fields") or {}
    support = _clean(fl.get("지원내용"))
    criteria = _clean(fl.get("선정기준"))
    method = _clean(fl.get("신청방법"))

    def quoted(quote: str | None) -> tuple[str | None, bool]:
        return quote, bool(quote) and quote_in_text(quote, text)

    benefit_q, benefit_ok = quoted(_first_line(support))
    method_q, method_ok = quoted(_first_line(method))
    conditions = []
    if criteria:
        crit_q, crit_ok = quoted(_first_line(criteria))
        conditions.append({"field": None, "op": "text", "value_json": None, "text": criteria, "hard": False,
                           "quote": crit_q, "quote_verified": crit_ok})
    actions = []
    if method or _clean(fl.get("신청기한")):
        reception = _clean(fl.get("접수기관"))
        action_text = f"신청: {method or '접수기관에 문의'}" + (f" (접수: {reception})" if reception else "")
        actions.append({"text": action_text, "due": None, "due_text": _clean(fl.get("신청기한")) or None,
                        "documents": [], "quote": method_q, "quote_verified": method_ok})
    return {
        "audience": _clean(fl.get("지원대상")),
        "conditions": conditions,
        "benefit": {"text": support, "rate_text": None, "limit_text": None, "quote": benefit_q,
                    "quote_verified": benefit_ok},
        "actions": actions,
        "changes": [],
        "source_note": "정부24 공공서비스 목록",
        "catalog": {
            "source": "gov24", "service_id": entry["ext_id"], "agency": entry.get("agency"),
            "agency_type": entry.get("agency_type"), "support_type": _clean(fl.get("지원유형")) or None,
            "field": _clean(fl.get("서비스분야")) or None, "url": detail_url(entry),
            "views": entry.get("views") or 0, "facts": f, "digest": _digest(entry),
        },
        "base": {"document_id": document["id"], "section_id": section_id, "source_id": document["source_id"],
                 "doc_url": document["url"], "as_of": as_of},
        "amendments": [],
    }


def _evidence(body: dict) -> list[dict]:
    base = body["base"]
    rows = []

    def add(name: str, claim: str, element: dict) -> None:
        if element.get("quote"):
            rows.append({"field": name, "claim": claim[:300] or element["quote"], "quote": element["quote"],
                         "document_id": base["document_id"], "section_id": base["section_id"],
                         "verified": bool(element.get("quote_verified"))})

    for i, c in enumerate(body["conditions"]):
        add(f"conditions[{i}]", c["text"], c)
    add("benefit", body["benefit"]["text"], body["benefit"])
    for i, a in enumerate(body["actions"]):
        add(f"actions[{i}]", a["text"], a)
    return rows


def _store_document(conn, entry: dict, text: str, as_of: str) -> tuple[dict, int]:
    """The service text as a document with one section, already marked extracted."""
    url = detail_url(entry)
    digest = entry["content_hash"]
    existing = policy_repo.find_document(conn, url, digest)
    if existing is not None:
        sections = policy_repo.list_sections(conn, document_id=existing["id"])
        if sections:
            return existing, sections[0]["id"]
    source = policy_repo.get_source(conn, entry["source_id"])
    rel = f"raw/{source['key'] if source else 'catalog'}/{digest[:2]}/{digest}.txt"
    path = config.data_path(rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    if existing is None:
        doc_id = policy_repo.insert_document(
            conn, source_id=entry["source_id"], url=url, title=entry["title"], format="txt",
            content_hash=digest, raw_path=rel, publisher=entry.get("agency"), published_at=as_of,
            meta={"catalog": "gov24", "service_id": entry["ext_id"], "as_of": as_of})
    else:
        doc_id = existing["id"]
    policy_repo.set_document_text(conn, doc_id, text_path=rel, text_chars=len(text))
    [section_id] = policy_repo.replace_sections(
        conn, doc_id, [{"seq": 1, "heading": entry["title"], "text_path": rel, "text_chars": len(text)}])
    policy_repo.set_section_status(conn, section_id, "extracted", "정부24 목록에서 코드로 항목화")
    policy_repo.set_document_status(conn, doc_id, "extracted", "정부24 목록에서 코드로 항목화")
    return policy_repo.get_document(conn, doc_id), section_id


def _summary(entry: dict) -> str:
    fl = entry.get("fields") or {}
    text = _clean(fl.get("서비스목적요약")) or _first_line(_clean(fl.get("지원내용")), 300) or entry["title"]
    return text[:300]


def materialize(conn, entry: dict, f: dict) -> str:
    """Create or refresh the item of one catalog entry. Returns 'new', 'updated' or 'same'."""
    item = policy_repo.get_item(conn, entry["item_id"]) if entry.get("item_id") else None
    if item is not None and entry.get("item_hash") == entry["content_hash"] and item["status"] != "종료":
        return "same"
    text = render_text(entry)
    as_of = _as_of(entry)
    document, section_id = _store_document(conn, entry, text, as_of)
    body = _body(entry, text, f, document, section_id, as_of)
    if item is None:
        item_id = policy_repo.insert_item(
            conn, key=policy_repo.unique_item_key(conn, _domain(f), entry["title"]), domain=_domain(f),
            kind="benefit", title=entry["title"], aliases=[], summary=_summary(entry), status="시행중",
            confirmed=True, effective_from=None, effective_to=None, tax_year=None, basis_note=None,
            as_of=as_of, body=body, document_id=document["id"], section_id=section_id)
        policy_repo.add_evidence(conn, item_id, 1, _evidence(body))
        policy_repo.link_catalog_item(conn, entry["id"], item_id, entry["content_hash"])
        return "new"
    # Later documents about the service that are newer than this listing stay beside it.
    body["amendments"] = [a for a in item["body"].get("amendments") or [] if (a.get("as_of") or "") > as_of]
    old_digest = (item["body"].get("catalog") or {}).get("digest")
    summary = "정부24 목록에 다시 올라왔습니다." if item["status"] == "종료" else change_summary(old_digest, entry)
    version = policy_repo.update_item(
        conn, item["id"], title=entry["title"], aliases=item["aliases"], summary=_summary(entry),
        kind="benefit", status="시행중", confirmed=True, effective_from=None, effective_to=None, tax_year=None,
        basis_note=None, as_of=as_of, body=body, document_id=document["id"], section_id=section_id,
        change_summary=summary)
    policy_repo.add_evidence(conn, item["id"], version, _evidence(body))
    policy_repo.link_catalog_item(conn, entry["id"], item["id"], entry["content_hash"])
    return "updated"

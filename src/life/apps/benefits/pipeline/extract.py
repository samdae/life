"""Section extraction. docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import logging

from life.core import config
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import (Budget, BudgetExhausted, LLMError, LLMOutputError,
                               LLMProvider, LLMQuotaError, load_schema, render_prompt)
from life.apps.benefits.pipeline import gate
from life.apps.benefits.pipeline.upsert import upsert_extracted
from life.core.profile import fields

log = logging.getLogger("life.pipeline")

DOMAIN_LABELS = {"tax": "세금", "benefit": "지원금·복지", "realestate": "부동산·대출", "business": "사업자"}
_UNKNOWN = "미상"
_KIND_ORDER = {"file": 0, "page": 1, "board": 2}


def _basis_text(document: dict) -> str:
    meta = document.get("meta") or {}
    if meta.get("basis") == "previous_year":
        year = meta.get("tax_year")
        return f"{year}년 귀속 자료 (전년도 기준)" if year else "전년도 기준 자료"
    return "현행"


def _ordered_pending(policy_conn, document_id: int | None) -> list[tuple[dict, dict | None, dict | None]]:
    """Pending sections with their document and source, reference material first.

    An item gets its base from the first document that mentions it, and later documents only
    amend it. So the detailed sources go first (files, then pages) and news (boards) last;
    inside a kind the oldest document first.
    """
    documents: dict[int, dict | None] = {}
    sources: dict[int, dict | None] = {}
    rows: list[tuple[dict, dict | None, dict | None]] = []
    for section in policy_repo.list_sections(policy_conn, document_id=document_id, status="pending"):
        doc_id = section["document_id"]
        if doc_id not in documents:
            documents[doc_id] = policy_repo.get_document(policy_conn, doc_id)
        document = documents[doc_id]
        source = None
        if document is not None:
            source_id = document["source_id"]
            if source_id not in sources:
                sources[source_id] = policy_repo.get_source(policy_conn, source_id)
            source = sources[source_id]
        rows.append((section, document, source))
    rows.sort(key=lambda r: (_KIND_ORDER.get((r[2] or {}).get("kind"), len(_KIND_ORDER)),
                             r[0]["document_id"], r[0]["seq"]))
    return rows


def _skip(policy_conn, section: dict, document: dict, note: str) -> None:
    policy_repo.set_section_status(policy_conn, section["id"], "skipped", note)
    policy_repo.refresh_document_extraction_status(policy_conn, document["id"])


def extract_pending(policy_conn, provider: LLMProvider, *, budget: Budget,
                    limit: int | None = None, document_id: int | None = None,
                    profile: dict | None = None, profiles: list[dict] | None = None) -> dict:
    """Read pending sections with the model. With a profile, news posts that say nothing about
    the owner's situation wait (they stay pending and are scored again on the next run). With
    several (`profiles`, one per family member whose benefits are searched) a post goes on when it
    speaks to any of them."""
    stats = {"sections": 0, "items_new": 0, "items_updated": 0, "errors": 0, "stopped": None,
             "skipped_reference": 0, "skipped_seen": 0, "partial": 0, "deferred": 0}
    rows = _ordered_pending(policy_conn, document_id)
    if limit is not None:
        rows = rows[:max(0, limit)]
    schema = load_schema("extract")
    gate.backfill_seen_lines(policy_conn)
    wanted = [p for p in ([profile] if profile else []) + list(profiles or []) if p]
    terms: set[str] | None = None
    for p in wanted:
        terms = (terms or set()) | gate.owner_terms(p, config.today_local())
    min_score = config.settings().extract_min_score
    for section, document, source in rows:
        if document is None or source is None:
            policy_repo.set_section_status(policy_conn, section["id"], "error", "문서 또는 출처를 찾을 수 없습니다")
            stats["errors"] += 1
            continue
        if document.get("superseded_by"):
            policy_repo.set_section_status(policy_conn, section["id"], "skipped",
                                           "더 새로운 버전의 문서가 수집되어 읽지 않습니다")
            policy_repo.refresh_document_extraction_status(policy_conn, document["id"])
            continue
        try:
            text = config.data_path(section["text_path"]).read_text(encoding="utf-8")
        except OSError:
            text = ""
        if not text.strip():
            _skip(policy_conn, section, document, "본문 파일이 없거나 비어 있습니다")
            continue
        note = gate.reference_reason(policy_conn, document, source)
        if note:
            _skip(policy_conn, section, document, note)
            stats["skipped_reference"] += 1
            continue
        hashes = gate.line_hashes(text)
        view, new, counted = gate.new_lines_view(text, policy_repo.seen_line_hashes(policy_conn, hashes))
        if not view.strip():
            _skip(policy_conn, section, document, gate.SEEN_SKIP_NOTE)
            stats["skipped_seen"] += 1
            continue
        if terms is not None and source["kind"] == "board":
            score, _ = gate.relevance(document["title"], text, terms)
            if score < min_score:
                stats["deferred"] += 1
                continue
        partial = view != text
        read_text = gate.compact(view)
        heading = section.get("heading") or _UNKNOWN
        if partial:
            heading += " (이미 읽은 부분은 […]로 줄였습니다)"
            stats["partial"] += 1

        try:
            budget.spend()
        except BudgetExhausted:
            stats["stopped"] = "budget"
            break
        prompt = render_prompt(
            "extract",
            doc_title=document["title"] or _UNKNOWN,
            doc_publisher=document.get("publisher") or _UNKNOWN,
            doc_published_at=document.get("published_at") or _UNKNOWN,
            doc_basis=_basis_text(document),
            domain=DOMAIN_LABELS.get(source["domain"], source["domain"]),
            section_heading=heading,
            today=config.today_local().isoformat(),
            field_dictionary=fields.describe_for_llm(),
            section_text=read_text,
        )
        try:
            result = provider.run("extract", prompt, schema=schema, tier="normal")
        except LLMQuotaError:
            stats["stopped"] = "quota"
            break
        except LLMOutputError as exc:
            policy_repo.set_section_status(policy_conn, section["id"], "error", str(exc)[:500])
            stats["errors"] += 1
            continue
        except LLMError:
            log.warning("extract: LLM run failed; stopping")
            stats["stopped"] = "llm_error"
            break
        try:
            applied = upsert_extracted(
                policy_conn, provider, result.data.get("items", []), document=document,
                section=section, section_text=read_text, domain=source["domain"], budget=budget,
                partial=partial)
        except LLMQuotaError:
            stats["stopped"] = "quota"
            break
        except BudgetExhausted:
            stats["stopped"] = "budget"
            break
        except LLMError:
            stats["stopped"] = "llm_error"
            break
        except Exception as exc:  # one bad section must not stop the run
            log.exception("upsert failed for section %s", section["id"])
            policy_repo.set_section_status(policy_conn, section["id"], "error", f"저장 중 오류: {exc}"[:500])
            stats["errors"] += 1
            continue
        policy_repo.set_section_status(policy_conn, section["id"], "extracted")
        policy_repo.add_seen_lines(policy_conn, section["id"], hashes)
        policy_repo.refresh_document_extraction_status(policy_conn, document["id"])
        stats["sections"] += 1
        stats["items_new"] += applied["new"]
        stats["items_updated"] += applied["updated"]
    log.info("extract: %s", stats)
    return stats

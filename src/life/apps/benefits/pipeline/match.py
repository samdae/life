"""Judge which items apply to the owner. docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone

from life.core import config
from life.core.profile import repo as profile_repo
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import policy as policy_repo
from life.core.llm.provider import (Budget, BudgetExhausted, LLMError, LLMOutputError,
                               LLMProvider, LLMQuotaError, load_schema, render_prompt)
from life.apps.benefits.pipeline import catalog, catalog_screen, triage
from life.apps.benefits.pipeline.catalog_household import Household
from life.core.evidence import evidence_windows, quote_in_text
from life.apps.benefits.pipeline.point import unknown_fields_text
from life.core.profile.text import profile_json_text
from life.core.profile import fields
from life.core.profile.eval import deps_unchanged, evaluate_conditions, snapshot_deps

log = logging.getLogger("life.pipeline")

# Verdicts whose questions are put to the user: an answer could change them.
_ASKING_VERDICTS = ("정보부족", "불확실")


def _read_section(section: dict) -> str:
    try:
        return config.data_path(section["text_path"]).read_text(encoding="utf-8")
    except OSError:
        return ""


def source_text_for_item(policy_conn, item: dict, *, max_chars: int) -> tuple[str, str]:
    """(windows, full): text shown to the model, and the text quotes are checked against."""
    evidence = policy_repo.list_evidence(policy_conn, item["id"])
    section_ids = sorted({e["section_id"] for e in evidence if e["section_id"] is not None})
    if not section_ids:
        section_ids = sorted({s["section_id"] for s in policy_repo.list_item_sources(policy_conn, item["id"])
                              if not s["stale"] and s["section_id"] is not None})
    sections = [s for s in (policy_repo.get_section(policy_conn, sid) for sid in section_ids) if s]
    if not sections:
        return "", ""
    share = max(1, max_chars // len(sections))
    windows: list[str] = []
    fulls: list[str] = []
    for section in sections:
        text = _read_section(section)
        quotes = [e["quote"] for e in evidence if e["section_id"] == section["id"] and e["verified"]]
        windows.append(evidence_windows(text, quotes, max_chars=share))
        fulls.append(text)
    return "\n\n".join(windows), "\n\n".join(fulls)


def _local_day(stamp: str | None) -> str:
    """Local (Asia/Seoul) date of a stored UTC timestamp, '' when it cannot be read."""
    try:
        moment = datetime.strptime(stamp or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    return moment.astimezone(config.TZ).date().isoformat()


def todo_out_of_date(match: dict, day: str) -> bool:
    """A dated step of the verdict has gone by since the verdict was written: its headline and
    steps speak of a date that is past (the monthly return, the first of two instalments).
    Judging again writes them for what is still ahead. A date that was already past when the
    verdict was written does not count, so judging again cannot repeat itself."""
    judged = _local_day(match.get("created_at"))
    return any(judged <= t["due"] < day for t in match.get("todo") or [] if t.get("due"))


def is_valid(match: dict | None, profile: dict, as_of: date) -> bool:
    """Whether a stored verdict still stands for this profile and this day."""
    if match is None or not deps_unchanged(match["deps"], profile, as_of=as_of):
        return False
    return not todo_out_of_date(match, as_of.isoformat())


def pending_count(policy_conn, me_conn, *, as_of: date | None = None) -> int:
    as_of = as_of or config.today_local()
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        return 0
    count = 0
    for item in policy_repo.list_items(policy_conn):
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        if not is_valid(match, profile, as_of):
            count += 1
    return count


def _prefilter(item: dict, profile: dict, as_of: date, house=None) -> tuple[str, dict] | None:
    """(why, deps) when the hard, verified conditions definitely rule the item out."""
    body = item["body"]
    if body.get("catalog"):
        return catalog.prefilter(item, profile, as_of, house=house)
    if body.get("amendments"):
        return None  # an amendment may have loosened a condition
    result = evaluate_conditions(body.get("conditions") or [], profile, as_of=as_of)
    if result.result != "fail":
        return None
    derived = fields.derive(profile, as_of=as_of)
    reasons = []
    for cond in result.failed:
        field = fields.FIELD_BY_KEY.get(cond.get("field"))
        label = field.label if field else cond.get("field")
        reasons.append(f"조건 '{cond.get('text')}'을(를) 충족하지 않습니다 "
                       f"(프로필 {label}: {_fmt(derived.get(cond.get('field')))})")
    deps = snapshot_deps([c["field"] for c in result.failed], profile, as_of=as_of)
    return " / ".join(reasons), deps


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _answered_questions_text(me_conn) -> str:
    lines = []
    for q in benefit_repo.list_questions(me_conn, status="answered"):
        if q["field_key"] is None:
            answer = q["answer"]
            if not isinstance(answer, str):
                answer = json.dumps(answer, ensure_ascii=False)
            lines.append(f"- 질문: {q['text']} / 답: {answer}")
        if len(lines) >= 30:
            break
    return "\n".join(lines) if lines else "없음"


def _item_json(item: dict) -> dict:
    body = item["body"]
    cat = body.get("catalog")
    if cat:
        # The service text is in its source file; the body would only repeat it.
        out = {"key": item["key"], "title": item["title"], "summary": item["summary"],
               "agency": cat.get("agency"), "support_type": cat.get("support_type"), "source": "정부24 서비스 목록"}
        if body.get("amendments"):
            out["amendments"] = body["amendments"]
        return out
    return {k: item[k] for k in ("title", "summary", "kind", "status", "confirmed", "tax_year",
                                 "basis_note")} | {"key": item["key"], "body": body}


def match_all(policy_conn, me_conn, provider: LLMProvider, *, budget: Budget,
              as_of: date | None = None, force: bool = False) -> dict:
    as_of = as_of or config.today_local()
    stats = {"kept": 0, "prefiltered": 0, "triaged": 0, "triaged_out": 0, "judged": 0, "questions": 0,
             "pending": 0, "stopped": None, "skipped": None}
    profile = profile_repo.get_profile(me_conn)
    if not profile:
        stats["skipped"] = "empty_profile"
        return stats
    stats["catalog"] = catalog.refresh(policy_conn, me_conn, as_of=as_of)
    phash = profile_repo.profile_hash(me_conn)
    house = Household(profile, as_of)

    unjudged: list[dict] = []
    rejudge: list[dict] = []
    for item in policy_repo.list_items(policy_conn):
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        if not force and is_valid(match, profile, as_of):
            stats["kept"] += 1
            continue
        pre = _prefilter(item, profile, as_of, house)
        if pre is not None:
            why, deps = pre
            benefit_repo.save_match(me_conn, item_id=item["id"], item_version=item["current_version"],
                               profile_hash=phash, verdict="비해당", stage="prefilter", why=why,
                               deps=deps, importance=3)
            stats["prefiltered"] += 1
            continue
        (unjudged if match is None else rejudge).append(item)
    queue = [i for i in unjudged + rejudge if not i["body"].get("catalog")]
    listed = [i for i in unjudged + rejudge if i["body"].get("catalog")]
    if listed:
        # Catalog services go through the fast model first; what it keeps is judged after the
        # items read from documents, most viewed first.
        queue += triage.triage(me_conn, provider, listed, profile, phash, as_of, budget, stats, force=force)

    if queue and stats["stopped"] not in ("quota", "llm_error"):
        _judge_queue(policy_conn, me_conn, provider, queue, profile, phash, as_of, budget, stats)
    stats["classified"] = 0
    if stats["stopped"] not in ("quota", "llm_error"):
        from life.apps.benefits.pipeline import classify  # imported here: classify.py imports this module

        stats["classified"] = classify.classify_shown(policy_conn, me_conn, provider, budget=budget,
                                                      as_of=as_of, stats=stats)
    stats["questions"] = open_questions(policy_conn, me_conn, as_of=as_of)
    stats["pending"] = pending_count(policy_conn, me_conn, as_of=as_of)
    log.info("match: %s", stats)
    return stats


def _packs(policy_conn, queue: list[dict], cfg):
    """Judge batches: at most `judge_batch` items and about `judge_batch_chars` of source text
    and item JSON each, so one call neither carries too little to be worth its fixed cost nor
    so much that the model skims. Source text is read only when its batch is next."""
    size, cap = max(1, cfg.judge_batch), max(1, cfg.judge_batch_chars)
    packed: list[tuple[dict, str, str]] = []
    used = 0
    for item in queue:
        windows, full = source_text_for_item(policy_conn, item, max_chars=cfg.judge_source_chars)
        cost = len(windows) + len(json.dumps(_item_json(item), ensure_ascii=False))
        if packed and (len(packed) >= size or used + cost > cap):
            yield packed
            packed, used = [], 0
        packed.append((item, windows, full))
        used += cost
    if packed:
        yield packed


def _judge_queue(policy_conn, me_conn, provider, queue, profile, phash, as_of, budget, stats) -> None:
    cfg = config.settings()
    schema = load_schema("judge")
    point_md = benefit_repo.get_point(me_conn, phash) or "없음"
    common = {
        "today": as_of.isoformat(),
        "profile_json": profile_json_text(profile),
        "unknown_fields": unknown_fields_text(profile),
        "answered_questions": _answered_questions_text(me_conn),
        "point_md": point_md,
    }
    for packed in _packs(policy_conn, queue, cfg):
        batch = [item for item, _, _ in packed]
        files: dict[str, str] = {}
        fulls: dict[str, str] = {}
        index_lines: list[str] = []
        for n, (item, windows, full) in enumerate(packed, 1):
            name = f"sources/{n}.txt"
            files[name] = windows
            fulls[item["key"]] = full
            index_lines.append(f"- {item['key']}: {name}")
        prompt = render_prompt(
            "judge", source_index="\n".join(index_lines),
            items_json=json.dumps([_item_json(i) for i in batch], ensure_ascii=False), **common)
        try:
            budget.spend()
        except BudgetExhausted:
            stats["stopped"] = "budget"
            return
        try:
            result = provider.run("judge", prompt, schema=schema, tier="smart", files=files)
        except LLMQuotaError:
            stats["stopped"] = "quota"
            return
        except LLMOutputError:
            log.warning("judge batch gave no usable output; skipped")
            continue
        except LLMError:
            log.warning("judge: LLM run failed; stopping")
            stats["stopped"] = "llm_error"
            return
        by_key = {i["key"]: i for i in batch}
        for res in result.data.get("results", []):
            item = by_key.get(res["item_key"])
            if item is not None:
                _save_result(me_conn, item, res, fulls[item["key"]], profile, phash, as_of, stats)


def _save_result(me_conn, item: dict, res: dict, full: str, profile: dict, phash: str,
                 as_of: date, stats: dict) -> None:
    unverified = any(not quote_in_text(q["quote"], full) for q in res["quotes"])
    todo = [{"text": t["text"], "due": t["due"], "documents": t["documents"],
             "unverified": unverified} for t in res["todo"]]
    keys = set(res["used_fields"])
    keys.update(c["field"] for c in item["body"].get("conditions") or [] if c.get("field"))
    keys.update(m["field"] for m in res["missing"] if m.get("field"))
    facts = (item["body"].get("catalog") or {}).get("facts")
    if facts:
        keys.update(catalog_screen.dep_keys(facts))
    deps = snapshot_deps(sorted(keys), profile, as_of=as_of)
    benefit_repo.save_match(
        me_conn, item_id=item["id"], item_version=item["current_version"], profile_hash=phash,
        verdict=res["verdict"], stage="llm", why=res["why"], deps=deps, headline=res["headline"],
        todo=todo, missing=res["missing"], importance=res["importance"], unverified=unverified)
    stats["judged"] += 1


def open_questions(policy_conn, me_conn, *, as_of: date | None = None) -> int:
    """Turn what the verdicts are still missing into questions, a few at a time.

    At most `max_open_questions` wait for an answer at once: the questions of the most
    important items first, and the next ones when these have been answered. Thirty questions
    on the first morning would be the fatigue this app is meant to take away."""
    as_of = as_of or config.today_local()
    profile = profile_repo.get_profile(me_conn)
    waiting = []
    undecided: set[int] = set()  # items waiting to be judged (again): their questions stay
    for item in policy_repo.list_items(policy_conn):
        match = benefit_repo.get_match(me_conn, item["id"], item["current_version"])
        if not is_valid(match, profile, as_of):
            undecided.add(item["id"])
        elif match["verdict"] in _ASKING_VERDICTS:
            waiting.append((match["importance"], item["id"], item, match))
    wanted = {item["id"]: match["missing"] for _, _, item, match in waiting}

    # A question no standing verdict asks any more is taken back: the item was judged again
    # without it, or has ended.
    still_open = 0
    for q in benefit_repo.list_questions(me_conn, status="open"):
        asked = wanted.get(q["item_id"], [])
        if q["field_key"]:
            needed = any(m.get("field") == q["field_key"] for m in asked)
        else:
            needed = any(m.get("question") == q["text"] for m in asked)
        if q["item_id"] is None or q["item_id"] in undecided or needed:
            still_open += 1
        else:
            benefit_repo.delete_question(me_conn, q["id"])

    room = config.settings().max_open_questions - still_open
    opened = 0
    for _, _, item, match in sorted(waiting, key=lambda w: w[:2]):
        for m in match["missing"]:
            if opened >= room:
                return opened
            field = fields.FIELD_BY_KEY.get(m.get("field") or "")
            field_key = field.key if field is not None and not field.derived else None
            qid = benefit_repo.open_question(me_conn, text=m["question"], field_key=field_key,
                                        why=item["title"], item_id=item["id"])
            if qid is not None:
                opened += 1
    return opened

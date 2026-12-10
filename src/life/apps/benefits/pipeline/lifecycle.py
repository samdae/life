"""Keep item statuses in step with the calendar. No LLM. docs/impl/32-apps-benefits-pipeline.md

Two things happen on their own as days pass: a confirmed rule reaches its start date, and a
one-off deadline goes by. Nothing else is decided here. Whether a rule has ended is for the
documents to say: a deduction whose last day was 31 December still matters in the following
year-end settlement, so an `effective_to` in the past does not end a rule or a benefit.
"""

from __future__ import annotations

import logging
from datetime import date

from life.core import config
from life.apps.benefits.repo import policy as policy_repo
from life.apps.benefits.pipeline.quotes import evidence_rows

log = logging.getLogger("life.pipeline")

_ONE_OFF_KINDS = ("deadline", "procedure")
ENDED_REASON = "기한이 지났습니다."


def _last_day(item: dict) -> str | None:
    """The last date on which a one-off item still asks something of the user, or None when
    that cannot be told (an undated step, or no dates at all)."""
    body = item["body"]
    actions = body.get("actions") or []
    dates = [a.get("due") for a in actions]
    if any(not d for d in dates):
        return None  # an open-ended step: not ours to end
    for amendment in body.get("amendments") or []:
        dates += [a["due"] for a in amendment.get("actions") or [] if a.get("due")]
        if amendment.get("effective_to"):
            dates.append(amendment["effective_to"])
    if item.get("effective_to"):
        dates.append(item["effective_to"])
    return max(dates) if dates else None


def upcoming_dues(body: dict, day: str) -> list[str]:
    """The dates, on `day` or later, that the item itself gives for its steps (base and
    amendments), earliest first."""
    actions = list(body.get("actions") or [])
    for amendment in body.get("amendments") or []:
        actions += amendment.get("actions") or []
    return sorted({a["due"] for a in actions if a.get("due") and a["due"] >= day})


def refresh_item_statuses(policy_conn, *, today: date | None = None) -> dict:
    """End one-off items whose last date has passed and start confirmed items whose start date
    has come. Returns {'started': n, 'ended': n}."""
    day = (today or config.today_local()).isoformat()
    stats = {"started": 0, "ended": 0}
    for item in policy_repo.list_items(policy_conn, statuses=("시행중", "시행예정")):
        # Dates in last year's edition belong to last year's round; they say nothing about now.
        if item["kind"] in _ONE_OFF_KINDS and not item.get("basis_note"):
            last = _last_day(item)
            if last is not None and last < day:
                policy_repo.end_item(policy_conn, item["id"], ended_at=day, reason=ENDED_REASON)
                stats["ended"] += 1
                continue
        start = item.get("effective_from")
        base = item["body"].get("base") or {}
        if (item["status"] == "시행예정" and item["confirmed"] and start and start <= day
                and base.get("document_id") is not None):
            # A new version, so that the item is judged again and shows up as changed.
            version = policy_repo.update_item(
                policy_conn, item["id"], title=item["title"], aliases=item["aliases"],
                summary=item["summary"], kind=item["kind"], status="시행중",
                confirmed=item["confirmed"], effective_from=item["effective_from"],
                effective_to=item["effective_to"], tax_year=item["tax_year"],
                basis_note=item["basis_note"], as_of=item["as_of"], body=item["body"],
                document_id=base["document_id"], section_id=base.get("section_id"),
                change_summary=f"시행일({start})이 되어 시행 중으로 바뀌었습니다.")
            policy_repo.add_evidence(policy_conn, item["id"], version, evidence_rows(item["body"]))
            stats["started"] += 1
    if stats["started"] or stats["ended"]:
        log.info("lifecycle: %s", stats)
    return stats

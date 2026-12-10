"""An app as text for a prompt: its head, its collections and fields, the newest records, and the
sums that code counts (so totals are right however many records there are).

docs/impl/22-tools-appkit.md "An app as text"."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from typing import Any, Callable

from life.tools.appkit import spec as app_spec

RECORDS_IN_PROMPT = 30  # newest records of each collection a prompt sees
APP_TEXT_CHARS = 12000  # per app, so one big app cannot crowd out the rest of the prompt
GROUP_LINES = 24  # months or choices shown per collection


def day_of(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def record_day(coll: dict, rec: dict) -> str | None:
    """The record's date: its date field, else the day it was written."""
    key = app_spec.date_field(coll) if coll.get("fields") else None
    value = (rec.get("values") or {}).get(key) if key else None
    return day_of(value) or day_of((rec.get("created_at") or "")[:10])


def _num(value: Any) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def sums_text(coll: dict, recs: list[dict]) -> str:
    bits = []
    for f in coll.get("fields") or []:
        if f["type"] in ("money", "number"):
            nums = [n for n in ((r.get("values") or {}).get(f["key"]) for r in recs) if _num(n) is not None]
            if nums:
                bits.append(f"{f['label']} {app_spec.display(f, sum(nums))}({len(nums)}건)")
    return ", ".join(bits)


def grouped(coll: dict, recs: list[dict], key_of: Callable[[dict], str | None], newest_first: bool) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for rec in recs:
        key = key_of(rec)
        if key:
            groups[key].append(rec)
    if newest_first:
        order = sorted(groups, reverse=True)
    else:
        order = sorted(groups, key=lambda k: (-len(groups[k]), k))
    lines = []
    for key in order[:GROUP_LINES]:
        sums = sums_text(coll, groups[key])
        lines.append(f"{key} {len(groups[key])}건" + (f" {sums}" if sums else ""))
    if len(order) > GROUP_LINES:
        lines.append(f"(그 밖에 {len(order) - GROUP_LINES}개 묶음)")
    return lines


SUMMARY_MONTHS = 3


def summary_lines(coll: dict, recs: list[dict]) -> list[str]:
    """For the chat prompt: the sums over every record of a collection and its newest months,
    counted in code, so totals are right however many records there are."""
    if len(recs) < 2:
        return []
    out = []
    sums = sums_text(coll, recs)
    if sums:
        out.append(f"전체 합계(코드가 셈, {len(recs):,}건): {sums}")
    if app_spec.date_field(coll):
        months = grouped(coll, recs, lambda r: (record_day(coll, r) or "")[:7] or None, True)
        months = [m for m in months if not m.startswith("(")][:SUMMARY_MONTHS]
        if len(months) > 1 or (months and sums):
            out.append("최근 달마다(코드가 셈): " + " | ".join(months))
    return out


def app_head(app: dict) -> str:
    s = app["spec"]
    head = f"- [앱 {app['id']}] {s.get('icon') or ''} {s['name']}"
    return head + (f": {s['description']}" if s.get("description") else "")


def app_body(app: dict, rows: list[dict]) -> list[str]:
    """Collections, fields and the newest records of each collection."""
    lines = []
    for c in app["spec"]["collections"]:
        kind = "한 건" if c["single"] else "여러 건"
        lines.append(f"  - 묶음 {c['key']} ({kind}): {c['label']}")
        for f in c["fields"]:
            opts = f": {'/'.join(f['options'])}" if f["options"] else ""
            need = ", 필수" if f["required"] else ""
            lines.append(f"    - {f['key']} ({f['type']}{opts}{need}): {f['label']}")
        mine = [r for r in rows if (r.get("collection") or app_spec.MAIN) == c["key"]]
        lines += [f"    {line}" for line in summary_lines(c, mine)]
        if mine:
            lines.append(f"    기록 {len(mine)}건" + (f" 중 최근 {RECORDS_IN_PROMPT}건" if len(mine) > RECORDS_IN_PROMPT else "")
                         + ":")
            for r in mine[:RECORDS_IN_PROMPT]:
                lines.append(f"    · #{r['id']} {json.dumps(r.get('values') or {}, ensure_ascii=False)}")
    return lines


def cut_app(text: str) -> str:
    if len(text) > APP_TEXT_CHARS:
        text = text[:APP_TEXT_CHARS] + "\n    (기록이 많아 뒤는 줄였어요)"
    return text


def apps_text(apps: list[dict], records: dict[int, list[dict]] | None = None) -> str:
    """The owner's apps for the chat prompt: collections, fields and the newest records."""
    blocks = [cut_app("\n".join([app_head(app)] + app_body(app, (records or {}).get(app["id"]) or [])))
              for app in apps]
    return "\n".join(blocks) if blocks else "없음"

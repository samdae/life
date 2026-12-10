"""An app as a project.

What is coming and what is late (the dated records that are not done yet), how far along the
project is, what it adds up to when it ends, and the words that find benefits related to it.
Pure code over the spec and the records, no model calls: an app the model designed is read the
way a person would read it. A choice field with a "done" option (완료, 취소, ...) or a bool field
labelled like one (완료했음, ...) marks a record done; the first date field labelled like a due
day (마감, 까지, 예정, ...) or else the first date field is when it is due.

docs/impl/22-tools-appkit.md "An app as a project"."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from life.tools.appkit.spec import display

DONE_WORDS = ("완료", "끝", "마침", "마무리", "취소", "했음", "다녀옴", "종료")
NOT_DONE_PREFIXES = ("미", "안", "못")  # 미완료, 안 함, 못 함
DONE_LABEL_WORDS = ("완료", "했", "끝", "마침", "다녀")
DUE_LABEL_WORDS = ("마감", "까지", "기한", "예정")
REMIND_DAYS = (0, 1, 3, 7)  # a reminder goes out this many days before
UPCOMING_DAYS = 7
OVERDUE_DAYS = 30  # older ones are taken as forgotten, not late
TITLE_CHARS = 40
# Words of an app's name that say nothing about what it is for.
STOP_WORDS = {"앱", "기록", "관리", "준비", "노트", "스케줄", "일정", "목록", "리스트", "계획", "메모",
              "체크리스트", "트래커", "다이어리", "도우미", "나의", "내"}


def _is_done_option(option: str) -> bool:
    o = option.replace(" ", "")
    return not o.startswith(NOT_DONE_PREFIXES) and any(w in o for w in DONE_WORDS)


def done_rule(coll: dict) -> dict | None:
    """{key, values}: the field and the values that mark a record of this collection done."""
    for f in coll["fields"]:
        if f["type"] == "choice":
            done = [o for o in f["options"] if _is_done_option(o)]
            if done and len(done) < len(f["options"]):
                return {"key": f["key"], "values": done}
    for f in coll["fields"]:
        if f["type"] == "bool" and any(w in f["label"] for w in DONE_LABEL_WORDS):
            return {"key": f["key"], "values": [True]}
    return None


def is_done(rule: dict | None, values: dict) -> bool:
    return bool(rule) and values.get(rule["key"]) in rule["values"]


def due_field(coll: dict) -> str | None:
    dated = [f for f in coll["fields"] if f["type"] == "date"]
    for f in dated:
        if any(w in f["label"] for w in DUE_LABEL_WORDS):
            return f["key"]
    return dated[0]["key"] if dated else None


def title_of(coll: dict, values: dict) -> str:
    texts = [f for f in coll["fields"] if f["type"] in ("text", "longtext") and values.get(f["key"])]
    texts.sort(key=lambda f: not f["required"])
    if texts:
        title = str(values[texts[0]["key"]])
    else:
        shown = [display(f, values[f["key"]]) for f in coll["fields"]
                 if f["type"] not in ("date", "time") and values.get(f["key"]) is not None]
        title = shown[0] if shown else coll["label"]
    return title if len(title) <= TITLE_CHARS else title[:TITLE_CHARS - 1] + "…"


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def dated(app: dict, records: list[dict], today: date) -> list[dict]:
    """Every record that has a due day, with how many days are left (negative when past)."""
    spec = app["spec"]
    out = []
    for coll in spec["collections"]:
        key = due_field(coll)
        if coll["single"] or key is None:
            continue
        rule = done_rule(coll)
        for r in records:
            if (r.get("collection") or "main") != coll["key"]:
                continue
            values = r.get("values") or {}
            day = _day(values.get(key))
            if day is None:
                continue
            out.append({"app_id": app["id"], "app_name": spec["name"], "icon": spec.get("icon") or "",
                        "color": spec.get("color") or "green", "record_id": r["id"],
                        "collection": coll["key"], "collection_label": coll["label"],
                        "title": title_of(coll, values), "date": day.isoformat(),
                        "days": (day - today).days, "done": is_done(rule, values), "knows_done": rule is not None})
    out.sort(key=lambda e: (e["date"], e["record_id"]))
    return out


def upcoming(app: dict, records: list[dict], today: date, *, within: int = UPCOMING_DAYS) -> list[dict]:
    return [e for e in dated(app, records, today) if not e["done"] and 0 <= e["days"] <= within]


def overdue(app: dict, records: list[dict], today: date) -> list[dict]:
    """Past due and not done. Only where done can be told: otherwise every past day would count."""
    return [e for e in dated(app, records, today)
            if e["knows_done"] and not e["done"] and -OVERDUE_DAYS <= e["days"] < 0]


def next_due(app: dict, records: list[dict], today: date) -> dict | None:
    return next((e for e in dated(app, records, today) if not e["done"] and e["days"] >= 0), None)


def due_for_reminder(app: dict, records: list[dict], today: date) -> list[dict]:
    return [e for e in upcoming(app, records, today, within=max(REMIND_DAYS)) if e["days"] in REMIND_DAYS]


def progress(app: dict, records: list[dict]) -> dict | None:
    """{done, total} over the collections where done can be told, or None when there is none."""
    done = total = 0
    known = False
    for coll in app["spec"]["collections"]:
        rule = done_rule(coll)
        if coll["single"] or rule is None:
            continue
        known = True
        for r in records:
            if (r.get("collection") or "main") == coll["key"]:
                total += 1
                done += is_done(rule, r.get("values") or {})
    return {"done": done, "total": total} if known and total else None


def week(app: dict, records: list[dict], today: date) -> dict:
    """The weekly look: done in the last 7 days, coming in the next 7, late."""
    since = (today - timedelta(days=7)).isoformat()
    done_lately = 0
    for coll in app["spec"]["collections"]:
        rule = done_rule(coll)
        if coll["single"] or rule is None:
            continue
        for r in records:
            if (r.get("collection") or "main") == coll["key"] and is_done(rule, r.get("values") or {}) \
                    and (r.get("updated_at") or "")[:10] >= since:
                done_lately += 1
    return {"done": done_lately, "coming": len(upcoming(app, records, today)),
            "late": len(overdue(app, records, today))}


def facts(app: dict, records: list[dict], today: date) -> list[list[str]]:
    """What a finished project adds up to, worked out by code (the summary's model call only
    writes words around these): how long it ran, how many records, money totals."""
    spec = app["spec"]
    start = (app.get("created_at") or today.isoformat())[:10]
    days = max(0, (today - (_day(start) or today)).days) + 1
    out = [["기간", f"{start} ~ {today.isoformat()} ({days}일)"]]
    for coll in spec["collections"]:
        rows = [r for r in records if (r.get("collection") or "main") == coll["key"]]
        if coll["single"]:
            values = (rows[0].get("values") or {}) if rows else {}
            for f in coll["fields"]:
                if f["type"] == "money" and values.get(f["key"]) is not None:
                    out.append([f"{coll['label']} · {f['label']}", display(f, values[f["key"]])])
            continue
        if not rows:
            continue
        rule = done_rule(coll)
        line = f"{len(rows)}건"
        if rule is not None:
            line += f" (완료 {sum(is_done(rule, r.get('values') or {}) for r in rows)}건)"
        out.append([coll["label"], line])
        for f in coll["fields"]:
            if f["type"] != "money":
                continue
            amounts = [r["values"][f["key"]] for r in rows
                       if isinstance((r.get("values") or {}).get(f["key"]), (int, float))]
            if amounts:
                out.append([f"{coll['label']} · {f['label']} 합계", display(f, sum(amounts))])
    return out


def terms(spec: dict) -> list[str]:
    """Words for finding what relates to the app: its keywords, else the telling words of its name."""
    words = list(spec.get("keywords") or [])
    for w in re.split(r"[\s·,/()\-_]+", spec.get("name") or ""):
        if len(w) >= 2 and w not in STOP_WORDS and w not in words:
            words.append(w)
    return words


def mentions(spec: dict, text: str) -> bool:
    return any(w in text for w in terms(spec))


def relates(spec: dict, *texts: Any) -> bool:
    """Whether any of the texts (a benefit's title, aliases, summary) has one of the app's words."""
    joined = " ".join(t if isinstance(t, str) else " ".join(map(str, t)) for t in texts if t)
    return mentions(spec, joined)

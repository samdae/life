"""The basic screen of an app (its records as plain lists, with a form for each collection) and its
profile link suggestions. An app's own screen is life.tools.appkit.screen; the basic screen is what is
shown before an app has one, and always when asked, so records never depend on a written screen.

docs/impl/22-tools-appkit.md "The basic screen"."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from life.core import config
from life.core.profile import fields as profile_fields
from life.core.web import fmt
from life.tools.appkit.spec import MAIN, date_field, display
from life.tools.appkit.spec import collection as get_collection

MAX_ROWS = 200


def record_day(coll: dict, record: dict) -> str:
    """The record's own date when its collection has a date field and it is filled, else the day it was made."""
    key = date_field(coll)
    value = (record.get("values") or {}).get(key) if key else None
    if isinstance(value, str) and len(value) == 10:
        return value
    try:
        moment = datetime.fromisoformat(record["created_at"].replace("Z", "+00:00"))
        return moment.astimezone(config.TZ).date().isoformat()
    except (KeyError, ValueError, AttributeError):
        return config.today_local().isoformat()


def _this_year(day: str, today: date) -> bool:
    try:
        return date.fromisoformat(day).year == today.year
    except ValueError:
        return False


def _cells(coll: dict, record: dict) -> list[list[str]]:
    values = record.get("values") or {}
    return [[f["label"], display(f, values[f["key"]])] for f in coll["fields"] if f["key"] in values]


def basic_sections(spec: dict, records: list[dict]) -> list[dict]:
    """One section per collection: its rows (by its date field, newest first, else newest made first)."""
    out = []
    for coll in spec["collections"]:
        rows = [r for r in records if (r.get("collection") or "main") == coll["key"]]  # newest first already
        key = date_field(coll)
        if key:
            rows.sort(key=lambda r: ((r.get("values") or {}).get(key) or "", r["id"]), reverse=True)
        out.append({"key": coll["key"], "label": coll["label"], "single": coll["single"],
                    "rows": [{"id": r["id"], "cells": _cells(coll, r), "values": r.get("values") or {},
                              "member_id": r.get("member_id")}
                             for r in rows[:MAX_ROWS]],
                    "more": max(0, len(rows) - MAX_ROWS)})
    return out


def record_form(coll: dict, values: dict, *, fill_today: bool) -> list[dict]:
    """The fields of a collection as the inputs of a form, each with its value and the text its input shows
    (`fill_today`: an empty date field starts as today)."""
    today = config.today_local().isoformat()
    form = []
    for f in coll["fields"]:
        value = values.get(f["key"])
        if value is None and f["type"] == "date" and fill_today:
            value = today
        form.append({**f, "value": value,
                     "text": "" if value is None or f["type"] == "bool" else
                     (fmt.group_int(value) if f["type"] == "money" else str(value))})
    return form


def form_sections(spec: dict, records: list[dict], editing: dict | None = None) -> list[dict]:
    """basic_sections, each with the form the basic screen draws for it: of the record being edited, of
    the one record of a single collection, or an empty one for a new record."""
    sections = []
    for section in basic_sections(spec, records):
        coll = get_collection(spec, section["key"])
        if editing is not None and (editing.get("collection") or MAIN) == coll["key"]:
            section["form"] = record_form(coll, editing.get("values") or {}, fill_today=False)
            section["editing"] = editing
        elif coll["single"]:
            current = section["rows"][0]["values"] if section["rows"] else {}
            section["form"] = record_form(coll, current, fill_today=False)
        else:
            section["form"] = record_form(coll, {}, fill_today=True)
        section["fed_by"] = coll.get("fed_by") or ""
        sections.append(section)
    return sections


def link_total(spec: dict, link: dict, records: list[dict], *, today: date) -> int:
    coll = get_collection(spec, link["collection"])
    total = 0
    for r in records:
        if (r.get("collection") or "main") != coll["key"]:
            continue
        values = r.get("values") or {}
        if link["where_field"] and values.get(link["where_field"]) != link["where_value"]:
            continue
        if not _this_year(record_day(coll, r), today):
            continue
        n = values.get(link["field"])
        if isinstance(n, (int, float)) and not isinstance(n, bool):
            total += n
    return int(round(total))


def link_suggestions(spec: dict, records: list[dict], profile: dict, *, today: date) -> list[dict]:
    """Links whose total of this year is above zero and differs from the profile value."""
    out = []
    for index, link in enumerate(spec.get("links") or []):
        pf = profile_fields.FIELD_BY_KEY.get(link["profile_field"])
        if pf is None:
            continue
        total = link_total(spec, link, records, today=today)
        current: Any = profile.get(pf.key)
        if total > 0 and current != total:
            coll = get_collection(spec, link["collection"])
            labels = {f["key"]: f["label"] for f in coll["fields"]}
            where = f"'{link['where_value']}' " if link["where_field"] else ""
            out.append({"index": index, "profile_field": pf.key, "label": pf.label,
                        "what": f"올해 {where}{labels.get(link['field'], link['field'])} 합계",
                        "total": total, "total_text": f"{total:,}원",
                        "current": None if current is None else f"{int(current):,}원"})
    return out

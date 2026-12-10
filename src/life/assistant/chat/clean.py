"""Checking what the model answered before it becomes a proposal: answers to open questions, the
screen to open, records for the member's apps. docs/impl/41-assistant-chat.md

A proposal stands only on the member's own words: its quote must be in what they wrote (or the
turn has photos), and what it names (a question, an app, a record) must be theirs. Whatever does
not pass is dropped without a word. (Profile values are checked by life.core.profile.text.)
"""

from __future__ import annotations

import logging
from typing import Any

from life.assistant.chat import judging
from life.core.profile.text import parse_json, quote_source
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo
from life.tools.appkit import spec as app_spec

log = logging.getLogger("life.pipeline")

MAX_ANSWER_CHARS = 2000
MAX_RECORDS = 30  # a pasted schedule or estimate can hold many
RECORD_ACTIONS = ("add", "change", "remove")


def answers(data: dict, me_conn, said: str, photos: bool = False) -> list[dict]:
    """Answers to the open questions that are not a profile field, one per question (the last wins)."""
    open_free = {q["id"]: q for q in judging.open_questions(me_conn) if not q["field_key"]}
    out: dict[int, dict] = {}
    for a in data.get("answers") or []:
        q = open_free.get(a.get("question_id"))
        answer = (a.get("answer") or "").strip()
        quote = (a.get("quote") or "").strip()
        source = quote_source(quote, said, photos)
        if q is None or not answer or len(answer) > MAX_ANSWER_CHARS or source is None:
            continue
        out[q["id"]] = {"question_id": q["id"], "question": q["text"], "answer": answer, "quote": quote}
        if source == "photo":
            out[q["id"]]["from_photo"] = True
    return list(out.values())


def open_target(target: Any, targets: dict[str, tuple[str, str]], apps: dict[int, dict]) -> dict | None:
    """The screen to open: {url, label} of one of `targets` or of an active app ("app:<id>")."""
    if not isinstance(target, str):
        return None
    if target in targets:
        url, label = targets[target]
        return {"url": url, "label": label}
    if target.startswith("app:"):
        try:
            app = apps.get(int(target[4:]))
        except ValueError:
            return None
        if app is not None:
            return {"url": f"/apps/{app['id']}", "label": app["spec"]["name"]}
    return None


def _record_add(app: dict, r: dict) -> dict:
    coll = app_spec.collection(app["spec"], r.get("collection") or app_spec.MAIN)
    values = app_spec.clean_record(app["spec"], coll["key"], parse_json(r.get("values_json")),
                                   partial=coll["single"])
    return {"action": "add", "collection": coll["key"], "collection_label": coll["label"], "values": values,
            "display": [[f["label"], app_spec.display(f, values[f["key"]])]
                        for f in coll["fields"] if f["key"] in values]}


def _record_change(app: dict, rec: dict, r: dict) -> dict:
    """A change to a record: the given fields (null empties one), checked as the whole record it
    makes. display: [label, before, after] of each field that changes."""
    coll = app_spec.collection(app["spec"], rec.get("collection") or app_spec.MAIN)
    changes = parse_json(r.get("values_json"))
    if not isinstance(changes, dict):
        raise app_spec.SpecError("바꿀 내용이 올바르지 않아요.")
    own = {f["key"] for f in coll["fields"]}
    emptied = sorted(k for k, v in changes.items() if v is None and k in own)
    given = {k: v for k, v in changes.items() if v is not None}
    clean = app_spec.clean_record(app["spec"], coll["key"], given, partial=True) if given else {}
    before = {k: v for k, v in (rec.get("values") or {}).items() if k in own}
    after = {k: v for k, v in {**before, **clean}.items() if k not in emptied}
    app_spec.clean_record(app["spec"], coll["key"], after)  # still a whole record (required fields)
    display = [[f["label"], app_spec.display(f, before.get(f["key"])) or "(없음)",
                app_spec.display(f, after.get(f["key"])) or "(비움)"]
               for f in coll["fields"] if before.get(f["key"]) != after.get(f["key"])]
    if not display:
        raise app_spec.SpecError("바뀌는 것이 없어요.")
    return {"action": "change", "collection": coll["key"], "collection_label": coll["label"],
            "record_id": rec["id"], "title": project.title_of(coll, before),
            "values": {**clean, **{k: None for k in emptied}}, "display": display}


def _record_remove(app: dict, rec: dict) -> dict:
    coll = app_spec.collection(app["spec"], rec.get("collection") or app_spec.MAIN)
    values = rec.get("values") or {}
    shown = [[f["label"], app_spec.display(f, values[f["key"]])]
             for f in coll["fields"] if values.get(f["key"]) is not None][:4]
    return {"action": "remove", "collection": coll["key"], "collection_label": coll["label"],
            "record_id": rec["id"], "title": project.title_of(coll, values), "values": {}, "display": shown}


def records(data: dict, apps: dict[int, dict], said: str, me_conn, photos: bool = False) -> list[dict]:
    """New records, changes and removals for the owner's active apps. A change or removal names
    a record of that app by id; a change must leave a whole record behind."""
    out = []
    for r in data.get("records") or []:
        app = apps.get(r.get("app_id"))
        quote = (r.get("quote") or "").strip()
        action = r.get("action") or "add"
        source = quote_source(quote, said, photos)
        if app is None or action not in RECORD_ACTIONS or source is None:
            continue
        try:
            if action == "add":
                item = _record_add(app, r)
            else:
                rid = r.get("record_id")
                rec = app_repo.get_record(me_conn, rid) if isinstance(rid, int) and not isinstance(rid, bool) else None
                if rec is None or rec["app_id"] != app["id"]:
                    log.info("chat: dropped a %s of a record that app %s does not have", action, app["id"])
                    continue
                item = _record_change(app, rec, r) if action == "change" else _record_remove(app, rec)
        except app_spec.SpecError as exc:
            log.info("chat: dropped a record %s for app %s: %s", action, app["id"], exc)
            continue
        out.append({"app_id": app["id"], "app_name": app["spec"]["name"], **item, "quote": quote,
                    **({"from_photo": True} if source == "photo" else {})})
        if len(out) >= MAX_RECORDS:
            break
    return out

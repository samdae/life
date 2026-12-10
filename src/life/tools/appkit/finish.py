"""Finishing a project: the summary written when an app's work is done, and archiving it with that.

    draft(me_conn, app, message, profile, provider) -> the proposal (nothing is stored)
    apply(me_conn, app_id, proposal)                -> the app is archived with the summary

The numbers are worked out by code (project.facts), the words by the model, and the profile values
the end of it changes (a wedding done: married) each quote the records or the owner's words.
The chat does both (the app menu's 마무리하기 is a link that opens the chat with the sentence).

docs/impl/22-tools-appkit.md "Finishing"."""

from __future__ import annotations

import json
from typing import Any

from life.core import config
from life.core.llm.provider import LLMProvider, load_schema, render_prompt
from life.core.profile.text import clean_values, dictionary_text, profile_lines
from life.tools.appkit import project
from life.tools.appkit import repo as app_repo
from life.tools.appkit import spec as app_spec
from life.tools.appkit.describe import app_body, app_head

FINISH_RECORD_CHARS = 40_000
SUMMARY_HIGHLIGHTS = 6
SUMMARY_KEYS = ("title", "summary", "highlights", "facts", "written_on")


def records_text(app: dict, records: list[dict]) -> str:
    colls = {c["key"]: c for c in app["spec"]["collections"]}
    lines = []
    for r in reversed(records):  # oldest first
        coll = colls.get(r.get("collection") or app_spec.MAIN)
        label = coll["label"] if coll else (r.get("collection") or "")
        lines.append(f"- [{label}] {json.dumps(r.get('values') or {}, ensure_ascii=False)}")
    text = "\n".join(lines)
    if len(text) > FINISH_RECORD_CHARS:
        text = text[:FINISH_RECORD_CHARS] + "\n(기록이 많아 뒤는 줄였어요)"
    return text or "없음"


def draft(me_conn, app: dict, message: str, profile: dict, provider: LLMProvider) -> dict:
    """The summary of a project the owner is finishing: numbers worked out by code, words by the
    model, and the profile values the end of it changes (e.g. a wedding done: married), each
    quoting the records or the owner's words. Nothing is stored until the owner applies it."""
    today = config.today_local()
    records = app_repo.list_records(me_conn, app["id"])
    facts = project.facts(app, records, today)
    spec = app["spec"]
    record_lines = records_text(app, records)
    prompt = render_prompt(
        "finish", today=today.isoformat(), dictionary=dictionary_text(), profile_lines=profile_lines(profile),
        app="\n".join([app_head(app)] + app_body(app, [])),
        facts="\n".join(f"- {label}: {text}" for label, text in facts),
        records=record_lines, message=message)
    data = provider.run("finish", prompt, schema=load_schema("finish"), tier="normal").data
    values = [{**v, "source": "finish"} for v in clean_values(data, profile, f"{message}\n{record_lines}")]

    def line(value: Any, limit: int) -> str:
        s = value.strip() if isinstance(value, str) else ""
        return s if len(s) <= limit else s[:limit - 1] + "…"

    highlights = [line(h, 80) for h in data.get("highlights") or [] if line(h, 80)][:SUMMARY_HIGHLIGHTS]
    return {"app_id": app["id"], "app_name": spec["name"], "icon": spec.get("icon") or "",
            "color": spec.get("color") or "green", "title": line(data.get("title"), 40) or spec["name"],
            "summary": line(data.get("summary"), 600), "highlights": highlights, "facts": facts,
            "written_on": today.isoformat(), "values": values}


def apply(me_conn, app_id: int, proposal: dict) -> bool:
    """Archive the app with the summary of a proposal draft() made. False when the app is not there
    or is not in use any more (finished, archived or deleted before)."""
    app = app_repo.get_app(me_conn, app_id)
    if app is None or app["status"] != "active":
        return False
    app_repo.finish_app(me_conn, app_id, {k: proposal[k] for k in SUMMARY_KEYS})
    return True

"""Looking up app records beyond what the chat prompt shows. See docs/IMPLEMENTATION.md 8.14
"Lookup".

The chat prompt carries only the newest records of the active apps. When a question needs more
(older records, totals over a period, an archived or deleted app), the chat model asks for a
lookup: app ids (or none: every app), words and a period. Code then searches every record of the
apps the member sees, in any state (active, archived, finished, deleted), counts and adds up the
matches itself, and the model reads the matching records and writes the answer, in parts when
there are many. When nothing turns up it searches wider before it gives up: every app with the
same words, then every record of every app. Only then does the answer ask the member where it was.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import defaultdict
from datetime import date
from typing import Any, Callable

from life.core import config
from life.tools.appkit import spec as app_spec
from life.core import family as family_repo
from life.tools.appkit import repo as app_repo
from life.core.llm.provider import LLMProvider, load_schema, render_prompt

log = logging.getLogger("life.pipeline")

CHUNK_CHARS = 60_000  # record lines (or notes) per model call
MAX_PARTS = 100  # a safety stop, about six million characters of records
LINE_CHARS = 600  # one record line
NOTES_CHARS = 4_000  # what one part hands on
GROUP_LINES = 24  # months or choices shown per collection
CHOICE_GROUPS = 3  # choice fields grouped per collection
MAX_WORDS = 8
NONE = "없음"

PROGRESS_SEARCH = "앱 기록을 찾는 중이에요."
PROGRESS_WIDE = "다른 앱 기록까지 넓혀 찾는 중이에요."
PROGRESS_ALL = "모든 앱의 기록을 처음부터 읽는 중이에요. 오래 걸릴 수 있어요."
PROGRESS_JOIN = "찾은 것을 모아 답을 쓰는 중이에요."
NO_RECORDS = "찾아볼 앱 기록이 아직 없어요."
NOT_FOUND = ("앱 기록을 모두 찾아봤지만 맞는 것을 못 찾았어요. 어느 앱에 적었는지, 대략 언제쯤인지 "
             "알려 주시면 다시 찾아볼게요.")


def _norm(s: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s)).lower())


def _day(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def clean_request(raw: Any) -> dict | None:
    """The chat's `lookup` as {app_ids, words, date_from, date_to}, or None when there is none."""
    if not isinstance(raw, dict):
        return None
    ids = [i for i in raw.get("app_ids") or [] if isinstance(i, int) and not isinstance(i, bool)]
    words = []
    for w in raw.get("words") or []:
        if isinstance(w, str) and _norm(w) and w.strip() not in words:
            words.append(w.strip())
    start, end = _day(raw.get("date_from")), _day(raw.get("date_to"))
    if start and end and start > end:
        start, end = end, start
    return {"app_ids": list(dict.fromkeys(ids)), "words": words[:MAX_WORDS], "date_from": start, "date_to": end}


# --- searching ---------------------------------------------------------------------------------------


def state_label(app: dict) -> str:
    if app.get("deleted_at"):
        return "지운 앱"
    if app.get("status") == "archived":
        return "마무리한 앱" if app.get("finished_at") else "보관한 앱"
    return "쓰는 앱"


def _collections(app: dict) -> dict[str, dict]:
    return {c["key"]: c for c in app["spec"]["collections"]}


def _coll_of(app: dict, rec: dict) -> dict:
    key = rec.get("collection") or app_spec.MAIN
    return _collections(app).get(key) or {"key": key, "label": key, "fields": [], "single": False}


def record_day(coll: dict, rec: dict) -> str | None:
    """The record's date: its date field, else the day it was written."""
    key = app_spec.date_field(coll) if coll.get("fields") else None
    value = (rec.get("values") or {}).get(key) if key else None
    return _day(value) or _day((rec.get("created_at") or "")[:10])


def _pairs(coll: dict, rec: dict) -> list[tuple[str, str]]:
    values = rec.get("values") or {}
    known = {f["key"] for f in coll.get("fields") or []}
    out = [(f["label"], app_spec.display(f, values.get(f["key"])))
           for f in coll.get("fields") or [] if values.get(f["key"]) not in (None, "")]
    out += [(k, str(v)) for k, v in values.items() if k not in known and v not in (None, "")]
    return out


def record_line(app: dict, coll: dict, rec: dict, names: dict[int, str]) -> str:
    body = " · ".join(f"{label} {text}" for label, text in _pairs(coll, rec)) or "(빈 기록)"
    by = names.get(rec.get("member_id")) if app.get("shared") else None
    line = (f"#{rec['id']} [{app['name']} · {coll['label']}] {body}"
            f" (적은 날 {(rec.get('created_at') or '')[:10]}{f', 적은 사람 {by}' if by else ''})")
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS - 1] + "…"


def _hit(coll: dict, rec: dict, words: list[str], start: str | None, end: str | None) -> bool:
    if start or end:
        day = record_day(coll, rec)
        if day is None or (start and day < start) or (end and day > end):
            return False
    if words:
        text = _norm(" ".join(f"{label} {value}" for label, value in _pairs(coll, rec)) + coll["label"])
        if not any(_norm(w) in text for w in words):
            return False
    return True


def search(me_conn, app_ids: list[int], words: list[str], start: str | None, end: str | None) -> dict:
    """Every record of the apps the member sees (only `app_ids` when given), in any state, that
    holds one of the words (any, when none) and falls in the period. Groups keep the app order
    and, inside one, the records oldest first."""
    apps = app_repo.list_apps(me_conn, status=None, deleted=None)
    if app_ids:
        wanted = set(app_ids)
        apps = [a for a in apps if a["id"] in wanted]
    scanned, groups = 0, []
    for app in apps:
        rows = list(reversed(app_repo.list_records(me_conn, app["id"])))  # oldest first
        scanned += len(rows)
        by_coll: dict[str, list[dict]] = defaultdict(list)
        colls: dict[str, dict] = {}
        for rec in rows:
            coll = _coll_of(app, rec)
            if _hit(coll, rec, words, start, end):
                colls[coll["key"]] = coll
                by_coll[coll["key"]].append(rec)
        for key, recs in by_coll.items():
            totals = len([r for r in rows if (r.get("collection") or app_spec.MAIN) == key])
            groups.append({"app": app, "coll": colls[key], "records": recs, "total": totals})
    return {"apps": apps, "scanned": scanned, "groups": groups,
            "matched": sum(len(g["records"]) for g in groups)}


# --- what code counts --------------------------------------------------------------------------------


def _num(value: Any) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _sums_text(coll: dict, recs: list[dict]) -> str:
    bits = []
    for f in coll.get("fields") or []:
        if f["type"] in ("money", "number"):
            nums = [n for n in ((r.get("values") or {}).get(f["key"]) for r in recs) if _num(n) is not None]
            if nums:
                bits.append(f"{f['label']} {app_spec.display(f, sum(nums))}({len(nums)}건)")
    return ", ".join(bits)


def _grouped(coll: dict, recs: list[dict], key_of: Callable[[dict], str | None], newest_first: bool) -> list[str]:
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
        sums = _sums_text(coll, groups[key])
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
    sums = _sums_text(coll, recs)
    if sums:
        out.append(f"전체 합계(코드가 셈, {len(recs):,}건): {sums}")
    if app_spec.date_field(coll):
        months = _grouped(coll, recs, lambda r: (record_day(coll, r) or "")[:7] or None, True)
        months = [m for m in months if not m.startswith("(")][:SUMMARY_MONTHS]
        if len(months) > 1 or (months and sums):
            out.append("최근 달마다(코드가 셈): " + " | ".join(months))
    return out


def totals_text(found: dict) -> str:
    """Counts and sums of the matching records, worked out in code: per app and collection, in
    all, by month, and by each choice field."""
    if not found["groups"]:
        return NONE
    out = []
    for g in found["groups"]:
        app, coll, recs = g["app"], g["coll"], g["records"]
        out.append(f"- [앱 {app['id']}] {app['name']} ({state_label(app)}) · {coll['label']}: "
                   f"맞는 기록 {len(recs):,}건 / 이 묶음 전체 {g['total']:,}건")
        sums = _sums_text(coll, recs)
        if sums:
            out.append(f"  합계: {sums}")
        if len(recs) > 1:
            months = _grouped(coll, recs, lambda r: (record_day(coll, r) or "")[:7] or None, True)
            if len(months) > 1:
                out.append("  달마다: " + " | ".join(months))
            for f in [f for f in coll.get("fields") or [] if f["type"] == "choice"][:CHOICE_GROUPS]:
                kinds = _grouped(coll, recs, lambda r, k=f["key"]: (r.get("values") or {}).get(k), False)
                if kinds:
                    out.append(f"  {f['label']}마다: " + " | ".join(kinds))
    return "\n".join(out)


def scope_text(found: dict, words: list[str], start: str | None, end: str | None) -> str:
    apps = ", ".join(f"[앱 {a['id']}] {a['name']}({state_label(a)})" for a in found["apps"]) or NONE
    period = f"{start or '처음'} ~ {end or '지금'}" if (start or end) else "전체 기간"
    return (f"찾은 앱: {apps}\n찾은 낱말: {', '.join(words) if words else '없음(모든 기록)'}\n기간: {period}\n"
            f"뒤진 기록 {found['scanned']:,}건 중 맞는 기록 {found['matched']:,}건")


# --- reading ---------------------------------------------------------------------------------------


def _chunks(lines: list[str], limit: int) -> list[str]:
    parts, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) + 1 > limit:
            parts.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        parts.append("\n".join(cur))
    return parts


class _Reader:
    def __init__(self, provider: LLMProvider, question: str, history: str, progress: Callable[[str], None]):
        self.provider, self.question, self.history, self.progress = provider, question, history, progress
        self.calls = 0

    def call(self, mode: str, scope: str, totals: str, part: str, material: str) -> dict:
        prompt = render_prompt(
            "lookup", today=config.today_local().isoformat(), mode=mode, question=self.question,
            history=self.history, scope=scope, totals=totals, part=part, material=material)
        self.calls += 1
        data = self.provider.run("lookup", prompt, schema=load_schema("lookup"), tier="mid").data
        return {"reply": (data.get("reply") or "").strip(), "found": data.get("found") is True,
                "notes": (data.get("notes") or "").strip()}

    def read(self, found: dict, scope: str, totals: str, names: dict[int, str]) -> dict:
        lines = [record_line(g["app"], g["coll"], r, names) for g in found["groups"] for r in g["records"]]
        parts = _chunks(lines, CHUNK_CHARS)
        if len(parts) <= 1:
            return self.call("답하기", scope, totals, "맞는 기록 전부", parts[0] if parts else NONE)
        cut = len(parts) > MAX_PARTS
        parts = parts[:MAX_PARTS]
        notes = self._notes(parts, scope, totals, f"기록 {found['matched']:,}건")
        while sum(len(n) + 1 for n in notes) > CHUNK_CHARS and len(notes) > 1:
            notes = self._notes(_chunks(notes, CHUNK_CHARS), scope, totals, "모은 메모")
        self.progress(PROGRESS_JOIN)
        part = f"{len(parts)}부분에서 모은 메모" + (f" (기록이 너무 많아 앞 {MAX_PARTS}부분만 읽음)" if cut else "")
        return self.call("답하기", scope, totals, part, "\n".join(notes) if notes else "없음 (어느 부분에도 관련된 기록이 없음)")

    def _notes(self, parts: list[str], scope: str, totals: str, what: str) -> list[str]:
        notes = []
        for i, chunk in enumerate(parts, 1):
            self.progress(f"{what}을 나눠 읽는 중이에요 ({i}/{len(parts)}).")
            d = self.call("메모하기", scope, totals, f"{i}/{len(parts)}부분", chunk)
            if d["found"] and d["notes"]:
                notes.append(f"[{i}/{len(parts)}부분] {d['notes'][:NOTES_CHARS]}")
        return notes


def run(me_conn, request: dict, *, question: str, history: str, provider: LLMProvider,
        progress: Callable[[str], None] = lambda text: None) -> dict:
    """Answer `question` from the app records: as asked, then wider (every app with the same
    words and period), then every record of every app. {reply, found, matched, scanned, apps,
    wide, calls}."""
    ids, words, start, end = request["app_ids"], request["words"], request["date_from"], request["date_to"]
    plans = [(ids, words, start, end, PROGRESS_SEARCH)]
    if ids:
        plans.append(([], words, start, end, PROGRESS_WIDE))
    if words or start or end:
        plans.append(([], [], None, None, PROGRESS_ALL))
    names = {m["id"]: m["name"] for m in family_repo.list_members(me_conn)}
    reader = _Reader(provider, question, history, progress)
    last: dict | None = None
    found: dict = {"apps": [], "scanned": 0, "matched": 0, "groups": []}
    for level, (p_ids, p_words, p_start, p_end, text) in enumerate(plans):
        progress(text)
        found = search(me_conn, p_ids, p_words, p_start, p_end)
        if found["matched"] == 0:
            continue
        last = reader.read(found, scope_text(found, p_words, p_start, p_end), totals_text(found), names)
        if last["found"]:
            break
    info = {"matched": found["matched"], "scanned": found["scanned"],
            "apps": list({g["app"]["id"]: g["app"]["name"] for g in found["groups"]}.values()),
            "wide": level > 0, "calls": reader.calls}
    if last is not None and last["found"]:
        return {"reply": last["reply"] or NOT_FOUND, "found": True, **info}
    if found["scanned"] == 0:
        return {"reply": NO_RECORDS, "found": False, **info}
    reply = last["reply"] if last is not None and last["reply"] else NOT_FOUND
    return {"reply": reply, "found": False, **info}

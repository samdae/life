"""App specs and record values: validation and display. See docs/IMPLEMENTATION.md section 8.15.

A spec says what an app keeps: one or more collections (kinds of records), each with its fields.
How the app looks is its screen (life.tools.appkit.screen), written separately. All records live in life's
own database under these fields, so the chat and the rest of life can read and add to them.

The model writes the spec; every spec and every record passes through here before it is stored,
and the messages are Korean because the owner sees them. Specs stored before collections existed
(one `fields` list and `views`) are read through upgrade_spec.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any

from life.core.profile import fields as profile_fields

FIELD_TYPES = ("text", "longtext", "number", "money", "date", "time", "choice", "bool")
TYPE_LABELS = {"text": "글", "longtext": "긴 글", "number": "숫자", "money": "금액", "date": "날짜",
               "time": "시각", "choice": "고르기", "bool": "예/아니오"}
# Accent colours of an app: (light theme, dark theme). The same pairs as .accent-* in life-ui.css,
# so the app's icon and bar in life and its own screen (the frame's --accent) are one colour.
COLORS: dict[str, tuple[str, str]] = {
    "green": ("#1f8a6a", "#7fdcb9"), "teal": ("#0f8f8a", "#86dde0"), "blue": ("#2f62d0", "#9dbaff"),
    "indigo": ("#4a4fc0", "#b0b4ff"), "purple": ("#7046b8", "#d0b8ff"), "pink": ("#c8407e", "#ffa8cf"),
    "red": ("#c8322a", "#ffaaa0"), "orange": ("#c8601e", "#ffc08f"), "amber": ("#a87400", "#f6d68e"),
    "gray": ("#5a6270", "#cdd2db"),
}
DEFAULT_COLOR = "green"
DEFAULT_ICON = "📋"
MAIN = "main"  # the one collection of an app made before collections existed
MAX_COLLECTIONS = 6
MAX_FIELDS = 20
MAX_LINKS = 3
MAX_OPTIONS = 20
MAX_SEED = 60
MAX_KEYWORDS = 8  # words that find benefits related to the app (life.tools.appkit.project)
KEYWORD_CHARS = 12
TEXT_CHARS = 200
LONGTEXT_CHARS = 4000

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
# The app's server code (docs/APP_CONTAINER.md 3.2, 4): functions the screen calls (actions), functions
# run on a schedule (jobs) and the outside accounts the code signs in with. Keys are the code's
# function names, so actions and jobs share one set of keys.
MAX_ACTIONS = 8
MAX_JOBS = 4
MAX_ACCOUNTS = 3
MAX_ACCOUNT_FIELDS = 4
EVERY = {"5m": 300, "10m": 600, "15m": 900, "30m": 1800, "1h": 3600, "3h": 10800, "6h": 21600,
         "12h": 43200, "1d": 86400}
EVERY_LABELS = {"5m": "5분마다", "10m": "10분마다", "15m": "15분마다", "30m": "30분마다", "1h": "1시간마다",
                "3h": "3시간마다", "6h": "6시간마다", "12h": "12시간마다", "1d": "하루 한 번"}
JOB_TIMEOUT = 120
MAX_JOB_TIMEOUT = 600
_WHEN_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-4]):([0-5]\d)$")
_RESERVED_FUNCS = {"ctx", "life", "main", "test", "self"}
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_NUMERIC = ("number", "money")


class SpecError(ValueError):
    """A spec or record that does not pass. The message is shown to the owner."""


def _text(value: Any, what: str, *, low: int, high: int) -> str:
    if not isinstance(value, str):
        raise SpecError(f"{what}이(가) 글자가 아니에요.")
    s = value.strip()
    if not low <= len(s) <= high:
        raise SpecError(f"{what}은(는) {low}~{high}자여야 해요.")
    return s


def _key(value: Any, what: str, seen: set[str]) -> str:
    if not isinstance(value, str) or not _KEY_RE.match(value):
        raise SpecError(f"{what} '{value}'은(는) 영문 소문자로 시작하는 24자 이내여야 해요.")
    if value in seen:
        raise SpecError(f"{what} '{value}'이(가) 두 번 나와요.")
    seen.add(value)
    return value


def upgrade_spec(spec: Any) -> Any:
    """A spec of the shape before collections (fields + views) as a one-collection spec.

    Not a check: specs from the database were checked when they were stored. Views are dropped;
    the app's screen shows records now."""
    if not isinstance(spec, dict) or "collections" in spec or "fields" not in spec:
        return spec
    out = {"name": spec.get("name"), "icon": spec.get("icon"), "description": spec.get("description") or "",
           "color": spec.get("color") or DEFAULT_COLOR,
           "collections": [{"key": MAIN, "label": "기록", "single": False, "fields": spec.get("fields")}],
           "links": [{**link, "collection": MAIN} for link in spec.get("links") or [] if isinstance(link, dict)]}
    return out


def _field(raw: Any, seen: set[str], where: str) -> dict:
    if not isinstance(raw, dict):
        raise SpecError(f"{where}의 칸 설명이 올바르지 않아요.")
    key = _key(raw.get("key"), f"{where}의 칸 이름", seen)
    label = _text(raw.get("label"), f"칸 '{key}'의 이름", low=1, high=20)
    ftype = raw.get("type")
    if ftype not in FIELD_TYPES:
        raise SpecError(f"칸 '{label}'의 종류 '{ftype}'은(는) 쓸 수 없어요.")
    options: list[str] = []
    if ftype == "choice":
        raw_opts = raw.get("options")
        if not isinstance(raw_opts, list) or not 1 <= len(raw_opts) <= MAX_OPTIONS:
            raise SpecError(f"고르기 칸 '{label}'에는 선택지가 1~{MAX_OPTIONS}개 있어야 해요.")
        for opt in raw_opts:
            o = _text(opt, f"'{label}'의 선택지", low=1, high=20)
            if o in options:
                raise SpecError(f"'{label}'의 선택지 '{o}'이(가) 두 번 나와요.")
            options.append(o)
    unit = raw.get("unit") or ""
    if not isinstance(unit, str) or len(unit.strip()) > 6:
        raise SpecError(f"칸 '{label}'의 단위는 6자 이내여야 해요.")
    unit = unit.strip()
    if ftype == "money" and not unit:
        unit = "원"
    return {"key": key, "label": label, "type": ftype, "required": bool(raw.get("required")),
            "options": options, "unit": unit}


def _collection(raw: Any, seen: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise SpecError("기록 묶음 설명이 올바르지 않아요.")
    key = _key(raw.get("key"), "기록 묶음 이름", seen)
    label = _text(raw.get("label"), f"기록 묶음 '{key}'의 이름", low=1, high=20)
    raw_fields = raw.get("fields")
    if not isinstance(raw_fields, list) or not 1 <= len(raw_fields) <= MAX_FIELDS:
        raise SpecError(f"'{label}'의 칸은 1~{MAX_FIELDS}개여야 해요.")
    field_keys: set[str] = set()
    fields = [_field(f, field_keys, f"'{label}'") for f in raw_fields]
    out = {"key": key, "label": label, "single": bool(raw.get("single")), "fields": fields}
    if isinstance(raw.get("fed_by"), str) and raw["fed_by"].strip():
        out["fed_by"] = raw["fed_by"].strip()
    return out


def _function(raw: Any, seen: set[str], what: str) -> tuple[str, str]:
    if not isinstance(raw, dict):
        raise SpecError(f"{what} 설명이 올바르지 않아요.")
    key = _key(raw.get("key"), f"{what} 이름", seen)
    if key in _RESERVED_FUNCS:
        raise SpecError(f"{what} 이름으로 '{key}'는 쓸 수 없어요.")
    return key, _text(raw.get("label"), f"{what} '{key}'의 이름", low=1, high=20)


def _job(raw: Any, seen: set[str]) -> dict:
    key, label = _function(raw, seen, "자동 작업")
    every = raw.get("every")
    if every not in EVERY:
        raise SpecError(f"자동 작업 '{label}'의 주기는 {', '.join(EVERY)} 중 하나여야 해요.")
    when = raw.get("when") or ""
    if not isinstance(when, str) or (when and not _WHEN_RE.match(when.strip())):
        raise SpecError(f"자동 작업 '{label}'의 시간대는 '06:00-23:00' 모양이어야 해요.")
    timeout = raw.get("timeout") or JOB_TIMEOUT
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 10 <= timeout <= MAX_JOB_TIMEOUT:
        timeout = JOB_TIMEOUT
    return {"key": key, "label": label, "every": every, "when": when.strip(), "weekdays": bool(raw.get("weekdays")),
            "timeout": timeout}


def _account(raw: Any, seen: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise SpecError("계정 설명이 올바르지 않아요.")
    key = _key(raw.get("key"), "계정 이름", seen)
    label = _text(raw.get("label"), f"계정 '{key}'의 이름", low=1, high=30)
    fields = raw.get("fields") or ["id", "password"]
    if (not isinstance(fields, list) or not 1 <= len(fields) <= MAX_ACCOUNT_FIELDS
            or not all(isinstance(f, str) and _KEY_RE.match(f) for f in fields) or len(set(fields)) != len(fields)):
        raise SpecError(f"계정 '{label}'의 칸이 올바르지 않아요.")
    return {"key": key, "label": label, "fields": list(fields)}


def _code_parts(spec: dict, collections: list[dict]) -> dict:
    """actions, jobs and accounts of a spec; only the ones it has (an app without server code keeps
    the spec it always had)."""
    out: dict = {}
    funcs: set[str] = set()
    raw_actions = spec.get("actions") or []
    if not isinstance(raw_actions, list) or len(raw_actions) > MAX_ACTIONS:
        raise SpecError(f"화면이 부르는 기능은 {MAX_ACTIONS}개까지예요.")
    actions = []
    for raw in raw_actions:
        key, label = _function(raw, funcs, "기능")
        actions.append({"key": key, "label": label})
    raw_jobs = spec.get("jobs") or []
    if not isinstance(raw_jobs, list) or len(raw_jobs) > MAX_JOBS:
        raise SpecError(f"자동 작업은 {MAX_JOBS}개까지예요.")
    jobs = [_job(raw, funcs) for raw in raw_jobs]
    raw_accounts = spec.get("accounts") or []
    if not isinstance(raw_accounts, list) or len(raw_accounts) > MAX_ACCOUNTS:
        raise SpecError(f"계정은 {MAX_ACCOUNTS}개까지예요.")
    account_keys: set[str] = set()
    accounts = [_account(raw, account_keys) for raw in raw_accounts]
    for c in collections:
        if "fed_by" in c and c["fed_by"] not in funcs:
            c.pop("fed_by")
    if actions:
        out["actions"] = actions
    if jobs:
        out["jobs"] = jobs
    if accounts:
        out["accounts"] = accounts
    return out


def has_code(spec: dict) -> bool:
    """Whether the app needs server code (an action or a job)."""
    return bool(spec.get("actions") or spec.get("jobs"))


def _link(raw: Any, by_key: dict[str, dict]) -> dict:
    if not isinstance(raw, dict):
        raise SpecError("프로필 연결 설명이 올바르지 않아요.")
    pf = profile_fields.FIELD_BY_KEY.get(raw.get("profile_field") or "")
    if pf is None or pf.derived or pf.type != "money":
        raise SpecError(f"프로필 칸 '{raw.get('profile_field')}'에는 연결할 수 없어요(금액 칸만 돼요).")
    coll = by_key.get(raw.get("collection") or "")
    if coll is None or coll["single"]:
        raise SpecError(f"프로필 '{pf.label}' 연결의 기록 묶음이 없거나 한 건짜리예요.")
    fields = {f["key"]: f for f in coll["fields"]}
    field = raw.get("field")
    if field not in fields or fields[field]["type"] not in _NUMERIC:
        raise SpecError(f"프로필 '{pf.label}'에 더할 칸은 숫자나 금액 칸이어야 해요.")
    where_field, where_value = raw.get("where_field"), raw.get("where_value")
    if (where_field is None) != (where_value is None):
        raise SpecError(f"프로필 '{pf.label}' 연결의 조건이 반쪽만 있어요.")
    if where_field is not None:
        wf = fields.get(where_field)
        if wf is None or wf["type"] != "choice" or where_value not in wf["options"]:
            raise SpecError(f"프로필 '{pf.label}' 연결의 조건은 고르기 칸과 그 선택지여야 해요.")
    return {"collection": coll["key"], "profile_field": pf.key, "field": field,
            "where_field": where_field, "where_value": where_value}


def validate_spec(spec: Any) -> dict:
    """A cleaned copy of the spec, or SpecError naming the first broken rule."""
    spec = upgrade_spec(spec)
    if not isinstance(spec, dict):
        raise SpecError("설계도가 올바르지 않아요.")
    name = _text(spec.get("name"), "앱 이름", low=1, high=20)
    icon = spec.get("icon") or DEFAULT_ICON
    if not isinstance(icon, str) or not 1 <= len(icon.strip()) <= 4:
        icon = DEFAULT_ICON
    description = spec.get("description") or ""
    if not isinstance(description, str) or len(description.strip()) > 80:
        raise SpecError("앱 설명은 80자 이내여야 해요.")
    color = spec.get("color") if spec.get("color") in COLORS else DEFAULT_COLOR
    raw_colls = spec.get("collections")
    if not isinstance(raw_colls, list) or not 1 <= len(raw_colls) <= MAX_COLLECTIONS:
        raise SpecError(f"기록 묶음은 1~{MAX_COLLECTIONS}개여야 해요.")
    seen: set[str] = set()
    collections = [_collection(c, seen) for c in raw_colls]
    by_key = {c["key"]: c for c in collections}
    raw_links = spec.get("links") or []
    if not isinstance(raw_links, list) or len(raw_links) > MAX_LINKS:
        raise SpecError(f"프로필 연결은 {MAX_LINKS}개까지예요.")
    links = [_link(link, by_key) for link in raw_links]
    return {"name": name, "icon": icon.strip(), "description": description.strip(), "color": color,
            "collections": collections, "links": links, "keywords": clean_keywords(spec.get("keywords")),
            **_code_parts(spec, collections)}


def clean_keywords(raw: Any) -> list[str]:
    """Words that find benefits related to the app: short, distinct, at most MAX_KEYWORDS. Any
    that do not fit are dropped rather than failing the spec (they only help a search)."""
    out: list[str] = []
    for word in raw if isinstance(raw, list) else []:
        if not isinstance(word, str):
            continue
        w = word.strip()
        if 2 <= len(w) <= KEYWORD_CHARS and w not in out:
            out.append(w)
        if len(out) >= MAX_KEYWORDS:
            break
    return out


def collection(spec: dict, key: Any) -> dict:
    for c in spec["collections"]:
        if c["key"] == key:
            return c
    raise SpecError(f"이 앱에는 '{key}' 기록 묶음이 없어요.")


def color_pair(spec: dict) -> tuple[str, str]:
    return COLORS.get(spec.get("color") or "", COLORS[DEFAULT_COLOR])


# --- records ---------------------------------------------------------------------------------------


def _number(value: Any, label: str) -> int | float:
    if isinstance(value, bool):
        raise SpecError(f"'{label}'에는 숫자를 넣어 주세요.")
    if isinstance(value, str):
        try:
            value = float(value.replace(",", "").strip())
        except ValueError:
            raise SpecError(f"'{label}'에는 숫자를 넣어 주세요.") from None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SpecError(f"'{label}'에는 숫자를 넣어 주세요.")
    return int(value) if float(value).is_integer() else float(value)


def _value(f: dict, value: Any) -> Any:
    label, ftype = f["label"], f["type"]
    if ftype in ("text", "longtext"):
        if not isinstance(value, str):
            value = str(value)
        limit = TEXT_CHARS if ftype == "text" else LONGTEXT_CHARS
        value = value.strip()
        if len(value) > limit:
            raise SpecError(f"'{label}'은(는) {limit}자 이내로 적어 주세요.")
        return value
    if ftype == "number":
        return _number(value, label)
    if ftype == "money":
        n = _number(value, label)
        if n < 0 or not float(n).is_integer():
            raise SpecError(f"'{label}'에는 0 이상의 원 단위 금액을 넣어 주세요.")
        return int(n)
    if ftype == "date":
        if not isinstance(value, str) or not _DAY_RE.match(value.strip()):
            raise SpecError(f"'{label}'은(는) 2026-12-08처럼 적어 주세요.")
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            raise SpecError(f"'{label}'의 날짜가 없는 날이에요.") from None
    if ftype == "time":
        m = _TIME_RE.match(value.strip()) if isinstance(value, str) else None
        if m is None:
            raise SpecError(f"'{label}'은(는) 14:30처럼 적어 주세요.")
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    if ftype == "choice":
        if value not in f["options"]:
            raise SpecError(f"'{label}'은(는) {', '.join(f['options'])} 중에서 골라 주세요.")
        return value
    if ftype == "bool":
        if isinstance(value, bool):
            return value
        if value in ("예", "true", "1", 1):
            return True
        if value in ("아니오", "false", "0", 0):
            return False
        raise SpecError(f"'{label}'은(는) 예나 아니오로 골라 주세요.")
    raise SpecError(f"'{label}'의 종류를 알 수 없어요.")


def clean_record(spec: dict, collection_key: Any, values: Any, *, partial: bool = False) -> dict:
    """Values that fit the collection's fields: unknown keys and empty values dropped.
    `partial`: only the values given are checked (a change still to be merged with a record)."""
    coll = collection(spec, collection_key)
    if not isinstance(values, dict):
        raise SpecError("기록 내용이 올바르지 않아요.")
    out: dict[str, Any] = {}
    for f in coll["fields"]:
        raw = values.get(f["key"])
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            if f["required"] and not partial:
                raise SpecError(f"'{f['label']}'을(를) 넣어 주세요.")
            continue
        out[f["key"]] = _value(f, raw)
    if not out:
        raise SpecError("넣을 내용이 없어요.")
    return out


def clean_seed(spec: dict, raw: Any) -> list[dict]:
    """Starter records the model proposed: those that fit, at most MAX_SEED, one per single collection."""
    out: list[dict] = []
    singles: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        values = item.get("values")
        if values is None and isinstance(item.get("values_json"), str):
            try:
                values = json.loads(item["values_json"])
            except ValueError:
                continue
        try:
            coll = collection(spec, item.get("collection"))
            clean = clean_record(spec, coll["key"], values)
        except SpecError:
            continue
        if coll["single"]:
            if coll["key"] in singles:
                continue
            singles.add(coll["key"])
        out.append({"collection": coll["key"], "values": clean})
        if len(out) >= MAX_SEED:
            break
    return out


# --- display -----------------------------------------------------------------------------------------


def _num_text(n: int | float) -> str:
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.2f}".rstrip("0").rstrip(".")
    return f"{int(n):,}"


def display(field: dict, value: Any) -> str:
    if value is None:
        return ""
    if field["type"] == "bool":
        return "예" if value else "아니오"
    if field["type"] in _NUMERIC and isinstance(value, (int, float)) and not isinstance(value, bool):
        return _num_text(value) + (field.get("unit") or "")
    return str(value)


def date_field(coll: dict) -> str | None:
    for f in coll["fields"]:
        if f["type"] == "date":
            return f["key"]
    return None


def _field_text(f: dict) -> str:
    extra = f": {'/'.join(f['options'])}" if f["options"] else ""
    if f["unit"] and f["type"] != "money":
        extra += f", {f['unit']}"
    need = ", 필수" if f["required"] else ""
    return f"{f['label']}({TYPE_LABELS[f['type']]}{extra}{need})"


def describe(spec: dict) -> list[str]:
    """Korean lines for the build card and the design fold: the collections and the profile links."""
    by_key = {c["key"]: c for c in spec["collections"]}
    lines = []
    for c in spec["collections"]:
        kind = "한 건" if c["single"] else "여러 건"
        lines.append(f"{c['label']} ({kind}): " + ", ".join(_field_text(f) for f in c["fields"]))
    for link in spec["links"]:
        pf = profile_fields.FIELD_BY_KEY[link["profile_field"]]
        coll = by_key[link["collection"]]
        labels = {f["key"]: f["label"] for f in coll["fields"]}
        where = f"{labels[link['where_field']]} '{link['where_value']}'인 " if link["where_field"] else ""
        lines.append(f"프로필 연결: 올해 {coll['label']} 중 {where}{labels[link['field']]} 합계 → {pf.label}")
    for job in spec.get("jobs") or []:
        when = f" ({job['when']}{', 평일만' if job.get('weekdays') else ''})" if job["when"] or job.get("weekdays") else ""
        lines.append(f"자동 작업: {job['label']} · {EVERY_LABELS[job['every']]}{when}")
    for action in spec.get("actions") or []:
        lines.append(f"화면 버튼 기능: {action['label']}")
    for account in spec.get("accounts") or []:
        lines.append(f"필요한 계정: {account['label']}")
    return lines

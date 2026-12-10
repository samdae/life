"""One value of a record: the field types, what a value of each type must be on its way in (clean) and
how it is shown as text (display). Which fields a collection has is its spec (life.tools.appkit.spec),
which shows these names as its own: other modules say spec.SpecError, spec.display.

docs/impl/22-tools-appkit.md "Spec and records"."""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

FIELD_TYPES = ("text", "longtext", "number", "money", "date", "time", "choice", "bool")
TYPE_LABELS = {"text": "글", "longtext": "긴 글", "number": "숫자", "money": "금액", "date": "날짜",
               "time": "시각", "choice": "고르기", "bool": "예/아니오"}
NUMERIC = ("number", "money")
TEXT_CHARS = 200
LONGTEXT_CHARS = 4000

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class SpecError(ValueError):
    """A spec or record that does not pass. The message is shown to the owner."""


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


def clean(field: dict, value: Any) -> Any:
    """The value as the field keeps it, or SpecError saying what the field takes."""
    label, ftype = field["label"], field["type"]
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
        if value not in field["options"]:
            raise SpecError(f"'{label}'은(는) {', '.join(field['options'])} 중에서 골라 주세요.")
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


def _num_text(n: int | float) -> str:
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.2f}".rstrip("0").rstrip(".")
    return f"{int(n):,}"


def display(field: dict, value: Any) -> str:
    if value is None:
        return ""
    if field["type"] == "bool":
        return "예" if value else "아니오"
    if field["type"] in NUMERIC and isinstance(value, (int, float)) and not isinstance(value, bool):
        return _num_text(value) + (field.get("unit") or "")
    return str(value)

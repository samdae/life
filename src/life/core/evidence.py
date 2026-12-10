"""Quote verification and evidence windows. See docs/IMPLEMENTATION.md section 8.1."""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from typing import Sequence

_MIDDOTS = frozenset("ㆍ·•‧∙")
_SINGLE_QUOTES = frozenset("‘’‚‛")
_DOUBLE_QUOTES = frozenset("“”„‟")
_TILDES = frozenset("～〜")
_MIN_QUOTE_CHARS = 4
_GAP = "\n[…]\n"


@lru_cache(maxsize=16)
def _normalize_with_map(s: str) -> tuple[str, list[int]]:
    """Normalize character by character; the map gives the source index of every output char.

    Cached because one section text is checked against dozens of quotes. Callers only read the
    returned list.
    """
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(s):
        # ㆍ (U+318D) would turn into a jamo under NFKC, so unify the dots first.
        for c in ("·" if ch in _MIDDOTS else unicodedata.normalize("NFKC", ch)):
            if c.isspace():
                continue
            if c in _MIDDOTS:
                c = "·"
            elif c in _SINGLE_QUOTES:
                c = "'"
            elif c in _DOUBLE_QUOTES:
                c = '"'
            elif c in _TILDES:
                c = "~"
            chars.append(c)
            index.append(i)
    out: list[str] = []
    out_index: list[int] = []
    for j, c in enumerate(chars):
        if c == "," and 0 < j < len(chars) - 1 and chars[j - 1].isdigit() and chars[j + 1].isdigit():
            continue
        out.append(c)
        out_index.append(index[j])
    return "".join(out), out_index


def normalize_text(s: str) -> str:
    return _normalize_with_map(s)[0]


def quote_in_text(quote: str | None, text: str) -> bool:
    return locate_quote(quote, text) is not None


def locate_quote(quote: str | None, text: str) -> tuple[int, int] | None:
    """Span (start, end) of the quote in the ORIGINAL text, or None."""
    if not quote:
        return None
    nq = normalize_text(quote)
    if len(nq) < _MIN_QUOTE_CHARS:
        return None
    nt, index = _normalize_with_map(text)
    pos = nt.find(nq)
    if pos < 0:
        return None
    return index[pos], index[pos + len(nq) - 1] + 1


def evidence_windows(text: str, quotes: Sequence[str], *, max_chars: int, radius: int = 500) -> str:
    if len(text) <= max_chars:
        return text
    spans: list[tuple[int, int]] = []
    for quote in quotes:
        span = locate_quote(quote, text)
        if span is None:
            continue
        start = max(0, span[0] - radius)
        end = min(len(text), span[1] + radius)
        start = text.rfind("\n", 0, start) + 1  # 0 when there is no earlier line break
        nl = text.find("\n", end)
        end = len(text) if nl < 0 else nl
        spans.append((start, end))
    if not spans:
        return text[:max_chars]
    spans.sort()
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    pieces: list[str] = []
    used = 0
    for start, end in merged:
        piece = text[start:end]
        cost = len(piece) + (len(_GAP) if pieces else 0)
        if used + cost > max_chars:
            continue
        pieces.append(piece)
        used += cost
    if not pieces:
        # Every merged span is larger than the cap: keep the start of the first one.
        return text[merged[0][0]:merged[0][0] + max_chars]
    return _GAP.join(pieces)

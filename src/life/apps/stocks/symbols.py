"""Which stock is meant. docs/impl/35-apps-stocks.md

- suggest: stocks as a name is typed, from Naver's stock autocomplete (Korean and US listings);
- resolve: the symbol and the names behind a ticker, a code or a name, from Yahoo Finance's search.
Neither needs a key. Without an answer the words typed stand in, so a trend can still be looked for.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
import urllib.parse
import urllib.request
from typing import Callable

log = logging.getLogger("life.stocks")

MAX_QUERY = 40
UA = "Mozilla/5.0 (life personal app)"

_SUFFIX = re.compile(r"[,\s]+(Corporation|Corp\.?|Incorporated|Inc\.?|Co\.?,?\s*Ltd\.?|Ltd\.?|Holdings?|"
                     r"plc|N\.V\.|S\.A\.|Company|Group)$", re.I)
_HANGUL = re.compile(r"[가-힣]")


def http_get(url: str, timeout: int = 15) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def clean_name(name: str) -> str:
    name = re.sub(r"\(주\)|㈜|주식회사", "", name or "").strip()
    for _ in range(2):
        name = _SUFFIX.sub("", name).strip()
    return name


def _english_name(symbol: str, fetch: Callable[[str], bytes]) -> str | None:
    """A Korean listing's English name from Yahoo's US edition ("Samsung Electronics"), for the SNS
    search; None when it has none."""
    url = ("https://query2.finance.yahoo.com/v1/finance/search?" +
           urllib.parse.urlencode({"q": symbol, "quotesCount": 3, "newsCount": 0, "lang": "en-US", "region": "US"}))
    try:
        quotes = json.loads(fetch(url)).get("quotes") or []
    except Exception:  # noqa: BLE001 - the short name stays
        return None
    for x in quotes:
        if isinstance(x, dict) and x.get("symbol") == symbol:
            name = clean_name(str(x.get("longname") or ""))
            return name if name and not _HANGUL.search(name) else None
    return None


NAVER_AC = "https://ac.stock.naver.com/ac"
MAX_SUGGEST = 8
SUGGEST_SECONDS = 600
CODE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.\-]{0,14}$")
_KR_CODE = re.compile(r"^[0-9][0-9A-Z]{5}$")  # 005930, 0004V0
_suggested: dict[str, tuple[float, list[dict]]] = {}


def suggest(q: str, fetch: Callable[[str], bytes] | None = None) -> list[dict]:
    """[{code, name, market, nation}]: stocks whose Korean or English name or code begins like q, from
    Naver's stock autocomplete (no key; Korean and US listings). Raises when Naver does not answer.
    Kept for 10 minutes when it comes from the network, so typing does not ask twice."""
    q = " ".join((q or "").split())[:MAX_QUERY]
    if not q:
        return []
    cached = _suggested.get(q.lower()) if fetch is None else None
    if cached and time.monotonic() - cached[0] < SUGGEST_SECONDS:
        return cached[1]
    url = NAVER_AC + "?" + urllib.parse.urlencode({"q": q, "target": "stock"})
    data = json.loads((fetch or http_get)(url))
    out = []
    for x in data.get("items") or [] if isinstance(data, dict) else []:
        if not isinstance(x, dict) or x.get("category", "stock") != "stock":
            continue
        code, name = str(x.get("code") or "").strip(), html.unescape(str(x.get("name") or "")).strip()
        if code and name and CODE.match(code):
            out.append({"code": code, "name": name[:60], "market": str(x.get("typeName") or x.get("typeCode") or ""),
                        "nation": str(x.get("nationCode") or "")})
    out = out[:MAX_SUGGEST]
    if fetch is None:
        if len(_suggested) > 500:
            _suggested.clear()
        _suggested[q.lower()] = (time.monotonic(), out)
    return out


def _korean_name_of(code: str, fetch: Callable[[str], bytes]) -> str | None:
    """The Korean name Naver gives a code ("NVDA" → "엔비디아"), for the column search."""
    try:
        return next((x["name"] for x in suggest(code, fetch) if x["code"].upper() == code.upper()), None)
    except Exception:  # noqa: BLE001
        return None


def resolve(query: str, fetch: Callable[[str], bytes] = http_get, name: str | None = None) -> dict:
    """{query, symbol, ticker, name, name_en, name_ko, exchange, korean}. A Korean name typed is
    turned into its code first (suggest). name: the name picked from the suggestions. Without an
    answer from Yahoo the code (or the words typed) and the name picked stand in."""
    q, known = query.strip(), (name or "").strip() or None
    if _HANGUL.search(q):
        try:
            items = suggest(q, fetch)
        except Exception as exc:  # noqa: BLE001
            log.info("stocks: suggest failed for %r: %s", q, exc)
            items = []
        pick = next((x for x in items if x["name"] == q), items[0] if items else None)
        if pick is not None:
            q, known = pick["code"], pick["name"]
    hangul = bool(_HANGUL.search(q))
    korean_code = bool(_KR_CODE.match(q.upper()))
    fallback = {"query": q, "symbol": None, "ticker": None if hangul else q.upper(), "name": known or q,
                "name_en": q if not hangul else (known or q), "name_ko": known if known and _HANGUL.search(known) else None,
                "exchange": None, "korean": hangul or korean_code}
    if hangul:
        return fallback
    url = ("https://query2.finance.yahoo.com/v1/finance/search?" +
           urllib.parse.urlencode({"q": q, "quotesCount": 6, "newsCount": 0, "lang": "ko-KR", "region": "KR"}))
    try:
        quotes = json.loads(fetch(url)).get("quotes") or []
    except Exception as exc:  # noqa: BLE001 - the typed words still work
        log.info("stocks: yahoo search failed for %r: %s", q, exc)
        quotes = []
    quotes = [x for x in quotes if isinstance(x, dict) and x.get("symbol") and x.get("quoteType") in ("EQUITY", "ETF")]
    if not quotes:
        return fallback
    up = q.upper()
    best = next((x for x in quotes if x["symbol"].upper() == up or x["symbol"].split(".")[0].upper() == up), quotes[0])
    symbol = best["symbol"]
    korean = symbol.endswith((".KS", ".KQ"))
    long_name, short_name = str(best.get("longname") or ""), str(best.get("shortname") or "")
    name_en = clean_name(short_name if korean else (long_name or short_name)) or symbol
    if korean:  # the Korean edition names it in Hangul and shortens the English ("SamsungElec")
        name_en = _english_name(symbol, fetch) or name_en
        name = clean_name(long_name) if _HANGUL.search(long_name) else (known or name_en)
        name_ko = name if _HANGUL.search(name) else None
    else:
        name = name_en
        name_ko = known if known and _HANGUL.search(known) else _korean_name_of(symbol.split(".")[0], fetch)
    return {"query": q, "symbol": symbol, "ticker": symbol.split(".")[0], "name": name or name_en,
            "name_en": name_en, "name_ko": name_ko, "exchange": best.get("exchange"), "korean": korean}

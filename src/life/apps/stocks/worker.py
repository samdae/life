"""The trend worker: one thread that takes the oldest queued trend and makes it. docs/impl/35-apps-stocks.md

run is one trend from start to end: resolve the stock (symbols), gather its SNS, news and columns
(gather), then the summary (summary). The row's progress says which step runs; the page polls it.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from typing import Callable

from life.apps.stocks import gather, repo, summary, symbols
from life.core import config
from life.core.db import conn as db_conn
from life.core.llm.provider import LLMProvider, get_provider

log = logging.getLogger("life.stocks")

P_RESOLVE = "종목을 찾는 중이에요"
P_SOCIAL = "SNS를 모으는 중이에요 (1~3분)"
P_NEWS = "뉴스를 모으는 중이에요"
P_COLUMNS = "관련 컬럼을 찾는 중이에요"
P_SUMMARY = "동향을 정리하는 중이에요 (1~3분)"


def run(family, trend: dict, provider: LLMProvider | None = None, *,
        fetch: Callable[[str], bytes] = symbols.http_get,
        run_program: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> None:
    tid = trend["id"]
    try:
        repo.set_values(family, tid, progress=P_RESOLVE)
        info = symbols.resolve(trend["query"], fetch, name=trend.get("name"))
        repo.set_values(family, tid, symbol=info.get("symbol") or info.get("ticker"),
                        name=info.get("name_ko") or info["name"], progress=P_SOCIAL)
        notes = []
        social_rows, note = gather.social(info, run_program)
        notes += [note] if note else []
        repo.set_values(family, tid, progress=P_NEWS)
        news_rows, note = gather.news(info, fetch)
        notes += [note] if note else []
        repo.set_values(family, tid, progress=P_COLUMNS)
        column_rows, note = gather.columns(info)
        notes += [note] if note else []
        sources = {"info": info, "social": social_rows, "news": news_rows, "columns": column_rows, "notes": notes}
        repo.set_values(family, tid, sources_json=json.dumps(sources, ensure_ascii=False), progress=P_SUMMARY)
        if not (social_rows or news_rows or column_rows):
            raise RuntimeError("모은 자료가 없어요. 티커나 이름을 확인해 주세요.")
        result = summary.summarize(info, sources, provider or get_provider())
        repo.set_values(family, tid, result_json=json.dumps(result, ensure_ascii=False), status="done", progress=None,
                        finished_at=config.now_iso())
    except repo.TrendGone:
        log.info("stocks: trend %s was deleted while it ran; stopped", tid)
    except Exception as exc:  # noqa: BLE001 - the page shows it
        log.warning("stocks: trend %s failed: %s", tid, exc)
        message = str(exc) if isinstance(exc, RuntimeError) else "동향을 정리하지 못했어요. 잠시 뒤에 다시 찾아 주세요."
        try:
            repo.set_values(family, tid, status="error", error=message, progress=None, finished_at=config.now_iso())
        except repo.TrendGone:
            pass


def process_next(provider: LLMProvider | None = None) -> bool:
    family = db_conn.connect_family()
    try:
        trend = repo.claim(family)
        if trend is None:
            return False
        run(family, trend, provider)
        return True
    finally:
        family.close()


_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop(poll_seconds: float) -> None:
    try:
        family = db_conn.connect_family()
        try:
            repo.recover(family)
        finally:
            family.close()
    except Exception:  # noqa: BLE001
        log.exception("stock trend recovery failed")
    while not _stop.is_set():
        did = False
        try:
            did = process_next()
        except Exception:  # noqa: BLE001
            log.exception("stock trend worker iteration failed")
        if not did:
            _stop.wait(poll_seconds)


def start_worker(poll_seconds: float = 2.0) -> None:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(poll_seconds,), name="life-stock-trends", daemon=True)
        _thread.start()


def stop_worker(timeout: float = 5.0) -> None:
    global _thread
    with _lock:
        thread = _thread
        _stop.set()
    if thread is not None:
        thread.join(timeout)
    with _lock:
        _thread = None

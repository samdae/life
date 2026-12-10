"""주식칼럼: GANT's column reads and the ticker trend job (life/apps/stocks: gant, symbols, gather,
summary, repo, worker, trend). docs/impl/35-apps-stocks.md"""

from __future__ import annotations

import json
import subprocess
import time

import pytest

YAHOO_NVDA = {"quotes": [
    {"symbol": "NVDA", "quoteType": "EQUITY", "longname": "NVIDIA Corporation", "shortname": "NVIDIA Corp",
     "exchange": "NMS"},
    {"symbol": "NVD.F", "quoteType": "EQUITY", "longname": "NVIDIA Corp (Frankfurt)", "exchange": "FRA"}]}
YAHOO_SAMSUNG = {"quotes": [
    {"symbol": "005930.KS", "quoteType": "EQUITY", "longname": "삼성전자(주)", "shortname": "SamsungElec",
     "exchange": "KSC"}]}
YAHOO_SAMSUNG_EN = {"quotes": [
    {"symbol": "005930.KS", "quoteType": "EQUITY", "longname": "Samsung Electronics Co., Ltd.",
     "shortname": "SamsungElec", "exchange": "KSC"}]}

NAVER_NVDA = {"items": [{"category": "stock", "code": "NVDA", "name": "엔비디아", "typeName": "NASDAQ",
                         "nationCode": "USA"}]}
NAVER_SAMSUNG = {"items": [
    {"category": "stock", "code": "005930", "name": "삼성전자", "typeName": "코스피", "nationCode": "KOR"},
    {"category": "industry", "code": "반도체", "name": "반도체 업종"},
    {"category": "stock", "code": "<bad>", "name": "이상한 코드"},
    {"category": "stock", "code": "005935", "name": "삼성전자우", "typeCode": "KOSPI", "nationCode": "KOR"}]}

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss><channel>
<item><title>Nvidia beats estimates - Reuters</title><link>https://news.example/a</link>
  <pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Nvidia beats estimates - Reuters</title><link>https://news.example/dup</link>
  <pubDate>Mon, 07 Dec 2026 09:00:00 GMT</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Chip stocks slide - CNBC</title><link>https://news.example/b</link>
  <pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate><source url="https://cnbc.com">CNBC</source></item>
</channel></rss>"""

L30 = {"results": [
    {"source": "stocktwits", "title": "$NVDA&#39;s looking strong", "url": "https://st.example/1",
     "published_at": "2026-12-08T03:00:00Z", "relevance_score": 0.4, "summary": "bulls"},
    {"source": "polymarket", "title": "Will NVDA close above 200?", "url": "https://pm.example/2",
     "published_at": "2026-12-07", "relevance_score": 0.9, "summary": "62% yes"},
    {"source": "hackernews", "title": "", "url": "https://hn.example/3"}]}

RESULT = {"headline": "실적 기대와 반도체 약세가 엇갈려요", "mood": "엇갈림",
          "summary": "실적은 기대를 넘었지만 반도체 주가는 약해요.",
          "points": [{"text": "실적이 예상을 넘었어요", "refs": ["N2", "S1", "X9"]},
                     {"text": "컬럼은 수요를 길게 봐요", "refs": ["C1"]}],
          "columns_view": "메르는 AI 수요가 오래 간다고 봐요.", "watch": ["다음 실적 발표"]}


def fetcher(pages: dict):
    """A fake HTTP GET: the first key the URL contains picks the answer (bytes, or an exception)."""
    seen = []

    def fetch(url):
        seen.append(url)
        for key, value in pages.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
        raise AssertionError(f"unexpected URL {url}")

    fetch.seen = seen
    return fetch


def program(stdout: dict | bytes, returncode: int = 0):
    calls = []

    def run(args, **kwargs):
        calls.append({"args": args, **kwargs})
        out = stdout if isinstance(stdout, bytes) else json.dumps(stdout).encode("utf-8")
        return subprocess.CompletedProcess(args, returncode, out, b"")

    run.calls = calls
    return run


@pytest.fixture
def script(life_home, tmp_path, monkeypatch):
    path = tmp_path / "last30days.py"
    path.write_text("# stand-in", encoding="utf-8")
    monkeypatch.setenv("LIFE_LAST30DAYS_SCRIPT", str(path))
    return path


@pytest.fixture
def family(life_home):
    from life.core.db import conn

    c = conn.connect_family()
    yield c
    c.close()


@pytest.fixture
def gant_columns(monkeypatch):
    from life.apps.stocks import gant

    asked = []

    def search(q="", tag="", page=1, limit=gant.PAGE_SIZE, offset=None):
        asked.append(q)
        return {"total": 1, "posts": [{"post_id": "224305346386", "title": "젠슨 황이 칭찬한 기업",
                                       "published_at": "2026-06-05T00:10:00+09:00"}]}

    def column(post_id):
        return {"post_id": post_id, "comment": {"summary": "요약", "takeaway": "AI 수요가 길다", "watch": "수주"}}

    monkeypatch.setattr(gant, "search", search)
    monkeypatch.setattr(gant, "column", column)
    return asked


# --- gant -----------------------------------------------------------------------------------------


def test_gant_reads_the_day_the_archive_and_one_column(life_home, monkeypatch):
    from life.apps.stocks import gant

    calls = []
    monkeypatch.setattr(gant, "_get", lambda path, params=None: calls.append((path, params)) or {"posts": []})
    gant.daily()
    gant.daily("2026-12-08")
    gant.daily("어제")
    gant.search(q=" 엔비디아 ", page=3)
    gant.search(tag="맞춤형ai반도체")
    gant.search(tag="bad tag!")
    assert calls[:3] == [(gant.COLUMNS, {"daily": "1"}), (gant.COLUMNS, {"day": "2026-12-08"}),
                         (gant.COLUMNS, {"daily": "1"})]
    assert calls[3] == (gant.COLUMNS, {"offset": "40", "limit": "20", "q": "엔비디아"})
    assert calls[4][1]["tag"] == "맞춤형ai반도체" and "tag" not in calls[5][1]
    assert gant.column("../etc") is None and len(calls) == 6
    gant.column("224305346386")
    assert calls[-1] == (f"{gant.COLUMNS}/224305346386", None)


def test_gant_down_is_its_own_error(life_home, monkeypatch):
    from life.apps.stocks import gant

    monkeypatch.setenv("LIFE_GANT_URL", "http://127.0.0.1:9")  # nothing listens there
    with pytest.raises(gant.GantUnavailable):
        gant.daily()


# --- resolve, news, social --------------------------------------------------------------------------


def test_resolve_finds_the_symbol_and_a_plain_name(life_home):
    from life.apps.stocks import symbols

    fetch = fetcher({"ac.stock.naver.com": NAVER_NVDA, "finance/search": YAHOO_NVDA})
    us = symbols.resolve("nvda", fetch)
    assert us == {"query": "nvda", "symbol": "NVDA", "ticker": "NVDA", "name": "NVIDIA", "name_en": "NVIDIA",
                  "name_ko": "엔비디아", "exchange": "NMS", "korean": False}
    assert "q=NVDA" in fetch.seen[-1]  # the Korean name, for the column search
    # Naver not answering: no Korean name, nothing else lost
    assert symbols.resolve("nvda", fetcher({"finance/search": YAHOO_NVDA}))["name_ko"] is None
    kr = symbols.resolve("005930", fetcher({"lang=en-US": YAHOO_SAMSUNG_EN, "finance/search": YAHOO_SAMSUNG}))
    assert (kr["symbol"], kr["ticker"], kr["name"], kr["name_en"], kr["name_ko"], kr["korean"]) == \
        ("005930.KS", "005930", "삼성전자", "Samsung Electronics", "삼성전자", True)
    # no English edition answer: the short English name stays
    kr = symbols.resolve("005930", fetcher({"lang=en-US": OSError("x"), "finance/search": YAHOO_SAMSUNG}))
    assert kr["name_en"] == "SamsungElec"


def test_resolve_falls_back_to_the_words_typed(life_home):
    from life.apps.stocks import symbols

    hangul = fetcher({})  # Naver does not answer either
    info = symbols.resolve("삼성전자", hangul)
    assert len(hangul.seen) == 1 and "ac.stock.naver.com" in hangul.seen[0]
    assert info["name"] == "삼성전자" and info["ticker"] is None and info["korean"]
    # a stock picked from the suggestions keeps its name when Yahoo is down
    picked = symbols.resolve("005930", fetcher({"finance/search": OSError("offline")}), name="삼성전자")
    assert (picked["ticker"], picked["name"], picked["name_ko"], picked["korean"]) == ("005930", "삼성전자", "삼성전자", True)
    down = symbols.resolve("tsla", fetcher({"finance/search": OSError("offline")}))
    assert (down["symbol"], down["ticker"], down["name"], down["korean"]) == (None, "TSLA", "tsla", False)


def test_a_korean_name_is_turned_into_its_code_first(life_home):
    from life.apps.stocks import symbols

    fetch = fetcher({"ac.stock.naver.com": NAVER_SAMSUNG, "lang=en-US": YAHOO_SAMSUNG_EN,
                     "finance/search": YAHOO_SAMSUNG})
    info = symbols.resolve("삼성", fetch)
    assert (info["query"], info["symbol"], info["name"], info["name_en"], info["name_ko"]) == \
        ("005930", "005930.KS", "삼성전자", "Samsung Electronics", "삼성전자")
    assert "q=005930" in fetch.seen[1]  # Yahoo is asked for the code, not the Hangul it cannot read
    exact = symbols.resolve("삼성전자우", fetcher({"ac.stock.naver.com": NAVER_SAMSUNG, "finance/search": {"quotes": []}}))
    assert (exact["query"], exact["name"]) == ("005935", "삼성전자우")


def test_suggest_lists_stocks_from_naver(life_home, monkeypatch):
    from life.apps.stocks import symbols

    fetch = fetcher({"ac.stock.naver.com": NAVER_SAMSUNG})
    assert symbols.suggest("  삼성  ", fetch) == [
        {"code": "005930", "name": "삼성전자", "market": "코스피", "nation": "KOR"},
        {"code": "005935", "name": "삼성전자우", "market": "KOSPI", "nation": "KOR"}]
    assert "q=%EC%82%BC%EC%84%B1&target=stock" in fetch.seen[0]
    assert symbols.suggest("   ", fetch) == [] and len(fetch.seen) == 1
    many = {"items": [{"category": "stock", "code": f"A{i}", "name": f"회사{i}"} for i in range(12)]}
    assert len(symbols.suggest("회사", fetcher({"naver": many}))) == symbols.MAX_SUGGEST
    with pytest.raises(OSError):
        symbols.suggest("삼성", fetcher({"naver": OSError("offline")}))
    # from the network: kept for a while, so typing the same word does not ask again
    asked = []
    monkeypatch.setattr(symbols, "_suggested", {})
    monkeypatch.setattr(symbols, "http_get", lambda url: asked.append(url) or json.dumps(NAVER_NVDA).encode("utf-8"))
    assert symbols.suggest("엔비")[0]["code"] == "NVDA" and symbols.suggest("엔비")[0]["name"] == "엔비디아"
    assert len(asked) == 1


def test_news_reads_google_news_newest_first_without_repeats(life_home):
    from life.apps.stocks import gather

    fetch = fetcher({"news.google.com": RSS.encode("utf-8")})
    rows, note = gather.news({"name": "NVIDIA", "name_en": "NVIDIA", "ticker": "NVDA", "korean": False}, fetch)
    assert note is None
    assert [(r["title"], r["source"], r["published_at"]) for r in rows] == [
        ("Chip stocks slide", "CNBC", "2026-12-08"), ("Nvidia beats estimates", "Reuters", "2026-12-07")]
    assert "hl=en-US" in fetch.seen[0] and "when%3A30d" in fetch.seen[0]
    gather.news({"name": "삼성전자", "name_en": "SamsungElec", "ticker": "005930", "korean": True}, fetch)
    assert "hl=ko" in fetch.seen[1] and "%EC%82%BC%EC%84%B1" in fetch.seen[1]
    rows, note = gather.news({"name": "x", "name_en": "x", "korean": False}, fetcher({"news": OSError("x")}))
    assert rows == [] and note


def test_social_runs_last30days_with_the_keyless_sources(script, monkeypatch):
    from life.apps.stocks import gather

    monkeypatch.setenv("CLAUDECODE", "1")
    run = program(L30)
    rows, note = gather.social({"name": "NVIDIA", "name_en": "NVIDIA", "ticker": "NVDA", "korean": False}, run)
    assert note is None
    assert [r["source"] for r in rows] == ["polymarket", "stocktwits"]  # by relevance; the untitled one dropped
    assert rows[1]["published_at"] == "2026-12-08" and rows[1]["title"] == "$NVDA's looking strong"
    call = run.calls[0]
    args = call["args"]
    assert args[args.index("--search") + 1] == gather.SOCIAL_SOURCES and "--ticker" in args
    assert args[args.index("--ticker") + 1] == "NVDA:NVIDIA" and "$NVDA NVIDIA" in args
    assert "CLAUDECODE" not in call["env"] and call["env"]["LAST30DAYS_ALLOW_ENGINE_PLAN"] == "1"


def test_social_says_why_it_has_nothing(life_home, script, monkeypatch, tmp_path):
    from life.apps.stocks import gather

    kr = {"name": "삼성전자", "name_en": "SamsungElec", "ticker": "005930", "korean": True}
    run = program(L30)
    gather.social(kr, run)
    assert "--ticker" not in run.calls[0]["args"]  # a Korean listing has no cashtag
    assert gather.social(kr, program(b"", returncode=1)) == ([], "SNS 수집이 실패했어요.")
    assert gather.social(kr, program(b"not json"))[1] == "SNS 수집 결과를 읽지 못했어요."
    assert gather.social(kr, program({"results": []})) == ([], "최근 30일 SNS에서 찾은 글이 없어요.")
    monkeypatch.setenv("LIFE_LAST30DAYS_SCRIPT", str(tmp_path / "missing.py"))
    assert gather.social(kr, run)[1].startswith("last30days가")


# --- the job --------------------------------------------------------------------------------------


def test_clean_result_keeps_only_known_references():
    from life.apps.stocks import summary

    sources = {"social": [{}], "news": [{}, {}], "columns": [{}]}
    out = summary.clean_result({**RESULT, "mood": "대박"}, sources)
    assert out["mood"] == "엇갈림"
    assert [p["refs"] for p in out["points"]] == [["N2", "S1"], ["C1"]]


def test_a_trend_is_made_from_the_numbered_sources(family, script, gant_columns):
    from life.core.context import Ctx
    from life.core.llm.fake import FakeProvider
    from life.apps.stocks import report as stocks_report
    from life.apps.stocks import repo, trend, worker

    tid = repo.create(family, 1, "NVDA")
    provider = FakeProvider({"stock_trend": RESULT})
    fetch = fetcher({"ac.stock.naver.com": NAVER_NVDA, "finance/search": YAHOO_NVDA,
                     "news.google.com": RSS.encode("utf-8")})
    claimed = repo.claim(family)
    assert claimed["id"] == tid and repo.get(family, tid)["status"] == "running"
    worker.run(family, claimed, provider, fetch=fetch, run_program=program(L30))

    done = repo.get(family, tid)
    assert done["status"] == "done" and done["symbol"] == "NVDA" and done["name"] == "엔비디아"
    assert done["result"]["headline"] == RESULT["headline"]
    assert done["result"]["points"][0]["refs"] == ["N2", "S1"]
    assert len(done["sources"]["social"]) == 2 and len(done["sources"]["news"]) == 2
    assert done["sources"]["columns"][0]["takeaway"] == "AI 수요가 길다"
    assert gant_columns == ["엔비디아"]  # GANT's columns are Korean: searched by the Korean name
    prompt = provider.calls[0]["prompt"]
    assert "[S1] (polymarket" in prompt and "[N1] (CNBC" in prompt and "[C1] (메르 컬럼" in prompt
    assert provider.calls[0]["task"] == "stock_trend"
    lines = trend.chat_text(family, 1).split("\n")
    assert lines[0] == trend.CHAT_HEAD and "stocks.trend_delete" in lines[0] and len(lines) == 2
    assert lines[1].startswith(f"- [동향 {tid}] ") and "엔비디아(NVDA): [" in lines[1]
    assert "실적 기대와 반도체 약세가 엇갈려요" in lines[1]
    assert trend.chat_text(family, 2) == trend.CHAT_HEAD + "\n(찾아본 종목 없음)"
    # what the app reports to the assistant: these lines for the chat, nothing for the briefing to draw
    told = stocks_report.build(Ctx(me=family, member_id=1))
    assert told.app.key == "stocks" and told.context == trend.chat_text(family, 1) and not told.shows()
    assert stocks_report.build(Ctx(me=family, member_id=2)).context == trend.chat_text(family, 2)


def test_a_trend_with_nothing_found_fails_without_a_model_call(family, script, monkeypatch):
    from life.core.llm.fake import FakeProvider
    from life.apps.stocks import gant, repo, worker

    monkeypatch.setattr(gant, "search", lambda **kw: (_ for _ in ()).throw(gant.GantUnavailable("down")))
    tid = repo.create(family, 1, "ZZZZ")
    provider = FakeProvider({})
    worker.run(family, repo.claim(family), provider,
               fetch=fetcher({"finance/search": {"quotes": []}, "news.google.com": b"<rss><channel/></rss>"}),
               run_program=program({"results": []}))
    failed = repo.get(family, tid)
    assert failed["status"] == "error" and failed["error"].startswith("모은 자료가 없어요")
    assert "GANT가 꺼져 있어서" in " ".join(failed["sources"]["notes"])
    assert provider.calls == []


def test_a_trend_deleted_while_it_runs_stops_before_the_model(family, script, gant_columns, monkeypatch):
    from life.core.llm.fake import FakeProvider
    from life.apps.stocks import gather, repo, worker

    tid = repo.create(family, 1, "NVDA")
    assert repo.delete(family, 2, tid) is False and repo.get(family, tid)  # not theirs
    claimed = repo.claim(family)

    def news_then_deleted(info, fetch):
        repo.delete(family, 1, tid)  # the member deletes it while the news is read
        return [], None

    monkeypatch.setattr(gather, "news", news_then_deleted)
    provider = FakeProvider({"stock_trend": RESULT})
    worker.run(family, claimed, provider, fetch=fetcher({"ac.stock.naver.com": NAVER_NVDA, "finance/search": YAHOO_NVDA}),
               run_program=program(L30))
    assert repo.get(family, tid) is None and provider.calls == []


def test_a_trend_left_running_is_failed_when_the_worker_starts(family):
    from life.apps.stocks import repo

    tid = repo.create(family, 1, "NVDA")
    repo.claim(family)
    assert repo.recover(family) == 1
    row = repo.get(family, tid)
    assert row["status"] == "error" and "다시 찾아" in row["error"]
    assert repo.claim(family) is None


def test_the_worker_takes_the_oldest_queued_trend(family, monkeypatch):
    from life.apps.stocks import repo, worker

    made = []
    monkeypatch.setattr(worker, "run", lambda conn, trend, provider=None: made.append((trend["id"], trend["query"])))
    assert worker.process_next() is False                      # nothing queued
    first, second = repo.create(family, 1, "NVDA"), repo.create(family, 2, "TSLA")
    assert worker.process_next() is True and worker.process_next() is True and worker.process_next() is False
    assert made == [(first, "NVDA"), (second, "TSLA")]
    assert [repo.get(family, tid)["status"] for tid in (first, second)] == ["running", "running"]


def test_the_worker_thread_makes_what_is_queued_and_stops(family, monkeypatch):
    from life.apps.stocks import repo, worker

    left_running = repo.create(family, 1, "OLD")   # what a server that went down left behind
    repo.claim(family)
    tid = repo.create(family, 1, "NVDA")
    monkeypatch.setattr(worker, "run", lambda conn, trend, provider=None: repo.set_values(conn, trend["id"], status="done"))
    worker.start_worker(poll_seconds=0.01)
    try:
        thread = worker._thread
        worker.start_worker(poll_seconds=0.01)                  # a second start keeps the one thread
        assert worker._thread is thread and thread.name == "life-stock-trends"
        deadline = time.monotonic() + 10
        while repo.get(family, tid)["status"] != "done" and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        worker.stop_worker()
    assert repo.get(family, tid)["status"] == "done"
    assert repo.get(family, left_running)["status"] == "error"   # recovered when the thread started
    assert worker._thread is None and not thread.is_alive()


def test_trend_keeps_the_names_the_rest_of_life_uses():
    """life.apps.stocks.trend is how other domains name the trends (the chat's prompt, the registry's
    worker): the same objects as in the modules that hold the work."""
    from life.apps.stocks import gather, repo, summary, symbols, trend, worker

    assert trend.start_worker is worker.start_worker and trend.stop_worker is worker.stop_worker
    assert trend.run is worker.run and trend.process_next is worker.process_next
    assert callable(trend.chat_text)
    for module, names in ((repo, ("TrendGone", "create", "delete", "get", "list_for", "recent_done", "recover")),
                          (symbols, ("CODE", "MAX_QUERY", "MAX_SUGGEST", "resolve", "suggest", "clean_name")),
                          (gather, ("SOCIAL_SOURCES", "MAX_NEWS", "social", "news", "columns")),
                          (summary, ("MOODS", "clean_result", "sources_text", "summarize"))):
        for name in names:
            assert getattr(trend, name) is getattr(module, name), name
    assert all(hasattr(trend, name) for name in trend.__all__)

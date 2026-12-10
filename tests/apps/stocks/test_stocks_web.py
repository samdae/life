"""주식칼럼 pages and API (/stocks: life/apps/stocks/routes.py). docs/impl/35-apps-stocks.md"""

from __future__ import annotations

import pytest

XLIFE = {"X-Life": "1"}

DAILY = {"day": "2026-12-08", "total": 1, "posts": [
    {"post_id": "224305346386", "title": "젠슨 황이 칭찬한 기업", "published_at": "2026-12-08T00:10:00+09:00",
     "category": "경제", "summary": "맞춤형 칩 이야기", "takeaway": "AI 칩 수요가 넓어져요", "watch": "수주 공시",
     "basis": "full_text"}]}
FOUND = {"total": 45, "offset": 20, "limit": 20, "tag": {"key": "맞춤형ai반도체", "label": "맞춤형 AI 반도체"},
         "posts": [{"post_id": "224462251924", "title": "엔비디아와 구글에 새로운 도전자가?",
                    "published_at": "2026-11-03T00:10:00+09:00", "category": "경제"}]}
DETAIL = {"post_id": "224305346386", "title": "젠슨 황이 칭찬한 기업", "published_at": "2026-12-08T00:10:00+09:00",
          "category": "경제", "author": "메르", "content_status": "licensed_text",
          "url": "https://blog.naver.com/ranto28/224305346386",
          "license_url": "https://creativecommons.org/licenses/by-nc-nd/2.0/kr/", "text": "본문 첫 줄\n둘째 줄",
          "tags": [{"key": "맞춤형ai반도체", "label": "맞춤형 AI 반도체", "count": 3}],
          "series": [{"title": "AI 칩", "entries": [
              {"post_id": "1001", "title": "1편", "published_at": "2026-10-01", "label": "1편"},
              {"post_id": "224305346386", "title": "2편", "published_at": "2026-12-08", "label": "2편"}]}],
          "comment": {"summary": "요약 글", "takeaway": "해석 글", "watch": "확인할 점", "basis": "full_text",
                      "generated_at": "2026-12-08T01:00:00Z", "model": "m", "consulted_post_ids": ["223487825260"]},
          "related": [{"post_id": "223487825260", "title": "파두 사태 다르게 보기", "published_at": "2024-06-22",
                       "reason": "글쓴이가 직접 연결했어요.", "kind": "저자 직접 링크"}],
          "later_related": [{"post_id": "224600000000", "title": "후속 글", "published_at": "2026-12-09",
                             "reason": "", "kind": "질문 검증",
                             "verification": {"direction": "incoming", "kind": "반론", "question": "수요가 계속될까?",
                                              "reason": "후속 글이 수주 둔화를 짚어요.", "insight": "수요는 고르지 않아요"}}]}


@pytest.fixture
def gant_up(monkeypatch):
    from life.apps.stocks import gant

    asked = []
    monkeypatch.setattr(gant, "daily", lambda day="": asked.append(("daily", day)) or DAILY)
    monkeypatch.setattr(gant, "search", lambda **kw: asked.append(("search", kw)) or FOUND)
    monkeypatch.setattr(gant, "column", lambda post_id: DETAIL if post_id == DETAIL["post_id"] else None)
    return asked


@pytest.fixture
def gant_down(monkeypatch):
    from life.apps.stocks import gant

    def down(*args, **kwargs):
        raise gant.GantUnavailable("refused")

    for name in ("daily", "search", "column"):
        monkeypatch.setattr(gant, name, down)


def test_home_has_the_stocks_app(client):
    r = client.get("/apps")
    assert r.status_code == 200
    assert 'href="/stocks"' in r.text and "주식칼럼" in r.text


def test_columns_show_the_day_then_the_archive_before_it(client, gant_up):
    r = client.get("/stocks")
    assert r.status_code == 200
    for text in ("컬럼인사이트", 'aria-current="page">데일리', "최근 발행", "1편", "젠슨 황이 칭찬한 기업", "글 요약",
                 "맞춤형 칩 이야기", "GANT 해석", "AI 칩 수요가 넓어져요", "다음에 확인할 점", "수주 공시", "글 읽기",
                 "컬럼 보관함", "45편", "엔비디아와 구글에 새로운 도전자가?", "보관함 전체 열기"):
        assert text in r.text, text
    assert 'href="/stocks/columns/224305346386?back=/stocks"' in r.text
    assert gant_up == [("daily", ""), ("search", {"offset": 1, "limit": 5})]  # after the day's 1 post
    r = client.get("/stocks?day=2026-12-01")
    assert "발행 컬럼" in r.text
    assert gant_up[-2:] == [("daily", "2026-12-01"), ("search", {"offset": 0, "limit": 5})]


def test_columns_search_by_meaning_by_tag_and_in_pages(client, gant_up):
    r = client.get("/stocks", params={"q": "엔비디아", "page": 2})
    assert r.status_code == 200
    for text in ('aria-current="page">보관함', "검색 결과", "45편", "엔비디아와 구글에 새로운 도전자가?", "2 / 3",
                 'value="엔비디아"', "주제나 종목으로 검색"):
        assert text in r.text, text
    assert "최근 발행" not in r.text and "보관함 전체 열기" not in r.text
    assert gant_up[-1] == ("search", {"q": "엔비디아", "tag": "", "page": 2})
    assert 'href="/stocks?view=archive&amp;q=%EC%97%94%EB%B9%84%EB%94%94%EC%95%84&amp;page=1"' in r.text
    r = client.get("/stocks", params={"tag": "맞춤형ai반도체"})
    assert "맞춤형 AI 반도체 컬럼" in r.text and "태그 필터 해제" in r.text and "이 태그의 글에서 검색" in r.text
    assert gant_up[-1][1]["tag"] == "맞춤형ai반도체"
    client.get("/stocks", params={"tag": "<script>"})
    assert gant_up[-2][0] == "daily"  # not a tag key: the day's columns
    r = client.get("/stocks?view=archive")
    assert "전체 컬럼" in r.text and gant_up[-1] == ("search", {"q": "", "tag": "", "page": 1})


def test_a_column_reads_as_gant_s_tabs(client, gant_up):
    r = client.get("/stocks/columns/224305346386", params={"back": "/stocks?q=x"})
    assert r.status_code == 200
    for text in ("컬럼 보관함", "젠슨 황이 칭찬한 기업", "KST 발행", "#맞춤형 AI 반도체", "3편", "연재 목차", "현재 2편",
                 "전체 2편 보기", 'aria-current="page">GANT 해석', ">본문<", "함께 읽기<small>2</small>",
                 "에이전트 요약", "요약 글", "해석 글", "다음에 확인할 점", "확인할 점", "해석에 참고한 컬럼",
                 "해석 근거 · 원문 본문", "출처와 이용 정보", "네이버 블로그 원문", "CC BY-NC-ND 2.0 KR"):
        assert text in r.text, text
    assert "본문 첫 줄" not in r.text  # the body is its own tab
    assert 'href="/stocks?q=x"' in r.text  # back to the list it came from
    assert 'href="/stocks?view=archive&amp;tag=%EB%A7%9E%EC%B6%A4%ED%98%95ai%EB%B0%98%EB%8F%84%EC%B2%B4"' in r.text
    assert 'href="/stocks/columns/224305346386?back=%2Fstocks%3Fq%3Dx&amp;tab=related"' in r.text

    body = client.get("/stocks/columns/224305346386", params={"back": "/stocks", "tab": "body"}).text
    assert "본문 첫 줄" in body and 'aria-current="page">본문' in body and "컬럼 데일리" in body
    assert "해석 글" not in body

    related = client.get("/stocks/columns/224305346386", params={"tab": "related"}).text
    for text in ("이 글을 근거로 읽는 후속 컬럼", "GANT 분석 · 반론", "수요는 고르지 않아요", "후속 글이 수주 둔화를 짚어요.",
                 "후속 글", "후속 글에서 출발한 질문", "수요가 계속될까?", "원문 인용으로 연결된 컬럼",
                 "파두 사태 다르게 보기", "저자 직접 링크"):
        assert text in related, text
    assert related.index("이 글을 근거로 읽는 후속 컬럼") < related.index("원문 인용으로 연결된 컬럼")
    # an unknown tab is the reading
    assert 'aria-current="page">GANT 해석' in client.get("/stocks/columns/224305346386?tab=x").text
    assert client.get("/stocks/columns/1", params={"back": "https://evil.example"}).status_code == 404
    r = client.get("/stocks/columns/224305346386", params={"back": "//evil.example/stocks"})
    assert 'href="//evil.example' not in r.text


def test_gant_down_is_said_plainly(client, gant_down):
    for url in ("/stocks", "/stocks?q=x", "/stocks/columns/224305346386"):
        r = client.get(url)
        assert r.status_code == 200 and "GANT가 꺼져 있어서" in r.text, url


def test_a_ticker_is_queued_and_its_state_read(client, me_conn):
    from life.core.db import conn
    from life.apps.stocks import repo

    page = client.get("/stocks/ticker").text
    assert "아직 찾아본 종목이 없어요" in page and "data-suggest" in page and 'role="combobox"' in page
    made = client.post("/api/stocks/trends", json={"query": "  nvda "}, headers=XLIFE).json()
    assert made["ok"] and made["url"] == f"/stocks/ticker/{made['id']}"
    state = client.get(f"/api/stocks/trends/{made['id']}").json()
    assert state["status"] == "queued" and state["progress"]
    page = client.get(made["url"])
    assert page.status_code == 200 and "data-progress" in page.text and "nvda" in page.text
    assert "nvda" in client.get("/stocks/ticker").text

    for bad in ("", "x" * 41, None, "a\tb\x00", 7, ["NVDA"]):
        r = client.post("/api/stocks/trends", json={"query": bad}, headers=XLIFE)
        assert r.status_code == 400 and r.json() == {"error": "티커나 회사 이름을 40자 안으로 적어 주세요."}, bad
    for body in (None, [], "NVDA", {}):  # no body, or not an object: the same refusal
        assert client.post("/api/stocks/trends", json=body, headers=XLIFE).status_code == 400, body
    client.post("/api/stocks/trends", json={"query": "TSLA"}, headers=XLIFE)
    client.post("/api/stocks/trends", json={"query": "AAPL"}, headers=XLIFE)
    r = client.post("/api/stocks/trends", json={"query": "MSFT"}, headers=XLIFE)
    assert r.status_code == 429
    assert r.json() == {"error": "찾는 중인 종목이 3개 있어요. 하나가 끝나면 다시 찾아 주세요."}

    family = conn.connect_family()
    try:
        theirs = repo.create(family, 2, "TSLA")
    finally:
        family.close()
    assert client.get(f"/stocks/ticker/{theirs}").status_code == 404
    assert client.get(f"/api/stocks/trends/{theirs}").status_code == 404


def test_a_suggested_stock_is_looked_up_by_its_code(client, monkeypatch):
    from life.apps.stocks import symbols

    asked = []
    items = [{"code": "005930", "name": "삼성전자", "market": "코스피", "nation": "KOR"}]
    monkeypatch.setattr(symbols, "suggest", lambda q: asked.append(q) or items)
    assert client.get("/api/stocks/suggest", params={"q": "  삼성 "}).json() == {"items": items}
    assert client.get("/api/stocks/suggest", params={"q": " "}).json() == {"items": []} and asked == ["삼성"]

    def down(q):
        raise OSError("offline")

    monkeypatch.setattr(symbols, "suggest", down)
    assert client.get("/api/stocks/suggest", params={"q": "삼성"}).json() == \
        {"items": [], "error": "추천 종목을 불러오지 못했어요."}

    made = client.post("/api/stocks/trends", json={"query": "삼성", "code": "005930", "name": " 삼성전자 "},
                       headers=XLIFE).json()
    page = client.get(made["url"]).text
    assert "삼성전자" in page and "‘005930’로 찾았어요" in page
    # a code that is not one: what was typed is looked up, without the name
    made = client.post("/api/stocks/trends", json={"query": "삼성", "code": "<b>", "name": "가짜"}, headers=XLIFE).json()
    page = client.get(made["url"]).text
    assert "가짜" not in page and "삼성" in page
    # a code or a name that is not text is left out, not refused
    made = client.post("/api/stocks/trends", json={"query": "삼성", "code": 5930, "name": ["가짜"]}, headers=XLIFE)
    assert made.status_code == 200
    page = client.get(made.json()["url"]).text
    assert "삼성" in page and "가짜" not in page and "로 찾았어요" not in page


def test_a_trend_is_deleted_by_its_member_only(client):
    from life.core.db import conn
    from life.apps.stocks import repo

    made = client.post("/api/stocks/trends", json={"query": "NVDA"}, headers=XLIFE).json()
    listing = client.get("/stocks/ticker").text
    assert f'data-trend-delete="{made["id"]}"' in listing and "NVDA 지우기" in listing
    assert 'data-after="/stocks/ticker"' in client.get(made["url"]).text
    family = conn.connect_family()
    try:
        theirs = repo.create(family, 2, "TSLA")
    finally:
        family.close()
    r = client.post(f"/api/stocks/trends/{theirs}/delete", headers=XLIFE)
    assert r.status_code == 404 and r.json() == {"error": "그 동향을 찾을 수 없어요."}
    assert client.post(f"/api/stocks/trends/{made['id']}/delete", headers=XLIFE).json() == {"ok": True}
    assert client.get(made["url"]).status_code == 404
    assert "아직 찾아본 종목이 없어요" in client.get("/stocks/ticker").text
    assert client.post(f"/api/stocks/trends/{made['id']}/delete", headers=XLIFE).status_code == 404
    family = conn.connect_family()
    try:
        assert repo.get(family, theirs) is not None  # theirs stays
    finally:
        family.close()


def test_a_finished_trend_shows_the_summary_and_its_sources(client):
    import json

    from life.core.db import conn
    from life.apps.stocks import repo

    family = conn.connect_family()
    try:
        tid = repo.create(family, 1, "NVDA")
        sources = {"info": {}, "notes": ["뉴스를 가져오지 못했어요."],
                   "social": [{"source": "stocktwits", "title": "$NVDA up", "url": "https://st.example/1",
                               "published_at": "2026-12-08", "summary": ""}],
                   "news": [],
                   "columns": [{"post_id": "224305346386", "title": "젠슨 황이 칭찬한 기업", "published_at": "2026-12-08",
                                "summary": "", "takeaway": "AI 칩 수요", "watch": ""}]}
        result = {"headline": "기대가 커지는 중이에요", "mood": "좋아지는 중", "summary": "요약이에요.",
                  "points": [{"text": "SNS가 밝아요", "refs": ["S1"]}], "columns_view": "컬럼 시각",
                  "watch": ["실적"]}
        repo.set_values(family, tid, status="done", symbol="NVDA", name="NVIDIA", progress=None,
                        sources_json=json.dumps(sources, ensure_ascii=False),
                        result_json=json.dumps(result, ensure_ascii=False))
    finally:
        family.close()
    r = client.get(f"/stocks/ticker/{tid}")
    for text in ("기대가 커지는 중이에요", "좋아지는 중", 'href="#src-S1"', 'id="src-S1"', "StockTwits",
                 'id="src-C1"', "/stocks/columns/224305346386?back=/stocks/ticker/", "뉴스를 가져오지 못했어요.",
                 "투자 권유가 아니에요"):
        assert text in r.text, text
    listing = client.get("/stocks/ticker").text
    assert "NVIDIA" in listing and "기대가 커지는 중이에요" in listing


def test_rows_that_come_and_go_have_a_key(client, gant_up):
    """The shell keeps a row's node from one drawing of the page to the next by its data-key."""
    first = client.post("/api/stocks/trends", json={"query": "NVDA"}, headers=XLIFE).json()
    second = client.post("/api/stocks/trends", json={"query": "TSLA"}, headers=XLIFE).json()
    listing = client.get("/stocks/ticker").text
    for trend in (first, second):
        assert f'data-key="trend-{trend["id"]}" data-trend data-trend-id="{trend["id"]}" data-status="queued"' in listing
    assert listing.count('data-key="trend-') == 2
    daily = client.get("/stocks").text
    assert 'data-key="daily-224305346386"' in daily and 'data-key="column-224462251924"' in daily
    assert 'data-key="column-224462251924"' in client.get("/stocks?view=archive").text


def test_the_ticker_script_follows_the_page_rules():
    """stocks.js as the shell expects a page script (docs/impl/35-apps-stocks.md 7): two pages with mount,
    unmount and update, not live (they poll their own trends), and nothing that leaves or reloads the
    document by itself."""
    from pathlib import Path

    from life.apps import stocks

    script = (Path(stocks.__file__).parent / "static" / "stocks.js").read_text(encoding="utf-8")
    assert script.count('Life.page("stocks_ticker", pageOf(') == 1
    assert script.count('Life.page("stocks_trend", pageOf(') == 1 and script.count("Life.page(") == 2
    for part in ("live: false", "mount: mount", "unmount: leave", "update: function (main)"):
        assert script.count(part) == 1, part
    for banned in ("location.", "fetch(", "DOMContentLoaded", "window.addEventListener", "document.addEventListener",
                   "document.querySelector", "document.getElementById", "LifeUI", "alert("):
        assert banned not in script, banned
    # the page is left or drawn again only once the button is free: after Life.busy, never in its work
    pieces = script.split("Life.busy(")[1:]
    assert len(pieces) == 2
    for piece in pieces:
        work, after = piece.split(").then(function () {", 1)
        assert "Life.go(" not in work and "Life.refresh(" not in work
        assert "Life.go(" in after.split("});", 1)[0]

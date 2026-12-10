"""Assistant 2차: news on the member's strongest interests becomes a nudge candidate."""
from datetime import date

from life.assistant.suggest import nudge


def _interest(conn, topic, strength):
    conn.execute("INSERT INTO member_interests (topic, strength, quote, updated_at) VALUES (?, ?, ?, ?)",
                 (topic, strength, f"{topic} 관심 있어", "2026-12-01T00:00:00Z"))
    conn.commit()


def test_strong_interests_get_their_freshest_article(me_conn, monkeypatch):
    _interest(me_conn, "캠핑", 0.9)
    _interest(me_conn, "주식", 0.4)  # too weak: not looked up
    asked = []

    def news(query, days):
        asked.append(query)
        return [{"title": "겨울 캠핑장 예약 열려", "source": "한겨레", "url": "https://news.example/1"},
                {"title": "캠핑 난로 안전", "source": "", "url": "https://news.example/2"}]

    monkeypatch.setattr(nudge, "_news", news)
    found = nudge.candidates(me_conn, date(2026, 12, 10), ["interest_news"])
    assert asked == ["캠핑"]
    assert len(found) == 1 and found[0]["topic"] == "news:캠핑" and found[0]["url"] == "https://news.example/1"
    assert "외 1건" in found[0]["body"] and "캠핑 난로 안전" in found[0]["facts"]


def test_news_failures_and_empty_results_are_quiet(me_conn, monkeypatch):
    _interest(me_conn, "캠핑", 0.9)
    _interest(me_conn, "육아", 0.8)

    def news(query, days):
        if query == "캠핑":
            raise OSError("down")
        return []

    monkeypatch.setattr(nudge, "_news", news)
    assert nudge.candidates(me_conn, date(2026, 12, 10), ["interest_news"]) == []
    assert "interest_news" in nudge.KIND_LABELS

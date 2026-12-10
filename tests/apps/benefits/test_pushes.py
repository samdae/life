"""The words of 정부 혜택's push (life.apps.benefits.pushes): which benefits of a briefing are named,
and the app's own push of a briefing. Sending is life.core.push (tests/core/test_push.py)."""

from __future__ import annotations

import json

from life.apps.benefits import pushes
from life.core import push

BRIEFING = {"id": 1, "notify_count": 3, "title": "12월 3일 브리핑",
            "body": {"day": "2026-12-03", "sections": [
                {"id": "urgent", "entries": [{"headline": "에너지바우처 신청", "due": "2026-12-05", "grade": 1}]},
                {"id": "new", "entries": [{"headline": "청년 월세 지원", "grade": 1},
                                          {"headline": "참고만", "grade": 2}]},
                {"id": "changed", "entries": [{"title": "문화누리카드"}]},
                {"id": "reference", "entries": [{"headline": "안 보냄"}]}]}}


def test_the_apps_own_push_says_what_is_new(me_conn, monkeypatch):
    """The owner chose (2026-12-08) to see the benefits in the notification itself; the payload is
    encrypted end to end, so the push service sees only its size."""
    push.upsert_subscription(me_conn, endpoint="https://push.example.test/sub1", p256dh="P1", auth="A1")
    payloads = []
    monkeypatch.setattr(push, "_send_one", lambda i, data, k, c: payloads.append(json.loads(data)))
    result = pushes.send_briefing_push(me_conn, BRIEFING)
    assert result["sent"] == 1
    assert payloads == [{"title": "오늘 브리핑", "url": "/briefing", "tag": "briefing",
                         "body": "확인할 혜택 3건\nD-2 · 에너지바우처 신청\n새로 · 청년 월세 지원\n바뀜 · 문화누리카드"}]


def test_the_lines_are_the_entries_that_counted_and_they_are_few():
    assert pushes.briefing_lines(BRIEFING) == ["D-2 · 에너지바우처 신청", "새로 · 청년 월세 지원", "바뀜 · 문화누리카드"]
    many = {"body": {"sections": [{"id": "new", "entries": [{"headline": str(i)} for i in range(9)]}]}}
    assert pushes.briefing_lines(many) == ["새로 · 0", "새로 · 1", "새로 · 2", "새로 · 3"]
    assert pushes.briefing_lines(many, limit=2) == ["새로 · 0", "새로 · 1"]
    # a due day that cannot be read, or a briefing without its day, is named "기한"
    odd = {"body": {"day": "2026-12-03", "sections": [{"id": "urgent", "entries": [{"title": "가", "due": "곧"}]}]}}
    assert pushes.briefing_lines(odd) == ["기한 · 가"]
    assert pushes.briefing_lines({"body": {"sections": [{"id": "urgent", "entries": [{"title": "나"}]}]}}) == ["기한 · 나"]
    assert pushes.briefing_lines(None) == [] and pushes.briefing_lines({}) == []

import httpx
import pytest

from life.collect import http
from life.collect.http import FetchError, PoliteClient


class Clock:
    def __init__(self):
        self.now = 100.0
        self.sleeps: list[float] = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def monotonic(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(http, "_sleep", c.sleep)
    monkeypatch.setattr(http, "_monotonic", c.monotonic)
    return c


def client_for(handler, **kwargs):
    return PoliteClient(transport=httpx.MockTransport(handler), **kwargs)


def test_sends_fixed_user_agent_and_nothing_personal(clock):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text="ok")

    with client_for(handler, delay_sec=2.0) as client:
        client.get("https://www.nts.go.kr/a", referer="https://www.nts.go.kr/")
    request = seen[0]
    assert request.headers["user-agent"] == "Mozilla/5.0 (compatible; life-collector/0.1)"
    assert request.headers["referer"] == "https://www.nts.go.kr/"
    assert "cookie" not in request.headers
    assert "from" not in request.headers


def test_waits_between_requests_to_the_same_host(clock):
    def handler(request):
        return httpx.Response(200, text="ok")

    with client_for(handler, delay_sec=2.0) as client:
        client.get("https://www.nts.go.kr/a")
        assert clock.sleeps == []  # first request goes out at once
        client.get("https://www.nts.go.kr/b")
        assert clock.sleeps == [pytest.approx(2.0)]
        # nts.go.kr and www.nts.go.kr count as one host
        clock.sleeps.clear()
        client.get("https://nts.go.kr/c")
        assert clock.sleeps == [pytest.approx(2.0)]
        # another host is independent
        clock.sleeps.clear()
        client.get("https://www.korea.kr/x")
        assert clock.sleeps == []


def test_delay_counts_time_already_passed(clock):
    def handler(request):
        return httpx.Response(200, text="ok")

    with client_for(handler, delay_sec=2.0) as client:
        client.get("https://www.korea.kr/a")
        clock.now += 1.5
        client.get("https://www.korea.kr/b")
    assert clock.sleeps == [pytest.approx(0.5)]


def test_default_delay_comes_from_settings(life_home, monkeypatch):
    monkeypatch.setenv("LIFE_FETCH_DELAY_SEC", "3.5")
    client = PoliteClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert client.delay_sec == 3.5
    client.close()


def test_retries_5xx_with_2s_then_5s_and_succeeds(clock):
    codes = iter([503, 500, 200])

    def handler(request):
        return httpx.Response(next(codes), text="body")

    with client_for(handler, delay_sec=0) as client:
        response = client.get("https://www.korea.kr/a")
    assert response.text == "body"
    assert clock.sleeps == [2.0, 5.0]


def test_gives_up_after_three_attempts(clock):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(502)

    with client_for(handler, delay_sec=0) as client:
        with pytest.raises(FetchError):
            client.get("https://www.korea.kr/a")
    assert len(calls) == 3


def test_retries_timeouts(clock):
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, text="late")

    with client_for(handler, delay_sec=0) as client:
        assert client.get("https://www.korea.kr/a").text == "late"
    assert len(calls) == 3


def test_4xx_fails_at_once_and_keeps_status(clock):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404)

    with client_for(handler, delay_sec=0) as client:
        with pytest.raises(FetchError) as info:
            client.get("https://www.korea.kr/missing")
    assert len(calls) == 1
    assert info.value.status == 404


def test_follows_redirects(clock):
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "https://www.korea.kr/new"})
        return httpx.Response(200, text="new page")

    with client_for(handler, delay_sec=0) as client:
        response = client.get("https://www.korea.kr/old")
    assert response.text == "new page"
    assert str(response.url) == "https://www.korea.kr/new"

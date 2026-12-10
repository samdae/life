"""The server-code toolkit (life.tools.toolkit): what ctx offers an app's code, and the limits of one run.
docs/impl/21-tools-toolkit.md. The same tools, run by the runner in their own process:
tests/tools/appkit/test_code.py."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

import life
import life.toolkit
import life_app.base
from life.core.llm.fake import FakeProvider
from life.tools import toolkit
from life.tools.appkit import code as app_code
from life.tools.appkit import repo as app_repo
from life.tools.appkit import spec as app_spec
from life.tools.toolkit import ctx as toolkit_ctx
from life.tools.toolkit import errors
from life.tools.toolkit import http as toolkit_http
from life.tools.toolkit import records
from life.tools.toolkit import run as toolkit_run
from life.tools.toolkit import sources


def spec():
    field = {"options": [], "required": False, "unit": ""}
    return app_spec.validate_spec({
        "name": "캠핑 빈자리", "icon": "⛺", "description": "", "color": "green", "keywords": [], "links": [],
        "collections": [
            {"key": "dates", "label": "지켜볼 날짜", "single": False, "fed_by": "",
             "fields": [{**field, "key": "day", "label": "날짜", "type": "date", "required": True}]},
            {"key": "found", "label": "찾은 자리", "single": False, "fed_by": "check",
             "fields": [{**field, "key": "site", "label": "자리", "type": "text", "required": True},
                        {**field, "key": "day", "label": "날짜", "type": "date"},
                        {**field, "key": "price", "label": "값", "type": "money"}]},
            {"key": "state", "label": "마지막 확인", "single": True, "fed_by": "check",
             "fields": [{**field, "key": "seen", "label": "본 것", "type": "text"},
                        {**field, "key": "count", "label": "개수", "type": "number"}]}],
        "jobs": [{"key": "check", "label": "빈자리 확인", "every": "30m", "when": "", "weekdays": False, "timeout": 60}],
        "actions": [{"key": "count", "label": "개수"}, {"key": "broken", "label": "고장"}],
        "accounts": [{"key": "camp", "label": "캠핑장 계정", "fields": ["id", "password"]}]})


@pytest.fixture
def test_ctx(tmp_path):
    """A test run's ctx: records in memory from the seed, pushes collected, no account."""
    ctx = toolkit.Ctx(app={"id": None, "name": "캠핑 빈자리", "spec": spec()}, member_id=1, folder=tmp_path / "app",
                      test=True, seed=[{"collection": "dates", "values": {"day": "2026-12-24"}},
                                       {"collection": "dates", "values": {"day": "2026-12-31"}},
                                       {"collection": "dates", "values": {"day": "모름"}},        # not a date: left out
                                       {"collection": "nope", "values": {"day": "2026-12-24"}}])  # no such collection
    yield ctx
    ctx.close()


# --- the package ---------------------------------------------------------------------------------------


def test_the_package_keeps_the_names_others_import():
    assert life.toolkit.AccountMissing is toolkit.AccountMissing is errors.AccountMissing
    assert life.toolkit.ToolkitError is toolkit.ToolkitError is errors.ToolkitError
    assert issubclass(toolkit.AccountMissing, toolkit.ToolkitError)
    assert toolkit.Ctx is toolkit_ctx.Ctx and toolkit.Http is toolkit_http.Http
    assert (toolkit.HTTP_TIMEOUT, toolkit.HOST_GAP_SECONDS, toolkit.RETRIES) == (20, 1.0, 2)
    assert (toolkit.EXTRACT_CHARS, toolkit.DIFF_KEEP, toolkit.MAX_AI_CALLS, toolkit.MAX_NOTIFICATIONS) == (30_000, 5000, 20, 10)
    assert "life-app" in toolkit.UA
    assert set(toolkit.__all__) <= set(dir(toolkit))


def test_importing_the_toolkit_loads_nothing_heavy():
    """requests, bs4, the database, the app kit and the model are imported where they are used."""
    code = ("import sys\nimport life.toolkit, life.tools.toolkit, life.tools.toolkit.run\n"
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('requests', 'bs4', 'fastapi', 'sqlite3', 'jsonschema')"
            " or m.startswith(('life.core', 'life.tools.appkit', 'life.apps', 'life.assistant'))))")
    env = {**os.environ, "PYTHONPATH": str(Path(life.__file__).resolve().parent.parent)}
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, encoding="utf-8", env=env,
                         timeout=120)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


# --- a test run: records in memory -----------------------------------------------------------------------


def test_a_test_run_starts_from_the_seed_and_keeps_records_in_memory(test_ctx, tmp_path):
    ctx = test_ctx
    assert ctx.test is True and ctx.app == {"id": None, "name": "캠핑 빈자리", "spec": spec()}
    assert ctx.files == tmp_path / "app" / "files" and ctx.files.is_dir()
    assert (tmp_path / "app" / "state").is_dir() and (tmp_path / "app" / "logs").is_dir()
    rows = ctx.records("dates")
    assert [r["values"]["day"] for r in rows] == ["2026-12-31", "2026-12-24"]  # newest first
    assert set(rows[0]) == {"id", "collection", "values", "created_at", "updated_at"}
    rows[0]["values"]["day"] = "changed"  # a copy: the store is not touched
    assert ctx.records("dates")[0]["values"]["day"] == "2026-12-31"
    assert ctx.records("found") == [] and ctx.get("state") == {}
    with pytest.raises(app_spec.SpecError):
        ctx.records("nope")


def test_store_adds_or_changes_by_key_and_the_spec_checks_every_value(test_ctx):
    ctx = test_ctx
    first = ctx.store("found", {"site": "A-1", "day": "2026-12-24", "price": "30,000", "extra": "x"}, key=("site", "day"))
    assert first["new"] is True and first["values"] == {"site": "A-1", "day": "2026-12-24", "price": 30000}
    again = ctx.store("found", {"site": "A-1", "day": "2026-12-24", "price": 35000}, key=("site", "day"))
    assert again["new"] is False and again["id"] == first["id"] and again["values"]["price"] == 35000
    other = ctx.store("found", {"site": "A-1", "day": "2026-12-25"}, key=("site", "day"))
    assert other["new"] is True and other["id"] != first["id"]
    assert ctx.store("found", {"site": "A-1", "day": "2026-12-25"})["new"] is True  # no key: always one more
    assert len(ctx.records("found")) == 3
    with pytest.raises(app_spec.SpecError):
        ctx.store("found", {"day": "2026-12-24"})          # the required field is missing
    with pytest.raises(app_spec.SpecError):
        ctx.store("found", {"site": "B", "day": "내일"})    # not a date

    changed = ctx.update(first, {"price": None, "day": "2026-12-26"})  # None empties a field
    assert changed["values"] == {"site": "A-1", "day": "2026-12-26"}
    ctx.remove(other)
    ctx.remove(ctx.records("found")[0]["id"])  # a record or its id
    assert [r["id"] for r in ctx.records("found")] == [first["id"]]
    with pytest.raises(toolkit.ToolkitError):
        ctx.update({"id": 999}, {"site": "C"})
    assert ctx.dump_records() == {"dates": [{"day": "2026-12-24"}, {"day": "2026-12-31"}],
                                  "found": [{"site": "A-1", "day": "2026-12-26"}]}


def test_a_single_collection_is_one_record_to_get_and_set(test_ctx):
    ctx = test_ctx
    assert ctx.set("state", {"seen": "A-1", "count": 2})["values"] == {"seen": "A-1", "count": 2}
    assert ctx.set("state", {"count": 3})["values"] == {"seen": "A-1", "count": 3}  # merged
    assert ctx.get("state") == {"seen": "A-1", "count": 3} and len(ctx.records("state")) == 1
    assert ctx.store("state", {"seen": "B"})["values"] == {"seen": "B", "count": 3}  # store on a single one sets it
    assert ctx.dump_records()["state"] == [{"seen": "B", "count": 3}]


# --- what is new ---------------------------------------------------------------------------------------


def test_diff_gives_what_earlier_runs_did_not_see(test_ctx, tmp_path, monkeypatch):
    ctx = test_ctx
    items = [{"id": 1, "t": "가"}, {"id": 2, "t": "나"}]
    assert ctx.diff("seen", items, key="id") == items                       # the first run: everything is new
    assert ctx.diff("seen", items + [{"id": 3, "t": "다"}], key="id") == [{"id": 3, "t": "다"}]
    assert ctx.diff("seen", [{"id": 1, "t": "바뀜"}], key="id") == []        # the key decides, not the rest
    assert ctx.diff("seen", [{"id": 4}, {"id": 4}], key="id") == [{"id": 4}]  # once in one run too
    kept = json.loads((ctx.folder / "state" / "diff-seen.json").read_text(encoding="utf-8"))
    assert len(kept) == len(set(kept)) == 4                                 # and remembered once
    assert ctx.diff("by-fn", items, key=lambda item: item["t"]) == items
    assert ctx.diff("by-fn", [{"id": 9, "t": "가"}], key=lambda item: item["t"]) == []
    assert ctx.diff("whole", ["a", "b"]) == ["a", "b"] and ctx.diff("whole", ["b", "c"]) == ["c"]
    assert ctx.diff("found:2026-12-24 / 사이트?", [1]) == [1]                 # any name makes a file name
    state = tmp_path / "app" / "state"
    assert sorted(p.name for p in state.iterdir()) == ["diff-by-fn.json", "diff-found_2026-12-24_사이트_.json",
                                                       "diff-seen.json", "diff-whole.json"]
    seen = json.loads((state / "diff-seen.json").read_text(encoding="utf-8"))
    assert len(set(seen)) == 4 and all(len(k) == 16 for k in seen)          # keys only, never the items

    (state / "diff-whole.json").write_text("not json", encoding="utf-8")    # an unreadable memory starts again
    assert ctx.diff("whole", ["a"]) == ["a"]
    monkeypatch.setattr(life_app.base, "DIFF_KEEP", 3)                         # the oldest keys are forgotten
    assert ctx.diff("short", [1, 2, 3, 4, 5]) == [1, 2, 3, 4, 5]
    assert len(json.loads((state / "diff-short.json").read_text(encoding="utf-8"))) == 3
    assert ctx.diff("short", [1, 5]) == [1]


# --- reading pages -------------------------------------------------------------------------------------

PAGE = """<html><head><title>예약</title><style>.x{color:red}</style><script>var hidden = 1;</script></head>
<body><h1>빈 자리</h1><ul>
<li class="site open"><a href="/r/1" data-no="1">A-1  자리 <b>남음</b></a></li>
<li class="site"><a href="/r/2">A-2 자리</a></li></ul><noscript>스크립트를 켜세요</noscript></body></html>"""


def test_select_text_and_soup_read_a_page(test_ctx):
    ctx = test_ctx
    assert ctx.select(PAGE, "li.site a") == [
        {"text": "A-1 자리 남음", "href": "/r/1", "attrs": {"href": "/r/1", "data-no": "1"}},
        {"text": "A-2 자리", "href": "/r/2", "attrs": {"href": "/r/2"}}]
    assert ctx.select(PAGE, "li.open") == [{"text": "A-1 자리 남음", "href": None, "attrs": {"class": "site open"}}]
    assert ctx.select(PAGE, "table") == [] and ctx.select("", "a") == [] and ctx.select(None, "a") == []
    text = ctx.text(PAGE)
    assert text.split("\n")[:2] == ["예약", "빈 자리"] and "A-2 자리" in text
    assert "hidden" not in text and "color" not in text and "스크립트를 켜세요" not in text
    assert ctx.soup(PAGE).h1.get_text() == "빈 자리"


# --- AI ------------------------------------------------------------------------------------------------


def test_ai_asks_the_cheap_model_with_the_data_as_material(test_ctx, monkeypatch):
    fake = FakeProvider({"app_ai": [{"result": "두 자리가 났어요."}, {"result": [{"name": "A-1", "value": "남음"}]},
                                    {"result": {"n": 2}}]})
    monkeypatch.setattr("life.core.llm.provider.get_provider", lambda: fake)
    ctx = test_ctx
    assert ctx.ai("한 줄로 요약", {"sites": ["A-1", "A-2"]}) == "두 자리가 났어요."
    call = fake.calls[0]
    assert call["task"] == "app_ai" and call["tier"] == "normal"
    assert "캠핑 빈자리" in call["prompt"] and "한 줄로 요약" in call["prompt"] and '"sites": ["A-1", "A-2"]' in call["prompt"]
    assert call["schema"] == {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"],
                              "additionalProperties": False}

    assert ctx.extract(PAGE, "자리 이름과 상태") == [{"name": "A-1", "value": "남음"}]
    call = fake.calls[1]
    assert "다음 페이지 내용에서 뽑기: 자리 이름과 상태" in call["prompt"]
    assert "A-2 자리" in call["prompt"] and "<li" not in call["prompt"] and "hidden" not in call["prompt"]  # the text only
    assert call["schema"]["properties"]["result"]["items"]["required"] == ["name", "value"]

    class Response:
        text = "자리 2개"  # a response of ctx.http works as a page

    assert ctx.extract(Response(), "개수", {"type": "object"}) == {"n": 2}
    assert "자리 2개" in fake.calls[2]["prompt"] and fake.calls[2]["schema"]["properties"]["result"] == {"type": "object"}
    assert ctx.ai_calls == 3 and any("AI: 한 줄로 요약" in line for line in ctx.logs)


def test_ai_clips_long_material_and_stops_after_twenty_calls(test_ctx, monkeypatch):
    fake = FakeProvider({"app_ai": {"result": "ok"}})
    monkeypatch.setattr("life.core.llm.provider.get_provider", lambda: fake)
    monkeypatch.setattr(life_app.base, "EXTRACT_CHARS", 10)
    ctx = test_ctx
    ctx.ai("x" * 5000, "가나다라마바사아자차카타파하")
    prompt = fake.calls[0]["prompt"]
    assert "가나다라마바사아자차…" in prompt and "카타파하" not in prompt
    assert "x" * 2000 in prompt and "x" * 2001 not in prompt        # the task is cut too
    for _ in range(toolkit.MAX_AI_CALLS - 1):
        ctx.ai("다시", "자료")
    with pytest.raises(toolkit.ToolkitError, match="AI 호출은 한 번 실행에 20번까지예요."):
        ctx.extract("글", "무엇")                                    # extract counts as a call
    assert len(fake.calls) == toolkit.MAX_AI_CALLS


# --- telling the member, accounts, the rest ------------------------------------------------------------


def test_a_test_run_collects_pushes_and_has_no_account(test_ctx, monkeypatch, capsys):
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: pytest.fail("a test run pushed"))
    ctx = test_ctx
    ctx.notify("자리 났어요", "A-1", url="https://camp.example/r/1")
    ctx.notify("제" * 100, "내" * 400)
    assert ctx.notifications[0] == {"title": "자리 났어요", "body": "A-1", "url": "https://camp.example/r/1"}
    assert ctx.notifications[1] == {"title": "제" * 80, "body": "내" * 300, "url": None}
    assert any(line.endswith("알림(시험): 자리 났어요") for line in ctx.logs)
    with pytest.raises(toolkit.AccountMissing, match="시험 실행에는 'camp' 계정을 쓰지 않아요."):
        ctx.account("camp")
    from life.tools.toolkit import browser as browser_mod
    monkeypatch.setattr(browser_mod, "installed", lambda: False)
    with pytest.raises(toolkit.ToolkitError, match="브라우저 도구"):
        ctx.browser
    monkeypatch.setattr(browser_mod, "installed", lambda: True)
    tab = ctx.browser  # made, not started: a browser starts at its first use
    assert ctx.browser is tab and tab.page is None
    ctx.log("찾은 자리", 2, {"a": 1})
    ctx.log("긴" * 2000)
    assert ctx.logs[-2].endswith("찾은 자리 2 {'a': 1}") and ctx.logs[-2][2] == ":" and len(ctx.logs[-1]) == 1000
    assert "찾은 자리 2" in capsys.readouterr().err  # every line also goes to stderr, never to stdout


def test_a_real_run_writes_the_apps_records_and_pushes_under_its_name(life_home, me_conn, monkeypatch):
    pushed = []
    monkeypatch.setattr("life.core.push.send_push", lambda conn, payload: pushed.append(payload))
    app_id = app_repo.create_app(me_conn, spec(), None)
    other_id = app_repo.create_app(me_conn, spec(), None)
    foreign = app_repo.add_record(me_conn, other_id, {"site": "남의 것"}, "found")
    app = app_repo.get_app(me_conn, app_id)
    ctx = toolkit.Ctx(app=app, member_id=app["owner_id"], folder=app_code.app_dir(app_id), test=False)
    try:
        assert ctx.app == {"id": app_id, "name": "캠핑 빈자리", "spec": app["spec"]} and ctx.test is False
        first = ctx.store("found", {"site": "A-1", "day": "2026-12-24"}, key=("site",))
        again = ctx.store("found", {"site": "A-1", "day": "2026-12-25"}, key=("site",))
        assert first["new"] is True and again["new"] is False and again["id"] == first["id"]
        assert [r["values"] for r in app_repo.list_records(me_conn, app_id, "found")] == [{"site": "A-1", "day": "2026-12-25"}]
        assert ctx.records("found")[0]["values"] == {"site": "A-1", "day": "2026-12-25"}
        assert ctx.update(first, {"day": None})["values"] == {"site": "A-1"}
        ctx.set("state", {"seen": "A-1"})
        assert ctx.set("state", {"count": 1})["values"] == {"seen": "A-1", "count": 1} and ctx.get("state")["count"] == 1
        with pytest.raises(app_spec.SpecError):
            ctx.store("found", {"day": "2026-12-24"})
        with pytest.raises(toolkit.ToolkitError, match="기록을 찾지 못했어요."):
            ctx.remove(foreign)                                   # another app's record
        with pytest.raises(toolkit.ToolkitError, match="기록을 찾지 못했어요."):
            ctx.update({"id": foreign}, {"site": "내 것으로"})      # nor is it changed
        assert app_repo.get_record(me_conn, foreign)["values"] == {"site": "남의 것"}
        for gone in (999_999, None, "1"):                         # a record that is not there, or no number
            with pytest.raises(toolkit.ToolkitError, match="기록을 찾지 못했어요."):
                ctx.update({"id": gone}, {"site": "없는 것"})
        ctx.remove(first)
        assert ctx.records("found") == [] and ctx.dump_records() is None

        ctx.notify("자리 났어요", "A-1")
        ctx.notify("값이 내렸어요", url="https://camp.example/r/1")
        assert pushed == [
            {"title": "캠핑 빈자리: 자리 났어요", "body": "A-1", "url": f"/apps/{app_id}", "tag": f"app-{app_id}"},
            {"title": "캠핑 빈자리: 값이 내렸어요", "body": "", "url": "https://camp.example/r/1", "tag": f"app-{app_id}"}]
        for n in range(toolkit.MAX_NOTIFICATIONS):
            ctx.notify(f"알림 {n}")
        assert len(pushed) == toolkit.MAX_NOTIFICATIONS and len(ctx.notifications) == toolkit.MAX_NOTIFICATIONS + 2
        assert sum("알림(10개 넘어 건너뜀)" in line for line in ctx.logs) == 2

        monkeypatch.setattr(app_code, "read_account", lambda member_id, app, key: None)
        with pytest.raises(toolkit.AccountMissing, match="'camp' 계정이 아직 없어요. 앱 정보 → 계정에서 넣어 주세요."):
            ctx.account("camp")
        asked = []
        monkeypatch.setattr(app_code, "read_account",
                            lambda member_id, app, key: asked.append((member_id, app, key)) or {"id": "me"})
        assert ctx.account("camp") == {"id": "me"} and asked == [(app["owner_id"], app_id, "camp")]
    finally:
        ctx.close()
    with pytest.raises(toolkit.ToolkitError, match="앱을 찾지 못했어요."):
        records.DbRecords(app["owner_id"], 999)


# --- ctx.http ------------------------------------------------------------------------------------------


class Clock:
    """Stands in for the time module in http.py: sleeping moves the clock."""

    def __init__(self):
        self.now, self.slept = 100.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.now += seconds


class Answer:
    def __init__(self, status=200, content=b"ok", encoding="utf-8"):
        self.status_code, self.content, self.encoding, self.apparent_encoding = status, content, encoding, "euc-kr"


class Session:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def web(monkeypatch):
    """Http with a clock that does not wait and a session that answers from a list."""
    clock, lines = Clock(), []
    monkeypatch.setattr(toolkit_http, "time", clock)
    http = toolkit.Http(lines.append)
    assert http.session().headers["User-Agent"] == toolkit.UA

    def answers(*given):
        http._session = Session(*given)
        return http._session

    return http, answers, clock, lines


def test_http_waits_between_calls_to_one_host(web):
    http, answers, clock, lines = web
    session = answers(Answer(), Answer(), Answer(), Answer())
    http.get("https://camp.example/list", params={"p": 1})
    http.post("https://camp.example/login", data={"id": "me"}, timeout=5)
    http.get("https://other.example/")           # another host: no wait
    clock.now += 0.4
    http.get("https://camp.example/list")
    assert clock.slept == [1.0, 0.6]
    assert session.calls[0] == ("GET", "https://camp.example/list", {"params": {"p": 1}, "timeout": toolkit.HTTP_TIMEOUT})
    assert session.calls[1] == ("POST", "https://camp.example/login", {"data": {"id": "me"}, "timeout": 5})
    assert lines[0] == "GET https://camp.example/list → 200 (2 bytes)" and len(lines) == 4


def test_http_tries_again_after_a_failure_or_a_server_error(web):
    import requests

    http, answers, clock, lines = web
    session = answers(requests.ConnectionError("down"), Answer(503), Answer(200, b"done"))
    assert http.get("https://camp.example/").content == b"done" and len(session.calls) == 3
    assert lines == ["GET https://camp.example/ → 실패 (ConnectionError)", "GET https://camp.example/ → 503 (2 bytes)",
                     "GET https://camp.example/ → 200 (4 bytes)"]
    assert clock.slept == [1.0, 1.0]             # the retries wait their turn too

    session = answers(Answer(500), Answer(502), Answer(503))
    assert http.get("https://camp.example/").status_code == 503 and len(session.calls) == 3  # the last answer is given
    session = answers(Answer(404), Answer())
    assert http.get("https://camp.example/").status_code == 404 and len(session.calls) == 1  # 4xx is an answer

    session = answers(requests.Timeout("slow"), requests.Timeout("slow"), requests.Timeout("slow"))
    with pytest.raises(toolkit.ToolkitError, match="https://camp.example/에 닿지 못했어요: slow"):
        http.get("https://camp.example/")
    assert len(session.calls) == toolkit.RETRIES + 1


def test_http_reads_korean_pages_that_name_no_charset(web):
    http, answers, _clock, _lines = web
    answers(Answer(encoding=None), Answer(encoding="ISO-8859-1"), Answer(encoding="utf-8"))
    assert [http.get(f"https://h{n}.example/").encoding for n in range(3)] == ["euc-kr", "euc-kr", "utf-8"]


# --- ready-made sources --------------------------------------------------------------------------------


def _rss(*items):
    rows = "".join(
        f"<item><title>{title}</title><link>{url}</link>{'<pubDate>' + format_datetime(when) + '</pubDate>' if when else ''}"
        f"<source url='https://s.example'>{source}</source></item>" for title, url, when, source in items)
    return f"<?xml version='1.0' encoding='UTF-8'?><rss><channel>{rows}</channel></rss>".encode("utf-8")


def test_google_news_gives_recent_titles_newest_first():
    now = datetime.now(timezone.utc)
    asked = []

    def get(url):
        asked.append(url)
        return _rss(("어제 소식 - 한국일보", "https://n/1", now - timedelta(days=1), "한국일보"),
                    ("오늘 소식 - 연합뉴스", "https://n/2", now - timedelta(hours=1), "연합뉴스"),
                    ("오늘 소식 - 연합뉴스", "https://n/3", now - timedelta(hours=2), "연합뉴스"),   # the same title
                    ("오래된 소식 - 한국일보", "https://n/4", now - timedelta(days=30), "한국일보"),
                    ("날짜 없는 소식", "https://n/5", None, "어디"),
                    ("", "https://n/6", now, "제목 없음"))

    rows = sources.google_news("캠핑장 예약", days=7, get=get)
    assert [(r["title"], r["source"], r["url"]) for r in rows] == [
        ("오늘 소식", "연합뉴스", "https://n/2"), ("어제 소식", "한국일보", "https://n/1"), ("날짜 없는 소식", "어디", "https://n/5")]
    assert rows[0]["published_at"].startswith(str(now.year)) and rows[2]["published_at"] == ""
    assert set(rows[0]) == {"title", "source", "url", "published_at"}
    assert "q=%EC%BA%A0%ED%95%91%EC%9E%A5+%EC%98%88%EC%95%BD+when%3A7d" in asked[0] and "hl=ko&gl=KR&ceid=KR%3Ako" in asked[0]
    assert len(sources.google_news("x", limit=1, get=get)) == 1
    sources.google_news("nvidia", days=0, lang="en", get=get)
    sources.google_news("x", lang="??", get=get)
    assert "when%3A1d" in asked[-2] and "hl=en-US&gl=US&ceid=US%3Aen" in asked[-2] and "hl=ko" in asked[-1]


def test_google_news_gives_nothing_when_the_source_fails():
    def down(url):
        raise OSError("no network")

    assert sources.google_news("x", get=down) == [] and sources.google_news("x", get=lambda url: b"<html>") == []


def test_ctx_sources_pass_on_to_the_sources_module(test_ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(sources, "google_news", lambda query, **kw: asked.append((query, kw)) or [{"title": "소식"}])
    assert test_ctx.sources.google_news("캠핑", days=3, lang="en", limit=5) == [{"title": "소식"}]
    assert test_ctx.sources.google_news("캠핑") == [{"title": "소식"}]
    assert asked == [("캠핑", {"days": 3, "lang": "en", "limit": 5}), ("캠핑", {"days": 7, "lang": "ko", "limit": 20})]


# --- run.py: one call --------------------------------------------------------------------------------------

CODE = '''
from life.toolkit import AccountMissing

def check(ctx):
    print("checked", len(ctx.records("dates")))
    for r in ctx.records("dates"):
        if ctx.store("found", {"site": "A-" + r["values"]["day"]}, key=("site",))["new"]:
            ctx.notify("자리 났어요", r["values"]["day"])
    try:
        ctx.account("camp")
    except AccountMissing:
        ctx.log("no account")

def count(ctx, args):
    return {"found": len(ctx.records("found")), "args": args, "when": __import__("datetime").date(2026, 12, 24)}

def broken(ctx, args):
    print("before it breaks")
    raise RuntimeError("사이트가 바뀜")

not_a_function = 3
'''


def _call(tmp_path, func, kind, **over):
    code = tmp_path / "app.py"
    code.write_text(CODE, encoding="utf-8")
    request = {"app": {"id": None, "name": "캠핑 빈자리", "spec": spec()}, "member_id": 1, "func": func, "kind": kind,
               "args": {}, "test": True, "code_path": str(code), "folder": str(tmp_path / "app"),
               "seed": [{"collection": "dates", "values": {"day": "2026-12-24"}}], **over}
    path = tmp_path / "run.json"
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    assert toolkit_run.main(str(path)) == 0
    return json.loads((tmp_path / "run.json.out.json").read_text(encoding="utf-8"))


def test_run_calls_a_job_and_answers_with_what_it_did(tmp_path):
    out = _call(tmp_path, "check", "job")
    assert out["ok"] is True and out["result"] is None and out["error"] is None
    assert out["notifications"] == [{"title": "자리 났어요", "body": "2026-12-24", "url": None}]
    assert out["records"] == {"dates": [{"day": "2026-12-24"}], "found": [{"site": "A-2026-12-24"}]}
    logs = "\n".join(out["logs"])
    assert "checked 1" in logs and "no account" in logs and "알림(시험): 자리 났어요" in logs  # print goes to the log
    assert isinstance(out["seconds"], float) and set(out) == {"ok", "result", "error", "logs", "notifications",
                                                              "records", "seconds"}


def test_run_calls_an_action_with_its_args_and_makes_the_result_json(tmp_path):
    out = _call(tmp_path, "count", "action", args={"day": "2026-12-24"})
    assert out["ok"] is True and out["result"] == {"found": 0, "args": {"day": "2026-12-24"}, "when": "2026-12-24"}
    assert _call(tmp_path, "count", "action", args=None)["result"]["args"] == {}


def test_run_answers_a_failure_as_text(tmp_path):
    out = _call(tmp_path, "broken", "action")
    assert out["ok"] is False and out["error"] == "RuntimeError: 사이트가 바뀜" and "RuntimeError" in out["traceback"]
    assert any("before it breaks" in line for line in out["logs"]) and "오류: RuntimeError: 사이트가 바뀜" in out["logs"][-1]
    assert out["records"] == {"dates": [{"day": "2026-12-24"}]}
    for missing in ("nope", "not_a_function"):
        out = _call(tmp_path, missing, "action")
        assert out["ok"] is False and out["error"] == f"ToolkitError: 앱 코드에 '{missing}' 함수가 없어요."
    out = _call(tmp_path, "check", "job", app={"id": None, "name": "이름만"})  # a request the ctx cannot be made from
    assert out["ok"] is False and out["error"].startswith("KeyError") and out["logs"] == [] and out["records"] is None

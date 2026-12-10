"""Shared helpers for the web tests.

The clients are RenderingClient: a page that React draws (server.page: its data as JSON and an empty
<div data-react-root>) comes back from a GET as the document Chromium drew, so a test reads the page
the member sees. The drawing goes through the same client (Playwright's routing), and a script error
on the page fails the test."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"
XLIFE = {"X-Life": "1"}
BASE = "http://testserver"
_STATIC: dict[str, tuple[int, dict, bytes]] = {}
_chromium: dict = {}


def _browser():
    """Chromium, started once per process. Only ever used in the chromium thread (in_chromium)."""
    if "browser" not in _chromium:
        from playwright.sync_api import sync_playwright

        _chromium["play"] = sync_playwright().start()
        _chromium["browser"] = _chromium["play"].chromium.launch()
    return _chromium["browser"]


def in_chromium(work):
    """Run `work` in the one thread that drives Chromium: Playwright's event loop stays out of the
    test's own thread (where asyncio.run must still work). The driver ends with the process."""
    if "pool" not in _chromium:
        _chromium["pool"] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chromium")
    return _chromium["pool"].submit(work).result()


_DROP = {"content-encoding", "content-length", "set-cookie", "transfer-encoding"}


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, dict]] = []

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, {k: ("" if v is None else v) for k, v in attrs}))


# The state of the form, which the browser keeps in properties, written back as attributes, so that the
# HTML reads as the server used to send it (value="…", checked, selected, a textarea's text). The page's
# data (JSON) is emptied: what a test reads is what was drawn (client.raw gives the data).
_AS_ATTRIBUTES = """() => {
  for (const data of document.querySelectorAll("script[data-page-data]")) data.textContent = "";
  for (const el of document.querySelectorAll("input, textarea, select")) {
    if (el.type === "checkbox" || el.type === "radio") el.toggleAttribute("checked", el.checked);
    else if (el.tagName === "TEXTAREA") el.textContent = el.value;
    else if (el.tagName === "SELECT") for (const o of el.options) o.toggleAttribute("selected", o.selected && el.value !== "");
    else if (el.type !== "file" && el.type !== "password" && (el.value || el.hasAttribute("value"))) el.setAttribute("value", el.value);
  }
}"""


def has_tag(html: str, tag: str, **attrs: str) -> bool:
    """Whether `html` has a <tag> with all of `attrs` (data_kind="x" is data-kind="x"), whatever the
    order of its attributes. An attribute given as True only has to be there."""
    want = {k.replace("_", "-"): v for k, v in attrs.items()}
    parser = _Tags()
    parser.feed(html)
    return any(name == tag and all(k in got and (v is True or got[k] == str(v)) for k, v in want.items())
               for name, got in parser.found)


def page_data(client, url: str, **kwargs) -> dict:
    """The data a React page is drawn from (server.page's JSON), as the server sent it."""
    import json
    import re as _re

    text = client.raw(url, **kwargs).text
    found = _re.search(r'<script type="application/json" data-page-data>(.*?)</script>', text, _re.S)
    assert found, f"{url} is not a React page"
    return json.loads(found.group(1))["data"]


class RenderingClient(TestClient):
    """A TestClient whose GET of a React page gives back the page as drawn (raw: as the server sent it)."""

    def raw(self, url, **kwargs):
        """The server's document as it is, not drawn: what a fetch ahead of a click gets."""
        return TestClient.request(self, "GET", url, **kwargs)

    def request(self, method, url, *args, **kwargs):
        response = super().request(method, url, *args, **kwargs)
        if (method.upper() == "GET" and response.status_code < 300
                and response.headers.get("content-type", "").startswith("text/html")
                and b"data-page-data" in response.content):
            response._content = self.draw(str(response.url), response).encode("utf-8")
        return response

    def _fetch(self, method: str, path: str, headers: dict, body: bytes | None):
        if method == "GET" and path.startswith("/static/") and path in _STATIC:
            return _STATIC[path]
        got = TestClient.request(self, method, path, headers=headers, content=body, follow_redirects=False)
        out = (got.status_code, {k: v for k, v in got.headers.items() if k.lower() not in _DROP}, got.content)
        if method == "GET" and path.startswith("/static/") and got.status_code == 200:
            _STATIC[path] = out
        return out

    def draw(self, url: str, first) -> str:
        """The document at `url` as Chromium draws it (`first`: the response the test already has)."""
        return in_chromium(lambda: self._draw(url, first))

    def use(self, url: str, work, *, expected_error: str | None = None) -> str:
        """Open `url` in Chromium, run `work(page)` on it (Playwright's page: click, fill, wait), and give
        back the document as it is then. The page's requests go through this client. `expected_error`:
        a script error with these words is what the test is about (an app's screen that fails)."""
        first = TestClient.request(self, "GET", url)
        hash_ = "#" + url.split("#", 1)[1] if "#" in url else ""  # the address's #part stays for the page
        return in_chromium(lambda: self._draw(str(first.url) + hash_, first, work, expected_error))

    def _draw(self, url: str, first, work=None, expected_error: str | None = None) -> str:
        context = _browser().new_context(service_workers="block", viewport={"width": 375, "height": 812},
                                         base_url=BASE)
        errors: list[str] = []
        page = context.new_page()

        pending = [first] if first is not None else []  # a later GET of the page (Life.refresh) asks the server

        def route(route, request):
            if not request.url.startswith(BASE):
                route.abort()
                return
            path = request.url[len(BASE):]
            if path.startswith("/api/events"):
                route.fulfill(status=204, body="")
                return
            if request.url == url.split("#")[0] and request.method == "GET" and pending:  # the test's document: once
                pending.clear()
                status, headers, body = (first.status_code,
                                         {k: v for k, v in first.headers.items() if k.lower() not in _DROP},
                                         first.content)
            else:
                headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "cookie")}
                status, headers, body = self._fetch(request.method, path, headers, request.post_data_buffer)
            route.fulfill(status=status, headers=headers, body=body)

        page.route("**/*", route)
        page.on("pageerror", lambda e: errors.append(f"page error: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}")
                if m.type == "error" and "Failed to load resource" not in m.text else None)
        try:
            page.goto(url, wait_until="load")
            page.wait_for_function("window.LifeReact && window.LifeReact.drawn.count > 0", timeout=5000)
            page.wait_for_timeout(60)  # what the page says once it is on screen (its effects' requests) is said
            if work is not None:
                work(page)
                page.wait_for_timeout(60)
            page.evaluate(_AS_ATTRIBUTES)
            html = page.content()
        finally:
            context.close()
        errors = [e for e in errors if not (expected_error and expected_error in e)]
        assert not errors, chr(10).join(errors)
        return html


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    from life.core import auth

    auth.reset_rate_limit()
    yield
    auth.reset_rate_limit()


@pytest.fixture
def password_set(life_home, me_conn):
    from life.core import auth

    auth.set_password(me_conn, PASSWORD)
    return PASSWORD


@pytest.fixture
def raw_client(life_home):
    """A client without a session and without a password set."""
    from life.boot import create_app

    with RenderingClient(create_app()) as client:
        yield client


@pytest.fixture
def anon_client(password_set):
    """A client without a session; the password exists."""
    from life.boot import create_app

    with RenderingClient(create_app()) as client:
        yield client


@pytest.fixture
def client(anon_client, password_set):
    """A logged-in client."""
    response = anon_client.post("/login", data={"password": password_set}, follow_redirects=False)
    assert response.status_code == 303
    return anon_client


@pytest.fixture
def seeded(policy_conn):
    """One item with a base, an amendment, evidence, sources and two versions."""
    from life.apps.benefits.repo import policy as repo

    source_id = repo.upsert_source(policy_conn, key="t.guide", name="안내", domain="tax",
                                   kind="page", url="https://example.test/guide")
    doc_id = repo.insert_document(policy_conn, source_id=source_id,
                                  url="https://example.test/guide", title="연말정산 안내",
                                  format="html", content_hash="h1", raw_path="raw/x.html",
                                  publisher="국세청", published_at="2026-11-01")
    amend_doc = repo.insert_document(policy_conn, source_id=source_id,
                                     url="https://example.test/press", title="개정안 보도자료",
                                     format="html", content_hash="h2", raw_path="raw/y.html")
    body = {
        "audience": "월세로 사는 근로자",
        "conditions": [
            {"field": "pays_monthly_rent", "op": "is_true", "value_json": None,
             "text": "월세로 거주할 것", "hard": True, "quote": "월세", "quote_verified": True},
            {"field": None, "op": "text", "value_json": None, "text": "전입신고를 마칠 것",
             "hard": False, "quote": "전입", "quote_verified": False},
        ],
        "benefit": {"text": "월세의 15%를 공제", "rate_text": "15%", "limit_text": "연 1,000만원",
                    "quote": "15%", "quote_verified": True},
        "actions": [{"text": "임대차계약서 사본 제출", "due": "2026-12-31", "due_text": None,
                     "documents": ["임대차계약서", "주민등록등본"], "quote": "제출",
                     "quote_verified": True}],
        "changes": [{"text": "공제율이 오릅니다", "effective_from": "2027-01-01", "quote": "오릅니다",
                     "quote_verified": True}],
        "source_note": "3쪽",
        "base": {"document_id": doc_id, "section_id": None, "source_id": source_id,
                 "doc_url": "https://example.test/guide", "as_of": "2026-11-01"},
        "amendments": [
            {"document_id": amend_doc, "as_of": "2026-11-20", "doc_title": "개정안 보도자료",
             "doc_url": "https://example.test/press", "change_summary": "한도가 늘어납니다",
             "confirmed": False},
            {"document_id": amend_doc, "as_of": "2026-12-01", "doc_title": "두번째 보도자료",
             "doc_url": "javascript:alert(1)", "change_summary": "시행일이 앞당겨집니다",
             "confirmed": True},
        ],
    }
    item_id = repo.insert_item(
        policy_conn, key="tax.월세액-세액공제", domain="tax", kind="rule", title="월세액 세액공제",
        aliases=[], summary="월세를 내는 근로자에게 세액공제를 줍니다.", status="시행중",
        confirmed=True, effective_from="2026-01-01", effective_to=None, tax_year=2026,
        basis_note="2025년 귀속 자료 기준입니다. 올해 개정 여부는 확인이 필요합니다.",
        as_of="2026-11-01", body=body, document_id=doc_id, section_id=None)
    repo.update_item(
        policy_conn, item_id, title="월세액 세액공제", aliases=[],
        summary="월세를 내는 근로자에게 세액공제를 줍니다.", kind="rule", status="시행중",
        confirmed=True, effective_from="2026-01-01", effective_to=None, tax_year=2026,
        basis_note=None, as_of="2026-11-01", body=body, document_id=doc_id, section_id=None,
        change_summary="한도 정보가 보강됐어요")
    repo.add_evidence(policy_conn, item_id, 2, [
        {"field": "benefit", "claim": "월세의 15%를 공제", "quote": "월세액의 100분의 15",
         "document_id": doc_id, "section_id": None, "verified": True},
        {"field": "conditions[1]", "claim": "전입신고를 마칠 것", "quote": "전입신고",
         "document_id": doc_id, "section_id": None, "verified": False},
    ])
    return {"item_id": item_id, "doc_id": doc_id}


def make_entry(item_id: int, **overrides) -> dict:
    entry = {
        "item_id": item_id, "item_key": f"tax.k{item_id}", "title": "월세액 세액공제",
        "headline": "월세 세액공제를 신청하세요", "why": "월세로 거주 중이라 해당돼요",
        "verdict": "해당", "status": "시행중", "confirmed": True, "importance": 1, "due": None,
        "unverified": False, "todo": [], "change_summary": None, "basis_note": None,
        "stale": False, "item_version": 1,
    }
    entry.update(overrides)
    return entry


@pytest.fixture
def seeded_briefing(me_conn, seeded):
    """A daily briefing for today with entries in several sections."""
    from life.core.config import today_local
    from life.apps.benefits.repo import member as benefit_repo

    from datetime import timedelta

    today = today_local()
    item_id = seeded["item_id"]
    due = (today + timedelta(days=5)).isoformat()
    body = {
        "day": today.isoformat(), "generated_at": "2026-12-02T22:30:00Z", "notify_count": 3,
        "open_questions": 2,
        "sections": [
            {"id": "urgent", "title": "기한이 가까운 것", "entries": [
                make_entry(item_id, due=due, todo=[
                    {"text": "계약서를 제출하세요", "due": due, "documents": ["임대차계약서"],
                     "unverified": True}])]},
            {"id": "new", "title": "새로 해당되는 것", "entries": [
                make_entry(201, headline="새 제도 안내", title="새 제도", confirmed=False,
                           basis_note="전년도 자료")]},
            {"id": "changed", "title": "바뀐 것", "entries": [
                make_entry(202, headline="바뀐 제도", title="바뀐 제도",
                           change_summary="한도가 늘었어요", stale=True)]},
            {"id": "uncertain", "title": "해당 여부가 불확실한 것", "entries": [
                make_entry(203, headline="불확실한 제도", verdict="불확실", unverified=True)]},
            {"id": "ongoing", "title": "계속 해당되는 것", "entries": []},
        ],
    }
    briefing_id = benefit_repo.save_briefing(me_conn, day=today.isoformat(), kind="daily",
                                        title=f"{today.month}월 {today.day}일 브리핑", body=body,
                                        entry_count=4, notify_count=3)
    return {"id": briefing_id, "item_id": item_id, "due": due}

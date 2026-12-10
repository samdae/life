"""브라우저 일 (life/assistant/browse, life/tools/toolkit/browser.py): the loop with a scripted model and a
browser that answers from a dict, the worker, the pages and the actions through the screen and the chat.
No test opens a real browser or reaches the network. docs/impl/47-assistant-browse.md"""

from __future__ import annotations

import pytest

from life.assistant.browse import actions as browse_actions
from life.assistant.browse import agent, repo, worker
from life.core import actions
from life.core.actions import ActionError
from life.core.context import Ctx
from life.core.db import conn as db_conn
from life.core.llm.fake import FakeProvider
from life.core.llm.provider import LLMError, LLMOutputError
from life.tools.toolkit import browser
from life.tools.toolkit.browser import Browser, BrowserError

from tests.support.web import XLIFE

PAGES = {
    "https://search.example/": {
        "title": "검색", "text": "검색어를 넣으세요",
        "items": [{"ref": 1, "tag": "input", "type": "search", "role": "", "name": "검색어", "field": "q", "inView": True},
                  {"ref": 2, "tag": "button", "type": "submit", "role": "", "name": "검색", "field": "", "inView": True}]},
    "https://search.example/r": {
        "title": "결과", "text": "해님소아과 토요일 9시~13시",
        "items": [{"ref": 1, "tag": "a", "type": "", "role": "", "name": "해님소아과", "field": "",
                   "href": "https://clinic.example/", "inView": True}]},
    "https://clinic.example/": {
        "title": "해님소아과", "text": "진료시간 토요일 09:00-13:00",
        "items": [{"ref": 1, "tag": "button", "type": "", "role": "", "name": "예약하기", "field": "", "inView": True},
                  {"ref": 2, "tag": "input", "type": "text", "role": "", "name": "카드 번호", "field": "card", "inView": True}]},
}


class PageBrowser:
    """A browser that answers from PAGES: open, click a link, press Enter on the search page."""

    def __init__(self):
        self.url, self.page, self.done, self.closed, self._items = "", None, [], False, {}

    def start(self):
        pass

    def close(self):
        self.closed = True

    def open(self, url):
        self.url = browser.safe_url(url)
        self.done.append(("open", url))

    def snapshot(self):
        p = PAGES[self.url]
        self._items = {it["ref"]: it for it in p["items"]}
        return {"url": self.url, **p}

    def item(self, ref):
        return self._items.get(int(ref))

    def click(self, ref):
        it = self.item(ref)
        if it is None:
            raise BrowserError(f"[{ref}]번은 지금 화면에 없어요.")
        self.done.append(("click", ref))
        if it.get("href"):
            self.url = it["href"]

    def fill(self, ref, text):
        self.done.append(("fill", ref, text))

    def press(self, key):
        self.done.append(("press", key))
        if self.url == "https://search.example/":
            self.url = "https://search.example/r"

    def scroll(self, down=True):
        self.done.append(("scroll", down))

    def back(self):
        self.done.append(("back",))

    def select(self, ref, choice):
        self.done.append(("select", ref, choice))


def step(action, ref=0, text="", url="", answer="", irreversible=False, thought="본다"):
    return {"thought": thought, "action": action, "ref": ref, "text": text, "url": url, "answer": answer,
            "irreversible": irreversible}


@pytest.fixture(autouse=True)
def _public_names(monkeypatch):
    monkeypatch.setattr(browser, "addresses_of", lambda host: {"10.0.0.5"} if host == "nas.example" else {"93.184.215.14"})


def test_the_loop_searches_reads_and_answers(life_home):
    fp = FakeProvider({"browse": [step("open", url="https://search.example/"), step("fill", 1, "소아과 토요일"),
                                  step("press", text="Enter"), step("click", 1),
                                  step("done", answer="해님소아과는 토요일 09:00-13:00에 열어요. (clinic.example)")]})
    b = PageBrowser()
    seen = []
    steps, result = agent.run_task({"id": 1, "goal": "토요일에 여는 소아과", "start_url": None}, provider=fp,
                                   member="엄마", browser=b, on_step=lambda s, p: seen.append(p))
    assert result == {"kind": "done", "answer": "해님소아과는 토요일 09:00-13:00에 열어요. (clinic.example)",
                      "url": "https://clinic.example/", "title": "해님소아과"}
    assert b.done == [("open", "https://search.example/"), ("fill", 1, "소아과 토요일"), ("press", "Enter"), ("click", 1)]
    assert [s["action"] for s in steps] == ["open", "fill", "press", "click", "done"]
    assert steps[3]["target"] == "해님소아과" and steps[1]["at"] == "https://search.example/"
    assert {c["tier"] for c in fp.calls} == {"high"} and len(fp.calls) == 5
    first, fourth = fp.calls[0]["prompt"], fp.calls[3]["prompt"]
    assert "엄마님이 맡긴 일" in first and "아직 연 페이지 없음" in first and "토요일에 여는 소아과" in first
    assert '[1] a "해님소아과" → https://clinic.example/' in fourth and "3. press 'Enter'" in fourth
    assert seen[0] == agent.P_START and seen[-1] == "정리하는 중이에요"
    assert not b.closed  # a browser handed in is the caller's to close


def test_a_risky_button_or_an_irreversible_step_goes_to_the_member(life_home):
    b = PageBrowser()
    fp = FakeProvider({"browse": [step("click", 1, irreversible=False)]})
    steps, result = agent.run_task({"id": 1, "goal": "예약", "start_url": "https://clinic.example/"},
                                   provider=fp, browser=b)
    assert result["kind"] == "handoff" and result["answer"].startswith("‘예약하기’ 버튼 앞에서 멈췄어요.")
    assert b.done == [("open", "https://clinic.example/")] and steps[-1]["handoff"]  # never clicked

    b = PageBrowser()
    fp = FakeProvider({"browse": [step("press", text="Enter", irreversible=True, answer="신청서를 보내야 해요.")]})
    _steps, result = agent.run_task({"id": 1, "goal": "신청", "start_url": "https://clinic.example/"},
                                    provider=fp, browser=b)
    assert result["kind"] == "handoff" and result["answer"].endswith("신청서를 보내야 해요.")
    assert ("press", "Enter") not in b.done


def test_failed_steps_are_told_to_the_model_and_the_steps_run_out(life_home, monkeypatch):
    monkeypatch.setattr(agent, "MAX_STEPS", 3)
    b = PageBrowser()
    fp = FakeProvider({"browse": [step("click", 9), step("open", url="http://127.0.0.1:8054/"), step("scroll_down")]})
    steps, result = agent.run_task({"id": 1, "goal": "찾기", "start_url": "https://search.example/"},
                                   provider=fp, browser=b)
    assert result["kind"] == "limit" and result["answer"] == agent.LIMIT
    assert steps[0]["error"] == "[9]번은 지금 화면에 없어요." and "열 수 없어요" in steps[1]["error"]
    assert "→ 실패: [9]번은 지금 화면에 없어요." in fp.calls[1]["prompt"]


def test_unusable_answers_and_a_stop(life_home):
    fp = FakeProvider({"browse": LLMOutputError("bad")})
    with pytest.raises(LLMError, match="여러 번"):
        agent.run_task({"id": 1, "goal": "찾기", "start_url": None}, provider=fp, browser=PageBrowser())
    assert len(fp.calls) == agent.MAX_BAD_ANSWERS

    def stopped():
        raise agent.Stopped(1)

    fp = FakeProvider({"browse": step("scroll_down")})
    with pytest.raises(agent.Stopped):
        agent.run_task({"id": 1, "goal": "찾기", "start_url": None}, provider=fp, browser=PageBrowser(), check=stopped)
    assert fp.calls == []


def test_the_browser_keeps_its_own_rules(monkeypatch):
    for url in ("http://127.0.0.1:8054/", "http://localhost/", "file:///c:/x", "http://192.168.0.1/",
                "https://nas.example/", "javascript:alert(1)", "http://[::1]/"):
        with pytest.raises(BrowserError, match="열 수 없어요"):
            browser.safe_url(url)
    assert browser.safe_url("https://www.gov.kr/") == "https://www.gov.kr/"
    b = Browser()
    b._items = {1: {"type": "password", "name": "비번"}, 2: {"type": "text", "name": "카드 번호"},
                3: {"type": "text", "name": "", "field": "cc-number"}, 4: {"type": "text", "name": "주민등록번호 앞자리"}}
    with pytest.raises(BrowserError, match="비밀번호 칸"):
        b.fill(1, "x")
    for ref in (2, 3, 4):
        with pytest.raises(BrowserError, match="직접 해 주세요"):
            b.fill(ref, "x")
    assert agent.risky({"tag": "button", "name": "결제하기"}) and agent.risky({"tag": "input", "type": "submit", "name": "Submit"})
    assert agent.risky({"tag": "a", "name": "주문"}) and not agent.risky({"tag": "a", "name": "주문 방법과 배송 안내를 자세히 보기"})
    assert not agent.risky({"tag": "button", "name": "검색"}) and not agent.risky(None)
    text = browser.items_text([{"ref": 3, "tag": "select", "type": "", "name": "지역", "options": ["서울", "부산"],
                                "inView": False}, {"ref": 4, "tag": "input", "type": "checkbox", "name": "동의",
                                                   "checked": True, "inView": True}])
    assert text == '[3] select "지역" 선택지: 서울 / 부산 (화면 밖)\n[4] input:checkbox "동의" 체크됨'


def test_a_task_from_the_screen_runs_in_the_worker_and_pushes(client, me_conn, monkeypatch):
    monkeypatch.setattr(browser, "installed", lambda: True)
    pushed = []
    monkeypatch.setattr(worker.push, "send_push", lambda conn, payload: pushed.append(payload) or {})
    r = client.post("/api/browse", json={"goal": "  토요일에   여는 소아과 ", "url": "search.example/"}, headers=XLIFE)
    assert r.status_code == 200
    tid = r.json()["id"]
    assert r.json() == {"ok": True, "id": tid, "url": f"/browse/{tid}"}
    row = repo.get(me_conn, tid)
    assert (row["goal"], row["start_url"], row["status"]) == ("토요일에 여는 소아과", "https://search.example/", "queued")
    assert "토요일에 여는 소아과" in client.get("/browse").text and "data-browse-stop" in client.get(f"/browse/{tid}").text

    fp = FakeProvider({"browse": [step("fill", 1, "소아과"), step("press", text="Enter"),
                                  step("done", answer="해님소아과가 토요일 오전에 열어요.")]})
    assert worker.process_next(fp, PageBrowser()) and not worker.process_next(fp, PageBrowser())
    row = repo.get(me_conn, tid)
    assert row["status"] == "done" and row["result"]["kind"] == "done" and len(row["steps"]) == 3
    assert pushed == [{"title": "브라우저 일을 끝냈어요", "body": "해님소아과가 토요일 오전에 열어요.",
                       "url": f"/browse/{tid}", "tag": f"browse-{tid}"}]
    page = client.get(f"/browse/{tid}").text
    assert "해님소아과가 토요일 오전에 열어요." in page and "쓰기 &lsquo;검색어&rsquo;: 소아과" in page

    assert client.post(f"/api/browse/{tid}/stop", headers=XLIFE).status_code == 409
    assert client.post(f"/api/browse/{tid}/delete", headers=XLIFE).json() == {"ok": True}
    assert repo.get(me_conn, tid) is None and client.get(f"/browse/{tid}").status_code == 404


def test_a_failed_or_stopped_task(client, me_conn, monkeypatch):
    monkeypatch.setattr(browser, "installed", lambda: True)
    monkeypatch.setattr(worker.push, "send_push", lambda conn, payload: {})
    ctx = Ctx(me=me_conn, member_id=1)
    tid = actions.run(ctx, "browse.start", {"goal": "찾기"})["id"]
    worker.process_next(FakeProvider({"browse": LLMError("GPT: 한도 / Claude: 키 없음")}), PageBrowser())
    row = repo.get(me_conn, tid)
    assert row["status"] == "error" and row["error"] == "브라우저 일을 하지 못했어요. GPT: 한도 / Claude: 키 없음"

    tid = actions.run(ctx, "browse.start", {"goal": "또 찾기"})["id"]
    family = db_conn.connect_family()
    try:
        task = repo.claim(family)

        def stop_now(prompt, files):
            actions.run(ctx, "browse.stop", {"task_id": tid}, source="chat")
            return step("scroll_down")

        worker.run(family, task, FakeProvider({"browse": stop_now}), PageBrowser())
    finally:
        family.close()
    row = repo.get(me_conn, tid)
    assert row["status"] == "stopped" and row["result"] is None


def test_the_chat_gives_a_task_and_its_limits(me_conn, monkeypatch):
    ctx = Ctx(me=me_conn, member_id=1)
    monkeypatch.setattr(browser, "installed", lambda: False)
    with pytest.raises(ActionError, match="설치되어 있지 않아요"):
        actions.run(ctx, "browse.start", {"goal": "찾기"}, source="chat")
    monkeypatch.setattr(browser, "installed", lambda: True)
    about = actions.describe(ctx, "browse.start", {"goal": "소아과 찾기", "url": "https://clinic.example/"})
    assert about["confirm"] == "card" and about["text"].startswith("브라우저로 이 일을 해요: ‘소아과 찾기’. https://clinic.example/에서")
    with pytest.raises(ActionError, match="열 수 없어요"):
        actions.run(ctx, "browse.start", {"goal": "공유기", "url": "http://192.168.0.1/"}, source="chat")
    with pytest.raises(ActionError, match="500자"):
        actions.run(ctx, "browse.start", {"goal": "x"}, source="chat")
    for _ in range(browse_actions.MAX_WAITING):
        actions.run(ctx, "browse.start", {"goal": "찾기"}, source="chat")
    with pytest.raises(ActionError, match="2개"):
        actions.run(ctx, "browse.start", {"goal": "찾기"}, source="chat")
    other = Ctx(me=me_conn, member_id=2)
    with pytest.raises(ActionError, match="찾을 수 없어요"):
        actions.run(other, "browse.delete", {"task_id": repo.list_for(me_conn, 1)[0]["id"]})


def test_the_snapshot_falls_back_to_the_pages_world_and_follows_a_new_tab():
    class Cdp:
        def send(self, method, params=None):
            raise RuntimeError("no isolated world")

    class Page:
        def __init__(self, items):
            self.items, self.closed = items, False

        def evaluate(self, script, arg):
            assert script.startswith("(m) => JSON.stringify(") and arg == browser.MAX_ITEMS
            return self.items

        def close(self):
            self.closed = True

    b = Browser()
    b._cdp, b.page = Cdp(), Page('[{"ref": 1, "tag": "a", "name": "x"}, "junk"]')
    assert b._marked_items() == [{"ref": 1, "tag": "a", "name": "x"}]
    b.page = Page(None)
    assert b._marked_items() == []

    old, new = Page("[]"), Page("[]")
    b.page, b._cdp = old, Cdp()
    b._context = type("Context", (), {"pages": [old, new]})()
    b._follow_new_tab()
    assert b.page is new and old.closed and b._cdp is None
    b._follow_new_tab()  # the page in front is ours: nothing changes
    assert b.page is new and not new.closed

"""The chat's pages keep to the page rules (docs/impl/00-ground-rules.md section 7): the chat is a React
page (ui/) that polls its own turns and leaves nothing behind; a script of the ask page registers itself,
binds nothing at load and can be redrawn in place; the rows that come and go carry a key."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from life.assistant.chat import repo as chat_repo
from life.assistant.chat import routes as chat_routes

from tests.assistant.builder.helpers import ledger_spec
from tests.support.web import XLIFE

STATIC = Path(chat_routes.__file__).parent / "static"
UI = Path(chat_routes.__file__).parent / "ui"
PAGES = {"ask.js": "ask"}
BANNED = ("fetch(", "XMLHttpRequest", "location.reload", "location.assign", "location.replace", "location.href =",
          "DOMContentLoaded", "document.querySelector", "document.getElementById", "document.addEventListener",
          "window.addEventListener", "document.body")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def busy_works(source: str) -> list[str]:
    """The body of every function handed to Life.busy."""
    bodies = []
    for found in re.finditer(r"Life\.busy\(", source):
        start = end = source.index("{", found.end())
        depth = 1
        while depth:
            end += 1
            depth += {"{": 1, "}": -1}.get(source[end], 0)
        bodies.append(source[start:end + 1])
    return bodies


def test_every_script_of_the_chat_is_a_page_script():
    assert sorted(p.name for p in STATIC.iterdir()) == sorted(PAGES)


@pytest.mark.parametrize("name", sorted(PAGES))
def test_a_script_registers_for_its_page_and_keeps_to_the_rules(name):
    source = (STATIC / name).read_text(encoding="utf-8")
    assert source.count(f'Life.page("{PAGES[name]}", {{') == 1 and source.count("Life.page(") == 1
    assert "mount: function (root) {" in source and "unmount: function () {" in source
    # the page is redrawn in place (every part of a page has update), and never underneath: both pages poll
    assert "update: function () {" in source and "live: false," in source
    for words in BANNED:
        assert words not in source, (name, words)
    # listeners sit on root (nothing is looked up in the document), and each is taken off again when the page leaves
    bound = len(re.findall(r"\broot\.addEventListener\(", source))
    assert bound >= 1 and bound == len(re.findall(r"\broot\.removeEventListener\(", source))
    # a timer is stopped when the page leaves
    assert ("setInterval(" in source) == ("clearInterval(timer)" in source)
    # the page is drawn again, or left, only once the button is no longer busy
    for work in busy_works(source):
        assert not re.search(r"\b(refresh|refreshAtEnd|redraw|go)\(", work), (name, work)
    # nothing outside the functions that could keep something from one showing to the next
    top = [line for line in source.splitlines() if re.match(r"  (var|let|const) \w+ = ", line)]
    assert all(re.match(r"  var (Life|LifeChat|leave|shown|[A-Z_]+) = ", line) for line in top), top


def test_the_chat_is_a_react_page_that_leaves_nothing_behind():
    sources = {path.name: path.read_text(encoding="utf-8") for path in UI.glob("*.ts*")}
    assert {"chat.page.tsx", "turn.tsx", "cards.tsx", "nudges.tsx", "context.ts"} <= set(sources)
    page = sources["chat.page.tsx"]
    # it polls its own turns: the shell does not redraw it underneath
    assert re.search(r'definePage\("chat", ChatPage, \{\s+live: false,', page)
    for name, source in sources.items():
        for words in ("fetch(", "XMLHttpRequest", "location.reload", "location.assign", "location.href =",
                      "document.addEventListener", "window.addEventListener", "innerHTML"):
            assert words not in source, (name, words)
        # a timer is stopped when the page leaves (an effect's cleanup)
        assert source.count("setInterval(") == source.count("clearInterval(")


def test_the_pages_load_their_scripts(client):
    page = client.get("/chat").text
    assert 'data-page="chat"' in page and "<script type=\"application/json\" data-page-data" in page
    order = [page.index(f'<script src="/static/{name}?v=') for name in ("life-ui.js", "app.js", "life-react.js")]
    assert order == sorted(order) and "/static/chat.js" not in page
    assert "<script>" not in page and " onclick=" not in page  # no inline script (CSP)
    ask = client.get("/ask").text
    assert 'data-page="ask"' in ask and ask.count("/static/ask.js?v=") == 1


# --- rows that come and go carry a key ---------------------------------------------------------


class Rows(HTMLParser):
    """The attributes of the elements directly under the element with the given id."""

    def __init__(self, parent_id: str):
        super().__init__()
        self.parent_id, self.depth, self.rows = parent_id, None, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.depth is None:
            if attrs.get("id") == self.parent_id and not self.rows:
                self.depth = 0
            return
        if self.depth == 0:
            self.rows.append(attrs)
        if tag not in VOID:
            self.depth += 1

    def handle_endtag(self, tag):
        if self.depth is None or tag in VOID:
            return
        self.depth = self.depth - 1 if self.depth else None  # None: the parent itself has closed


def rows_of(page: str) -> list[dict]:
    """The rows of the talk, each with a key no other element of the page's <main> has."""
    parser = Rows("chat")
    parser.feed(page)
    assert parser.depth is None and parser.rows  # the talk was found, and closed again
    assert all(row.get("data-key") for row in parser.rows), [row for row in parser.rows if not row.get("data-key")]
    assert all(row["id"] == row["data-key"] for row in parser.rows if "id" in row)
    keys = re.findall(r'data-key="([^"]*)"', re.search(r"<main\b.*</main>", page, re.DOTALL).group(0))
    assert len(keys) == len(set(keys)), sorted(key for key in set(keys) if keys.count(key) > 1)
    return parser.rows


def finish(me_conn, message, reply=None, *, error=None, attachments=None) -> int:
    turn_id = chat_repo.create_chat_turn(me_conn, message, attachments)
    assert chat_repo.claim_next_chat_turn(me_conn)["id"] == turn_id
    chat_repo.finish_chat_turn(me_conn, turn_id, reply=reply, error=error)
    return turn_id


def reply(**over) -> dict:
    kept = {"reply": "알겠어요.", "values": [], "answers": [], "ask_id": None, "open": None, "records": [],
            "build": None, "build_error": None}
    kept.update(over)
    return kept


def test_the_rows_of_the_talk_carry_a_key(client, me_conn):
    assert [row["data-key"] for row in rows_of(client.get("/chat").text)] == ["hello", "chat-end"]

    region = {"field": "region_sido", "label": "사는 곳(시·도)", "value": "경기도", "display": "경기도",
              "current": None, "quote": "경기도 고양에 살아"}
    link = {"key": "push.subscribe", "label": "알림 켜기", "args": {}, "confirm": "none", "text": "알림 켜기",
            "url": "/settings", "screen_only": True}
    card = {"key": "app.archive", "label": "앱 보관", "args": {"app_id": 1}, "confirm": "card",
            "text": "가계부를 보관해요."}
    failed = finish(me_conn, "또", error="답을 만들지 못했어요: 한도")
    stopped = client.post("/api/chat", json={"message": "안녕"}, headers=XLIFE).json()["id"]
    assert client.post(f"/api/chat/{stopped}/stop", headers=XLIFE).status_code == 200
    applied = finish(me_conn, "경기도 고양에 살아", reply(values=[region], actions=[link, card]))
    assert client.post(f"/api/chat/{applied}/apply", json={"fields": ["region_sido"]},
                       headers=XLIFE).status_code == 200
    ask_id = chat_repo.create_ask(me_conn, "월세 공제는 어떻게 받아?")
    full = finish(me_conn, "이것저것 해 줘", reply(
        values=[region], ask_id=ask_id, build_error="칸은 1~15개여야 해요.", finish_error="마무리할 앱을 찾지 못했어요.",
        build_discarded={"icon": "💰", "name": "가계부", "app_id": None}, actions=[link, card],
        action_errors=["관리자만 할 수 있어요."],
        build_plan={"spec": ledger_spec(), "features": ["지출 적기"], "summary": ["기록 (여러 건)"], "seed": []}),
        attachments=[{"n": 0, "kind": "document", "format": "txt", "name": "메모.txt", "size": 3, "file": None}])
    asking = finish(me_conn, "가계부 만들어줘", reply(build_questions={
        "request": "가계부 만들어줘", "round": 1, "rounds": 3,
        "questions": [{"text": "무엇을 적나요?", "kind": "text", "options": []}]}))

    keys = {row["data-key"] for row in rows_of(client.get("/chat").text)}
    assert keys == {
        f"turn-{failed}-me", f"turn-{failed}-error",
        f"turn-{stopped}-me", f"turn-{stopped}",
        f"turn-{applied}-me", f"turn-{applied}-reply", f"turn-{applied}-action-link-0", f"turn-{applied}-applied",
        f"turn-{applied}-action-done-1",
        f"turn-{full}-files", f"turn-{full}-me", f"turn-{full}-reply", f"turn-{full}-ask", f"turn-{full}-build-error",
        f"turn-{full}-finish-error", f"turn-{full}-discarded", f"turn-{full}-action-error-0",
        f"turn-{full}-action-link-0", f"plan-{full}", f"turn-{full}",
        f"turn-{asking}-me", f"turn-{asking}-reply", f"turn-{asking}-clarify", "chat-end"}

    # a turn that waits: its box has the turn's key, and the questions of the turn before are no longer asked
    waiting = chat_repo.create_chat_turn(me_conn, "병원비 칸도")
    keys = {row["data-key"] for row in rows_of(client.get("/chat").text)}
    assert {f"turn-{waiting}-me", f"turn-{waiting}"} <= keys and f"turn-{asking}-clarify" not in keys

    asked = re.findall(r"<article [^>]*>", client.get("/ask").text)
    assert len(asked) == 1 and f'id="ask-{ask_id}" data-key="ask-{ask_id}"' in asked[0]

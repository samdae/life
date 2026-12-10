"""The chat's page scripts keep to the page rules (docs/impl/00-ground-rules.md section 7): each
registers itself for its page and binds nothing at load, and the pages load them."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from life.assistant.chat import routes as chat_routes

STATIC = Path(chat_routes.__file__).parent / "static"
PAGES = {"chat.js": "chat", "chat-cards.js": "chat", "chat-nudges.js": "chat", "ask.js": "ask"}
BANNED = ("fetch(", "XMLHttpRequest", "location.reload", "location.assign", "location.replace", "location.href =",
          "DOMContentLoaded", "document.querySelector", "document.getElementById", "document.addEventListener",
          "window.addEventListener", "document.body")


def test_every_script_of_the_chat_is_a_page_script():
    assert sorted(p.name for p in STATIC.iterdir()) == sorted(PAGES)


@pytest.mark.parametrize("name", sorted(PAGES))
def test_a_script_registers_for_its_page_and_keeps_to_the_rules(name):
    source = (STATIC / name).read_text(encoding="utf-8")
    assert source.count(f'Life.page("{PAGES[name]}", {{') == 1 and source.count("Life.page(") == 1
    assert "mount: function (root) {" in source and "unmount: function () {" in source
    for words in BANNED:
        assert words not in source, (name, words)
    # listeners sit on root (nothing is looked up in the document), and each is taken off again when the page leaves
    bound = len(re.findall(r"\broot\.addEventListener\(", source))
    assert bound >= 1 and bound == len(re.findall(r"\broot\.removeEventListener\(", source))
    # a timer is stopped when the page leaves
    assert ("setInterval(" in source) == ("clearInterval(timer)" in source)
    # nothing outside the functions that could keep something from one showing to the next
    top = [line for line in source.splitlines() if re.match(r"  (var|let|const) \w+ = ", line)]
    assert all(re.match(r"  var (Life|LifeChat|leave|[A-Z_]+) = ", line) for line in top), top


def test_the_pages_load_their_scripts(client):
    page = client.get("/chat").text
    assert 'data-page="chat"' in page
    order = [page.index(f'<script src="/static/{name}?v=') for name in ("app.js", "appframe.js", "chat.js",
                                                                       "chat-cards.js", "chat-nudges.js")]
    assert order == sorted(order)
    for name in ("chat.js", "chat-cards.js", "chat-nudges.js"):
        assert page.count(f"/static/{name}?v=") == 1 and client.get(f"/static/{name}").status_code == 200
    assert "<script>" not in page and " onclick=" not in page  # no inline script (CSP)
    ask = client.get("/ask").text
    assert 'data-page="ask"' in ask and ask.count("/static/ask.js?v=") == 1
    assert "/static/chat.js" not in ask

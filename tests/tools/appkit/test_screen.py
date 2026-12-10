"""An app's own screen (life/tools/appkit/screen.py): the guard for model-written screens and the frame."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from life.tools.appkit.screen import FRAME_CSP, FRAME_SANDBOX, MAX_SCREEN_CHARS, check_screen, compose
from life.tools.appkit.spec import SpecError, validate_spec

GOOD = """<main id="app"></main>
<style>main { color: var(--text); }</style>
<script>
  (async function () {
    const rows = await life.list("tasks");
    document.getElementById("app").textContent = rows.length + "건";
  })();
</script>"""


def spec() -> dict:
    return validate_spec({
        "name": "할 일 <b>", "icon": "✅", "description": "", "color": "blue",
        "collections": [{"key": "tasks", "label": "할 일", "single": False, "fields": [
            {"key": "title", "label": "할 일", "type": "text", "options": [], "required": True, "unit": ""}]}],
        "links": [],
    })


def test_a_good_screen_passes_as_it_is():
    assert check_screen("  " + GOOD + "\n") == GOOD
    # words that only look like banned calls are fine
    assert check_screen(GOOD + "<script>function confirmDelete(){} const refetch = 1; onConfirm();</script>")


@pytest.mark.parametrize("script", [
    "const api = window.life; api.list('tasks');",  # what a real model wrote
    "const { list, add } = life;",
    "life['list']('tasks');",
])
def test_the_bridge_may_be_reached_under_another_name(script):
    assert check_screen(f"<main></main><script>{script}</script>")


@pytest.mark.parametrize("html, words", [
    ("", "비어"),
    ("<!doctype html><html><body>" + GOOD + "</body></html>", "<body> 안에"),
    ('<script src="https://cdn.example.com/x.js"></script>' + GOOD, "바깥 스크립트"),
    ('<script type="module">import x from "./y.js"</script>' + GOOD, "모듈"),
    ('<img src="//example.com/a.png">' + GOOD, "바깥 주소"),
    ('<style>@import url(x.css);</style>' + GOOD, "바깥 글꼴"),
    ("<style>body{background:url('https://x/y.png')}</style>" + GOOD, "바깥 글꼴"),
    ('<link rel="stylesheet" href="a.css">' + GOOD, "<link>"),
    ("<iframe></iframe>" + GOOD, "<iframe>"),
    ("<script>fetch('/api/profile')</script>" + GOOD, r"fetch\(\)"),
    ("<script>if (confirm('지울까요?')) {}</script>" + GOOD, r"confirm\(\)"),
    ("<script>alert(1)</script>" + GOOD, r"alert\(\)"),
    ("<script>new XMLHttpRequest()</script>" + GOOD, "XMLHttpRequest"),
    ("<script>localStorage.setItem('a', 1)</script>" + GOOD, "localStorage"),
    ("<script>document.cookie</script>" + GOOD, "document.cookie"),
    ("<script>import('x')</script>" + GOOD, r"import\(\)"),
    ("<main>자료를 안 읽는 화면</main>", "life\\.\\*"),
    ("<main>my life story</main><script>const lifeTime = 1; wife.list();</script>", "life\\.\\*"),
    ("<p>" + "가" * MAX_SCREEN_CHARS + "</p>" + GOOD, "너무 길어요"),
])
def test_screens_that_would_not_work_in_the_frame_are_turned_away(html, words):
    with pytest.raises(SpecError, match=words):
        check_screen(html)


def test_the_frame_document_has_the_base_style_the_bridge_and_the_screen():
    doc = compose(spec(), GOOD, today="2026-12-08", preview=True)
    assert doc.startswith("<!doctype html>") and "<title>할 일 &lt;b></title>" in doc
    assert "--accent: color-mix(in srgb, #9dbaff var(--dk), #2f62d0);" in doc  # blue, dark and light
    assert doc.index("--fab-bg: linear-gradient") < doc.rindex("--fab-bg: linear-gradient(160deg, "
                                                              "color-mix(in srgb, var(--accent)")  # FAB in the app's colour
    assert ".lu-sheet" in doc and "window.LifeUI = LifeUI" in doc  # life's components, inlined
    assert doc.index("window.LifeUI = LifeUI") < doc.index("window.life = Object.freeze")  # life.ui
    assert '<html lang="ko">' in doc  # no theme chosen: the phone decides
    boot = re.search(r"window\.__LIFE_BOOT__=(.*?);\n", doc).group(1)
    assert "<" not in boot  # the spec's own '<b>' cannot close the script
    data = json.loads(boot)
    assert data["today"] == "2026-12-08" and data["preview"] is True
    assert data["app"]["collections"][0]["key"] == "tasks"
    assert doc.index("window.life = Object.freeze") < doc.index(GOOD)  # the bridge runs first
    assert doc.rstrip().endswith("</body></html>")


def test_the_frame_follows_the_theme_chosen_in_settings():
    assert '<html lang="ko" data-theme="dark">' in compose(spec(), GOOD, today="2026-12-08", theme="dark")
    assert '<html lang="ko" data-theme="light">' in compose(spec(), GOOD, today="2026-12-08", theme="light")
    for theme in ("system", None, 'x" onload="y'):
        assert '<html lang="ko">' in compose(spec(), GOOD, today="2026-12-08", theme=theme)


def test_the_kit_in_the_frame_is_the_one_life_loads():
    doc = compose(spec(), GOOD, today="2026-12-08")
    static = Path(__file__).parents[3] / "src/life/tools/ui/static"
    assert (static / "life-ui.css").read_text(encoding="utf-8") in doc
    assert (static / "life-ui.js").read_text(encoding="utf-8") in doc
    assert "ui: window.LifeUI" in doc  # the bridge hands it to the screen as life.ui


def test_the_bridge_holds_its_calls_until_the_page_says_hello():
    """The page's script is deferred and may start after the frame's: a call sent before it
    listens would be lost and the screen would wait forever (seen on a phone)."""
    doc = compose(spec(), GOOD, today="2026-12-08", preview=True)
    bridge = doc[doc.index("var host = window.parent"):doc.index("window.life = Object.freeze")]
    assert 'op: "hello"' in bridge and "setInterval(hello, 100)" in bridge
    assert "held.push(message)" in bridge and "clearInterval(helloTimer)" in bridge
    # calls, errors and toasts all wait; only hello goes out before the answer
    assert bridge.count("host.postMessage(") == 3  # send() when ready, hello(), and the flush
    page = (Path(__file__).parents[3] / "src/life/tools/appkit/static/appframe.js").read_text(encoding="utf-8")
    assert 'if (m.op === "hello")' in page and 'postMessage({ life: 1, op: "hello" }, "*")' in page


def test_the_frame_policy_allows_no_network_and_no_same_origin():
    assert "connect-src 'none'" in FRAME_CSP and "default-src 'none'" in FRAME_CSP
    assert "form-action 'none'" in FRAME_CSP and "frame-src 'none'" in FRAME_CSP
    assert "sandbox allow-scripts allow-forms" in FRAME_CSP
    assert "allow-same-origin" not in FRAME_CSP and FRAME_SANDBOX == "allow-scripts allow-forms"


@pytest.mark.parametrize("css", [
    ".wed :is(.btn,.chip){min-height:44px}", ".card.hero{padding:4px;display:grid}",
    ".cal-app button{min-height:44px}", ".wish-foot .btn{margin-left:auto}",
])
def test_a_screens_own_styling_of_components_is_left_as_it_is(css):
    screen = check_screen(f"<style>{css}</style><main id=a></main><script>life.list('main');</script>")
    assert screen.startswith(f"<style>{css}</style>")


def test_the_bridge_offers_the_record_form_and_editor():
    doc = compose(spec(), GOOD, today="2026-12-09")
    assert "form: form," in doc and "edit: edit," in doc

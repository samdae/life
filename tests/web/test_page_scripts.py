"""Every page script, of every domain, keeps to the shell's contract.

The shell (core/web/static/app.js) shows a page without a full load: it swaps the page's <main> and
calls the parts registered for it, and when only the data changed it puts the change into the page
in place. That works only when a script binds nothing at load, registers itself with Life.page for
the page it is loaded on, can be redrawn under (update), takes off what it bound outside the page
(unmount), and never loads or leaves a page on its own. A script that breaks this still works on a
full load, so nothing else would notice. docs/impl/00-ground-rules.md section 7,
docs/impl/12-core-web.md

The chat's scripts have stricter checks of their own (tests/assistant/chat/test_chat_scripts.py).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import life
from life import boot

SRC = Path(life.__file__).parent
# Not page scripts: the shell itself, what it loads on every page, and helpers a page script calls.
# life-react.js is the React pages, built (tests/web/test_react_build.py).
# appframe.js is LifeFrame, which the app pages call (it registers for no page since the chat went React).
LIBRARIES = {"app.js", "motion.js", "sw.js", "life-ui.js", "fields.js", "life-react.js", "appframe.js"}
SCRIPTS = {path.name: path for path in sorted(SRC.rglob("static/*.js")) if path.name not in LIBRARIES}
# What only the shell does: asking the server, loading a page, binding at load, listening on the document.
SHELL_ONLY = ("fetch(", "XMLHttpRequest", "location.reload", "location.assign", "location.replace", "location.href =",
              "DOMContentLoaded", "document.addEventListener", "history.pushState", "history.back(")
PAGE_CALL = re.compile(r'Life\.page\("([a-z_]+)"')
PAGE_LIST = re.compile(r"\[([^\]]+)\]\.forEach\(function \(name\) \{\s*Life\.page\(name,")


def source(name: str) -> str:
    return SCRIPTS[name].read_text(encoding="utf-8")


def pages_of(name: str) -> set[str]:
    """The pages a script registers a part for: Life.page("x", ...) and [..].forEach(... Life.page(name, ...))."""
    text = source(name)
    names = set(PAGE_CALL.findall(text))
    for listed in PAGE_LIST.findall(text):
        names |= set(re.findall(r'"([a-z_]+)"', listed))
    return names


def templates() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in SRC.rglob("templates/*.html")}


def settings_scripts() -> set[str]:
    """The scripts the cards of 설정 bring (registry.add_settings_section(..., script=...))."""
    from life.core import registry

    boot.load()
    return {section.script for section in registry.settings_sections() if section.script}


def test_there_are_page_scripts_and_no_name_is_used_twice():
    every = [path.name for path in SRC.rglob("static/*.js")]
    assert len(every) == len(set(every))  # static files are found by name alone
    assert LIBRARIES <= set(every)  # the page scripts go one by one as their pages turn React


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_page_script_registers_itself_and_leaves_the_page_to_the_shell(name):
    text = source(name)
    assert pages_of(name), f"{name} registers for no page (Life.page)"
    # every part can be redrawn under: a page is patched in place only when all its parts have update,
    # and one part without it has the whole page drawn anew at every change (typed text and open panels go)
    parts = len(re.findall(r"(?<![a-z])mount: ", text))
    assert parts >= 1 and len(re.findall(r"\bupdate: ", text)) >= parts, f"{name}: a part without update"
    for words in SHELL_ONLY:
        assert words not in text, (name, words)
    # what is bound outside the page's root is taken off again
    for target in ("window", "document"):
        bound = len(re.findall(rf"\b{target}\.addEventListener\(", text))
        assert bound == len(re.findall(rf"\b{target}\.removeEventListener\(", text)), (name, target)


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_page_script_is_loaded_by_the_pages_it_registers_for(name):
    pages, drawn, on_settings = pages_of(name), templates(), settings_scripts()
    for page in sorted(pages):
        assert f"{page}.html" in drawn, f"{name} registers for {page!r}, which is no page"
        loaded = f"static_url('{name}')" in drawn[f"{page}.html"]
        assert loaded or (page == "settings" and name in on_settings), f"{page}.html does not load {name}"


def test_every_script_a_page_loads_is_there():
    known = set(SCRIPTS) | LIBRARIES
    for name, text in templates().items():
        for script in re.findall(r"static_url\('([^']+\.js)'\)", text):
            assert script in known, f"{name} loads {script}, which is no script"
    assert settings_scripts() <= set(SCRIPTS)


def test_the_shell_alone_reloads_a_page():
    for path in SRC.rglob("static/*.js"):
        if path.name != "app.js":
            assert "location.reload" not in path.read_text(encoding="utf-8"), path.name
    for path in SRC.rglob("templates/*.html"):
        text = path.read_text(encoding="utf-8")
        assert "location.reload" not in text and "DOMContentLoaded" not in text, path.name

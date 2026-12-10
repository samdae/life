"""Every page of every domain keeps to the shell's contract, now that the pages are React.

The shell (core/web/static/app.js) shows a page without a full load: it swaps the page's <main>, and
when only the data changed it hands the new data to the page in place. A page is one React component
registered with `definePage(name, ...)` (core/web/ui/page.tsx) in a `ui/<x>.page.tsx` of its domain,
built into the one file /static/life-react.js; the server draws it with `server.page(request, name,
data)`. A page asks the server only through `api`/`act` (core/web/ui/life.ts, the shell's one
wrapper), moves only through `go`/`refresh`, and takes off what it put outside its own tree (a
listener on window or document, a timer) when it goes. Something that breaks this still works on a
full load, so nothing else would notice. docs/impl/00-ground-rules.md section 7,
docs/impl/12-core-web.md
"""

from __future__ import annotations

import re
from pathlib import Path

import life

SRC = Path(life.__file__).parent
# The only scripts left as files: the shell, what it loads on every page, the service worker, the kit
# (also put inside app frames) and the React build. Page scripts are gone (chapter 12 lists them).
SCRIPTS = {"app.js", "motion.js", "sw.js", "life-ui.js", "life-react.js"}
# What only the shell does: asking the server, loading a page, binding at load, the history.
SHELL_ONLY = ("fetch(", "XMLHttpRequest", "location.reload", "location.assign", "location.replace", "location.href =",
              "DOMContentLoaded", "history.pushState", "history.back(", "innerHTML",
              "dangerouslySetInnerHTML", "eval(", "new Function(")
DEFINE = re.compile(r'definePage\("([a-z_]+)", ')
DRAWN = re.compile(r'page\(request, "([a-z_]+)"')


def sources() -> dict[str, str]:
    """Every React source of the domains (not the shell's own core/web/ui), by its path under life/."""
    return {path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(SRC.rglob("*.ts*")) if path.suffix in (".ts", ".tsx")
            and "node_modules" not in path.parts and not path.relative_to(SRC).as_posix().startswith("core/web/ui/")}


def pages() -> dict[str, str]:
    """{page name: file} of every definePage."""
    out: dict[str, str] = {}
    for path in sorted(SRC.rglob("*.page.tsx")):
        names = DEFINE.findall(path.read_text(encoding="utf-8"))
        assert len(names) == 1, f"{path.name} registers {names}: one page per file"
        assert names[0] not in out, f"{names[0]!r} is registered by {out.get(names[0])} and {path.name}"
        out[names[0]] = path.name
    return out


def test_the_scripts_are_the_shells_and_the_build():
    every = [path.name for path in SRC.rglob("static/*.js")]
    assert len(every) == len(set(every))  # static files are found by name alone
    assert set(every) == SCRIPTS, "a page is a ui/<x>.page.tsx now, not a script in static/"


def test_every_page_the_server_draws_is_registered_and_the_other_way_round():
    drawn = set()
    for path in SRC.rglob("*.py"):
        drawn |= set(DRAWN.findall(path.read_text(encoding="utf-8")))
    registered = set(pages())
    assert len(registered) >= 20
    assert drawn == registered, (sorted(drawn - registered), sorted(registered - drawn))


def test_a_page_leaves_the_shell_to_the_shell():
    found = sources()
    assert any(name.endswith(".page.tsx") for name in found)
    for name, text in found.items():
        for words in SHELL_ONLY:
            assert words not in text, (name, words)
        # what is bound outside the page's tree is taken off again
        for target in ("window", "document"):
            bound = len(re.findall(rf"\b{target}\.addEventListener\(", text))
            assert bound == len(re.findall(rf"\b{target}\.removeEventListener\(", text)), (name, target)
        assert text.count("setInterval(") == text.count("clearInterval("), (name, "setInterval")
        assert "window.Life" not in text and "window.LifeUI" not in text, (name, "through core/web/ui/life.ts")


def test_the_templates_left_run_no_script_of_their_own():
    names = {path.name for path in SRC.rglob("templates/*.html")}
    # the frame (base, react), and the pages drawn before or outside a member's session
    assert names == {"base.html", "react.html", "error.html", "login.html", "setup.html", "join.html"}, names
    for path in SRC.rglob("templates/*.html"):
        text = path.read_text(encoding="utf-8")
        assert "location.reload" not in text and "DOMContentLoaded" not in text, path.name
        for tag in re.findall(r"<script\b[^>]*>", text):
            assert "src=" in tag or 'type="application/json"' in tag, (path.name, tag)

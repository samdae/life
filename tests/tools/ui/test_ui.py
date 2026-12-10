"""The UI kit (life.tools.ui): its public names, the app colours, and the gallery page with its script.
docs/impl/20-tools-ui.md"""

import re
from pathlib import Path

import life.tools.ui as ui_kit
from life.tools.appkit import spec as app_spec

STATIC = Path(ui_kit.__file__).parent / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_the_kit_keeps_the_names_screens_use():
    """The screens kept in the database (apps.screen_html) call these: a name once given stays."""
    offered = set(re.findall(r"^  LifeUI\.(\w+) = ", read("life-ui.js"), re.M))
    assert offered >= {"today", "formatDate", "formatMonth", "formatTime", "daysUntil", "dday", "sheet", "confirm",
                       "alert", "toast", "pickDate", "pickMonth", "pickTime", "pickOption", "enhance", "barChart",
                       "ring", "monthView", "icon"}
    css = read("life-ui.css")
    for part in (".card {", ".btn {", ".btn-primary {", ".badge {", ".chip {", ".notice, .banner {", ".field {",
                 ".list-row a", ".drow > a", ".dchip {", ".set-row {", ".subtab {", ".stat {", ".widget {",
                 ".ring {", ".lu-bars {", ".lu-sheet {", ".lu-dialog {", ".lu-toast {", ".fab {", ".tinted {"):
        assert part in css, part
    assert "[hidden] { display: none !important; }" in css


def test_an_app_colour_is_the_same_in_life_and_in_its_frame():
    css = read("life-ui.css")
    assert re.findall(r"^\.accent-([a-z]+) \{", css, re.M) == list(app_spec.COLORS)
    for name, (light, dark) in app_spec.COLORS.items():
        assert f".accent-{name} {{ --app-l: {light}; --app-d: {dark}; }}" in css, name


def test_the_gallery_is_a_page_named_ui_with_every_colour(client):
    page = client.get("/settings/ui").text
    assert '<main id="main" data-page="ui"' in page and "/static/gallery.js" in page
    assert page.index("/static/life-ui.js") < page.index("/static/gallery.js")
    for name in app_spec.COLORS:
        assert f'class="accent-{name} tinted"' in page, name
    assert page.count('name="preview_theme"') == 3 and "data-gallery-theme" in page


def test_the_gallery_is_for_members(anon_client):
    assert anon_client.get("/settings/ui", follow_redirects=False).status_code == 303


def test_every_sample_the_script_moves_is_on_the_page(client):
    page = client.get("/settings/ui").text
    script = read("gallery.js")
    names = set(re.findall(r'\b(?:demo|on)\("([a-z-]+)"', script))
    assert {"busy", "chips", "subtabs", "bars", "range-out", "month", "month-out", "pick-out", "sheet", "confirm",
            "confirm-danger", "alert", "toast", "toast-action", "pick-date", "pick-month", "pick-time",
            "pick-option"} == names
    for name in names:
        assert f'data-demo="{name}"' in page, name
    assert 'id="ui-range"' in page and 'data-demo-ring="62"' in page


def test_the_gallery_script_follows_the_page_rules():
    script = read("gallery.js")
    assert script.count('Life.page("ui", {') == 1 and "mount: function (root)" in script and "unmount: function ()" in script
    for banned in ("location.", "fetch(", "document.querySelector", "document.getElementById", "setInterval(",
                   "window.addEventListener", "document.addEventListener"):
        assert banned not in script, banned

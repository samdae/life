"""The UI kit (life.tools.ui): its public names, the app colours, and the gallery page (ui/gallery.page.tsx).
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
                       "alert", "toast", "closeLayers", "pickDate", "pickMonth", "pickTime", "pickOption", "enhance",
                       "barChart", "ring", "monthView", "icon"}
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
    assert '<main id="main" data-page="ui"' in page and "/static/gallery.js" not in page  # ui/gallery.page.tsx
    assert page.index("/static/life-ui.js") < page.index("/static/life-react.js")
    for name in app_spec.COLORS:
        assert f'class="accent-{name} tinted"' in page, name
    assert page.count('name="preview_theme"') == 3 and "data-gallery-theme" in page


def test_the_gallery_is_for_members(anon_client):
    assert anon_client.get("/settings/ui", follow_redirects=False).status_code == 303


def test_every_demo_is_on_the_page(client):
    page = client.get("/settings/ui").text
    for name in ("busy", "chips", "subtabs", "bars", "range-out", "month", "month-out", "pick-out", "sheet", "confirm",
                 "confirm-danger", "alert", "close-layers", "toast", "toast-action", "pick-date", "pick-month",
                 "pick-time", "pick-option", "ring-widget"):
        assert f'data-demo="{name}"' in page, name
    assert 'id="ui-range"' in page and 'class="ring' in page and 'class="lu-bars"' in page  # drawn by the kit
    assert 'class="lu-month lu-monthview"' in page


def test_the_demos_move_and_the_theme_preview_goes_with_the_page(client):
    def work(page):
        page.locator('[data-demo="chips"] .chip', has_text="예식").click()
        assert page.locator('[data-demo="chips"] .chip[aria-pressed="true"]').inner_text() == "예식"
        page.locator('[data-demo="subtabs"] .subtab', has_text="하객").click()
        assert page.locator('[data-demo="subtabs"] .is-active').inner_text() == "하객"
        page.locator('input[name="preview_theme"][value="dark"]').check(force=True)
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
        page.locator('[data-demo="sheet"]').click()
        sheet = page.locator(".lu-sheet", has_text="할 일 넣기")
        sheet.locator(".lu-sheet-foot .btn-primary").click()  # nothing typed: said in the sheet
        sheet.locator(".error", has_text="할 일을 적어 주세요.").wait_for()
        page.fill("#sheet-title", "청첩장 주문")
        sheet.locator(".lu-sheet-foot .btn-primary").click()
        page.locator(".lu-toast", has_text="‘청첩장 주문’ 넣었어요").wait_for()
        page.locator('[data-demo="confirm"]').click()
        page.locator(".lu-dialog-actions button:last-child").click()
        page.locator('[data-demo="pick-out"]', has_text="확인 창: 확인").wait_for()
        page.evaluate("Life.go('/settings')")
        page.wait_for_url("**/settings")
        assert page.evaluate("document.documentElement.getAttribute('data-theme')") is None  # the preview went

    client.use("/settings/ui", work)


def test_the_kit_closes_every_layer_for_the_shell():
    """LifeUI.closeLayers(): what the shell calls before it swaps to another page. It goes through each
    layer's own closing (closeLayer's Promise), so the history step a layer added is popped before it
    resolves, and it waits for a layer that is already on its way out."""
    script = read("life-ui.js")
    start = script.index("  LifeUI.closeLayers = function () {")
    body = script[start:script.index("  };", start)]
    assert "Promise.resolve()" in body and "dismiss(top)" in body and "closeLayer(top)" in body
    assert "leaving" in body and "history." not in body and "setTimeout" not in body

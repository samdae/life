"""An app's own screen: the guard for what the model writes, and the frame document around it.

The model writes the inside of <body> (markup, <style>, <script>). It runs in a frame that the
browser keeps apart from life (sandbox without same-origin, and a CSP with no network at all), so
a broken screen cannot break life and the screen cannot keep data anywhere but in life: its only
way to records is window.life (frame_bridge.js), answered by the page around the frame.

check_screen is not the wall (the sandbox and the CSP are). It turns away screens that would not
work in that frame (outside files, storage, alert) with a message the model can fix.

docs/impl/22-tools-appkit.md "An app's own screen"."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from starlette.responses import Response

from life.core import config
from life.tools.appkit.spec import SpecError, color_pair

MAX_SCREEN_CHARS = 150_000
_DIR = Path(__file__).resolve().parent
_BRIDGE_JS = (_DIR / "frame_bridge.js").read_text(encoding="utf-8")
_BASE_CSS = (_DIR / "frame_base.css").read_text(encoding="utf-8")
# life's component kit, the same files life's own pages load; inlined, as the frame's CSP allows
# nothing else. The bridge hands life-ui.js to the screen as life.ui.
_KIT_DIR = _DIR.parent / "ui" / "static"
_KIT_CSS = (_KIT_DIR / "life-ui.css").read_text(encoding="utf-8")
_KIT_JS = (_KIT_DIR / "life-ui.js").read_text(encoding="utf-8")
THEMES = ("light", "dark")  # forced by 설정 → 화면 테마; anything else follows the phone

# The frame's own CSP. `sandbox` holds even when the frame URL is opened on its own.
FRAME_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
             "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'; "
             "frame-src 'none'; worker-src 'none'; manifest-src 'none'; frame-ancestors 'self'; "
             "sandbox allow-scripts allow-forms")
FRAME_SANDBOX = "allow-scripts allow-forms"  # the iframe attribute; the same as the CSP above

_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<\s*(!doctype|html|head|body)\b", re.I),
     "문서 전체가 아니라 <body> 안에 들어갈 내용만 써야 해요."),
    (re.compile(r"<\s*(iframe|frame|object|embed|base|meta|link|portal)\b", re.I),
     "<{0}> 태그는 쓸 수 없어요."),
    (re.compile(r"<\s*script\b[^>]*\b(src\s*=|type\s*=\s*[\"']?module)", re.I),
     "바깥 스크립트나 모듈 스크립트는 쓸 수 없어요. 스크립트는 이 안에 직접 써야 해요."),
    (re.compile(r"\b(?:src|href|action|poster|srcset)\s*=\s*[\"']?\s*(?:https?:)?//", re.I),
     "바깥 주소(인터넷 파일, 링크)는 불러올 수 없어요."),
    (re.compile(r"url\(\s*[\"']?\s*(?:https?:)?//|@import", re.I),
     "바깥 글꼴이나 스타일은 불러올 수 없어요."),
    (re.compile(r"(?<![\w.$])(fetch|alert|confirm|prompt|importScripts|eval)\s*\(", re.I),
     "{0}()는 쓸 수 없어요. 자료는 life.* 로만 다루고, 확인은 화면 안에서 해야 해요."),
    (re.compile(r"\bnew\s+(XMLHttpRequest|WebSocket|EventSource|Worker|SharedWorker|RTCPeerConnection|Function)\b"),
     "{0}는 쓸 수 없어요. 자료는 life.* 로만 다뤄야 해요."),
    (re.compile(r"\b(localStorage|sessionStorage|indexedDB|document\.cookie|sendBeacon|window\.open|serviceWorker)\b"),
     "{0}는 쓸 수 없어요. 저장은 life.* 로만 해야 해요."),
    (re.compile(r"(?<![\w.$])import\s*\("), "import()는 쓸 수 없어요."),
]

# life.list(...), life["list"], window.life, `const {list} = life;`: any use of the bridge object.
_USES_LIFE = re.compile(r"(?<![\w$.])life\s*[.\[;,)}]|\bwindow\.life\b")


def check_screen(html: object) -> str:
    """The screen as stored, or SpecError saying what to fix (also shown to the model)."""
    if not isinstance(html, str) or not html.strip():
        raise SpecError("화면 내용이 비어 있어요.")
    html = html.strip()
    if len(html) > MAX_SCREEN_CHARS:
        raise SpecError(f"화면이 너무 길어요({len(html):,}자). {MAX_SCREEN_CHARS:,}자 안으로 줄여야 해요.")
    for pattern, message in _RULES:
        m = pattern.search(html)
        if m:
            name = m.group(1) if m.groups() else ""
            raise SpecError(message.format(name))
    if not _USES_LIFE.search(html):
        raise SpecError("화면이 life.list 같은 life.* 함수로 자료를 읽고 쓰지 않아요.")
    return html


def _script_json(value: object) -> str:
    """JSON that is safe inside a <script> element."""
    text = json.dumps(value, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _shown(spec: dict) -> dict:
    """What a screen gets of its spec (window.life.app)."""
    return {"name": spec["name"], "icon": spec.get("icon") or "", "color": spec.get("color"),
            "description": spec.get("description") or "", "collections": spec["collections"]}


def version(spec: dict, screen: str) -> str:
    """A short name for what the frame shows: another one when the screen changed, or the part of the
    spec the screen gets. The app page puts it on the iframe (data-version), so a page that is refreshed
    in place keeps the frame as it is and loads it again only then (ui/frames.tsx AppFrame)."""
    text = _script_json(_shown(spec)) + "\n" + screen
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def compose(spec: dict, screen: str, *, today: str, preview: bool = False, theme: str | None = None) -> str:
    """The whole frame document: life's component kit with the app's colour, the bridge, then the
    app's screen. theme "light" or "dark" fixes the look; otherwise it follows the phone."""
    light, dark = color_pair(spec)
    css = _BASE_CSS.replace("__ACCENT_LIGHT__", light).replace("__ACCENT_DARK__", dark)
    boot = {"app": _shown(spec), "today": today, "preview": preview}
    title = spec["name"].replace("&", "&amp;").replace("<", "&lt;")
    theme_attr = f" data-theme=\"{theme}\"" if theme in THEMES else ""
    return (f"<!doctype html>\n<html lang=\"ko\"{theme_attr}><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">"
            f"<title>{title}</title><style>{_KIT_CSS}\n{css}</style>"
            f"<script>{_KIT_JS}</script>"
            f"<script>window.__LIFE_BOOT__={_script_json(boot)};\n{_BRIDGE_JS}</script>"
            f"</head><body>\n{screen}\n</body></html>")


def frame_response(spec: dict, screen: str, *, preview: bool, theme: str | None = None) -> Response:
    """The frame document as an answer, with the frame's own headers."""
    html = compose(spec, screen, today=config.today_local().isoformat(), preview=preview, theme=theme)
    # no-transform: Cloudflare otherwise adds its bot-detection script to HTML pages. In the
    # sandboxed frame that script fails (it reads a hidden iframe's document, which the sandbox
    # makes cross-origin) and the frame reports its error as the screen's own.
    return Response(html, media_type="text/html; charset=utf-8", headers={
        "Content-Security-Policy": FRAME_CSP, "Cache-Control": "no-store, no-transform",
        "X-DNS-Prefetch-Control": "off"})

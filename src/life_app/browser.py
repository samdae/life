"""A headless browser (Playwright's Chromium) for the assistant and for app server code.
See docs/impl/21-tools-toolkit.md section 3.9.

One `Browser` is one tab. What a model sees of a page is `snapshot()`: the address, the title, the
visible text and the elements it may act on, each with a number (`ref`). Acting is by that number:
`click(ref)`, `fill(ref, text)`, `select(ref, choice)`. Only http and https pages on the internet are
opened: never this PC, the home network, files or the browser's own pages. A password field is never
filled. The browser keeps nothing after `close()` (a fresh profile each time).
"""

from __future__ import annotations

import importlib.util
import ipaddress
import json
import logging
import re
import socket
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("life.browser")

NAV_TIMEOUT_MS = 30000
ACT_TIMEOUT_MS = 10000
TEXT_CHARS = 6000
MAX_ITEMS = 150
VIEWPORT = {"width": 1280, "height": 900}


class BrowserError(Exception):
    """Something the browser could not do, in words the member can read."""


NOT_INSTALLED = "브라우저 도구(Playwright)가 설치되어 있지 않아요."
BLOCKED = "이 주소는 열 수 없어요. 인터넷의 http/https 페이지만 열어요(이 PC와 집 안 네트워크는 안 돼요)."
NO_PASSWORD = "비밀번호 칸은 채우지 않아요. 로그인은 직접 해 주세요."
NO_SECRET = "비밀번호·카드·계좌·주민번호·인증번호 칸은 채우지 않아요. 그건 직접 해 주세요."
# A field whose name says it wants a secret or a payment detail is never filled.
SECRET_FIELD = re.compile(r"비밀\s*번호|password|passwd|카드\s*번호|card\s*(number|no)|cvc|cvv|유효\s*기간|계좌|"
                          r"주민(등록)?\s*번호|인증\s*번호|otp|보안\s*코드|공동인증|공인인증", re.I)


def installed() -> bool:
    """Whether Playwright is there (its Chromium is checked only when a browser starts)."""
    return importlib.util.find_spec("playwright") is not None

# Marks the elements a model may act on with data-life-ref and returns them, in page order.
_SNAPSHOT_JS = r"""
(maxItems) => {
  const sel = 'a[href], button, input, select, textarea, summary, [role=button], [role=link], [role=tab], ' +
              '[role=checkbox], [role=radio], [role=menuitem], [role=option], [contenteditable=true], [onclick]';
  document.querySelectorAll('[data-life-ref]').forEach(e => e.removeAttribute('data-life-ref'));
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= maxItems) break;
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (el.type === 'hidden') continue;
    n += 1;
    el.setAttribute('data-life-ref', String(n));
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const label = el.labels && el.labels[0] ? el.labels[0].innerText : '';
    let name = el.getAttribute('aria-label') || label || el.innerText || el.getAttribute('placeholder') ||
               el.getAttribute('title') || el.getAttribute('alt') || el.getAttribute('name') || '';
    if (!name && tag === 'input' && (type === 'submit' || type === 'button')) name = el.value || '';
    const item = {ref: n, tag, type, role: el.getAttribute('role') || '',
                  name: name.replace(/\s+/g, ' ').trim().slice(0, 80),
                  field: [el.getAttribute('name'), el.getAttribute('id'), el.getAttribute('autocomplete'),
                          el.getAttribute('placeholder'), label].filter(Boolean).join(' ').slice(0, 120),
                  inView: r.top < innerHeight && r.bottom > 0};
    if (tag === 'a') item.href = (el.getAttribute('href') || '').slice(0, 120);
    if ((tag === 'input' || tag === 'textarea') && type !== 'password') item.value = (el.value || '').slice(0, 60);
    if (tag === 'select') item.options = Array.from(el.options).slice(0, 20).map(o => o.text.trim().slice(0, 40));
    if (type === 'checkbox' || type === 'radio') item.checked = !!el.checked;
    out.push(item);
  }
  return out;
}
"""


def addresses_of(host: str) -> set[str]:
    """The addresses a name resolves to (tests replace this)."""
    return {info[4][0] for info in socket.getaddrinfo(host, None)}


def safe_url(url: str) -> str:
    """The address as given when it is an http(s) page on the internet; BrowserError otherwise."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BrowserError(BLOCKED)
    host = parts.hostname.strip("[]").lower()
    if host in ("localhost",) or host.endswith((".local", ".localhost", ".internal", ".lan", ".home")):
        raise BrowserError(BLOCKED)
    try:
        addresses = {str(ipaddress.ip_address(host))}
    except ValueError:
        try:
            addresses = addresses_of(host)
        except OSError:
            return url  # an unknown name: the browser will say it cannot open it
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise BrowserError(BLOCKED)
    return url


def items_text(items: list[dict]) -> str:
    """The elements of a snapshot, one line each, as the model reads them."""
    lines = []
    for it in items:
        kind = it["tag"] + (f":{it['type']}" if it.get("type") else "")
        extra = []
        if it.get("href"):
            extra.append(f"→ {it['href']}")
        if "value" in it and it["value"]:
            extra.append(f"값='{it['value']}'")
        if it.get("options"):
            extra.append("선택지: " + " / ".join(it["options"]))
        if "checked" in it:
            extra.append("체크됨" if it["checked"] else "체크 안 됨")
        if not it.get("inView"):
            extra.append("(화면 밖)")
        lines.append(f"[{it['ref']}] {kind} \"{it['name']}\" {' '.join(extra)}".rstrip())
    return "\n".join(lines) or "(누를 수 있는 것이 없음)"


class Browser:
    """One tab of a headless Chromium. Use as a context manager, or call close()."""

    def __init__(self, *, headless: bool = True):
        self.headless = headless
        self._pw = self._browser = self._context = self.page = None
        self._cdp = None
        self._items: dict[int, dict] = {}

    def __enter__(self) -> "Browser":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> None:
        if self.page is not None:
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserError(NOT_INSTALLED) from exc
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=self.headless)
            self._context = self._browser.new_context(locale="ko-KR", timezone_id="Asia/Seoul", viewport=VIEWPORT,
                                                      accept_downloads=False)
            self._context.set_default_timeout(ACT_TIMEOUT_MS)
            self._context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
            self._context.route("**/*", self._guard)
            self.page = self._context.new_page()
        except Exception as exc:  # noqa: BLE001
            self.close()
            raise BrowserError(f"브라우저를 열지 못했어요: {type(exc).__name__}") from exc

    def _guard(self, route) -> None:
        """Every request the page makes: pages of this PC or the home network are refused."""
        request = route.request
        if request.is_navigation_request():
            try:
                safe_url(request.url)
            except BrowserError:
                route.abort("blockedbyclient")
                return
        route.continue_()

    def close(self) -> None:
        for thing, how in ((self._context, "close"), (self._browser, "close"), (self._pw, "stop")):
            if thing is not None:
                try:
                    getattr(thing, how)()
                except Exception:  # noqa: BLE001
                    pass
        self._pw = self._browser = self._context = self.page = self._cdp = None

    # ---- looking ----

    @property
    def url(self) -> str:
        return self.page.url if self.page else ""

    def _isolated(self, expression: str):
        """Runs `expression` in a world of its own on the page (Chromium's isolated world): it sees the
        same DOM but none of the page's scripts, so a page that changed the built-ins (some return
        nothing through Playwright's evaluate) or that watches its globals cannot get in the way."""
        if self._cdp is None:
            self._cdp = self._context.new_cdp_session(self.page)
        frame = self._cdp.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
        world = self._cdp.send("Page.createIsolatedWorld", {"frameId": frame, "worldName": "life"})
        answer = self._cdp.send("Runtime.evaluate", {"expression": expression, "returnByValue": True,
                                                      "contextId": world["executionContextId"]})
        if answer.get("exceptionDetails"):
            raise RuntimeError(answer["exceptionDetails"].get("text") or "script failed")
        return answer["result"].get("value")

    def _marked_items(self) -> list[dict]:
        script = _SNAPSHOT_JS.strip()
        try:
            items = self._isolated(f"({script})({MAX_ITEMS})")
        except Exception as exc:  # noqa: BLE001 - the page's own world is the fallback
            log.info("browser: isolated snapshot failed (%s); using the page's world", type(exc).__name__)
            items = None
        if not isinstance(items, list):
            raw = self.page.evaluate(f"(m) => JSON.stringify(({script})(m))", MAX_ITEMS)
            items = json.loads(raw) if isinstance(raw, str) else []
        return [it for it in items if isinstance(it, dict) and "ref" in it]

    def _follow_new_tab(self) -> None:
        """A link that opened a new tab: go on in it (the old one is closed)."""
        pages = self._context.pages
        if pages and pages[-1] is not self.page:
            old, self.page, self._cdp = self.page, pages[-1], None
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass

    def snapshot(self) -> dict:
        """{url, title, text, items}: what the model reads of the page now."""
        self.start()
        try:
            items = self._marked_items()
            text = self.page.inner_text("body", timeout=ACT_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"페이지를 읽지 못했어요: {type(exc).__name__}") from exc
        self._items = {int(it["ref"]): it for it in items}
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        return {"url": self.page.url, "title": self.page.title(), "text": text[:TEXT_CHARS], "items": items}

    def text(self, limit: int = TEXT_CHARS) -> str:
        return self.snapshot()["text"][:limit]

    def screenshot(self, path: Path) -> Path:
        self.start()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path))
        return Path(path)

    # ---- acting ----

    def _settle(self) -> None:
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=NAV_TIMEOUT_MS)
            self.page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:  # noqa: BLE001 - a page that never goes quiet is read as it is
            pass

    def open(self, url: str) -> None:
        self.start()
        url = safe_url(url)
        try:
            self.page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"페이지를 열지 못했어요: {type(exc).__name__}") from exc
        self._settle()

    def _el(self, ref: int):
        if int(ref) not in self._items:
            raise BrowserError(f"[{ref}]번은 지금 화면에 없어요.")
        return self.page.locator(f'[data-life-ref="{int(ref)}"]').first

    def item(self, ref: int) -> dict | None:
        return self._items.get(int(ref))

    def click(self, ref: int) -> None:
        try:
            self._el(ref).click()
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"[{ref}]번을 누르지 못했어요: {type(exc).__name__}") from exc
        self.page.wait_for_timeout(300)
        self._follow_new_tab()
        self._settle()

    def fill(self, ref: int, text: str) -> None:
        item = self.item(ref) or {}
        if item.get("type") == "password":
            raise BrowserError(NO_PASSWORD)
        secret = SECRET_FIELD.search(f"{item.get('name', '')} {item.get('field', '')}")
        if secret or " cc-" in f" {item.get('field', '')}".lower():
            raise BrowserError(NO_SECRET)
        try:
            self._el(ref).fill(text)
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"[{ref}]번에 쓰지 못했어요: {type(exc).__name__}") from exc

    def select(self, ref: int, choice: str) -> None:
        try:
            el = self._el(ref)
            try:
                el.select_option(label=choice)
            except Exception:  # noqa: BLE001
                el.select_option(value=choice)
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"[{ref}]번에서 '{choice}'를 고르지 못했어요: {type(exc).__name__}") from exc
        self._settle()

    def press(self, key: str) -> None:
        if key not in ("Enter", "Tab", "Escape", "ArrowDown", "ArrowUp", "PageDown", "PageUp"):
            raise BrowserError(f"'{key}' 키는 누르지 않아요.")
        self.page.keyboard.press(key)
        self.page.wait_for_timeout(300)
        self._follow_new_tab()
        self._settle()

    def scroll(self, down: bool = True) -> None:
        self.page.mouse.wheel(0, 700 if down else -700)
        self.page.wait_for_timeout(400)

    def back(self) -> None:
        try:
            self.page.go_back(wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"뒤로 가지 못했어요: {type(exc).__name__}") from exc
        self._settle()

"""The web server's shell: what every routes.py of every domain builds on.

- Templates and static files are found in every domain folder (`<domain>/templates`, `<domain>/static`)
  by file name, so `render(request, "login.html")` and `/static/life-ui.js` need no folder. A name used
  twice is an error at start-up (check_unique). The pages themselves are React (`page`, below): one
  `ui/<x>.page.tsx` per page, built into /static/life-react.js.
- The gate: the X-Life rule for API writes, the login, the security headers.
- render, error_page, json_error, bad_request: one way to answer for every page and API.

docs/impl/12-core-web.md
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from starlette.exceptions import HTTPException as StarletteHTTPException

from life.core import auth, config
from life.core.actions import ActionError
from life.core.db import kv
from life.core.db.conn import connect_family, connect_member, connect_policy
from life.core.web import fmt

log = logging.getLogger("life.web")

# A Windows registry can map .js to text/plain, which "nosniff" would then block.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("image/png", ".png")

WEB_DIR = Path(__file__).resolve().parent
LIFE_DIR = WEB_DIR.parents[1]  # src/life

CSP = "default-src 'self'; frame-ancestors 'none'"
PUBLIC_PATHS = {"/login", "/healthz", "/sw.js", "/manifest.webmanifest", "/favicon.ico"}
# /internal/: calls from this machine's own containers, each carrying its own token (tools/appkit/api.py).
PUBLIC_PREFIXES = ("/static/", "/join/", "/internal/")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
KV_THEME = "theme"  # 화면 테마: follow the phone, light or dark; one choice for every device and app screen
THEME_CHOICES = ("system", "light", "dark")
SERVER_ERROR = "서버에서 오류가 났어요."
SERVER_ERROR_DETAIL = "잠시 뒤에 다시 시도해 주세요. 계속되면 PC의 logs 폴더에 있는 server.log를 확인하세요."


# --- the folders of every domain ---------------------------------------------------------------------


def domain_dirs(name: str) -> list[Path]:
    """Every `<domain>/<name>` folder under life/ ("templates" or "static"), the shell's own first."""
    own = WEB_DIR / name
    found = sorted(p for p in LIFE_DIR.rglob(name) if p.is_dir() and p != own and "__pycache__" not in p.parts)
    return [own, *found]


TEMPLATE_DIRS: list[Path] = domain_dirs("templates")
STATIC_DIRS: list[Path] = domain_dirs("static")


def check_unique() -> None:
    """A template or static file name may exist in one domain only (they are found by name)."""
    for kind, dirs in (("template", TEMPLATE_DIRS), ("static file", STATIC_DIRS)):
        seen: dict[str, Path] = {}
        for folder in dirs:
            for path in folder.rglob("*"):
                if not path.is_file():
                    continue
                name = path.relative_to(folder).as_posix()
                if name in seen:
                    raise RuntimeError(f"two {kind}s are named {name}: {seen[name]} and {path}")
                seen[name] = path


def static_path(name: str) -> Path | None:
    """The file behind /static/<name>, from whichever domain has it."""
    for folder in STATIC_DIRS:
        path = folder / name
        if path.is_file():
            return path
    return None


_STATIC_VERSIONS: dict[str, tuple[int, str]] = {}


def static_url(name: str) -> str:
    """The /static/ address of a file with a short hash of its content added. A phone, or the
    Cloudflare edge in front of it, then fetches the new file as soon as it changes instead of
    keeping an old copy."""
    path = static_path(name)
    if path is None:
        return f"/static/{name}"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return f"/static/{name}"
    known = _STATIC_VERSIONS.get(name)
    if known is None or known[0] != mtime:
        known = (mtime, hashlib.sha256(path.read_bytes()).hexdigest()[:10])
        _STATIC_VERSIONS[name] = known
    return f"/static/{name}?v={known[1]}"


class DomainStatic(StaticFiles):
    """/static served from every domain's static folder."""

    def __init__(self, directories: list[Path]):
        super().__init__(directory=str(directories[0]))
        self.all_directories = [str(d) for d in directories]


templates = Jinja2Templates(directory=[str(d) for d in TEMPLATE_DIRS])
templates.env.filters.update({
    "kdate": fmt.kdate, "dday": fmt.dday, "dday_class": fmt.dday_class,
    "kdatetime": fmt.kdatetime, "safe_url": fmt.safe_url, "group_int": fmt.group_int,
    "emph": fmt.emph, "ktokens": fmt.ktokens, "kstamp": fmt.kstamp,
})
_stylesheets: list[str] = []


def add_stylesheet(name: str) -> None:
    """A domain's own CSS file (in its static/ folder), loaded on every page after the shared ones.
    Called by its routes.py."""
    if name not in _stylesheets:
        _stylesheets.append(name)


templates.env.globals.update({"static_url": static_url, "stylesheets": lambda: list(_stylesheets)})


def template_globals(**values: Any) -> None:
    """Names a domain's templates use everywhere (labels, small functions). Called by its routes.py."""
    templates.env.globals.update(values)


# --- connections (FastAPI dependencies) ------------------------------------------------------------


def policy_db():
    conn = connect_policy()
    try:
        yield conn
    finally:
        conn.close()


def me_db(request: Request):
    """The logged-in member's connection (their own file with the family's attached)."""
    member = getattr(request.state, "member", None)
    if member is None:  # only the gate's logged-in requests may ask for it
        raise RuntimeError("me_db needs a logged-in member")
    conn = connect_member(member["id"])
    try:
        yield conn
    finally:
        conn.close()


def family_db():
    conn = connect_family()
    try:
        yield conn
    finally:
        conn.close()


def member_of(request: Request) -> dict:
    return request.state.member


# --- answers ---------------------------------------------------------------------------------------


def is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def json_error(status: int, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status_code=status)


def bad_request(message: str = "요청 내용을 확인해 주세요.") -> JSONResponse:
    return json_error(400, message)


def as_dict(payload: Any) -> dict | None:
    return payload if isinstance(payload, dict) else None


def values_of(payload: Any) -> dict | None:
    """The `values` object of a JSON body ({"values": {...}}), or None."""
    data = as_dict(payload)
    return as_dict(data.get("values")) if data else None


def theme_of(request: Request) -> str:
    """The logged-in member's 화면 테마 from 설정; "system" when unset, before login (the login and
    invitation pages follow the phone) or when there is no data home yet."""
    theme = getattr(request.state, "theme", None)
    if theme is None:
        member = getattr(request.state, "member", None)
        try:
            if member is not None:
                me = connect_member(member["id"])
                try:
                    theme = kv.get(me, KV_THEME)
                finally:
                    me.close()
        except Exception:  # noqa: BLE001 - before setup there is nothing to read: the phone decides
            theme = None
        theme = theme or "system"
        request.state.theme = theme
    return theme if theme in THEME_CHOICES else "system"


def render(request: Request, name: str, *, status: int = 200, tab: str | None = None,
           **context: Any) -> Response:
    context["tab"] = tab
    context.setdefault("page_name", name.rsplit("/", 1)[-1].removesuffix(".html"))  # the page's name: definePage(name) of its ui/*.page.tsx
    context.setdefault("theme", theme_of(request))
    context.setdefault("member", getattr(request.state, "member", None))
    return templates.TemplateResponse(request, name, context, status_code=status)


def _plain(value: Any) -> Any:
    """What json cannot write by itself: dates as ISO text, sets and tuples as lists, rows as dicts."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    if isinstance(value, Markup):
        return str(value)
    if hasattr(value, "keys"):
        return {k: value[k] for k in value.keys()}
    raise TypeError(f"not JSON: {type(value).__name__}")


def page_json(data: Any) -> str:
    """The page's data for <script type="application/json">: nothing in it can end the element."""
    text = json.dumps({"today": config.today_local().isoformat(), "tz": config.TZ.key, "data": data},
                      ensure_ascii=False, default=_plain, separators=(",", ":"))
    for char in "<>&\u2028\u2029":
        text = text.replace(char, "\\u%04x" % ord(char))
    return text


def page(request: Request, name: str, data: Any, *, title: str = "life", status: int = 200,
         tab: str | None = None, **frame: Any) -> Response:
    """A React page: the document (react.html in base.html) carries `data` as JSON, and the page
    registered under `name` (definePage in a ui/*.page.tsx) draws it. `frame`: base.html's own
    switches (bare, app_mode)."""
    return render(request, "react.html", status=status, tab=tab, page_name=name, page_title=title,
                  page_data=Markup(page_json(data)), **frame)


def setup_page(request: Request) -> Response:
    return render(request, "setup.html", status=503, bare=True)


def error_page(request: Request, status: int, message: str, *, detail: str | None = None) -> Response:
    return render(request, "error.html", status=status, message=message, detail=detail, tab=None)


# --- gate: headers, X-Life rule and login ----------------------------------------------------------


def _is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


async def _gate(request: Request, call_next):
    path = request.url.path
    if is_api(request) and request.method not in SAFE_METHODS \
            and request.headers.get("x-life") != "1":
        return json_error(403, "허용되지 않은 요청이에요.")
    if _is_public(path):
        return await call_next(request)
    family = connect_family()
    try:
        password_set = auth.has_password(family)
        member = auth.session_member(request, family) if password_set else None
    finally:
        family.close()
    if not password_set:
        if is_api(request):
            return json_error(503, "비밀번호가 아직 정해지지 않았어요. 서버에서 scripts\\life.ps1 set-password "
                                   "(리눅스: life set-password)를 실행하세요.")
        return setup_page(request)
    request.state.member = member
    if member is None:
        if is_api(request):
            return json_error(401, "로그인이 필요해요.")
        target = path + (f"?{request.url.query}" if request.url.query else "")
        location = "/login" if target == "/" else f"/login?next={quote(target, safe='')}"
        return RedirectResponse(location, status_code=303)
    return await call_next(request)


async def security_middleware(request: Request, call_next):
    try:
        response = await _gate(request, call_next)
    except Exception:  # noqa: BLE001 - an unhandled error still gets the headers and a readable page
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if is_api(request):
            response = json_error(500, SERVER_ERROR)
        else:
            response = error_page(request, 500, SERVER_ERROR, detail=SERVER_ERROR_DETAIL)
    if "content-security-policy" not in response.headers:  # an app frame sets its own, stricter one
        response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    # The phone says light or dark on later requests: the manifest needs it for 폰 설정 따르기.
    response.headers["Accept-CH"] = "Sec-CH-Prefers-Color-Scheme"
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def install(app: FastAPI) -> None:
    """The shell's part of the app: the gate, /static and the error pages. Routers come from boot."""
    app.middleware("http")(security_middleware)
    app.mount("/static", DomainStatic(STATIC_DIRS), name="static")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        messages = {404: "찾을 수 없어요.", 405: "허용되지 않는 요청이에요."}
        message = messages.get(exc.status_code, "요청을 처리하지 못했어요.")
        if is_api(request):
            return json_error(exc.status_code, message)
        detail = None if exc.status_code == 404 else "주소를 확인하고 다시 시도해 주세요."
        return error_page(request, exc.status_code, message, detail=detail)

    @app.exception_handler(ActionError)
    async def action_error(request: Request, exc: ActionError):
        """A refusal from an action (life.core.actions), in the shape every API error has."""
        if is_api(request):
            return json_error(exc.status, exc.message)
        return error_page(request, exc.status, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if is_api(request):
            return bad_request()
        return error_page(request, 404, "찾을 수 없어요.")

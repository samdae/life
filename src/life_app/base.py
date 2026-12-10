"""BaseCtx: what an app's code is handed (def job(ctx), def action(ctx, args)), wherever the code runs.

Everything that stays inside the run is here: the log, reading pages, what is new (diff), the rules of
store, collecting notifications and their limit, counting AI calls, the browser. What reaches outside
the run is four things a subclass gives:

    self._records    list(coll), add(coll, values), update(record, values), remove(id),
                     set_single(coll, values), dump(), close()
    self._ask(task, text, schema)     the model's answer, the value of the wrapped schema's "result"
    self._push(note)                  send one push {title, body, url} to the member
    self._account_values(key)         the member's values of one of the spec's accounts, or None

life.tools.toolkit.Ctx gives them in life's own process (the database, the model, web push, the account
files); life_app.remote.Ctx asks life for them over its app API, from an app's container.
docs/impl/21-tools-toolkit.md

Nothing heavy is imported at the top: a run loads only what its code calls."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from life_app import http as _http
from life_app import sources as _sources
from life_app.errors import AccountMissing, ToolkitError

EXTRACT_CHARS = 30_000
DIFF_KEEP = 5000
MAX_AI_CALLS = 20  # ctx.ai and ctx.extract together, in one run
MAX_NOTIFICATIONS = 10  # pushes of one run; the rest are logged and dropped


def clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + "…"


def wrapped_schema(schema: dict | None) -> dict:
    """What the model is asked to fill for ctx.ai: {"result": <schema, or a short text>}."""
    return {"type": "object", "properties": {"result": schema or {"type": "string"}},
            "required": ["result"], "additionalProperties": False}


class BaseCtx:
    """Everything an app's code may use. See the module's docstring and toolkit.md."""

    def __init__(self, *, app: dict, member_id: int, folder: Path, test: bool):
        self.app = {"id": app.get("id"), "name": app["name"], "spec": app["spec"]}
        self.member_id = member_id
        self.test = test
        self.folder = Path(folder)
        for sub in ("files", "state", "logs"):
            (self.folder / sub).mkdir(parents=True, exist_ok=True)
        self.files = self.folder / "files"
        self.logs: list[str] = []
        self.notifications: list[dict] = []
        self.ai_calls = 0
        self.http = _http.Http(self.log)
        self._browser = None
        self._records = None  # the subclass sets it

    # ---- what reaches outside the run (the subclass) ----
    def _ask(self, task: str, text: str, schema: dict | None) -> Any:
        raise NotImplementedError

    def _push(self, note: dict) -> None:
        raise NotImplementedError

    def _account_values(self, key: str) -> dict | None:
        raise NotImplementedError

    # ---- logging ----
    def log(self, *parts: Any) -> None:
        line = " ".join(str(p) for p in parts)
        stamp = datetime.now().strftime("%H:%M:%S")
        self.logs.append(f"{stamp} {line}"[:1000])
        print(f"{stamp} {line}", file=sys.stderr)

    # ---- reading pages ----
    @staticmethod
    def soup(html: str):
        from bs4 import BeautifulSoup

        return BeautifulSoup(html or "", "html.parser")

    def select(self, html: str, css: str) -> list[dict]:
        """Elements matching a CSS selector: [{text, href, attrs}]."""
        out = []
        for el in self.soup(html).select(css):
            out.append({"text": " ".join(el.get_text(" ", strip=True).split()), "href": el.get("href"),
                        "attrs": {k: (" ".join(v) if isinstance(v, list) else v) for k, v in el.attrs.items()}})
        return out

    def text(self, html: str) -> str:
        """A page's readable text (scripts and styles left out)."""
        soup = self.soup(html)
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return "\n".join(line for line in (s.strip() for s in soup.get_text("\n").splitlines()) if line)

    # ---- AI ----
    def ai(self, task: str, data: Any, schema: dict | None = None) -> Any:
        """Ask the cheap model to clean, sum up or sort `data` as `task` says. Returns the value of
        `schema` (a JSON schema; a short text when None)."""
        self.ai_calls += 1
        if self.ai_calls > MAX_AI_CALLS:
            raise ToolkitError(f"AI 호출은 한 번 실행에 {MAX_AI_CALLS}번까지예요.")
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
        self.log(f"AI: {str(task)[:60]}")
        return self._ask(str(task)[:2000], clip(text, EXTRACT_CHARS), schema)

    def extract(self, page: Any, what: str, schema: dict | None = None) -> Any:
        """Read `what` out of a page (html or text) with AI; a list of items when no schema is given."""
        html = getattr(page, "text", page)
        content = self.text(html) if "<" in str(html)[:2000] else str(html)
        schema = schema or {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "value": {"type": "string"}}, "required": ["name", "value"],
            "additionalProperties": False}}
        return self.ai(f"다음 페이지 내용에서 뽑기: {what}", content, schema)

    # ---- what is new ----
    def diff(self, name: str, items: Iterable[Any], key: str | Callable[[Any], Any] | None = None) -> list:
        """The items not seen in earlier runs under `name` (by `key`: a field, a function, or the
        whole item). Seen keys are kept in the app's state folder."""
        safe = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", name)[:60] or "diff"
        path = self.folder / "state" / f"diff-{safe}.json"
        try:
            seen = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        except ValueError:
            seen = []
        known = set(seen)
        fresh: list[str] = []  # the keys this run saw first, each once, in order

        def key_of(item: Any) -> str:
            value = key(item) if callable(key) else (item.get(key) if isinstance(item, dict) and key else item)
            raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
            return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

        new = []
        for item in items:
            k = key_of(item)
            if k not in known:
                new.append(item)
                known.add(k)
                fresh.append(k)
        path.write_text(json.dumps((seen + fresh)[-DIFF_KEEP:]), encoding="utf-8")
        return new

    # ---- the app's own records ----
    def records(self, coll: str) -> list[dict]:
        """The collection's records, newest first: [{id, values, created_at, updated_at}]."""
        return self._records.list(coll)

    def store(self, coll: str, values: dict, key: Iterable[str] | None = None) -> dict:
        """Add a record; with `key` (field keys), change the record with the same values there
        instead when there is one. The result has "new": True or False."""
        if key:
            fields = list(key)
            for r in self._records.list(coll):
                if all(r["values"].get(f) == values.get(f) for f in fields):
                    return {**self._records.update(r, values), "new": False}
        return {**self._records.add(coll, values), "new": True}

    def update(self, record: dict, values: dict) -> dict:
        return self._records.update(record, values)

    def remove(self, record: dict | int) -> None:
        self._records.remove(record["id"] if isinstance(record, dict) else int(record))

    def get(self, coll: str) -> dict:
        rows = self._records.list(coll)
        return rows[0]["values"] if rows else {}

    def set(self, coll: str, values: dict) -> dict:
        return self._records.set_single(coll, values)

    # ---- telling the member ----
    def notify(self, title: str, body: str = "", url: str | None = None) -> None:
        """A push under the app's name to the member the code runs for (collected in a test run)."""
        note = {"title": str(title)[:80], "body": str(body)[:300], "url": url}
        self.notifications.append(note)
        if self.test or len(self.notifications) > MAX_NOTIFICATIONS:
            why = "(시험)" if self.test else f"({MAX_NOTIFICATIONS}개 넘어 건너뜀)"
            self.log(f"알림{why}: {note['title']}")
            return
        self._push(note)
        self.log(f"알림: {note['title']}")

    # ---- accounts ----
    def account(self, key: str) -> dict:
        """The member's values of one of the spec's accounts ({field: value}). Never log or pass them
        to ai()."""
        if self.test or self.app.get("id") is None:
            raise AccountMissing(f"시험 실행에는 '{key}' 계정을 쓰지 않아요.")
        values = self._account_values(key)
        if not values:
            raise AccountMissing(f"'{key}' 계정이 아직 없어요. 앱 정보 → 계정에서 넣어 주세요.")
        return values

    # ---- ready-made sources ----
    class _Sources:
        @staticmethod
        def google_news(query: str, days: int = 7, lang: str = "ko", limit: int = 20) -> list[dict]:
            return _sources.google_news(query, days=days, lang=lang, limit=limit)

    sources = _Sources()

    @property
    def browser(self):
        """One headless browser tab for this run (life_app/browser.py), opened at the first use and
        closed with the run. Internet pages only; password, card and ID fields are never filled."""
        if self._browser is None:
            from life_app import browser as _browser

            if not _browser.installed():
                raise ToolkitError("브라우저 도구(Playwright)가 이 PC에 없어요. ctx.http로 해 보세요.")
            self._browser = _browser.Browser()
        return self._browser

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
            self._browser = None
        if self._records is not None:
            self._records.close()

    def dump_records(self) -> dict | None:
        return self._records.dump() if self._records is not None else None

"""life.tools.toolkit: what an app's server code works with. See docs/APP_CONTAINER.md 4 and toolkit.md.

An app's code (`<life home>/apps/<id>/app.py`, written by the build agent) gets a `Ctx`:

    def check(ctx):                 # a job (spec "jobs")
        r = ctx.http.get("https://example.com/list")
        rows = ctx.select(r.text, "li.item")
        for row in ctx.diff("items", rows, key="text"):
            ctx.store("found", {"title": row["text"]}, key=("title",))
            ctx.notify("새 항목이 있어요", row["text"])

    def check_now(ctx, args):       # an action (spec "actions"), called by the screen: life.call()
        check(ctx)
        return {"found": len(ctx.records("found"))}

The code runs in its own process (life.tools.toolkit.run), started for each call with a time limit, in
the app's folder. Records go through the spec like every other write (life.tools.appkit.store). In a test
run (while the app is built) records live in memory, starting from the seed, and notifications
are collected, not sent.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from life.tools.toolkit import sources as _sources

HTTP_TIMEOUT = 20
HOST_GAP_SECONDS = 1.0  # at least this long between two requests to one host
RETRIES = 2
EXTRACT_CHARS = 30_000
DIFF_KEEP = 5000
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) life-app/1.0"


class ToolkitError(Exception):
    """A tool could not do what the code asked; the message is shown to the member."""


class AccountMissing(ToolkitError):
    pass


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + "…"


# --- requests --------------------------------------------------------------------------------------


class Http:
    """requests with a session (cookies stay), polite gaps per host, a few retries and a log line per call."""

    def __init__(self, log: Callable[..., None]):
        import requests

        self._requests = requests
        self._session = requests.Session()
        self._session.headers["User-Agent"] = UA
        self._last: dict[str, float] = {}
        self._log = log

    def session(self):
        return self._session

    def _wait(self, url: str) -> None:
        from urllib.parse import urlsplit

        host = urlsplit(url).netloc
        gap = time.monotonic() - self._last.get(host, 0.0)
        if gap < HOST_GAP_SECONDS:
            time.sleep(HOST_GAP_SECONDS - gap)
        self._last[host] = time.monotonic()

    def request(self, method: str, url: str, **kwargs):
        kwargs.setdefault("timeout", HTTP_TIMEOUT)
        error = None
        for attempt in range(RETRIES + 1):
            self._wait(url)
            try:
                r = self._session.request(method, url, **kwargs)
            except self._requests.RequestException as exc:
                error = exc
                self._log(f"{method} {url} → 실패 ({exc.__class__.__name__})")
                continue
            self._log(f"{method} {url} → {r.status_code} ({len(r.content)} bytes)")
            if r.status_code >= 500 and attempt < RETRIES:
                continue
            if r.encoding is None or r.encoding.lower() == "iso-8859-1":
                r.encoding = r.apparent_encoding
            return r
        raise ToolkitError(f"{url}에 닿지 못했어요: {error}")

    def get(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self.request("POST", url, **kwargs)


# --- records ---------------------------------------------------------------------------------------


class _DbRecords:
    def __init__(self, member_id: int, app_id: int):
        from life.core.db import conn as db_conn
        from life.tools.appkit import repo as app_repo

        self.conn = db_conn.connect_member(member_id)
        self.app = app_repo.get_app(self.conn, app_id)
        if self.app is None:
            raise ToolkitError("앱을 찾지 못했어요.")

    def list(self, coll: str) -> list[dict]:
        from life.tools.appkit import spec as app_spec
        from life.tools.appkit import store
        from life.tools.appkit import repo as app_repo

        key = app_spec.collection(self.app["spec"], coll)["key"]
        return [store.record_view(r) for r in app_repo.list_records(self.conn, self.app["id"], key)]

    def add(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import store

        return store.add(self.conn, self.app, coll, values)

    def update(self, record: dict, values: dict) -> dict:
        from life.tools.appkit import store
        from life.tools.appkit import repo as app_repo

        return store.update(self.conn, self.app, app_repo.get_record(self.conn, record["id"]), values, merge=True)

    def remove(self, record_id: int) -> None:
        from life.tools.appkit import repo as app_repo

        rec = app_repo.get_record(self.conn, record_id)
        if rec is None or rec["app_id"] != self.app["id"]:
            raise ToolkitError("기록을 찾지 못했어요.")
        app_repo.delete_record(self.conn, record_id)

    def set_single(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import store

        return store.set_single(self.conn, self.app, coll, values)

    def close(self) -> None:
        self.conn.close()

    def dump(self) -> dict | None:
        return None


class _MemoryRecords:
    """A test run's records: the seed, then what the code writes (checked by the spec all the same)."""

    def __init__(self, spec: dict, seed: list[dict]):
        from life.tools.appkit import spec as app_spec

        self.spec = spec
        self.rows: list[dict] = []
        now = datetime.now().isoformat(timespec="seconds")
        for s in seed or []:
            try:
                values = app_spec.clean_record(spec, s.get("collection"), s.get("values"))
            except app_spec.SpecError:
                continue
            self.rows.append({"id": len(self.rows) + 1, "collection": s["collection"], "values": values,
                              "created_at": now, "updated_at": now})
        self.written = 0

    def _key(self, coll: str) -> dict:
        from life.tools.appkit import spec as app_spec

        return app_spec.collection(self.spec, coll)

    def list(self, coll: str) -> list[dict]:
        key = self._key(coll)["key"]
        return [json.loads(json.dumps(r)) for r in reversed(self.rows) if r["collection"] == key]

    def add(self, coll: str, values: dict) -> dict:
        from life.tools.appkit import spec as app_spec

        c = self._key(coll)
        if c["single"]:
            return self.set_single(coll, values)
        now = datetime.now().isoformat(timespec="seconds")
        row = {"id": max([r["id"] for r in self.rows] or [0]) + 1, "collection": c["key"],
               "values": app_spec.clean_record(self.spec, c["key"], values), "created_at": now, "updated_at": now}
        self.rows.append(row)
        self.written += 1
        return json.loads(json.dumps(row))

    def update(self, record: dict, values: dict) -> dict:
        from life.tools.appkit import spec as app_spec

        row = next((r for r in self.rows if r["id"] == record["id"]), None)
        if row is None:
            raise ToolkitError("기록을 찾지 못했어요.")
        merged = {**row["values"], **{k: v for k, v in values.items() if v is not None}}
        for k, v in values.items():
            if v is None:
                merged.pop(k, None)
        row["values"] = app_spec.clean_record(self.spec, row["collection"], merged)
        row["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.written += 1
        return json.loads(json.dumps(row))

    def remove(self, record_id: int) -> None:
        self.rows = [r for r in self.rows if r["id"] != record_id]
        self.written += 1

    def set_single(self, coll: str, values: dict) -> dict:
        c = self._key(coll)
        existing = next((r for r in self.rows if r["collection"] == c["key"]), None)
        if existing is None:
            from life.tools.appkit import spec as app_spec

            now = datetime.now().isoformat(timespec="seconds")
            existing = {"id": max([r["id"] for r in self.rows] or [0]) + 1, "collection": c["key"],
                        "values": app_spec.clean_record(self.spec, c["key"], values), "created_at": now,
                        "updated_at": now}
            self.rows.append(existing)
            self.written += 1
            return json.loads(json.dumps(existing))
        return self.update(existing, values)

    def close(self) -> None:
        pass

    def dump(self) -> dict:
        out: dict[str, list] = {}
        for r in self.rows:
            out.setdefault(r["collection"], []).append(r["values"])
        return out


# --- the context -----------------------------------------------------------------------------------


class Ctx:
    """Everything an app's code may use. See the module docstring and toolkit.md."""

    def __init__(self, *, app: dict, member_id: int, folder: Path, test: bool, seed: list[dict] | None = None):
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
        self.http = Http(self.log)
        self._records = _MemoryRecords(app["spec"], seed or []) if test else _DbRecords(member_id, app["id"])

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

    # ---- AI (Codex) ----
    def ai(self, task: str, data: Any, schema: dict | None = None) -> Any:
        """Ask the cheap model to clean, sum up or sort `data` as `task` says. Returns the value of
        `schema` (a JSON schema; a short text when None)."""
        from life.core.llm.provider import get_provider, render_prompt

        self.ai_calls += 1
        if self.ai_calls > 20:
            raise ToolkitError("AI 호출은 한 번 실행에 20번까지예요.")
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
        wrapped = {"type": "object", "properties": {"result": schema or {"type": "string"}},
                   "required": ["result"], "additionalProperties": False}
        prompt = render_prompt("app_ai", app=self.app["name"], task=str(task)[:2000],
                               data=_clip(text, EXTRACT_CHARS))
        self.log(f"AI: {str(task)[:60]}")
        return get_provider().run("app_ai", prompt, schema=wrapped, tier="fast").data.get("result")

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

        def key_of(item: Any) -> str:
            value = key(item) if callable(key) else (item.get(key) if isinstance(item, dict) and key else item)
            raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
            return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

        new, keys = [], []
        for item in items:
            k = key_of(item)
            keys.append(k)
            if k not in known:
                new.append(item)
                known.add(k)
        seen = (seen + [k for k in keys if k not in set(seen)])[-DIFF_KEEP:]
        path.write_text(json.dumps(seen), encoding="utf-8")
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
        if self.test or len(self.notifications) > 10:
            self.log(f"알림{'(시험)' if self.test else '(10개 넘어 건너뜀)'}: {note['title']}")
            return
        from life.core.db import conn as db_conn
        from life.core.push import send_push

        conn = db_conn.connect_member(self.member_id)
        try:
            send_push(conn, {"title": f"{self.app['name']}: {note['title']}", "body": note["body"],
                             "url": url or f"/apps/{self.app['id']}", "tag": f"app-{self.app['id']}"})
        finally:
            conn.close()
        self.log(f"알림: {note['title']}")

    # ---- accounts ----
    def account(self, key: str) -> dict:
        """The member's values of one of the spec's accounts ({field: value}). Never log or pass them
        to ai()."""
        from life.tools.appkit import code

        if self.test or self.app.get("id") is None:
            raise AccountMissing(f"시험 실행에는 '{key}' 계정을 쓰지 않아요.")
        values = code.read_account(self.member_id, self.app["id"], key)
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
        raise ToolkitError("브라우저 도구(Playwright)는 아직 설치되지 않았어요. ctx.http로 해 보세요.")

    def close(self) -> None:
        self._records.close()

    def dump_records(self) -> dict | None:
        return self._records.dump()

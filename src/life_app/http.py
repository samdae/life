"""ctx.http: requests with a session, a gap between calls to one host, and a few retries.
docs/impl/21-tools-toolkit.md"""

from __future__ import annotations

import time
from typing import Callable

from life.tools.toolkit.errors import ToolkitError

HTTP_TIMEOUT = 20
HOST_GAP_SECONDS = 1.0  # at least this long between two requests to one host
RETRIES = 2
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) life-app/1.0"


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

"""Polite HTTP client: per-host delay, retries, fixed User-Agent. See docs/impl/10-core.md section 8."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

import httpx

from life.core.config import settings

log = logging.getLogger("life.collect.http")

USER_AGENT = "Mozilla/5.0 (compatible; life-collector/0.1)"
RETRY_WAITS = (2.0, 5.0)  # waits before attempt 2 and attempt 3

# Indirections so that tests can run without real waiting.
_sleep = time.sleep
_monotonic = time.monotonic


class FetchError(Exception):
    """A request failed for good (4xx, or the retries ran out)."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _host_key(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


class PoliteClient:
    def __init__(
        self,
        *,
        delay_sec: float | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.delay_sec = settings().fetch_delay_sec if delay_sec is None else delay_sec
        self._last: dict[str, float] = {}
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    def _wait_turn(self, url: str) -> None:
        key = _host_key(url)
        last = self._last.get(key)
        if last is not None:
            remaining = self.delay_sec - (_monotonic() - last)
            if remaining > 0:
                _sleep(remaining)

    def get(self, url: str, *, referer: str | None = None, headers: dict | None = None,
            params: dict | None = None) -> httpx.Response:
        """GET with retries. `headers` may carry a key: it never appears in an error message."""
        headers = {**({"Referer": referer} if referer else {}), **(headers or {})} or None
        last_error: str = "unknown error"
        for attempt in range(len(RETRY_WAITS) + 1):
            if attempt:
                _sleep(RETRY_WAITS[attempt - 1])
            self._wait_turn(url)
            try:
                response = self._client.get(url, headers=headers, params=params)
            except httpx.TimeoutException as exc:
                last_error = f"timeout: {exc}"
            except httpx.TransportError as exc:
                # Connection problems are handled like timeouts (retry, then give up).
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                self._last[_host_key(url)] = _monotonic()
                if response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}"
                elif response.status_code >= 400:
                    raise FetchError(f"HTTP {response.status_code} for {url}", status=response.status_code)
                else:
                    return response
            self._last[_host_key(url)] = _monotonic()
            log.warning("fetch attempt %d failed for %s: %s", attempt + 1, url, last_error)
        raise FetchError(f"giving up on {url}: {last_error}")

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

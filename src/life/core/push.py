"""Web push: VAPID keys and sending. See docs/IMPLEMENTATION.md section 9.3.

A payload says what the briefing holds: a count line, then a few short lines (the records due
and the benefits to check), as the owner asked on 2026-12-08 ("push 알림에 내용이 안뜸"). Web
push encrypts the payload end to end (RFC 8291, aes128gcm), so the push service carries it
without reading it; whether it shows on the lock screen is the phone's setting.
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import date
from pathlib import Path

from life.core import config
from life.core.db import me_repo

log = logging.getLogger("life.web.push")

PRIVATE_KEY_FILE = "vapid_private.pem"
PUSH_TTL_SECONDS = 24 * 3600
PUSH_LINES = 4          # lines under the count line (a phone shows them when the notice is opened)
PUSH_LINE_CHARS = 40
_PUSHED_SECTIONS = {"urgent": None, "new": "새로", "changed": "바뀜"}  # None: the due day is the label


def clip(text: str, limit: int = PUSH_LINE_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def dday_label(days: int) -> str:
    return "오늘" if days == 0 else "내일" if days == 1 else f"D-{days}" if days > 0 else f"{-days}일 지남"


def briefing_lines(briefing: dict | None, limit: int = PUSH_LINES) -> list[str]:
    """The benefits a briefing pushes, one short line each: the entries that counted toward its
    notify_count (grade 1, or not graded yet) in the due-soon, new and changed parts."""
    body = (briefing or {}).get("body") or {}
    try:
        day = date.fromisoformat(body.get("day") or "")
    except ValueError:
        day = None
    out: list[str] = []
    for section in body.get("sections") or []:
        if section.get("id") not in _PUSHED_SECTIONS:
            continue
        for e in section.get("entries") or []:
            if e.get("grade") not in (1, None):
                continue
            label = _PUSHED_SECTIONS[section["id"]]
            if label is None:
                try:
                    label = dday_label((date.fromisoformat(e.get("due") or "") - day).days) if day else "기한"
                except ValueError:
                    label = "기한"
            out.append(clip(f"{label} · {e.get('headline') or e.get('title') or ''}"))
            if len(out) >= limit:
                return out
    return out


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def ensure_vapid_keys() -> tuple[Path, str]:
    """Return (private key PEM path, public key as base64url uncompressed point).

    The key pair is created on first use and kept under secrets_dir().
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    path = config.secrets_dir() / PRIVATE_KEY_FILE
    private = None
    if path.is_file():
        try:
            private = serialization.load_pem_private_key(path.read_bytes(), password=None)
        except ValueError:
            log.warning("vapid key file is unreadable; creating a new key pair")
    if private is None:
        private = ec.generate_private_key(ec.SECP256R1())
        path.write_bytes(private.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()))
    public = private.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return path, _b64url(public)


def _vapid_subject() -> str:
    return config.settings().public_url or "https://localhost"


def _send_one(subscription_info: dict, data: str, private_key_path: str, claims: dict) -> None:
    """The only place that talks to pywebpush. Tests replace this function."""
    from pywebpush import webpush

    webpush(subscription_info=subscription_info, data=data, vapid_private_key=private_key_path,
            vapid_claims=claims, ttl=PUSH_TTL_SECONDS)


def _status_of(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def send_push(me_conn, payload: dict) -> dict:
    """Send payload to every subscription. 404 and 410 delete the subscription."""
    result = {"sent": 0, "removed": 0, "failed": 0}
    subscriptions = me_repo.list_subscriptions(me_conn)
    if not subscriptions:
        return result
    key_path, _public = ensure_vapid_keys()
    data = json.dumps(payload, ensure_ascii=False)
    for sub in subscriptions:
        info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
        claims = {"sub": _vapid_subject()}
        try:
            _send_one(info, data, str(key_path), claims)
        except Exception as exc:  # noqa: BLE001 - every failure is counted, none may stop the loop
            status = _status_of(exc)
            if status in (404, 410):
                me_repo.delete_subscription(me_conn, sub["endpoint"])
                result["removed"] += 1
            else:
                me_repo.mark_subscription_result(me_conn, sub["endpoint"], ok=False)
                result["failed"] += 1
                log.warning("push failed (status %s): %s", status, type(exc).__name__)
            continue
        me_repo.mark_subscription_result(me_conn, sub["endpoint"], ok=True)
        result["sent"] += 1
    return result


def send_briefing_push(me_conn, briefing: dict) -> dict:
    count = int(briefing.get("notify_count") or 0)
    lines = [f"확인할 혜택 {count}건"] + briefing_lines(briefing)
    payload = {"title": "오늘 브리핑", "body": "\n".join(lines), "url": "/briefing", "tag": "briefing"}
    return send_push(me_conn, payload)

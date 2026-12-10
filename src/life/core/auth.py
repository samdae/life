"""Login for each family member: scrypt password hash, signed session cookie that names the
member, login rate limit.

See docs/IMPLEMENTATION.md section 9.2. Nothing in this module logs or prints a password.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from life.core import config
from life.core import family as family_repo
from life.core.db.conn import OWNER_ID

SESSION_COOKIE = "life_session"
SESSION_DAYS = 60
SESSION_SECONDS = SESSION_DAYS * 24 * 3600
MIN_PASSWORD_LENGTH = 10  # when the app has a public_url (reachable from outside this PC)
LOCAL_MIN_PASSWORD_LENGTH = 4  # when it has none (127.0.0.1 only), or it sits behind Cloudflare Access
ACCESS_HEADER = "cf-access-jwt-assertion"  # Cloudflare adds it once a request passed Access

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAXMEM = 64 * 1024 * 1024

MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60


# --- password --------------------------------------------------------------------------------


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R,
                          p=_SCRYPT_P, dklen=_SCRYPT_DKLEN, maxmem=_SCRYPT_MAXMEM)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = _scrypt(password, salt)
    return "scrypt$%s$%s" % (base64.b64encode(salt).decode("ascii"),
                             base64.b64encode(digest).decode("ascii"))


def verify_password_hash(password: str, stored: str | None) -> bool:
    """Constant-time check. A missing or malformed hash still costs one scrypt run."""
    salt, expected = os.urandom(16), b""
    ok_format = False
    if stored:
        parts = stored.split("$")
        if len(parts) == 3 and parts[0] == "scrypt":
            try:
                salt = base64.b64decode(parts[1])
                expected = base64.b64decode(parts[2])
                ok_format = True
            except ValueError:
                ok_format = False
    actual = _scrypt(password, salt)
    return hmac.compare_digest(actual, expected) and ok_format


def has_password(conn) -> bool:
    """Whether anyone in the family can log in yet."""
    return any(m["has_password"] for m in family_repo.list_members(conn))


def check_password(conn, password: str, member_id: int = OWNER_ID) -> bool:
    return verify_password_hash(password, family_repo.password_hash_of(conn, member_id))


def is_public() -> bool:
    return bool(config.settings().public_url)


def behind_access() -> bool:
    return bool(config.settings().behind_access)


def min_password_length() -> int:
    if is_public() and not behind_access():
        return MIN_PASSWORD_LENGTH
    return LOCAL_MIN_PASSWORD_LENGTH


def validate_new_password(password: str) -> str | None:
    """Return a Korean error message, or None when the password is acceptable."""
    minimum = min_password_length()
    if len(password) < minimum:
        return f"비밀번호는 {minimum}자 이상이어야 해요."
    return None


def set_password(conn, password: str, member_id: int = OWNER_ID) -> None:
    """Store the member's new password. Their other sessions end (life.core.family)."""
    message = validate_new_password(password)
    if message:
        raise ValueError(message)
    family_repo.set_member_password(conn, member_id, hash_password(password),
                                    short=len(password) < MIN_PASSWORD_LENGTH)


def too_short_for_public(conn, request=None, member_id: int = OWNER_ID) -> bool:
    """The member's stored password is short and this login has no other gate in front of it.

    Without behind_access: refused once the app is reachable from outside (it has a public_url,
    or this request came through Cloudflare, a tunnel without public_url).
    With behind_access: refused only for a request that came through Cloudflare without the
    Access token, so a tunnel route that skips Access still cannot use the short password.
    """
    member = family_repo.get_member(conn, member_id)
    if member is None or not member["password_short"]:
        return False
    via_cloudflare = request is not None and bool(request.headers.get("cf-connecting-ip"))
    if behind_access():
        return via_cloudflare and not request.headers.get(ACCESS_HEADER)
    return is_public() or via_cloudflare


# --- session ---------------------------------------------------------------------------------


def _key_path():
    return config.secrets_dir() / "session.key"


def _session_key() -> bytes:
    path = _key_path()
    if path.is_file():
        key = path.read_bytes()
        if len(key) >= 32:
            return key
    key = secrets.token_bytes(32)
    path.write_bytes(key)
    return key


def rotate_session_key() -> None:
    """Invalidate every session of every member (one member's end with a new password instead,
    through session_epoch)."""
    try:
        _key_path().unlink()
    except FileNotFoundError:
        pass


def _sign(message: str, key: bytes) -> str:
    mac = hmac.new(key, message.encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")


def make_session_value(member_id: int = OWNER_ID, epoch: int = 0, *, now: float | None = None) -> str:
    """'<member>.<epoch>.<expiry>.<signature>'. The epoch is the member's session_epoch when they
    logged in; a new password moves it on, which ends the session."""
    expiry = int((time.time() if now is None else now) + SESSION_SECONDS)
    message = f"{int(member_id)}.{int(epoch)}.{expiry}"
    return f"{message}.{_sign(message, _session_key())}"


def verify_session_value(value: str | None, *, now: float | None = None) -> tuple[int, int] | None:
    """(member id, epoch) of a well-signed, unexpired value, else None. A value from before the
    family ('<expiry>.<signature>') is the first member's, epoch 0."""
    if not value or "." not in value:
        return None
    parts = value.split(".")
    if len(parts) == 2:  # made before 2026-12-08: only the owner could log in
        expiry_text, signature = parts
        member_text, epoch_text, message = str(OWNER_ID), "0", expiry_text
    elif len(parts) == 4:
        member_text, epoch_text, expiry_text, signature = parts
        message = f"{member_text}.{epoch_text}.{expiry_text}"
    else:
        return None
    if not (member_text.isdigit() and epoch_text.isdigit() and expiry_text.isdigit()):
        return None
    if int(expiry_text) <= (time.time() if now is None else now):
        return None
    if not hmac.compare_digest(_sign(message, _session_key()), signature):
        return None
    return int(member_text), int(epoch_text)


def session_member(request, conn) -> dict | None:
    """The active member the request's session belongs to, or None."""
    found = verify_session_value(request.cookies.get(SESSION_COOKIE))
    if found is None:
        return None
    member = family_repo.get_member(conn, found[0])
    if member is None or member["status"] != "active" or not member["has_password"] \
            or member["session_epoch"] != found[1]:
        return None
    return member


def cookie_secure(request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto == "https" or request.url.scheme == "https":
        return True
    public_url = config.settings().public_url
    return bool(public_url and public_url.lower().startswith("https"))


def set_session_cookie(response, request, member: dict) -> None:
    response.set_cookie(SESSION_COOKIE, make_session_value(member["id"], member["session_epoch"]),
                        max_age=SESSION_SECONDS, httponly=True, samesite="lax",
                        secure=cookie_secure(request), path="/")


def clear_session_cookie(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def is_logged_in(request, conn) -> bool:
    return session_member(request, conn) is not None


def safe_next(target: str | None) -> str:
    """Only local paths are allowed as a redirect target after login."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return "/"
    return target


# --- login rate limit ------------------------------------------------------------------------

_failures: dict[str, deque] = defaultdict(deque)
_failures_lock = threading.Lock()


def client_address(request) -> str:
    forwarded = request.headers.get("cf-connecting-ip")
    if forwarded:
        return forwarded.strip()
    return request.client.host if request.client else "unknown"


def _prune(address: str, now: float) -> deque:
    window = _failures[address]
    while window and now - window[0] > FAILURE_WINDOW_SECONDS:
        window.popleft()
    return window


def is_locked_out(address: str, *, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    with _failures_lock:
        return len(_prune(address, now)) >= MAX_FAILURES


def record_failure(address: str, *, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _failures_lock:
        _prune(address, now).append(now)


def clear_failures(address: str) -> None:
    with _failures_lock:
        _failures.pop(address, None)


def reset_rate_limit() -> None:
    """Forget every recorded failure (tests)."""
    with _failures_lock:
        _failures.clear()

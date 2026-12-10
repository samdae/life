"""The family's members, invitation links and the marks the members see of each other.
See docs/IMPLEMENTATION.md section 4.5 and DESIGN 4 "가족".

Works on a family connection or a member connection (the family's tables are attached to it).
Nothing here returns a password hash except password_hash_of, and nothing logs one.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from life.core.config import now_iso

NAME_MAX = 20
INVITE_DAYS = 3
_PUBLIC_COLS = ("id, name, role, status, password_short, session_epoch, created_at, last_login_at, "
                "password_hash IS NOT NULL AS has_password")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _member(row) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    out["has_password"] = bool(out["has_password"])
    out["password_short"] = bool(out["password_short"])
    out["is_admin"] = out["role"] == "admin"
    return out


def clean_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not 1 <= len(text) <= NAME_MAX:
        raise ValueError(f"이름은 1~{NAME_MAX}자로 적어 주세요.")
    return text


# --- members ---------------------------------------------------------------------------------


def list_members(conn, *, active_only: bool = True) -> list[dict]:
    sql = f"SELECT {_PUBLIC_COLS} FROM members"
    if active_only:
        sql += " WHERE status='active'"
    return [_member(r) for r in conn.execute(sql + " ORDER BY id").fetchall()]


def get_member(conn, member_id: int) -> dict | None:
    return _member(conn.execute(f"SELECT {_PUBLIC_COLS} FROM members WHERE id=?", (member_id,)).fetchone())


def password_hash_of(conn, member_id: int) -> str | None:
    row = conn.execute("SELECT password_hash FROM members WHERE id=? AND status='active'",
                       (member_id,)).fetchone()
    return row[0] if row else None


def add_member(conn, name: str, *, role: str = "member") -> int:
    """A new member row. Their own file is made the first time their connection is opened."""
    if role not in ("admin", "member"):
        raise ValueError(f"unknown role: {role}")
    cur = conn.execute("INSERT INTO members (name, role, created_at) VALUES (?, ?, ?)",
                       (clean_name(name), role, now_iso()))
    conn.commit()
    return cur.lastrowid


def rename_member(conn, member_id: int, name: str) -> None:
    conn.execute("UPDATE members SET name=? WHERE id=?", (clean_name(name), member_id))
    conn.commit()


def set_member_password(conn, member_id: int, password_hash: str, *, short: bool) -> None:
    """Store a new password hash; the member's other sessions end (session_epoch moves on)."""
    conn.execute("UPDATE members SET password_hash=?, password_short=?, session_epoch=session_epoch+1 "
                 "WHERE id=?", (password_hash, 1 if short else 0, member_id))
    conn.commit()


def remove_member(conn, member_id: int) -> None:
    """The member can no longer log in and gets no pushes. Their file and their apps stay."""
    from life.core.db.conn import OWNER_ID

    if member_id == OWNER_ID:
        raise ValueError("관리자는 뺄 수 없어요.")
    conn.execute("UPDATE members SET status='removed', session_epoch=session_epoch+1 WHERE id=?",
                 (member_id,))
    conn.execute("DELETE FROM push_subscriptions WHERE member_id=?", (member_id,))
    conn.execute("DELETE FROM item_marks WHERE member_id=?", (member_id,))
    conn.commit()


def touch_login(conn, member_id: int) -> None:
    conn.execute("UPDATE members SET last_login_at=? WHERE id=?", (now_iso(), member_id))
    conn.commit()


# --- invites ---------------------------------------------------------------------------------


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_invite(conn, name: str, *, created_by: int, now: datetime | None = None) -> str:
    """A one-time link for a new member, good for INVITE_DAYS. Returns the token; only its hash
    is stored, so the link cannot be shown again."""
    moment = _now(now)
    token = secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO invites (token_hash, name, created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (_token_hash(token), clean_name(name), created_by, _iso(moment),
         _iso(moment + timedelta(days=INVITE_DAYS))))
    conn.commit()
    return token


def find_invite(conn, token: str, *, now: datetime | None = None) -> dict | None:
    """The usable invite of a token: not used, not canceled, not expired."""
    if not token or len(token) > 100:
        return None
    row = conn.execute(
        "SELECT * FROM invites WHERE token_hash=? AND used_at IS NULL AND canceled_at IS NULL AND expires_at>?",
        (_token_hash(token), _iso(_now(now)))).fetchone()
    return dict(row) if row else None


def list_invites(conn, *, now: datetime | None = None) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, created_by, created_at, expires_at FROM invites "
        "WHERE used_at IS NULL AND canceled_at IS NULL AND expires_at>? ORDER BY id DESC",
        (_iso(_now(now)),)).fetchall()
    return [dict(r) for r in rows]


def cancel_invite(conn, invite_id: int) -> None:
    conn.execute("UPDATE invites SET canceled_at=? WHERE id=? AND used_at IS NULL", (now_iso(), invite_id))
    conn.commit()


def claim_invite(conn, invite_id: int, *, now: datetime | None = None) -> bool:
    """Use up a still usable invite. False when it was used, canceled or expired meanwhile (two
    joins with one link: only the first gets in)."""
    cur = conn.execute("UPDATE invites SET used_at=? WHERE id=? AND used_at IS NULL AND canceled_at IS NULL "
                       "AND expires_at>?", (now_iso(), invite_id, _iso(_now(now))))
    conn.commit()
    return cur.rowcount == 1


def set_invite_member(conn, invite_id: int, member_id: int) -> None:
    """The member a claimed invite made."""
    conn.execute("UPDATE invites SET member_id=? WHERE id=?", (member_id, invite_id))
    conn.commit()


# --- marks -----------------------------------------------------------------------------------


def others_marks(conn, member_id: int) -> dict[int, list[dict]]:
    """{item_id: [{member_id, name, state}]}: the benefits other active members marked 신청함 or
    쓰는 중 (benefit_repo.set_item_state keeps the rows)."""
    rows = conn.execute(
        "SELECT m.item_id, m.state, m.member_id, p.name FROM item_marks m "
        "JOIN members p ON p.id = m.member_id WHERE m.member_id<>? AND p.status='active' "
        "ORDER BY m.item_id, m.member_id", (member_id,)).fetchall()
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["item_id"], []).append({"member_id": r["member_id"], "name": r["name"],
                                                 "state": r["state"]})
    return out

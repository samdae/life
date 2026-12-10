"""life.core.push and the web CLI commands."""

from __future__ import annotations

import argparse
import base64
import json
from types import SimpleNamespace

import pytest

from life.core import push
from life.core import auth, push
from life import cli_web as cli


def _subscribe(me_conn, n: int) -> str:
    endpoint = f"https://push.example.test/sub{n}"
    push.upsert_subscription(me_conn, endpoint=endpoint, p256dh=f"P{n}", auth=f"A{n}")
    return endpoint


class Gone(Exception):
    def __init__(self, status):
        super().__init__("push service said no")
        self.response = SimpleNamespace(status_code=status)


def test_vapid_keys_are_created_once(life_home):
    path, public = push.ensure_vapid_keys()
    assert path.parent.name == "secrets" and path.is_file()
    assert path.read_text(encoding="utf-8").startswith("-----BEGIN PRIVATE KEY-----")
    raw = base64.urlsafe_b64decode(public + "=" * (-len(public) % 4))
    assert len(raw) == 65 and raw[0] == 4
    path2, public2 = push.ensure_vapid_keys()
    assert (path2, public2) == (path, public)


def test_send_push_counts_and_marks_results(me_conn, monkeypatch):
    first, second = _subscribe(me_conn, 1), _subscribe(me_conn, 2)
    seen = []

    def fake(info, data, key_path, claims):
        seen.append((info, json.loads(data), key_path, claims))

    monkeypatch.setattr(push, "_send_one", fake)
    result = push.send_push(me_conn, {"title": "t", "body": "b", "url": "/"})
    assert result == {"sent": 2, "removed": 0, "failed": 0}
    assert [s[0]["endpoint"] for s in seen] == [first, second]
    assert seen[0][0]["keys"] == {"p256dh": "P1", "auth": "A1"}
    assert seen[0][1] == {"title": "t", "body": "b", "url": "/"}
    assert seen[0][3] == {"sub": "https://localhost"}
    assert all(s["last_ok_at"] for s in push.list_subscriptions(me_conn))


def test_vapid_subject_follows_public_url(me_conn, monkeypatch):
    _subscribe(me_conn, 1)
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    claims = []
    monkeypatch.setattr(push, "_send_one", lambda i, d, k, c: claims.append(c))
    push.send_push(me_conn, {"title": "t"})
    assert claims == [{"sub": "https://life.example.com"}]


@pytest.mark.parametrize("status", [404, 410])
def test_send_push_removes_subscription_on_gone(me_conn, monkeypatch, status):
    gone, alive = _subscribe(me_conn, 1), _subscribe(me_conn, 2)

    def fake(info, data, key_path, claims):
        if info["endpoint"] == gone:
            raise Gone(status)

    monkeypatch.setattr(push, "_send_one", fake)
    result = push.send_push(me_conn, {"title": "t"})
    assert result == {"sent": 1, "removed": 1, "failed": 0}
    assert [s["endpoint"] for s in push.list_subscriptions(me_conn)] == [alive]


def test_send_push_keeps_subscription_on_other_failures(me_conn, monkeypatch):
    endpoint = _subscribe(me_conn, 1)

    def fake(info, data, key_path, claims):
        raise Gone(500)

    monkeypatch.setattr(push, "_send_one", fake)
    result = push.send_push(me_conn, {"title": "t"})
    assert result == {"sent": 0, "removed": 0, "failed": 1}
    sub = push.list_subscriptions(me_conn)[0]
    assert sub["endpoint"] == endpoint and sub["fail_count"] == 1

    def network_down(info, data, key_path, claims):
        raise OSError("no route")

    monkeypatch.setattr(push, "_send_one", network_down)
    assert push.send_push(me_conn, {"title": "t"})["failed"] == 1
    assert push.list_subscriptions(me_conn)[0]["fail_count"] == 2


def test_send_push_without_subscriptions_does_nothing(me_conn, monkeypatch):
    monkeypatch.setattr(push, "_send_one", lambda *a: pytest.fail("must not be called"))
    assert push.send_push(me_conn, {"title": "t"}) == {"sent": 0, "removed": 0, "failed": 0}


def test_send_briefing_push_says_what_is_new(me_conn, monkeypatch):
    """The owner chose (2026-12-08) to see the benefits in the notification itself; the payload is
    encrypted end to end, so the push service sees only its size."""
    _subscribe(me_conn, 1)
    payloads = []
    monkeypatch.setattr(push, "_send_one", lambda i, data, k, c: payloads.append(json.loads(data)))
    briefing = {"id": 1, "notify_count": 3, "title": "12월 3일 브리핑",
                "body": {"day": "2026-12-03", "sections": [
                    {"id": "urgent", "entries": [{"headline": "에너지바우처 신청", "due": "2026-12-05", "grade": 1}]},
                    {"id": "new", "entries": [{"headline": "청년 월세 지원", "grade": 1},
                                              {"headline": "참고만", "grade": 2}]},
                    {"id": "changed", "entries": [{"title": "문화누리카드"}]},
                    {"id": "reference", "entries": [{"headline": "안 보냄"}]}]}}
    result = push.send_briefing_push(me_conn, briefing)
    assert result["sent"] == 1
    assert payloads == [{"title": "오늘 브리핑", "url": "/briefing", "tag": "briefing",
                         "body": "확인할 혜택 3건\nD-2 · 에너지바우처 신청\n새로 · 청년 월세 지원\n바뀜 · 문화누리카드"}]


def test_push_lines_are_short_and_few():
    assert push.clip("가" * 50) == "가" * 39 + "…"
    assert [push.dday_label(d) for d in (0, 1, 5, -2)] == ["오늘", "내일", "D-5", "2일 지남"]
    many = {"body": {"sections": [{"id": "new", "entries": [{"headline": str(i)} for i in range(9)]}]}}
    assert push.briefing_lines(many) == ["새로 · 0", "새로 · 1", "새로 · 2", "새로 · 3"]


# --- CLI ----------------------------------------------------------------------------------------


def _run(func, args=None):
    return func(args or argparse.Namespace())


def test_set_password_command(life_home, me_conn, monkeypatch, capsys):
    answers = iter(["a very long password", "a very long password"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    assert _run(cli.cmd_set_password) == 0
    out = capsys.readouterr()
    assert "a very long password" not in out.out + out.err
    assert auth.check_password(me_conn, "a very long password")


def test_set_password_command_rejects_mismatch_and_short(life_home, me_conn, monkeypatch, capsys):
    answers = iter(["a very long password", "another long password"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    assert _run(cli.cmd_set_password) == 1
    assert not auth.has_password(me_conn)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "abc")
    assert _run(cli.cmd_set_password) == 1
    assert "4자" in capsys.readouterr().err
    assert not auth.has_password(me_conn)


class _Req:
    def __init__(self, value):
        self.cookies = {auth.SESSION_COOKIE: value}


def test_set_password_ends_old_sessions(life_home, me_conn, monkeypatch):
    from life.core import family as family_repo

    auth.set_password(me_conn, "the first long password")
    owner = family_repo.get_member(me_conn, 1)
    old = auth.make_session_value(1, owner["session_epoch"])
    assert auth.session_member(_Req(old), me_conn)["id"] == 1
    answers = iter(["a very long password", "a very long password"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    _run(cli.cmd_set_password)
    assert auth.verify_session_value(old) == (1, owner["session_epoch"])  # still well signed
    assert auth.session_member(_Req(old), me_conn) is None  # but its epoch is gone


def test_set_password_command_for_another_member(life_home, me_conn, monkeypatch, capsys):
    from life.core import family as family_repo

    wife = family_repo.add_member(me_conn, "아내")
    answers = iter(["her new long password", "her new long password"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    assert _run(cli.cmd_set_password, argparse.Namespace(member=wife)) == 0
    assert auth.check_password(me_conn, "her new long password", wife)
    assert not auth.check_password(me_conn, "her new long password")
    assert _run(cli.cmd_set_password, argparse.Namespace(member=99)) == 1
    assert "99번 구성원이 없어요" in capsys.readouterr().err


def test_push_test_command(life_home, me_conn, monkeypatch, capsys):
    _subscribe(me_conn, 1)
    monkeypatch.setattr(push, "_send_one", lambda *a: None)
    assert _run(cli.cmd_push_test) == 0
    assert "보냄 1건" in capsys.readouterr().out


def test_register_adds_three_commands():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")
    cli.register(sub)
    assert parser.parse_args(["serve", "--port", "9000"]).port == 9000
    assert parser.parse_args(["serve"]).host == "127.0.0.1"
    assert parser.parse_args(["set-password"]).func is cli.cmd_set_password
    assert parser.parse_args(["set-password", "--member", "2"]).member == 2
    assert parser.parse_args(["push-test"]).func is cli.cmd_push_test


def test_a_notice_waits_for_the_morning_push_until_it_has_gone(me_conn):
    from datetime import datetime

    from life.core import config
    from life.core.db import kv

    morning = datetime(2026, 12, 10, 7, 30, tzinfo=config.TZ)
    assert push.digest_pending(me_conn, morning) and not push.morning_sent(me_conn, morning)
    kv.set(me_conn, push.KV_MORNING_DAY, "2026-12-10")
    assert push.morning_sent(me_conn, morning) and not push.digest_pending(me_conn, morning)
    assert push.digest_pending(me_conn, morning.replace(day=11))            # the next day's is still to come
    assert not push.digest_pending(me_conn, morning.replace(day=11, hour=push.QUIET_FROM_HOUR))  # at night nothing waits

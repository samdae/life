"""Login, sessions, the rate limit, the 503 page, the X-Life rule and the security headers."""

from __future__ import annotations

import time

from life.core import auth

PASSWORD = "correct horse battery"
XLIFE = {"X-Life": "1"}


def test_password_hash_roundtrip():
    stored = auth.hash_password("a-long-enough-password")
    assert stored.startswith("scrypt$")
    assert auth.verify_password_hash("a-long-enough-password", stored)
    assert not auth.verify_password_hash("another-password-123", stored)
    assert not auth.verify_password_hash("x", None)
    assert not auth.verify_password_hash("x", "garbage")


def test_set_password_enforces_minimum_length(me_conn, monkeypatch):
    try:
        auth.set_password(me_conn, "abc")
    except ValueError as exc:
        assert "4자" in str(exc)
    else:
        raise AssertionError("a password under 4 characters must be rejected")
    assert not auth.has_password(me_conn)
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    try:
        auth.set_password(me_conn, "short")
    except ValueError as exc:
        assert "10자" in str(exc)
    else:
        raise AssertionError("with a public_url a short password must be rejected")
    assert not auth.has_password(me_conn)


def test_short_password_is_fine_while_local_only(me_conn):
    auth.set_password(me_conn, "1234")
    assert auth.check_password(me_conn, "1234")
    assert not auth.too_short_for_public(me_conn)


def _short_password_client(life_home, me_conn):
    from fastapi.testclient import TestClient

    from life.boot import create_app

    auth.set_password(me_conn, "1234")
    return TestClient(create_app())


def test_short_password_login_works_locally(life_home, me_conn):
    with _short_password_client(life_home, me_conn) as client:
        response = client.post("/login", data={"password": "1234"}, follow_redirects=False)
    assert response.status_code == 303


def test_short_password_login_is_blocked_with_public_url(life_home, me_conn, monkeypatch):
    with _short_password_client(life_home, me_conn) as client:
        monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
        response = client.post("/login", data={"password": "1234"}, follow_redirects=False)
    assert response.status_code == 403
    assert "set-password" in response.text
    assert "set-cookie" not in response.headers


def test_short_password_login_is_blocked_through_cloudflare(life_home, me_conn):
    with _short_password_client(life_home, me_conn) as client:
        response = client.post("/login", data={"password": "1234"},
                               headers={"CF-Connecting-IP": "203.0.113.5"}, follow_redirects=False)
    assert response.status_code == 403


ACCESS = {"CF-Connecting-IP": "203.0.113.5", "Cf-Access-Jwt-Assertion": "token"}


def test_behind_access_a_short_password_may_be_set_with_public_url(me_conn, monkeypatch):
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    monkeypatch.setenv("LIFE_BEHIND_ACCESS", "1")
    assert auth.min_password_length() == 4
    auth.set_password(me_conn, "123456")
    assert auth.check_password(me_conn, "123456")


def test_behind_access_short_password_login_through_access(life_home, me_conn, monkeypatch):
    with _short_password_client(life_home, me_conn) as client:
        monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
        monkeypatch.setenv("LIFE_BEHIND_ACCESS", "1")
        response = client.post("/login", data={"password": "1234"}, headers=ACCESS,
                               follow_redirects=False)
    assert response.status_code == 303
    assert "Secure" in response.headers["set-cookie"]


def test_behind_access_short_password_login_on_this_pc(life_home, me_conn, monkeypatch):
    with _short_password_client(life_home, me_conn) as client:
        monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
        monkeypatch.setenv("LIFE_BEHIND_ACCESS", "1")
        response = client.post("/login", data={"password": "1234"}, follow_redirects=False)
    assert response.status_code == 303


def test_behind_access_tunnel_request_without_the_access_token_is_blocked(life_home, me_conn,
                                                                          monkeypatch):
    with _short_password_client(life_home, me_conn) as client:
        monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
        monkeypatch.setenv("LIFE_BEHIND_ACCESS", "1")
        response = client.post("/login", data={"password": "1234"},
                               headers={"CF-Connecting-IP": "203.0.113.5"}, follow_redirects=False)
    assert response.status_code == 403
    assert "Access" in response.text
    assert "set-cookie" not in response.headers


def test_a_long_password_lifts_the_short_mark(life_home, me_conn, monkeypatch):
    auth.set_password(me_conn, "1234")
    auth.set_password(me_conn, PASSWORD)
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    assert not auth.too_short_for_public(me_conn)


def test_session_value_signature_and_expiry(life_home):
    value = auth.make_session_value(2, 5)
    assert auth.verify_session_value(value) == (2, 5)
    member, epoch, expiry, sig = value.split(".")
    assert not auth.verify_session_value(f"1.{epoch}.{expiry}.{sig}")  # another member
    assert not auth.verify_session_value(f"{member}.6.{expiry}.{sig}")  # another epoch
    assert not auth.verify_session_value(f"{member}.{epoch}.{int(expiry) + 1}.{sig}")
    assert not auth.verify_session_value(f"{member}.{epoch}.{expiry}.{sig[:-2]}xx")
    assert not auth.verify_session_value(None)
    assert not auth.verify_session_value("nonsense")
    assert not auth.verify_session_value("a.b.c.d")
    expired = auth.make_session_value(2, 5, now=time.time() - auth.SESSION_SECONDS - 10)
    assert not auth.verify_session_value(expired)


def test_a_session_from_before_the_family_is_the_owners(life_home):
    expiry = int(time.time()) + 3600
    legacy = f"{expiry}.{auth._sign(str(expiry), auth._session_key())}"
    assert auth.verify_session_value(legacy) == (1, 0)
    assert not auth.verify_session_value(f"{expiry + 1}.{legacy.split('.')[1]}")


class _Req:
    def __init__(self, value):
        self.cookies = {auth.SESSION_COOKIE: value}


def test_session_member_checks_status_password_and_epoch(life_home, me_conn):
    from life.core import family as family_repo

    wife = family_repo.add_member(me_conn, "아내")
    assert auth.session_member(_Req(auth.make_session_value(wife, 0)), me_conn) is None  # no password yet
    auth.set_password(me_conn, "her own password", wife)
    epoch = family_repo.get_member(me_conn, wife)["session_epoch"]
    value = auth.make_session_value(wife, epoch)
    assert auth.session_member(_Req(value), me_conn)["name"] == "아내"
    assert auth.session_member(_Req(auth.make_session_value(wife, epoch - 1)), me_conn) is None
    family_repo.remove_member(me_conn, wife)
    assert auth.session_member(_Req(value), me_conn) is None
    assert auth.session_member(_Req(auth.make_session_value(42, 0)), me_conn) is None


def test_session_key_rotation_invalidates_sessions(life_home):
    value = auth.make_session_value()
    auth.rotate_session_key()
    assert not auth.verify_session_value(value)


def test_login_success_sets_cookie(anon_client):
    response = anon_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("life_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie or "samesite=lax" in cookie.lower()
    assert "Secure" not in cookie
    assert "Max-Age=5184000" in cookie
    assert anon_client.get("/healthz").status_code == 200
    assert anon_client.get("/questions").status_code == 200


def test_login_cookie_is_secure_behind_https_proxy(anon_client):
    response = anon_client.post("/login", data={"password": PASSWORD},
                                headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
    assert "Secure" in response.headers["set-cookie"]


def test_login_cookie_is_secure_with_https_public_url(anon_client, monkeypatch):
    monkeypatch.setenv("LIFE_PUBLIC_URL", "https://life.example.com")
    response = anon_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert "Secure" in response.headers["set-cookie"]


def test_login_failure(anon_client):
    response = anon_client.post("/login", data={"password": "wrong password!"},
                                follow_redirects=False)
    assert response.status_code == 401
    assert "비밀번호가 맞지 않아요" in response.text
    assert "set-cookie" not in response.headers


def test_login_next_only_allows_local_paths(anon_client):
    response = anon_client.post("/login", data={"password": PASSWORD, "next": "//evil.example"},
                                follow_redirects=False)
    assert response.headers["location"] == "/"
    anon_client.cookies.clear()
    response = anon_client.post("/login", data={"password": PASSWORD, "next": "/profile"},
                                follow_redirects=False)
    assert response.headers["location"] == "/profile"


def test_rate_limit_blocks_after_five_failures(anon_client):
    for _ in range(5):
        r = anon_client.post("/login", data={"password": "nope nope nope"})
        assert r.status_code == 401
    r = anon_client.post("/login", data={"password": "nope nope nope"})
    assert r.status_code == 429
    # even the right password is refused while locked out
    r = anon_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 429
    assert "set-cookie" not in r.headers


def test_rate_limit_uses_cloudflare_address_and_expires():
    class Req:
        headers = {"cf-connecting-ip": "203.0.113.9"}
        client = None

    assert auth.client_address(Req()) == "203.0.113.9"
    now = 1_000_000.0
    for _ in range(5):
        auth.record_failure("a", now=now)
    assert auth.is_locked_out("a", now=now + 1)
    assert not auth.is_locked_out("b", now=now + 1)
    assert not auth.is_locked_out("a", now=now + auth.FAILURE_WINDOW_SECONDS + 1)


def test_rate_limit_is_per_address(anon_client):
    for _ in range(5):
        anon_client.post("/login", data={"password": "nope nope nope"},
                         headers={"CF-Connecting-IP": "198.51.100.1"})
    blocked = anon_client.post("/login", data={"password": "nope nope nope"},
                               headers={"CF-Connecting-IP": "198.51.100.1"})
    other = anon_client.post("/login", data={"password": PASSWORD},
                             headers={"CF-Connecting-IP": "198.51.100.2"}, follow_redirects=False)
    assert blocked.status_code == 429
    assert other.status_code == 303


def test_successful_login_clears_failures(anon_client):
    for _ in range(3):
        anon_client.post("/login", data={"password": "nope nope nope"})
    anon_client.post("/login", data={"password": PASSWORD}, follow_redirects=False)
    assert not auth.is_locked_out("testclient")


def test_no_password_answers_503_page(raw_client):
    for path in ("/", "/profile", "/questions", "/settings", "/login"):
        r = raw_client.get(path)
        assert r.status_code == 503, path
        assert "scripts\\life.ps1 set-password" in r.text
    r = raw_client.post("/login", data={"password": "whatever12345"})
    assert r.status_code == 503
    api = raw_client.get("/api/run/status")
    assert api.status_code == 503
    assert "set-password" in api.json()["error"]
    # public routes still work
    assert raw_client.get("/healthz").json() == {"ok": True}
    assert raw_client.get("/sw.js").status_code == 200


def test_html_redirects_to_login_without_session(anon_client):
    r = anon_client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    r = anon_client.get("/items/3?x=1", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=%2Fitems%2F3%3Fx%3D1"
    for path in ("/briefing", "/wallet", "/questions", "/profile", "/ask", "/filtered", "/settings"):
        assert anon_client.get(path, follow_redirects=False).status_code == 303, path


def test_api_answers_401_without_session(anon_client):
    assert anon_client.get("/api/run/status").status_code == 401
    assert anon_client.get("/api/push/key").status_code == 401
    r = anon_client.post("/api/ask", json={"question": "hi"}, headers=XLIFE)
    assert r.status_code == 401
    assert r.json()["error"]


def test_login_page_and_public_files_need_no_session(anon_client):
    assert anon_client.get("/login").status_code == 200
    assert anon_client.get("/healthz").status_code == 200
    assert anon_client.get("/manifest.webmanifest").status_code == 200
    assert anon_client.get("/sw.js").status_code == 200
    assert anon_client.get("/static/style.css").status_code == 200
    assert anon_client.get("/static/app.js").status_code == 200


def test_logged_in_user_is_redirected_away_from_login(client):
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 303


def test_logout_clears_session(client):
    r = client.post("/logout", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    client.cookies.clear()
    assert client.get("/", follow_redirects=False).status_code == 303


def test_x_life_header_required_for_non_get_api(client):
    r = client.post("/api/push/test")
    assert r.status_code == 403
    r = client.put("/api/profile", json={"values": {}})
    assert r.status_code == 403
    r = client.post("/api/push/test", headers=XLIFE)
    assert r.status_code == 200
    # the rule is checked before the login, so it cannot be used to probe the session
    client.cookies.clear()
    assert client.post("/api/push/test").status_code == 403
    # GET does not need it
    assert client.get("/api/run/status").status_code == 401


def test_x_life_value_must_be_one(client):
    r = client.post("/api/push/test", headers={"X-Life": "0"})
    assert r.status_code == 403


def test_security_headers_on_every_kind_of_response(client):
    expected = {
        "content-security-policy": "default-src 'self'; frame-ancestors 'none'",
        "x-content-type-options": "nosniff",
        "referrer-policy": "same-origin",
    }
    responses = [
        client.get("/"), client.get("/healthz"), client.get("/static/style.css"),
        client.get("/sw.js"), client.get("/nope"), client.post("/api/push/test"),
        client.get("/api/ask/9999"),
    ]
    client.cookies.clear()
    responses.append(client.get("/", follow_redirects=False))
    responses.append(client.get("/login"))
    for response in responses:
        for name, value in expected.items():
            assert response.headers.get(name) == value, (response.request.url, name)


def test_security_headers_on_503_page(raw_client):
    r = raw_client.get("/")
    assert r.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"


def test_pages_use_no_inline_script_or_style(client, seeded, seeded_briefing):
    import re

    for path in ("/", "/profile", "/questions", "/ask", "/settings", "/filtered",
                 f"/items/{seeded['item_id']}", "/briefing", "/wallet"):
        html = client.raw(path).text  # what the server sends (React sets styles through the CSSOM, which CSP allows)
        # a page's data is JSON in a script element the browser never runs (type="application/json")
        assert not re.search(r'<script(?![^>]*\bsrc=)(?![^>]*type="application/json")[^>]*>(?![\s]*</script>)', html), path
        assert " style=" not in html, path
        assert "<style" not in html, path
        assert not re.search(r"\son[a-z]+=", html), path

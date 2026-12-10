"""Sending photos and documents with a chat message (POST /api/chat/files) and getting them back."""

from __future__ import annotations

from life.core import family as family_repo
from life.assistant.chat import repo as chat_repo
from life.core import auth

XLIFE = {"X-Life": "1"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WIFE_PASSWORD = "her own long password"


def test_a_message_with_files_queues_one_turn_and_shows_them(client, me_conn):
    r = client.post("/api/chat/files", headers=XLIFE, data={"message": "이 영수증 가계부에 넣어줘"},
                    files=[("files", ("영수증.jpg", JPEG, "image/jpeg")),
                           ("files", ("메모.txt", "점심 12,000원 카드로 계산했음".encode(), "text/plain"))])
    assert r.status_code == 200, r.text
    turn = chat_repo.get_chat_turn(me_conn, r.json()["id"])
    assert turn["message"] == "이 영수증 가계부에 넣어줘" and turn["status"] == "queued"
    assert [a["name"] for a in turn["attachments"]] == ["영수증.jpg", "메모.txt"]

    page = client.get("/chat").text
    assert f'src="/api/chat/{turn["id"]}/files/0"' in page and "📄 메모.txt" in page

    photo = client.get(f"/api/chat/{turn['id']}/files/0")
    assert photo.status_code == 200 and photo.content == JPEG
    assert photo.headers["content-type"] == "image/jpeg"
    assert photo.headers["content-disposition"].startswith("inline")
    text = client.get(f"/api/chat/{turn['id']}/files/1")
    assert text.headers["content-disposition"].startswith("attachment")
    assert client.get(f"/api/chat/{turn['id']}/files/7").status_code == 404


def test_files_alone_are_a_message_and_bad_files_are_refused(client, me_conn):
    r = client.post("/api/chat/files", headers=XLIFE, files=[("files", ("a.jpg", JPEG, "image/jpeg"))])
    assert r.status_code == 200 and chat_repo.get_chat_turn(me_conn, r.json()["id"])["message"] == ""

    r = client.post("/api/chat/files", headers=XLIFE, data={"message": "이거"},
                    files=[("files", ("x.exe", b"MZ" + b"\x00" * 30, "application/octet-stream"))])
    assert r.status_code == 400 and "x.exe" in r.json()["error"]
    r = client.post("/api/chat/files", headers=XLIFE, data={"message": "파일 없이"})
    assert r.status_code == 400 and "파일을 골라" in r.json()["error"]
    r = client.post("/api/chat/files", data={"message": "x"}, files=[("files", ("a.jpg", JPEG, "image/jpeg"))])
    assert r.status_code == 403  # no X-Life header
    assert len(chat_repo.list_chat_turns(me_conn)) == 1


def test_another_member_cannot_open_my_files(client, me_conn, password_set):
    r = client.post("/api/chat/files", headers=XLIFE, files=[("files", ("a.jpg", JPEG, "image/jpeg"))])
    turn_id = r.json()["id"]
    wife = family_repo.add_member(me_conn, "아내")
    auth.set_password(me_conn, WIFE_PASSWORD, wife)
    from fastapi.testclient import TestClient

    from life.web.app import create_app

    with TestClient(create_app()) as other:
        assert other.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD},
                          follow_redirects=False).status_code == 303
        assert other.get(f"/api/chat/{turn_id}/files/0").status_code == 404
    anon = client.__class__(client.app)
    assert anon.get(f"/api/chat/{turn_id}/files/0", follow_redirects=False).status_code in (303, 401)

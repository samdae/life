"""Files sent with a chat message (life.assistant.chat.attach) and how the chat uses them."""

from __future__ import annotations

import io
import json
import os
import time
import zipfile

import pytest

from life.core import config
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.assistant.chat import attach, chat

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
BILL = "Electricity bill: amount 45,000 won, pay by 2026-12-31 at any bank."


def tiny_pdf(text: str) -> bytes:
    content = f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode() if text else b""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 200] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def docx(text: str) -> bytes:
    body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p><w:p><w:r><w:t>둘째 줄</w:t><w:tab/><w:t>칸</w:t></w:r></w:p>'
            '</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", body)
    return buf.getvalue()


def hwpx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml",
                   f'<hs:sec xmlns:hs="h" xmlns:hp="p"><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></hs:sec>')
    return buf.getvalue()


def test_each_kind_is_told_by_its_bytes_and_documents_are_read(life_home):
    saved = attach.save(1, [("영수증.png", PNG), ("bill.pdf", tiny_pdf(BILL)),
                            ("메모.docx", docx("관리비 고지서 12월분 납부 기한은 말일까지")),
                            ("안내.hwpx", hwpx("전입신고는 이사 후 14일 안에 해야 합니다"))])
    assert [(a["n"], a["kind"], a["format"]) for a in saved] == [
        (0, "image", "png"), (1, "document", "pdf"), (2, "document", "docx"), (3, "document", "hwpx")]
    assert saved[0]["text_file"] is None and saved[0]["size"] == len(PNG)
    assert "45,000 won" in attach.text_of(saved[1])
    assert attach.text_of(saved[2]) == "관리비 고지서 12월분 납부 기한은 말일까지\n둘째 줄\t칸"
    assert "14일 안에" in attach.text_of(saved[3])
    for a in saved:
        path = attach.path_of(a)
        assert path is not None and path.parent == config.data_dir() / "uploads" / "1"
        assert a["file"].startswith("uploads/1/") and not a["file"].endswith(a["name"])  # random file names
    assert attach.mime_of(saved[0]) == "image/png" and attach.mime_of(saved[1]) == "application/pdf"


def test_text_files_go_by_their_name_and_korean_encodings_are_read(life_home):
    [a] = attach.save(2, [("일정.txt", "3월 2일 상견례, 4월 5일 드레스 투어".encode("cp949"))])
    assert a["format"] == "txt" and attach.text_of(a).startswith("3월 2일 상견례")
    with pytest.raises(attach.AttachmentError, match="사진.*문서"):
        attach.save(2, [("실행.exe", b"MZ\x90\x00" + b"\x00" * 64)])
    with pytest.raises(attach.AttachmentError, match="사진.*문서"):
        attach.save(2, [("notes.bin", "글자 같은 내용".encode())])  # text only by a text name


def test_a_refused_file_leaves_nothing_behind(life_home):
    with pytest.raises(attach.AttachmentError, match="스캔한 문서라면 사진으로"):
        attach.save(1, [("ok.jpg", JPEG), ("scan.pdf", tiny_pdf(""))])
    assert not list((config.data_dir() / "uploads").glob("*/*"))
    with pytest.raises(attach.AttachmentError, match="4개까지"):
        attach.save(1, [("a.jpg", JPEG)] * 5)
    with pytest.raises(attach.AttachmentError, match="빈 파일"):
        attach.save(1, [("a.jpg", b"")])


def test_size_limits(life_home, monkeypatch):
    monkeypatch.setattr(attach, "MAX_IMAGE_BYTES", 50)
    with pytest.raises(attach.AttachmentError, match="사진은 0MB까지"):
        attach.save(1, [("a.jpg", JPEG)])
    monkeypatch.setattr(attach, "MAX_TOTAL_BYTES", 10)
    with pytest.raises(attach.AttachmentError, match="모두 합쳐"):
        attach.save(1, [("a.jpg", JPEG)])


def test_names_are_cleaned():
    assert attach.clean_name("C:\\Users\\me\\사진.jpg") == "사진.jpg"
    assert attach.clean_name("../../etc/passwd") == "passwd"
    assert attach.clean_name("\x00\x1f") == "파일"
    long = attach.clean_name("가" * 120 + ".pdf")
    assert len(long) <= attach.NAME_CHARS and long.endswith("….pdf")


def test_stored_paths_outside_the_uploads_folder_are_never_read(life_home):
    (config.data_dir() / "secret.txt").write_text("비밀", encoding="utf-8")
    assert attach.path_of({"file": "../secret.txt"}) is None
    assert attach.path_of({"file": "secret.txt"}) is None
    assert attach.text_of({"text_file": "me.db"}) is None


def test_prompt_text_lists_the_files_and_cuts_long_documents(life_home, monkeypatch):
    monkeypatch.setattr(attach, "TEXT_CHARS_PER_FILE", 30)
    saved = attach.save(1, [("영수증.jpg", JPEG), ("긴 글.txt", ("가나다라마바사 " * 20).encode())])
    text = attach.prompt_text(saved)
    assert "[첨부 1] 사진 영수증.jpg: 이 글과 함께 보낸 그림 1번째" in text
    assert "[첨부 2] 문서 긴 글.txt (길어서 앞 30자만):" in text
    assert "=== 첨부 2 글자 시작 ===" in text
    assert attach.prompt_text([]) == "없음"
    assert attach.history_note(saved) == " (사진 영수증.jpg, 문서 긴 글.txt 첨부)"


def test_old_uploads_are_deleted_and_then_show_as_gone(life_home):
    [a] = attach.save(1, [("a.jpg", JPEG)])
    path = attach.path_of(a)
    assert attach.cleanup(now=time.time()) == 0
    old = time.time() - (attach.KEEP_DAYS + 1) * 86400
    os.utime(path, (old, old))
    assert attach.cleanup() == 1
    assert attach.path_of(a) is None and attach.image_paths([a]) == []
    assert "보관 기간이 지나" in attach.prompt_text([a])


# --- the chat with files ---------------------------------------------------------------------------


def answer(**over) -> dict:
    data = {"reply": "확인했어요.", "values": [], "answers": [], "ask": None, "open": None, "records": [],
            "build": None, "finish": None, "lookup": None, "actions": []}
    data.update(over)
    return data


def test_photos_go_to_the_model_and_what_it_read_there_is_marked(me_conn):
    files = attach.save(1, [("고지서.jpg", JPEG)])
    turn_id = chat_repo.create_chat_turn(me_conn, "이거 내 정보에 넣어줘", files)
    fp = FakeProvider({"chat": answer(values=[
        {"field": "houses_owned", "value_json": "0", "quote": "무주택 세대주 확인서"}])})
    assert chat.process_next(fp)
    call = fp.calls[0]
    assert call["images"] == [attach.path_of(files[0])]
    assert "[첨부 1] 사진 고지서.jpg" in call["prompt"]
    turn = chat_repo.get_chat_turn(me_conn, turn_id)
    assert turn["attachments"][0]["name"] == "고지서.jpg"
    [v] = turn["reply"]["values"]
    assert v["field"] == "houses_owned" and v["from_photo"] is True


def test_without_a_photo_a_quote_must_still_be_found(me_conn):
    files = attach.save(1, [("bill.pdf", tiny_pdf(BILL))])
    turn_id = chat_repo.create_chat_turn(me_conn, "", files)
    fp = FakeProvider({"chat": answer(values=[
        {"field": "houses_owned", "value_json": "0", "quote": "무주택 세대주 확인서"},  # nowhere: dropped
        {"field": "region_sido", "value_json": json.dumps("서울특별시"), "quote": "pay by 2026-12-31"}])})
    assert chat.process_next(fp)
    call = fp.calls[0]
    assert call["images"] == [] and "45,000 won" in call["prompt"]
    assert "(글 없이 파일만 보냄)" in call["prompt"]
    [v] = chat_repo.get_chat_turn(me_conn, turn_id)["reply"]["values"]
    assert v["field"] == "region_sido" and "from_photo" not in v  # found in the document


def test_earlier_files_show_in_the_history_by_name(me_conn):
    files = attach.save(1, [("일정표.jpg", JPEG)])
    chat_repo.create_chat_turn(me_conn, "이거 봐줘", files)
    fp = FakeProvider({"chat": answer()})
    assert chat.process_next(fp)
    chat_repo.create_chat_turn(me_conn, "아까 그거 고마워")
    assert chat.process_next(fp)
    assert "사용자: 이거 봐줘 (사진 일정표.jpg 첨부)" in fp.calls[1]["prompt"]
    assert fp.calls[1]["images"] == []  # earlier photos are not sent again

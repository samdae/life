"""Looking up app records beyond the chat prompt (life.assistant.chat.lookup): every record of every app the
member sees, in any state, counted in code, read in parts, searched wider before asking."""

from __future__ import annotations

from life.tools.appkit.spec import validate_spec
from life.core import family as family_repo
from life.tools.appkit import repo as app_repo
from life.assistant.chat import repo as chat_repo
from life.core.llm.fake import FakeProvider
from life.assistant.chat import chat, lookup


def f(key, label, type_, *, options=(), required=False):
    return {"key": key, "label": label, "type": type_, "options": list(options), "required": required, "unit": ""}


def ledger(name="가계부") -> dict:
    return validate_spec({
        "name": name, "icon": "💰", "description": "",
        "collections": [{"key": "spend", "label": "지출", "single": False, "fields": [
            f("day", "날짜", "date", required=True), f("amount", "금액", "money", required=True),
            f("category", "분류", "choice", options=["식비", "교통", "병원비"]), f("memo", "메모", "text")]}],
        "links": [],
    })


def notes(**over) -> dict:
    return {"reply": "", "found": False, "notes": "", **over}


def chat_answer(**over) -> dict:
    data = {"reply": "기록을 찾아볼게요.", "values": [], "answers": [], "ask": None, "open": None, "records": [],
            "build": None, "finish": None, "lookup": None, "actions": []}
    data.update(over)
    return data


def want(app_ids=(), words=(), date_from=None, date_to=None) -> dict:
    return {"app_ids": list(app_ids), "words": list(words), "date_from": date_from, "date_to": date_to}


def spend(conn, app_id, day, amount, category="식비", memo=""):
    return app_repo.add_record(conn, app_id, {"day": day, "amount": amount, "category": category, "memo": memo},
                              "spend")


def test_clean_request():
    assert lookup.clean_request(None) is None
    got = lookup.clean_request({"app_ids": [3, True, "4", 3], "words": [" 스드메 ", "", "스드메", 7],
                                "date_from": "2026-12-31", "date_to": "2026-01-01"})
    assert got == {"app_ids": [3], "words": ["스드메"], "date_from": "2026-01-01", "date_to": "2026-12-31"}
    assert lookup.clean_request({"date_from": "12월"})["date_from"] is None


def test_search_reads_every_record_of_every_state_and_counts_in_code(me_conn):
    active = app_repo.create_app(me_conn, ledger())
    for i in range(1, 41):  # more than the chat prompt shows
        spend(me_conn, active, f"2026-{(i % 3) + 10:02d}-{(i % 27) + 1:02d}", 1000 * i,
              "식비" if i % 2 else "교통", "점심" if i == 7 else "")
    old = app_repo.create_app(me_conn, ledger("작년 가계부"))
    spend(me_conn, old, "2025-03-02", 55000, "병원비", "치과")
    app_repo.set_app_status(me_conn, old, "archived")
    app_repo.delete_app(me_conn, old)

    found = lookup.search(me_conn, [], [], None, None)
    assert found["scanned"] == 41 and found["matched"] == 41
    totals = lookup.totals_text(found)
    assert "맞는 기록 40건 / 이 묶음 전체 40건" in totals and "금액 820,000원(40건)" in totals
    assert "달마다: 2026-12" in totals and "식비 20건 금액 400,000원(20건)" in totals
    assert "작년 가계부 (지운 앱)" in totals and "금액 55,000원(1건)" in totals

    found = lookup.search(me_conn, [], ["치과"], None, None)
    assert found["matched"] == 1 and found["groups"][0]["app"]["id"] == old
    found = lookup.search(me_conn, [active], [], "2026-11-01", "2026-11-30")
    assert found["matched"] == len([i for i in range(1, 41) if (i % 3) + 10 == 11])
    line = lookup.record_line(found["groups"][0]["app"], found["groups"][0]["coll"], found["groups"][0]["records"][0], {})
    assert line.startswith("#") and "[가계부 · 지출]" in line and "날짜 2026-11-" in line


def test_the_chat_prompt_carries_totals_over_all_records(me_conn):
    app_id = app_repo.create_app(me_conn, ledger())
    for i in range(1, 36):
        spend(me_conn, app_id, f"2026-12-{(i % 28) + 1:02d}", 1000)
    fp = FakeProvider({"chat": chat_answer(reply="네.")})
    chat_repo.create_chat_turn(me_conn, "가계부 얼마 썼어?")
    assert chat.process_next(fp) is True
    prompt = fp.calls[0]["prompt"]
    assert "전체 합계(코드가 셈, 35건): 금액 35,000원(35건)" in prompt and "기록 35건 중 최근 30건" in prompt


def test_a_lookup_answers_from_every_record(me_conn):
    app_id = app_repo.create_app(me_conn, ledger())
    for i in range(1, 50):
        spend(me_conn, app_id, f"2026-0{(i % 9) + 1}-10", 1000, memo="커피" if i == 3 else "")
    fp = FakeProvider({"chat": chat_answer(lookup=want([app_id], ["커피"])),
                       "lookup": notes(reply="3월 10일에 커피로 1,000원 썼어요. (가계부)", found=True)})
    chat_repo.create_chat_turn(me_conn, "커피 언제 마셨지?")
    assert chat.process_next(fp) is True
    turn = chat_repo.list_chat_turns(me_conn, limit=1)[0]
    assert turn["status"] == "done" and turn["reply"]["reply"] == "3월 10일에 커피로 1,000원 썼어요. (가계부)"
    info = turn["reply"]["lookup"]
    assert info["found"] is True and info["matched"] == 1 and info["scanned"] == 49 and info["wide"] is False
    prompt = fp.calls[1]["prompt"]
    assert fp.calls[1]["task"] == "lookup" and "할 일: 답하기" in prompt and "메모 커피" in prompt
    assert "뒤진 기록 49건 중 맞는 기록 1건" in prompt


def test_nothing_found_searches_wider_before_asking(me_conn):
    ledger_id = app_repo.create_app(me_conn, ledger())
    spend(me_conn, ledger_id, "2026-05-01", 30000, memo="꽃다발")
    other = app_repo.create_app(me_conn, ledger("선물 기록"))
    spend(me_conn, other, "2026-05-02", 70000, memo="반지")

    # 1. the app it guessed has no 반지; 2. every app with the same word finds it
    fp = FakeProvider({"chat": chat_answer(lookup=want([ledger_id], ["반지"])),
                       "lookup": notes(reply="5월 2일 선물 기록에 반지 70,000원이 있어요.", found=True)})
    chat_repo.create_chat_turn(me_conn, "반지 얼마였지?")
    chat.process_next(fp)
    turn = chat_repo.list_chat_turns(me_conn, limit=1)[0]
    assert turn["reply"]["lookup"]["wide"] is True and turn["reply"]["lookup"]["apps"] == ["선물 기록"]
    assert len([c for c in fp.calls if c["task"] == "lookup"]) == 1  # the empty search cost no call

    # nothing anywhere: every record of every app is read, then the member is asked
    fp = FakeProvider({"chat": chat_answer(lookup=want([ledger_id], ["자동차"])),
                       "lookup": notes(reply="모든 앱 기록에서 자동차를 못 찾았어요. 어느 앱에 적으셨어요?")})
    chat_repo.create_chat_turn(me_conn, "자동차 보험 얼마 냈지?")
    chat.process_next(fp)
    turn = chat_repo.list_chat_turns(me_conn, limit=1)[0]
    reads = [c for c in fp.calls if c["task"] == "lookup"]
    assert len(reads) == 1 and "꽃다발" in reads[0]["prompt"] and "반지" in reads[0]["prompt"]
    assert turn["reply"]["reply"].endswith("어느 앱에 적으셨어요?") and turn["reply"]["lookup"]["found"] is False


def test_no_records_at_all(me_conn):
    fp = FakeProvider({"chat": chat_answer(lookup=want())})
    chat_repo.create_chat_turn(me_conn, "작년에 뭐 했지?")
    chat.process_next(fp)
    assert chat_repo.list_chat_turns(me_conn, limit=1)[0]["reply"]["reply"] == lookup.NO_RECORDS


def test_many_records_are_read_in_parts(me_conn, monkeypatch):
    monkeypatch.setattr(lookup, "CHUNK_CHARS", 2_000)
    app_id = app_repo.create_app(me_conn, ledger())
    for i in range(1, 121):
        spend(me_conn, app_id, f"2026-{(i % 12) + 1:02d}-01", 1000 * i, memo=f"기록{i}")

    def read(prompt, files):
        if "할 일: 메모하기" in prompt:
            return notes(found="기록77 " in prompt or "기록77)" in prompt, notes="#77 기록77 77,000원")
        return notes(reply="77,000원 쓴 건 기록77이에요.", found="#77 기록77" in prompt)

    fp = FakeProvider({"chat": chat_answer(lookup=want([app_id])), "lookup": read})
    chat_repo.create_chat_turn(me_conn, "7만7천원 쓴 거 뭐였지?")
    chat.process_next(fp)
    turn = chat_repo.list_chat_turns(me_conn, limit=1)[0]
    parts = [c for c in fp.calls if c["task"] == "lookup" and "할 일: 메모하기" in c["prompt"]]
    assert len(parts) > 3 and all("부분)" in c["prompt"] for c in parts)
    final = [c for c in fp.calls if c["task"] == "lookup" and "할 일: 답하기" in c["prompt"]][-1]
    assert "부분에서 모은 메모" in final["prompt"] and "#77 기록77" in final["prompt"]
    assert turn["reply"]["reply"] == "77,000원 쓴 건 기록77이에요." and turn["reply"]["lookup"]["calls"] == len(parts) + 1


def test_a_failed_lookup_keeps_the_rest_of_the_turn(me_conn):
    app_id = app_repo.create_app(me_conn, ledger())
    spend(me_conn, app_id, "2026-05-01", 1000)
    fp = FakeProvider({"chat": chat_answer(lookup=want([app_id])), "lookup": RuntimeError("한도")})
    chat_repo.create_chat_turn(me_conn, "5월에 얼마 썼지?")
    chat.process_next(fp)
    turn = chat_repo.list_chat_turns(me_conn, limit=1)[0]
    assert turn["status"] == "done" and turn["reply"]["reply"] == chat.LOOKUP_FAILED


def test_a_member_never_looks_up_another_members_private_app(life_home, me_conn):
    from life.core.db.conn import connect_member
    wife = family_repo.add_member(me_conn, "아내")
    private = app_repo.create_app(me_conn, ledger("내 비밀 장부"))
    spend(me_conn, private, "2026-05-01", 990000, memo="비밀메모")
    app_repo.set_app_status(me_conn, private, "archived")
    app_repo.delete_app(me_conn, private)
    shared = app_repo.create_app(me_conn, ledger("우리 가계부"), shared=True)
    spend(me_conn, shared, "2026-05-01", 12000, memo="장보기")

    her = connect_member(wife)
    try:
        found = lookup.search(her, [private, shared], [], None, None)
        assert [g["app"]["id"] for g in found["groups"]] == [shared] and found["scanned"] == 1
        assert lookup.search(her, [], ["비밀메모"], None, None)["matched"] == 0
        fp = FakeProvider({"lookup": notes(reply="못 찾았어요.")})
        out = lookup.run(her, want([private], ["비밀메모"]), question="비밀메모 뭐였지?", history="없음", provider=fp)
        assert all("비밀" not in c["prompt"].replace("비밀메모 뭐였지?", "") for c in fp.calls)
        assert out["found"] is False
    finally:
        her.close()

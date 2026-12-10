"""The benefit.* actions (life/apps/benefits/actions.py). Every test runs twice with the same expectations:
through the action's screen route, and the way the chat runs it (actions.run(..., source="chat"))."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest

from life.apps.benefits import actions as benefit_actions  # noqa: F401 - registers the actions
from life.apps.benefits import runner
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import runs as runs_repo
from life.core import actions, auth
from life.core import family as family_repo
from life.core.actions import ActionError
from life.core.config import today_local
from life.core.context import Ctx
from life.core.db.conn import connect_member
from life.core.profile import repo as profile_repo
from tests.support.web import XLIFE

KEYS = ("benefit.answer", "benefit.dismiss_question", "benefit.kind_hide", "benefit.run", "benefit.state")
WIFE_PASSWORD = "her own long password"


def _request(key: str, args: dict) -> tuple[str, dict | None]:
    """The request the screen sends for the same thing: (address, JSON body)."""
    if key == "benefit.state":
        body = {k: v for k, v in args.items() if k != "item_id"}
        if body.get("state") == "clear":
            body["state"] = None
        if body.get("until") == "":
            body["until"] = None
        return f"/api/items/{args['item_id']}/state", body
    if key == "benefit.kind_hide":
        return f"/api/kinds/{args['kind']}", {"hidden": args["hidden"]}
    if key == "benefit.answer":
        return f"/api/questions/{args['question_id']}/answer", args["answer"]
    if key == "benefit.dismiss_question":
        return f"/api/questions/{args['question_id']}/dismiss", None
    assert key == "benefit.run"
    return "/api/run", ({"steps": args["steps"]} if "steps" in args else None)


@pytest.fixture(params=["route", "chat"])
def do(request, me_conn, policy_conn):
    """do(key, args) -> (status, answer), as the admin (member 1). A refusal reads (status, {"error": message})
    both ways."""
    if request.param == "route":
        client = request.getfixturevalue("client")

        def through_route(key, args):
            url, body = _request(key, args)
            r = client.post(url, json=body, headers=XLIFE)
            return r.status_code, r.json()

        return through_route

    def through_chat(key, args):
        ctx = Ctx(me=me_conn, member_id=1, is_admin=True, _policy=policy_conn)
        try:
            return 200, actions.run(ctx, key, args, source="chat")
        except ActionError as exc:
            return exc.status, {"error": exc.message}

    return through_chat


def _ctx(me_conn, policy_conn, *, is_admin=True) -> Ctx:
    return Ctx(me=me_conn, member_id=1, is_admin=is_admin, _policy=policy_conn)


def _day(days: int) -> str:
    return (today_local() + timedelta(days=days)).isoformat()


# --- what is registered ---------------------------------------------------------------------------


def test_the_five_actions_are_registered_for_a_card_with_words_for_the_model(me_conn, policy_conn):
    rows = {row["key"]: row for row in actions.catalog(_ctx(me_conn, policy_conn)) if row["key"].startswith("benefit.")}
    assert sorted(rows) == list(KEYS)
    for key, row in rows.items():
        act = actions.get(key)
        assert row["confirm"] == "card" and row["label"] and row["help"], key
        assert act.describe is not None and act.chat and not act.secret, key
        assert all(p["description"] for p in row["params"].values()), key
    assert {n for n, p in rows["benefit.state"]["params"].items() if p["required"]} == {"item_id", "state"}


# --- benefit.state --------------------------------------------------------------------------------


def test_state_done_then_cleared(do, me_conn, seeded):
    item_id = seeded["item_id"]
    assert do("benefit.state", {"item_id": item_id, "state": "done"}) == \
        (200, {"ok": True, "snooze_until": None, "until": None})
    assert benefit_repo.get_item_states(me_conn)[item_id]["state"] == "done"
    assert do("benefit.state", {"item_id": item_id, "state": "clear"}) == \
        (200, {"ok": True, "snooze_until": None, "until": None})
    assert item_id not in benefit_repo.get_item_states(me_conn)


def test_state_later_snoozes_a_week_or_the_days_given(do, me_conn, seeded):
    item_id = seeded["item_id"]
    assert do("benefit.state", {"item_id": item_id, "state": "later"}) == \
        (200, {"ok": True, "snooze_until": _day(7), "until": None})
    assert do("benefit.state", {"item_id": item_id, "state": "later", "snooze_days": 3}) == \
        (200, {"ok": True, "snooze_until": _day(3), "until": None})
    state = benefit_repo.get_item_states(me_conn)[item_id]
    assert (state["state"], state["snooze_until"]) == ("later", _day(3))


def test_state_done_comes_back_after_again_days(do, me_conn, seeded):
    item_id = seeded["item_id"]
    assert do("benefit.state", {"item_id": item_id, "state": "done", "again_days": 330}) == \
        (200, {"ok": True, "snooze_until": None, "until": _day(330)})
    assert benefit_repo.get_item_states(me_conn)[item_id]["until_day"] == _day(330)
    # the other states do not read it
    assert do("benefit.state", {"item_id": item_id, "state": "ignored", "again_days": 330}) == \
        (200, {"ok": True, "snooze_until": None, "until": None})


def test_state_using_keeps_the_last_day(do, me_conn, seeded):
    item_id = seeded["item_id"]
    match_id = benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h",
                                       verdict="해당", stage="llm", why="해당돼요")
    benefit_repo.set_match_tags(me_conn, match_id, {"pattern": "repeat", "until": "2027-06-30"})
    # not said: the day the judging found
    assert do("benefit.state", {"item_id": item_id, "state": "using"}) == \
        (200, {"ok": True, "snooze_until": None, "until": "2027-06-30"})
    # a month means its last day
    assert do("benefit.state", {"item_id": item_id, "state": "using", "until": "2027-02"}) == \
        (200, {"ok": True, "snooze_until": None, "until": "2027-02-28"})
    assert benefit_repo.get_item_states(me_conn)[item_id]["until_day"] == "2027-02-28"
    # said to be none (the screen sends null, the chat an empty string)
    assert do("benefit.state", {"item_id": item_id, "state": "using", "until": ""}) == \
        (200, {"ok": True, "snooze_until": None, "until": None})
    state = benefit_repo.get_item_states(me_conn)[item_id]
    assert (state["state"], state["until_day"]) == ("using", None)


@pytest.mark.parametrize("args, status, message", [
    ({"state": "bogus"}, 400, "알 수 없는 상태예요."),
    ({"state": "later", "snooze_days": 0}, 400, "미룰 날수는 1일에서 365일 사이여야 해요."),
    ({"state": "later", "snooze_days": 366}, 400, "미룰 날수는 1일에서 365일 사이여야 해요."),
    ({"state": "done", "again_days": 731}, 400, "다시 보일 날수는 1일에서 730일 사이여야 해요."),
    ({"state": "using", "until": "내년 봄"}, 400, "끝나는 날은 2027-03-31이나 2027-03처럼 적어 주세요."),
    ({"state": "later", "snooze_days": "x"}, 400, "요청 내용을 확인해 주세요."),
    ({}, 400, "요청 내용을 확인해 주세요."),
])
def test_state_refusals(do, me_conn, seeded, args, status, message):
    item_id = seeded["item_id"]
    assert do("benefit.state", {"item_id": item_id, **args}) == (status, {"error": message})
    assert item_id not in benefit_repo.get_item_states(me_conn)


def test_state_of_an_item_that_is_not_there(do):
    assert do("benefit.state", {"item_id": 9999, "state": "done"}) == (404, {"error": "그 항목을 찾을 수 없어요."})
    # the state is checked first, as before
    assert do("benefit.state", {"item_id": 9999, "state": "bogus"}) == (400, {"error": "알 수 없는 상태예요."})


def test_state_card_names_the_item(me_conn, policy_conn, seeded):
    ctx = _ctx(me_conn, policy_conn)
    item_id = seeded["item_id"]
    card = actions.describe(ctx, "benefit.state", {"item_id": item_id, "state": "done"})
    assert card["text"] == "'월세액 세액공제' 했다고 표시" and card["confirm"] == "card"
    assert card["url"] == f"/items/{item_id}"
    texts = {state: actions.describe(ctx, "benefit.state", {"item_id": item_id, "state": state})["text"]
             for state in ("using", "ignored", "later", "clear")}
    assert texts["using"] == "'월세액 세액공제' 쓰는 중으로 표시"
    assert texts["ignored"] == "'월세액 세액공제' 관심 없음으로 표시"
    assert texts["later"].startswith("'월세액 세액공제' ") and texts["later"].endswith("까지 나중으로 미루기")
    assert texts["clear"] == "'월세액 세액공제' 표시 지우기"
    # nothing is shown for what would be refused, and nothing was kept
    for args in ({"item_id": 9999, "state": "done"}, {"item_id": item_id, "state": "bogus"}):
        with pytest.raises(ActionError):
            actions.describe(ctx, "benefit.state", args)
    assert benefit_repo.get_item_states(me_conn) == {}


# --- benefit.kind_hide ----------------------------------------------------------------------------


def test_kind_hidden_and_shown_again(do, me_conn):
    from life.apps.benefits.pipeline import classify

    assert do("benefit.kind_hide", {"kind": "other", "hidden": True}) == (200, {"ok": True, "hidden": ["other"]})
    assert do("benefit.kind_hide", {"kind": "job", "hidden": True}) == \
        (200, {"ok": True, "hidden": ["job", "other"]})
    assert do("benefit.kind_hide", {"kind": "other", "hidden": False}) == (200, {"ok": True, "hidden": ["job"]})
    assert classify.hidden_kinds(me_conn) == ["job"]


def test_kind_refusals(do, me_conn):
    from life.apps.benefits.pipeline import classify

    assert do("benefit.kind_hide", {"kind": "support", "hidden": True}) == (400, {"error": "접을 수 없는 종류예요."})
    assert do("benefit.kind_hide", {"kind": "job", "hidden": "yes"}) == (400, {"error": "요청 내용을 확인해 주세요."})
    assert classify.hidden_kinds(me_conn) == []


def test_kind_card_names_the_kind(me_conn, policy_conn):
    ctx = _ctx(me_conn, policy_conn)
    assert actions.describe(ctx, "benefit.kind_hide", {"kind": "job", "hidden": True})["text"] == \
        "'일자리' 종류는 참고로만 보기"
    assert actions.describe(ctx, "benefit.kind_hide", {"kind": "job", "hidden": False})["text"] == \
        "'일자리' 종류 다시 보기"
    with pytest.raises(ActionError):
        actions.describe(ctx, "benefit.kind_hide", {"kind": "support", "hidden": True})


# --- benefit.answer -------------------------------------------------------------------------------


def test_answer_to_a_profile_question_goes_into_the_profile(do, me_conn):
    qid = benefit_repo.open_question(me_conn, text="월세가 얼마인가요?", field_key="monthly_rent")
    status, body = do("benefit.answer", {"question_id": qid, "answer": {"value": "650,000"}})
    assert (status, body) == (200, {"ok": True, "profile_hash": profile_repo.profile_hash(me_conn)})
    assert profile_repo.get_profile(me_conn)["monthly_rent"] == 650000
    question = benefit_repo.get_question(me_conn, qid)
    assert (question["status"], question["answer"]) == ("answered", 650000)
    # once only
    assert do("benefit.answer", {"question_id": qid, "answer": {"value": 700000}}) == \
        (409, {"error": "이미 처리한 질문이에요."})
    assert profile_repo.get_profile(me_conn)["monthly_rent"] == 650000


def test_answer_takes_the_values_the_screen_sends(do, me_conn):
    yes = benefit_repo.open_question(me_conn, text="ISA가 있나요?", field_key="isa_account")
    kids = benefit_repo.open_question(me_conn, text="자녀가 태어난 해는?", field_key="children_birth_years")
    assert do("benefit.answer", {"question_id": yes, "answer": {"value": True}})[0] == 200
    assert do("benefit.answer", {"question_id": kids, "answer": {"value": []}})[0] == 200
    profile = profile_repo.get_profile(me_conn)
    assert profile["isa_account"] is True and profile["children_birth_years"] == []


def test_answer_in_words_to_a_question_about_an_item(do, me_conn, seeded):
    item_id = seeded["item_id"]
    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="불확실",
                            stage="llm", why="전입신고 여부를 몰라요")
    qid = benefit_repo.open_question(me_conn, text="전입신고를 하셨나요?", item_id=item_id)
    status, body = do("benefit.answer", {"question_id": qid, "answer": {"value": "  네, 했어요  "}})
    assert (status, body) == (200, {"ok": True, "profile_hash": profile_repo.profile_hash(me_conn)})
    assert benefit_repo.get_question(me_conn, qid)["answer"] == "네, 했어요"
    assert benefit_repo.latest_match_for_item(me_conn, item_id) is None  # judged again on the next run


@pytest.mark.parametrize("field_key, answer, message", [
    ("marital_status", {"value": "모름"}, "목록에 있는 값을 선택하세요"),
    ("marital_status", {"value": ""}, "값을 입력해 주세요. 모르면 건너뛰기를 누르세요."),
    ("marital_status", {"value": None}, "값을 입력해 주세요. 모르면 건너뛰기를 누르세요."),
    ("no_such_field", {"value": "x"}, "이 질문은 지금 답할 수 없어요. 건너뛰기를 눌러 주세요."),
    (None, {"value": "  "}, "답을 입력해 주세요."),
    (None, {"value": 3}, "답을 입력해 주세요."),
    (None, {"value": "가" * 2001}, "2000자 이내로 입력해 주세요."),
    (None, {}, "요청 내용을 확인해 주세요."),
])
def test_answer_refusals(do, me_conn, field_key, answer, message):
    qid = benefit_repo.open_question(me_conn, text="물어볼 것", field_key=field_key)
    assert do("benefit.answer", {"question_id": qid, "answer": answer}) == (400, {"error": message})
    assert benefit_repo.get_question(me_conn, qid)["status"] == "open"


def test_answer_to_a_question_that_is_not_there(do):
    assert do("benefit.answer", {"question_id": 999, "answer": {"value": "x"}}) == \
        (404, {"error": "그 질문을 찾을 수 없어요."})


def test_answer_card_names_the_question(me_conn, policy_conn):
    ctx = _ctx(me_conn, policy_conn)
    qid = benefit_repo.open_question(me_conn, text="월세가 얼마인가요?", field_key="monthly_rent")
    card = actions.describe(ctx, "benefit.answer", {"question_id": qid, "answer": {"value": "650,000"}})
    assert card["text"] == "질문 '월세가 얼마인가요?'에 답하기: 650000" and card["url"] == "/questions"
    with pytest.raises(ActionError) as caught:
        actions.describe(ctx, "benefit.answer", {"question_id": qid, "answer": {"value": "많이"}})
    assert caught.value.status == 400
    assert benefit_repo.get_question(me_conn, qid)["status"] == "open"


# --- benefit.dismiss_question ---------------------------------------------------------------------


def test_dismiss_question(do, me_conn):
    qid = benefit_repo.open_question(me_conn, text="월세가 얼마인가요?", field_key="monthly_rent")
    assert do("benefit.dismiss_question", {"question_id": qid}) == (200, {"ok": True})
    assert benefit_repo.get_question(me_conn, qid)["status"] == "dismissed"
    assert do("benefit.dismiss_question", {"question_id": 999}) == (404, {"error": "그 질문을 찾을 수 없어요."})


def test_dismiss_card_names_the_question(me_conn, policy_conn):
    ctx = _ctx(me_conn, policy_conn)
    qid = benefit_repo.open_question(me_conn, text="월세가 얼마인가요?", field_key="monthly_rent")
    assert actions.describe(ctx, "benefit.dismiss_question", {"question_id": qid})["text"] == \
        "질문 '월세가 얼마인가요?' 건너뛰기"
    with pytest.raises(ActionError):
        actions.describe(ctx, "benefit.dismiss_question", {"question_id": 999})


# --- benefit.run ----------------------------------------------------------------------------------


@pytest.fixture
def runs(monkeypatch):
    """The steps of every run the runner starts, instead of the real daily run."""
    seen = []
    monkeypatch.setattr(runner, "run_daily", seen.append)
    yield seen
    _join()


def _join():
    thread = runner.thread()
    if thread is not None:
        thread.join(5)


def test_run_starts_the_daily_run_in_the_background(do, runs):
    assert do("benefit.run", {"steps": ["point", "match", "brief"]}) == (200, {"started": True})
    _join()
    assert runs == [["point", "match", "brief"]]
    assert do("benefit.run", {}) == (200, {"started": True})
    _join()
    assert runs[-1] is None  # every step


def test_run_is_not_started_while_one_is_going(do, me_conn, runs, monkeypatch):
    # a run of another process, by its row
    run_id = runs_repo.start_run(me_conn, "daily")
    assert do("benefit.run", {}) == (200, {"started": False})
    runs_repo.finish_run(me_conn, run_id, status="ok", stats={})
    # the one started here before, by its thread
    release = threading.Event()
    monkeypatch.setattr(runner, "run_daily", lambda steps: release.wait(5))
    assert do("benefit.run", {}) == (200, {"started": True})
    assert do("benefit.run", {}) == (200, {"started": False})
    release.set()
    _join()
    assert runs == []


@pytest.mark.parametrize("steps, message", [
    (["collect", "bogus"], "실행할 단계를 확인해 주세요."),
    ([], "실행할 단계를 확인해 주세요."),
    ([1], "실행할 단계를 확인해 주세요."),
    ("match", "요청 내용을 확인해 주세요."),
])
def test_run_refuses_unknown_steps(do, runs, steps, message):
    assert do("benefit.run", {"steps": steps}) == (400, {"error": message})
    assert runs == []


def test_a_failing_run_is_only_logged(do, monkeypatch):
    def boom(steps):
        raise RuntimeError("boom")

    monkeypatch.setattr(runner, "run_daily", boom)
    assert do("benefit.run", {}) == (200, {"started": True})
    _join()
    assert not runner.thread().is_alive()


@pytest.fixture
def wife(life_home, me_conn, password_set):
    """A second member, not an admin, with a password of her own."""
    member_id = family_repo.add_member(me_conn, "아내")
    auth.set_password(me_conn, WIFE_PASSWORD, member_id)
    connect_member(member_id).close()
    return member_id


def test_run_is_for_the_admin_through_the_route(anon_client, wife, runs):
    r = anon_client.post("/login", data={"member": str(wife), "password": WIFE_PASSWORD}, follow_redirects=False)
    assert r.status_code == 303
    r = anon_client.post("/api/run", json={}, headers=XLIFE)
    assert (r.status_code, r.json()) == (403, {"error": "관리자만 할 수 있어요."})
    assert runs == []


def test_run_is_for_the_admin_through_the_chat(wife, policy_conn, runs):
    me = connect_member(wife)
    try:
        ctx = Ctx(me=me, member_id=wife, is_admin=False, _policy=policy_conn)
        with pytest.raises(ActionError) as caught:
            actions.run(ctx, "benefit.run", {}, source="chat")
        assert (caught.value.status, caught.value.message) == (403, "관리자만 할 수 있어요.")
        with pytest.raises(ActionError) as caught:  # and no card is shown for it
            actions.describe(ctx, "benefit.run", {})
        assert caught.value.status == 403
    finally:
        me.close()
    assert runs == []


def test_run_card_names_the_steps(me_conn, policy_conn):
    ctx = _ctx(me_conn, policy_conn)
    assert actions.describe(ctx, "benefit.run", {})["text"] == "매일 실행을 지금 시작 (모든 단계)"
    assert actions.describe(ctx, "benefit.run", {"steps": ["match", "brief"]})["text"] == \
        "매일 실행을 지금 시작 (해당 여부 판정, 브리핑 만들기)"
    with pytest.raises(ActionError):
        actions.describe(ctx, "benefit.run", {"steps": ["bogus"]})


def test_a_run_that_did_not_start_is_said_in_the_chat(me_conn, policy_conn):
    ctx = _ctx(me_conn, policy_conn)
    assert actions.outcome(ctx, "benefit.run", {}, {"started": True}) == {}
    assert actions.outcome(ctx, "benefit.run", {}, {"started": False}) == {
        "text": "이미 돌고 있어서 새로 시작하지 않았어요."}

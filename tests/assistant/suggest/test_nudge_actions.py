"""먼저 말 거는 비서: its three actions (life/assistant/suggest/actions.py). Each is done twice here:
through its address, as the screen's button does, and through life.core.actions as the chat does."""

from __future__ import annotations

import pytest

from life.assistant.suggest import actions as suggest_actions
from life.assistant.suggest import prefs, repo
from life.core import actions, config
from life.core.actions import ActionError
from life.core.context import Ctx

from tests.support.web import XLIFE

IDEA = {"kind": "app_idea", "topic": "app:장보기", "title": "장보기 앱 만들어 드릴까요?", "body": "자주 사는 걸 기억해요.",
        "why": "장보기를 두 번 부탁하셔서", "say": "장보기 앱 만들어줘", "score": 0.8}
NEWS = {"kind": "interest_news", "topic": "news:캠핑", "title": "겨울 캠핑장 예약 열려", "body": "'캠핑' 새 소식이에요.",
        "url": "https://news.example/1", "score": 0.7}
ALL_KINDS = ["app_idea", "shared_app", "interest_news"]


def bundle(conn, *items):
    return repo.save(conn, day=config.today_local().isoformat(), kind="bundle", intro="민수님, 찾아온 게 있어요.",
                     items=list(items))


def chat(conn, key, args=None, **more):
    """As the chat runs an action the member agreed to."""
    return actions.run(Ctx(me=conn, member_id=1), key, args, source="chat", **more)


def card(conn, key, args=None):
    """What the chat's card says before anything is done."""
    return actions.describe(Ctx(me=conn, member_id=1), key, args)


def refused(conn, key, args=None) -> tuple[int, str]:
    with pytest.raises(ActionError) as caught:
        chat(conn, key, args)
    return caught.value.status, caught.value.message


def test_the_chat_is_offered_the_three_with_what_to_put_in(me_conn):
    rows = {row["key"]: row for row in actions.catalog(Ctx(me=me_conn, member_id=1))}
    for key in ("prefs.nudge", "nudge.react", "nudge.less"):
        assert rows[key]["confirm"] == "card" and rows[key]["help"] and "screen_only" not in rows[key]
        assert all(p["description"] for p in rows[key]["params"].values())
    assert rows["prefs.nudge"]["params"]["level"]["choices"] == ["off", "sometimes", "normal", "often"]
    assert rows["nudge.react"]["params"]["reaction"]["choices"] == ["acted", "liked", "dismissed"]
    assert rows["nudge.react"]["params"]["item_id"]["required"] and not rows["nudge.less"]["params"]["nudge_id"]["required"]
    for kind in ALL_KINDS:  # the kinds are named for the model; the two that went are not
        assert kind in rows["prefs.nudge"]["params"]["kinds"]["description"]
    assert "benefit" not in str(rows["prefs.nudge"]) and "app_care" not in str(rows["prefs.nudge"])


# --- prefs.nudge -----------------------------------------------------------------------------------


def test_how_often_is_set_by_the_screen_and_by_the_chat(client, me_conn):
    r = client.post("/api/prefs/nudge", json={"level": "often"}, headers=XLIFE)
    assert r.json() == {"ok": True, "level": "often", "kinds": ALL_KINDS}
    assert prefs.level_of(me_conn) == "often"

    assert card(me_conn, "prefs.nudge", {"level": "sometimes"})["text"] == (
        "비서가 먼저 찾아오는 횟수를 '가끔'(일주일에 2번까지)(으)로 바꿔요.")
    assert prefs.level_of(me_conn) == "often"  # the card does nothing yet
    assert chat(me_conn, "prefs.nudge", {"level": "sometimes"}) == {"ok": True, "level": "sometimes",
                                                                    "kinds": ALL_KINDS}
    assert prefs.level_of(me_conn) == "sometimes"
    assert 'value="sometimes" checked' in client.get("/settings").text

    assert card(me_conn, "prefs.nudge", {"level": "off"})["text"] == "비서가 먼저 말을 걸지 않게 꺼요."
    assert chat(me_conn, "prefs.nudge", {"level": "off"})["level"] == "off"


def test_what_it_brings_is_set_whole_by_the_screen_and_one_by_one_by_the_chat(client, me_conn):
    r = client.post("/api/prefs/nudge", json={"kinds": ["app_idea", "interest_news"]}, headers=XLIFE)
    assert r.json()["kinds"] == ["app_idea", "interest_news"]

    text = card(me_conn, "prefs.nudge", {"remove": ["interest_news"], "add": ["shared_app"]})["text"]
    assert text == "비서가 가져올 것을 '새 앱 아이디어, 가족이 만든 앱'(으)로 정해요."
    assert chat(me_conn, "prefs.nudge", {"remove": ["interest_news"], "add": ["shared_app"]})["kinds"] == [
        "app_idea", "shared_app"]
    assert prefs.kinds_of(me_conn) == ["app_idea", "shared_app"]
    assert chat(me_conn, "prefs.nudge", {"kinds": ["interest_news"]})["kinds"] == ["interest_news"]
    # a kind that was taken out is dropped, by either way in
    assert chat(me_conn, "prefs.nudge", {"add": ["benefit", "app_idea"]})["kinds"] == ["app_idea", "interest_news"]
    assert "모두 꺼요" in card(me_conn, "prefs.nudge", {"kinds": []})["text"]
    assert chat(me_conn, "prefs.nudge", {"kinds": []})["kinds"] == []
    page = client.get("/settings").text
    assert page.count('name="nudge_kind"') == 3 and 'name="nudge_kind" value="app_idea" checked' not in page


def test_the_intro_is_answered_by_its_button_and_by_a_sentence(client, me_conn):
    first = repo.save(me_conn, day=config.today_local().isoformat(), kind="intro", intro="먼저 찾아와도 될까요?",
                      items=[])
    r = client.post("/api/prefs/nudge", json={"level": "normal", "nudge_id": first}, headers=XLIFE)
    assert r.json()["level"] == "normal" and repo.get_nudge(me_conn, first)["answered_at"]

    second = repo.save(me_conn, day=config.today_local().isoformat(), kind="intro", intro="먼저 찾아와도 될까요?",
                       items=[])
    assert chat(me_conn, "prefs.nudge", {"level": "off", "nudge_id": second})["level"] == "off"
    assert repo.get_nudge(me_conn, second)["answered_at"] and prefs.level_of(me_conn) == "off"
    # a number that is no intro's only sets the level (as the address always did)
    assert client.post("/api/prefs/nudge", json={"level": "often", "nudge_id": "x"}, headers=XLIFE).json()["level"] == "often"
    assert chat(me_conn, "prefs.nudge", {"level": "normal", "nudge_id": 999})["level"] == "normal"


def test_a_wrong_choice_is_refused_in_the_same_words_and_saves_nothing(client, me_conn):
    for body, message in (({}, "바꿀 것이 없어요."), ({"nudge_id": 3}, "바꿀 것이 없어요."),
                          ({"level": "loud"}, "비서 설정을 알 수 없어요."), ({"level": ["often"]}, "비서 설정을 알 수 없어요."),
                          ({"kinds": "app_idea"}, "비서 설정을 알 수 없어요."), ({"kinds": ["spam"]}, "비서 설정을 알 수 없어요."),
                          ({"level": "often", "kinds": ["spam"]}, "비서 설정을 알 수 없어요.")):
        r = client.post("/api/prefs/nudge", json=body, headers=XLIFE)
        assert (r.status_code, r.json()) == (400, {"error": message}), body
    assert refused(me_conn, "prefs.nudge", {}) == (400, "바꿀 것이 없어요.")
    assert refused(me_conn, "prefs.nudge", {"kinds": ["spam"]}) == (400, "비서 설정을 알 수 없어요.")
    assert refused(me_conn, "prefs.nudge", {"remove": ["spam"]}) == (400, "비서 설정을 알 수 없어요.")
    assert refused(me_conn, "prefs.nudge", {"level": "often", "add": [{"kind": "app_idea"}]})[0] == 400
    assert refused(me_conn, "prefs.nudge", {"level": "loud"})[0] == 400       # not one of the choices
    assert refused(me_conn, "prefs.nudge", {"level": "often", "loud": True})[0] == 400  # a name it does not take
    with pytest.raises(ActionError):
        card(me_conn, "prefs.nudge", {})
    assert prefs.level_of(me_conn) == "normal" and prefs.kinds_of(me_conn) == ALL_KINDS  # nothing was saved
    # the function itself does not trust its caller either
    with pytest.raises(ActionError) as caught:
        suggest_actions.set_nudge_prefs(Ctx(me=me_conn, member_id=1), level="loud")
    assert caught.value.message == "비서 설정을 알 수 없어요."


# --- nudge.react -----------------------------------------------------------------------------------


def test_an_item_is_answered_by_its_button_and_by_a_sentence(client, me_conn):
    nudge_id = bundle(me_conn, IDEA, NEWS)
    idea, news = (it["id"] for it in repo.get_nudge(me_conn, nudge_id)["items"])
    r = client.post(f"/api/nudges/items/{idea}/react", json={"reaction": "liked"}, headers=XLIFE)
    assert r.json() == {"ok": True, "reaction": "liked"}
    assert repo.get_item(me_conn, idea)["reaction"] == "liked"

    about = card(me_conn, "nudge.react", {"item_id": news, "reaction": "dismissed"})
    assert about["text"] == ("비서가 가져온 '겨울 캠핑장 예약 열려'에 '관심 없어요'라고 답해요. "
                             "한 달 동안 이 주제는 가져오지 않아요.")
    assert about["confirm"] == "card" and repo.get_item(me_conn, news)["reaction"] is None
    assert chat(me_conn, "nudge.react", {"item_id": news, "reaction": "dismissed"}) == {"ok": True,
                                                                                    "reaction": "dismissed"}
    assert repo.get_item(me_conn, news)["reaction"] == "dismissed"
    assert repo.muted_topics(me_conn, config.today_local()) == {"news:캠핑"}
    assert repo.get_nudge(me_conn, nudge_id)["answered_at"]
    assert "하기로 한 것으로" in card(me_conn, "nudge.react", {"item_id": idea, "reaction": "acted"})["text"]


def test_an_answer_takes_a_step_of_less_often_back_by_either_way(client, me_conn):
    nudge_id = bundle(me_conn, IDEA, NEWS)
    idea, news = (it["id"] for it in repo.get_nudge(me_conn, nudge_id)["items"])
    prefs.step_less(me_conn)
    prefs.step_less(me_conn)
    client.post(f"/api/nudges/items/{idea}/react", json={"reaction": "acted"}, headers=XLIFE)
    assert prefs.less_steps(me_conn) == 1
    chat(me_conn, "nudge.react", {"item_id": news, "reaction": "liked"})
    assert prefs.less_steps(me_conn) == 0


def test_an_answer_to_nothing_or_in_no_known_word_is_refused(client, me_conn):
    nudge_id = bundle(me_conn, IDEA)
    item = repo.get_nudge(me_conn, nudge_id)["items"][0]["id"]
    r = client.post(f"/api/nudges/items/{item}/react", json={"reaction": "loved"}, headers=XLIFE)
    assert (r.status_code, r.json()) == (400, {"error": "반응을 알 수 없어요."})
    assert client.post(f"/api/nudges/items/{item}/react", headers=XLIFE).json() == {"error": "반응을 알 수 없어요."}
    r = client.post("/api/nudges/items/999/react", json={"reaction": "liked"}, headers=XLIFE)
    assert (r.status_code, r.json()) == (404, {"error": "찾지 못했어요."})
    assert refused(me_conn, "nudge.react", {"item_id": 999, "reaction": "liked"}) == (404, "찾지 못했어요.")
    assert refused(me_conn, "nudge.react", {"item_id": item, "reaction": "loved"})[0] == 400
    assert refused(me_conn, "nudge.react", {"reaction": "liked"})[0] == 400  # which item is not said
    with pytest.raises(ActionError) as caught:
        card(me_conn, "nudge.react", {"item_id": 999, "reaction": "liked"})
    assert caught.value.status == 404
    assert repo.get_item(me_conn, item)["reaction"] is None


# --- nudge.less ------------------------------------------------------------------------------------


def test_less_often_by_the_button_and_by_a_sentence(client, me_conn):
    first = bundle(me_conn, IDEA)
    r = client.post(f"/api/nudges/{first}/less", headers=XLIFE)
    assert r.json() == {"ok": True, "cap": 1}  # the first weeks' 3, one step less
    assert prefs.less_steps(me_conn) == 1 and repo.get_nudge(me_conn, first)["answered_at"]

    second = bundle(me_conn, NEWS)
    assert card(me_conn, "nudge.less", {"nudge_id": second})["text"] == (
        "비서가 한 단계 덜 자주 찾아오게 해요. 지금은 일주일에 1번까지예요.")
    assert chat(me_conn, "nudge.less", {"nudge_id": second}) == {"ok": True, "cap": 1}
    assert prefs.less_steps(me_conn) == 2 and repo.get_nudge(me_conn, second)["answered_at"]
    assert chat(me_conn, "nudge.less") == {"ok": True, "cap": 1}  # no message named: only the step
    assert prefs.less_steps(me_conn) == 2  # two steps at most

    r = client.post("/api/nudges/999/less", headers=XLIFE)
    assert (r.status_code, r.json()) == (404, {"error": "찾지 못했어요."})
    assert refused(me_conn, "nudge.less", {"nudge_id": 999}) == (404, "찾지 못했어요.")


# --- what the chat's model reads -------------------------------------------------------------------


def test_the_chat_reads_the_numbers_the_actions_take(me_conn):
    nudge_id = bundle(me_conn, IDEA, NEWS)
    idea, news = (it["id"] for it in repo.get_nudge(me_conn, nudge_id)["items"])
    text = repo.history_text(me_conn, None)
    assert f"비서(먼저 보냄, {config.today_local().isoformat()}, 메시지 {nudge_id}): 민수님, 찾아온 게 있어요." in text
    assert f'  - (항목 {idea}) 장보기 앱 만들어 드릴까요?: 자주 사는 걸 기억해요. (해 줘 = "장보기 앱 만들어줘")' in text
    assert f"  - (항목 {news}) 겨울 캠핑장 예약 열려: '캠핑' 새 소식이에요." in text
    # an answered item says so: 해 줘 answers first and then sends its words to the chat
    repo.react(me_conn, idea, "acted")
    text = repo.history_text(me_conn, None)
    assert '(해 줘 = "장보기 앱 만들어줘") [이미 답함: 해 줘를 누름]' in text
    assert "새 소식이에요. [" not in text

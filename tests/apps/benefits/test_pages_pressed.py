"""정부 혜택's pages pressed in Chromium (ui/*.page.tsx): a card marked shows what was done and takes it
back, the item page's marking and its question box, and a judging question answered or skipped."""

from __future__ import annotations

from life.apps.benefits.repo import member as benefit_repo
from life.assistant.chat import repo as chat_repo


def press(page, selector: str) -> None:
    """A click on the first match, whether or not a fold hides it."""
    page.locator(selector).first.evaluate("el => el.click()")


def test_a_marked_card_says_what_was_done_and_the_page_holds_still(client, me_conn, seeded, seeded_briefing):
    item_id = seeded["item_id"]

    def work(page):
        press(page, f'article[data-item-id="{item_id}"] button[data-set-state="ignored"]')
        page.wait_for_selector(f'article[data-item-id="{item_id}"][data-handled]')

    html = client.use("/benefits", work)
    assert "관심 없음으로 표시했어요. 이 항목은 브리핑에서 빠져요." in html and "되돌리기" in html
    assert benefit_repo.get_item_states(me_conn)[item_id]["state"] == "ignored"


def test_taking_a_mark_back_shows_the_card_again(client, me_conn, seeded, seeded_briefing):
    item_id = seeded["item_id"]

    def work(page):
        press(page, f'article[data-item-id="{item_id}"] button[data-set-state="later"]')
        page.wait_for_selector(f'article[data-item-id="{item_id}"][data-handled]')
        assert "7일 뒤에 다시 보여드려요." in page.content()
        press(page, f'article[data-item-id="{item_id}"][data-handled] button[data-set-state="clear"]')
        page.wait_for_selector(f'article[data-item-id="{item_id}"] button[data-set-state="ignored"]')

    html = client.use("/benefits", work)
    assert "data-handled" not in html and item_id not in benefit_repo.get_item_states(me_conn)


def test_the_first_button_says_what_the_item_is(client, me_conn, seeded, seeded_briefing):
    item_id = seeded["item_id"]

    def work(page):
        press(page, f'article[data-item-id="{item_id}"] .actions button.btn-primary')
        page.wait_for_selector(f'article[data-item-id="{item_id}"][data-handled]')

    html = client.use("/benefits", work)
    assert "신청했다고 표시했어요." in html  # arrange.use_action's words for a benefit applied for once
    assert benefit_repo.get_item_states(me_conn)[item_id]["state"] == "done"


def test_the_item_page_marks_and_shows_what_the_server_says(client, me_conn, seeded):
    item_id = seeded["item_id"]

    def work(page):
        press(page, '[data-state-panel][data-item-id] button[data-set-state="later"]')
        page.locator("[data-state-text]", has_text="나중으로 미뤘어요").wait_for()

    html = client.use(f"/items/{item_id}", work)
    assert 'data-set-state="clear"' in html and "표시 지우기" in html
    assert benefit_repo.get_item_states(me_conn)[item_id]["state"] == "later"


def test_a_question_about_the_item_goes_to_ask(client, me_conn, seeded):
    item_id = seeded["item_id"]

    def work(page):
        page.fill("#ask-q", "제 경우에도 받을 수 있나요?")
        press(page, "[data-ask-form] button[type=submit]")
        page.wait_for_url("**/ask")

    client.use(f"/items/{item_id}", work)
    asks = chat_repo.list_asks(me_conn)
    assert [(a["question"], a["item_id"]) for a in asks] == [("제 경우에도 받을 수 있나요?", item_id)]


def test_a_question_is_answered_or_skipped(client, me_conn):
    rent = benefit_repo.open_question(me_conn, text="월세는 얼마인가요?", field_key="monthly_rent")
    words = benefit_repo.open_question(me_conn, text="전입신고를 하셨나요?")

    def work(page):
        card = f'[data-question-id="{rent}"]'
        press(page, f"{card} [data-answer]")  # nothing typed: said in the card
        page.locator(f"{card} > [data-error]", has_text="건너뛰기").wait_for()
        page.fill(f"#q{rent}-monthly_rent", "500,000")
        press(page, f"{card} [data-answer]")
        page.wait_for_selector(card, state="detached")  # saved, then the page again without it
        press(page, f'[data-question-id="{words}"] [data-dismiss]')
        page.wait_for_selector(f'[data-question-id="{words}"]', state="detached")

    html = client.use("/questions", work)
    assert "지금 답할 질문이 없어요" in html
    assert benefit_repo.get_question(me_conn, rent)["status"] == "answered"
    assert benefit_repo.get_question(me_conn, words)["status"] == "dismissed"

"""Rows that come and go carry data-key, so that a page refreshed in place follows a row when its
list changes (docs/impl/30-apps-benefits.md, "Templates and scripts")."""

from __future__ import annotations

from tests.support.web import has_tag

from life.apps.benefits.pipeline import classify
from life.apps.benefits.repo import member as benefit_repo
from life.apps.benefits.repo import runs as runs_repo


def test_a_question_card_carries_its_key(client, me_conn, seeded):
    first = benefit_repo.open_question(me_conn, text="월세는 얼마인가요?", field_key="monthly_rent",
                                       why="월세 공제", item_id=seeded["item_id"])
    second = benefit_repo.open_question(me_conn, text="전입신고를 하셨나요?")
    html = client.get("/questions").text
    for question_id in (first, second):
        assert f'data-question-id="{question_id}" data-key="question-{question_id}"' in html


def test_what_is_drawn_for_an_item_carries_the_items_key(client, me_conn, seeded, seeded_briefing):
    item_id = seeded["item_id"]
    key = f'data-key="benefit-{item_id}"'
    html = client.get("/benefits").text
    assert has_tag(html, "article", data_entry=True, data_item_id=str(item_id), data_key=f"benefit-{item_id}")  # a card of the briefing
    assert 'data-key="tier-' in html and 'data-key="wallet-' not in html

    benefit_repo.set_item_state(me_conn, item_id, "using")  # into the wallet
    html = client.get("/wallet").text
    assert has_tag(html, "article", data_entry=True, data_item_id=str(item_id), data_key=f"benefit-{item_id}")
    assert 'data-key="wallet-group-세금"' in html
    assert f'<li data-key="wallet-{item_id}">' in client.get("/benefits").text  # the strip above the briefing

    benefit_repo.save_match(me_conn, item_id=item_id, item_version=2, profile_hash="h", verdict="비해당",
                            stage="prefilter", why="나이 조건에 맞지 않아요", importance=3)
    assert f'<article class="list-card" {key}>' in client.get("/filtered").text


def test_the_cards_of_settings_carry_keys(client, me_conn):
    run_id = runs_repo.start_run(me_conn, "daily")
    runs_repo.finish_run(me_conn, run_id, status="ok", stats={})
    classify.set_kind_hidden(me_conn, "job", True)
    html = client.get("/settings").text
    assert f'<li data-key="run-{run_id}">' in html
    assert 'data-kind-hide="job" data-hidden="0" data-key="kind-job"' in html

"""life.core.profile.view: a profile field as the templates draw it (the partial _profile.html is
shared by the profile page and the judging questions)."""

from __future__ import annotations

import re

from life.core.profile import fields, view
from life.core.profile import repo as profile_repo


def test_the_initial_value_is_written_the_way_the_pages_script_writes_it():
    """The script compares JSON.stringify(what it reads) with data-initial: no spaces between items,
    or a list of two would always count as changed."""
    years = fields.FIELD_BY_KEY["children_birth_years"]
    got = view.field_view(years, [2015, 2019])
    assert got["initial_json"] == "[2015,2019]" and got["display"] == "2015, 2019" and not got["none_checked"]
    none = view.field_view(years, [])
    assert none["initial_json"] == "[]" and none["none_checked"]
    assert view.field_view(years, None)["initial_json"] == "null"
    words = view.field_view(fields.FIELD_BY_KEY["employment_types"], ["직장인", "프리랜서"])
    assert words["initial_json"] == '["직장인","프리랜서"]'  # as it is, not as \u escapes


def _children_input(page: str) -> str:
    return re.search(r'<input id="[^"]*children_birth_years"[^>]*>', page).group(0)


def test_no_children_draws_its_input_disabled_without_a_script(client, me_conn):
    profile_repo.set_profile_values(me_conn, {"children_birth_years": [2015, 2019]})
    page = client.get("/profile").text
    assert " disabled" not in _children_input(page) and 'data-initial="[2015,2019]"' in page
    profile_repo.set_profile_values(me_conn, {"children_birth_years": []})
    assert " disabled" in _children_input(client.get("/profile").text)

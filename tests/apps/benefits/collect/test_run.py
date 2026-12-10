import re
from datetime import date

import pytest

from life.core import config
from life.apps.benefits.collect import run as run_module
from life.apps.benefits.collect.adapters import Fetched
from life.apps.benefits.collect.run import collect_all, content_hash_for
from life.apps.benefits.collect.sources import SEED_SOURCES, seed_sources
from life.apps.benefits.repo import policy as policy_repo

NTS = "https://www.nts.go.kr"
POST_BASE = f"{NTS}/nts/na/ntt/selectNttInfo.do?mi=2201&bbsId=1028&nttSn="
DL = f"{NTS}/comm/nttFileDownload.do?fileKey="
POST_IDS = ("1356610", "1356421", "1355806", "1355774", "1355638", "1355617", "1355434", "1355405")


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(config, "today_local", lambda: date(2026, 12, 3))


@pytest.fixture
def seeded(policy_conn):
    seed_sources(policy_conn)
    return policy_conn


def press_routes(fixture_bytes, pdf_factory):
    list_url = f"{NTS}/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028"
    routes = {
        list_url: (fixture_bytes("nts_press_list1.html"), "text/html"),
        list_url + "&currPage=2": (fixture_bytes("nts_press_list2.html"), "text/html"),
        DL + "7b1302066fba15bc7fe5c129386d07c6": (pdf_factory(["press pdf"]), "application-download"),
    }
    old_key = "7b1302066fba15bc7fe5c129386d07c6"
    for sn in POST_IDS:
        key = f"{int(sn):032x}"  # every post gets its own PDF, as on the real site
        html = fixture_bytes("nts_post_1356610.html").decode("utf-8").replace(old_key, key)
        routes[POST_BASE + sn] = (html.encode("utf-8"), "text/html")
        routes[DL + key] = (pdf_factory([f"press pdf {sn}"]), "application-download")
    return routes


BOOKLET_KEY = DL + "88c482e8d69eb1653515871654a4ab42"


def guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory, html=None):
    return {
        next(s for s in SEED_SOURCES if s["key"] == "nts.yearend.guide")["url"]: (
            html or fixture_bytes("nts_guide.html"),
            "text/html",
        ),
        DL + "d68280b905b4d057a1b8ea26039cd832": (pdf_factory(["wolse"]), "application-download"),
        DL + "eb079dcdb9aedea1fe391cc9cbd9569c": (pdf_factory(["leaflet"]), "application-download"),
        DL + "b63fd12eec36895fef98e8222a6fb9b0": (pdf_factory(["withholding"]), "application-download"),
        DL + "80f530130ae715e65dd1383b95e59e6e": (hwp_bytes, "application-download"),
        BOOKLET_KEY: (zip_factory({"x.hwp": hwp_bytes, "book.pdf": pdf_factory(["booklet"])}), "application-download"),
    }


def test_seed_sources_is_idempotent_and_complete(policy_conn):
    seed_sources(policy_conn)
    seed_sources(policy_conn)
    sources = policy_repo.list_sources(policy_conn, enabled_only=False)
    assert [s["key"] for s in sources] == [s["key"] for s in SEED_SOURCES]
    for seed, row in zip(SEED_SOURCES, sources):
        assert row["config"] == seed["config"]
        assert row["config"]["adapter"] in ("page", "file", "nts_board", "korea_press", "gov24")


def test_nts_income_seeds_are_plain_guide_pages():
    pages = [s for s in SEED_SOURCES if s["key"].startswith(("nts.income.", "nts.eitc."))]
    assert len(pages) == 11
    for s in pages:
        assert re.fullmatch(r"https://www\.nts\.go\.kr/nts/cm/cntnts/cntntsView\.do\?mi=\d+&cntntsId=\d+",
                            s["url"])
        assert s["config"] == {"adapter": "page", "title": s["config"]["title"], "publisher": "국세청",
                               "selectors": ["#contents"]}
        assert s["name"] == "국세청 " + s["config"]["title"]
        assert s["domain"] == ("benefit" if s["key"].startswith("nts.eitc.") else "tax")
    assert len({s["url"] for s in pages}) == len(pages)
    keys = [s["key"] for s in SEED_SOURCES]
    assert len(set(keys)) == len(keys)


def test_nts_income_page_is_collected_and_parsed(seeded, site_factory, fixture_bytes):
    from life.apps.benefits.collect.parse import parse_pending

    source = next(s for s in SEED_SOURCES if s["key"] == "nts.income.refund")
    site = site_factory({source["url"]: (fixture_bytes("nts_income_refund.html"), "text/html")})
    result = collect_all(seeded, only=["nts.income.refund"], client=site.client())
    assert result == {"sources": 1, "new_documents": 1, "unchanged": 0, "errors": []}
    assert parse_pending(seeded)["parsed"] == 1
    [doc] = policy_repo.list_documents(seeded, status="parsed")
    assert doc["title"] == "종합소득세 모두채움 신고 안내(환급)" and doc["publisher"] == "국세청"
    text = config.data_path(doc["text_path"]).read_text(encoding="utf-8")
    assert "3.3%" in text and "환급금이 발생" in text
    assert "국세청로" not in text
    # the same page again is unchanged
    again = collect_all(seeded, only=["nts.income.refund"], client=site.client())
    assert again["new_documents"] == 0 and again["unchanged"] == 1


def test_board_collection_stores_posts_and_attachments(seeded, site_factory, fixture_bytes, pdf_factory):
    site = site_factory(press_routes(fixture_bytes, pdf_factory))
    result = collect_all(seeded, only=["nts.press"], client=site.client())
    assert result == {"sources": 1, "new_documents": 16, "unchanged": 0, "errors": []}

    source = policy_repo.list_sources(seeded)[1]
    assert source["key"] == "nts.press" and source["last_checked_at"] and source["last_error"] is None
    docs = policy_repo.list_documents(seeded, source_id=source["id"])
    posts = [d for d in docs if d["parent_id"] is None]
    children = [d for d in docs if d["parent_id"] is not None]
    assert len(posts) == 8 and len(children) == 8
    first = posts[0]
    assert first["url"] == POST_BASE + "1356610" and first["format"] == "html"
    assert first["published_at"] == "2026-12-02" and first["publisher"] == "국세청"
    assert first["meta"]["department"] == "원천세과"
    child = next(c for c in children if c["parent_id"] == first["id"])
    assert child["format"] == "pdf" and child["url"] == DL + f"{1356610:032x}"

    # raw bytes: relative forward-slash path raw/<source_key>/<hash[:2]>/<hash>.<ext>
    assert first["raw_path"] == f"raw/nts.press/{first['content_hash'][:2]}/{first['content_hash']}.html"
    assert "\\" not in first["raw_path"]
    assert config.data_path(first["raw_path"]).read_bytes().startswith(b"<!DOCTYPE html>")
    assert config.data_path(child["raw_path"]).read_bytes().startswith(b"%PDF")


def test_second_run_adds_nothing_for_a_board(seeded, site_factory, fixture_bytes, pdf_factory):
    collect_all(seeded, only=["nts.press"], client=site_factory(press_routes(fixture_bytes, pdf_factory)).client())
    site = site_factory(press_routes(fixture_bytes, pdf_factory))
    result = collect_all(seeded, only=["nts.press"], client=site.client())
    assert result["new_documents"] == 0 and result["errors"] == []
    assert not any("selectNttInfo" in url for url in site.urls)  # known posts are not fetched again
    assert len(policy_repo.list_documents(seeded)) == 16


def test_page_unchanged_ignores_noise_outside_the_main_text(seeded, site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory):
    first = site_factory(guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory))
    result = collect_all(seeded, only=["nts.yearend.guide"], client=first.client())
    assert result["new_documents"] == 6 and result["unchanged"] == 0

    # Same page, but with a changed token, counter and comment around the content root.
    noisy = fixture_bytes("nts_guide.html").decode("utf-8").replace(
        '<div id="container">', '<!-- t=123 --><div id="counter">조회수 99999</div><div id="container">'
    )
    second = site_factory(guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory, html=noisy.encode("utf-8")))
    result = collect_all(seeded, only=["nts.yearend.guide"], client=second.client())
    # Only the page is fetched and compared; its stored files are not downloaded again.
    assert result["new_documents"] == 0 and result["unchanged"] == 1
    assert len(second.urls) == 1
    assert len(policy_repo.list_documents(seeded)) == 6


def test_page_with_changed_text_becomes_a_new_version(seeded, site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory):
    collect_all(seeded, only=["nts.yearend.guide"],
                client=site_factory(guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory)).client())
    changed = fixture_bytes("nts_guide.html").decode("utf-8").replace("연말정산 주요 정보", "연말정산 주요 정보 (개정)")
    assert "(개정)" in changed
    site = site_factory(guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory, html=changed.encode("utf-8")))
    result = collect_all(seeded, only=["nts.yearend.guide"], client=site.client())
    assert result["new_documents"] == 1 and result["unchanged"] == 0
    assert len(site.urls) == 1  # the files are already stored
    pages = [d for d in policy_repo.list_documents(seeded) if d["parent_id"] is None]
    assert len(pages) == 2
    old, new = pages
    assert old["superseded_by"] == new["id"] and new["superseded_by"] is None
    assert new["content_hash"] != old["content_hash"]


def test_html_hash_covers_extracted_text_binary_hash_covers_bytes():
    a = Fetched(url="u", title="t", format="html", content=b"<div id=m>same</div><span>1</span>")
    b = Fetched(url="u", title="t", format="html", content=b"<div id=m>same</div><span>2</span>")
    assert content_hash_for(a, ["#m"]) == content_hash_for(b, ["#m"])
    assert content_hash_for(a) != content_hash_for(b)
    p = Fetched(url="u", title="t", format="pdf", content=b"%PDF-1")
    q = Fetched(url="u", title="t", format="pdf", content=b"%PDF-2")
    assert content_hash_for(p) != content_hash_for(q)


def test_one_failing_source_does_not_stop_the_others(seeded, site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory):
    routes = guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory)
    # nts.tax-calendar and nts.press are not routed: every request answers 404
    site = site_factory(routes)
    result = collect_all(seeded, only=["nts.press", "nts.yearend.guide", "nts.tax-calendar"], client=site.client())
    assert result["sources"] == 3
    assert sorted(e["source"] for e in result["errors"]) == ["nts.press", "nts.tax-calendar"]
    assert result["new_documents"] == 6
    by_key = {s["key"]: s for s in policy_repo.list_sources(seeded)}
    assert by_key["nts.press"]["last_error"] and "404" in by_key["nts.press"]["last_error"]
    assert by_key["nts.yearend.guide"]["last_error"] is None
    assert by_key["nts.yearend.guide"]["last_checked_at"]


def test_error_is_cleared_by_a_later_good_run(seeded, site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory):
    collect_all(seeded, only=["nts.yearend.guide"], client=site_factory({}).client())
    source = next(s for s in policy_repo.list_sources(seeded) if s["key"] == "nts.yearend.guide")
    assert source["last_error"]
    site = site_factory(guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory))
    collect_all(seeded, only=["nts.yearend.guide"], client=site.client())
    source = next(s for s in policy_repo.list_sources(seeded) if s["key"] == "nts.yearend.guide")
    assert source["last_error"] is None


def test_unknown_only_key_is_reported(seeded, site_factory):
    result = collect_all(seeded, only=["no.such.source"], client=site_factory({}).client())
    assert result["sources"] == 0
    assert result["errors"][0]["source"] == "no.such.source"


def test_disabled_sources_are_skipped_unless_asked_for(seeded, site_factory):
    guide = next(s for s in SEED_SOURCES if s["key"] == "nts.yearend.guide")
    policy_repo.upsert_source(seeded, key=guide["key"], name=guide["name"], domain="tax", kind="page",
                              url=guide["url"], config=guide["config"], enabled=False)
    for s in SEED_SOURCES:
        if s["key"] != "nts.yearend.guide":
            policy_repo.upsert_source(seeded, key=s["key"], name=s["name"], domain="tax", kind=s["kind"],
                                      url=s["url"], config=s["config"], enabled=False)
    site = site_factory({})
    assert collect_all(seeded, client=site.client())["sources"] == 0
    assert site.urls == []


def test_booklet_zip_is_stored_as_its_pdf(seeded, site_factory, zip_factory, pdf_factory, hwp_bytes, fixture_bytes):
    pdf = pdf_factory(["booklet"])
    routes = guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory)
    routes[BOOKLET_KEY] = (zip_factory({"x.hwp": hwp_bytes, "book.pdf": pdf}), "application-download")
    site = site_factory(routes)
    result = collect_all(seeded, only=["nts.yearend.guide"], client=site.client())
    assert result["new_documents"] == 6
    doc = next(d for d in policy_repo.list_documents(seeded) if d["url"] == BOOKLET_KEY)
    assert doc["title"] == "2025년 연말정산 신고안내(책자)" and doc["parent_id"] is not None
    assert doc["format"] == "pdf" and doc["raw_path"].endswith(".pdf")
    assert "basis" not in doc["meta"] and "tax_year" not in doc["meta"]  # worked out at parse time
    assert config.data_path(doc["raw_path"]).read_bytes() == pdf
    fetched_before = len(site.urls)
    again = collect_all(seeded, only=["nts.yearend.guide"], client=site.client())
    assert again["new_documents"] == 0 and again["unchanged"] == 1
    assert len(site.urls) == fetched_before + 1  # the page only, not the booklet again


def test_new_file_on_an_unchanged_page_is_stored_under_the_page(seeded, site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory):
    routes = guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory)
    collect_all(seeded, only=["nts.yearend.guide"], client=site_factory(routes).client())
    page = next(d for d in policy_repo.list_documents(seeded) if d["parent_id"] is None)
    # Next year's booklet: same link text pattern, new download URL.
    new_key = DL + "0123456789abcdef0123456789abcdef"
    html = fixture_bytes("nts_guide.html").decode("utf-8").replace(
        "88c482e8d69eb1653515871654a4ab42", "0123456789abcdef0123456789abcdef")
    routes = guide_routes(fixture_bytes, pdf_factory, hwp_bytes, zip_factory, html=html.encode("utf-8"))
    routes[new_key] = (pdf_factory(["next booklet"]), "application-download")
    site = site_factory(routes)
    result = collect_all(seeded, only=["nts.yearend.guide"], client=site.client())
    assert result["new_documents"] == 1
    assert [u for u in site.urls if "nttFileDownload" in u] == [new_key]
    new_doc = next(d for d in policy_repo.list_documents(seeded) if d["url"] == new_key)
    assert new_doc["parent_id"] == page["id"] and new_doc["format"] == "pdf"


def test_seed_sources_disables_sources_that_are_not_seeds(policy_conn):
    old = policy_repo.upsert_source(policy_conn, key="nts.yearend.booklet", name="옛 책자", domain="tax",
                                    kind="file", url="https://x/old", config={"adapter": "file"})
    seed_sources(policy_conn)
    rows = {s["key"]: s for s in policy_repo.list_sources(policy_conn, enabled_only=False)}
    assert rows["nts.yearend.booklet"]["id"] == old and not rows["nts.yearend.booklet"]["enabled"]
    assert all(rows[s["key"]]["enabled"] for s in SEED_SOURCES)
    seed_sources(policy_conn)
    again = {s["key"]: s["enabled"] for s in policy_repo.list_sources(policy_conn, enabled_only=False)}
    assert again == {k: bool(r["enabled"]) for k, r in rows.items()}
    assert policy_repo.disable_sources_except(policy_conn, [s["key"] for s in SEED_SOURCES]) == 0


def test_collect_all_creates_and_closes_its_own_client(seeded, monkeypatch):
    created = []

    class Stub:
        def __init__(self):
            created.append(self)
            self.closed = False

        def close(self):
            self.closed = True

    monkeypatch.setattr(run_module, "PoliteClient", Stub)
    monkeypatch.setattr(run_module, "discover", lambda source, client, is_known: iter(()))
    result = collect_all(seeded)
    assert result["sources"] == len(SEED_SOURCES) and result["errors"] == []
    assert len(created) == 1 and created[0].closed

import copy
from datetime import date

import pytest

from life.core import config
from life.apps.benefits.collect.adapters import Fetched, discover, sniff_format, unwrap_archive
from life.core.http import FetchError
from life.apps.benefits.collect.sources import SEED_SOURCES

NTS = "https://www.nts.go.kr"
KOREA = "https://www.korea.kr"
POST_BASE = f"{NTS}/nts/na/ntt/selectNttInfo.do?mi=2201&bbsId=1028&nttSn="
DL = f"{NTS}/comm/nttFileDownload.do?fileKey="


def seed(key: str) -> dict:
    found = next(s for s in SEED_SOURCES if s["key"] == key)
    return copy.deepcopy(found)


def never_known(url: str) -> bool:
    return False


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(config, "today_local", lambda: date(2026, 12, 3))


# --- format sniffing ---------------------------------------------------------------------------


def test_sniff_format(pdf_factory, hwpx_factory, zip_factory, hwp_bytes):
    assert sniff_format(pdf_factory(["x"])) == "pdf"
    assert sniff_format(hwpx_factory([["a"]])) == "hwpx"
    assert sniff_format(hwp_bytes) == "hwp"
    assert sniff_format(zip_factory({"a.txt": b"x"})) == "zip"
    assert sniff_format(b"<!DOCTYPE html><html></html>") == "html"
    assert sniff_format(b"plain", "text/plain; charset=utf-8") == "txt"
    assert sniff_format(b"\x00\x01binary", "application/octet-stream") is None


def test_unwrap_archive_prefers_pdf_over_hwp(zip_factory, pdf_factory, hwp_bytes):
    pdf = pdf_factory(["inside"])
    data = zip_factory({"note.hwp": hwp_bytes, "book.pdf": pdf})
    assert unwrap_archive(data) == ("pdf", pdf)
    assert unwrap_archive(zip_factory({"forms.hwp": hwp_bytes})) is None
    assert unwrap_archive(b"not a zip") is None


# --- file adapter ----------------------------------------------------------------------------------


def test_file_adapter_plain_pdf_and_title_from_header(site_factory, pdf_factory):
    source = {"key": "x", "name": "이름", "url": f"{NTS}/f", "config": {"adapter": "file"}}
    pdf = pdf_factory(["x"])
    disposition = {"content-disposition": 'attachment; filename="안내문.pdf"'}
    site = site_factory({f"{NTS}/f": (pdf, "application/pdf", disposition)})
    [item] = list(discover(source, site.client(), is_known=never_known))
    assert (item.format, item.title) == ("pdf", "안내문")


def test_file_adapter_rejects_unusable_content(site_factory, zip_factory, hwp_bytes):
    source = {"key": "x", "name": "n", "url": f"{NTS}/f", "config": {"adapter": "file"}}
    site = site_factory({f"{NTS}/f": (zip_factory({"a.hwp": hwp_bytes}), "application/zip")})
    with pytest.raises(FetchError):
        list(discover(source, site.client(), is_known=never_known))


def test_file_adapter_keeps_hwp_for_later_skipping(site_factory, hwp_bytes):
    source = {"key": "x", "name": "n", "url": f"{NTS}/f", "config": {"adapter": "file", "title": "옛 문서"}}
    site = site_factory({f"{NTS}/f": (hwp_bytes, "application/octet-stream")})
    [item] = list(discover(source, site.client(), is_known=never_known))
    assert (item.format, item.title) == ("hwp", "옛 문서")


def test_unknown_adapter_is_an_error(site_factory):
    source = {"key": "x", "name": "n", "url": f"{NTS}/f", "config": {"adapter": "nope"}}
    with pytest.raises(ValueError):
        list(discover(source, site_factory({}).client(), is_known=never_known))


# --- page adapter ----------------------------------------------------------------------------------


def test_page_adapter_guide_picks_configured_attachments(
    site_factory, fixture_bytes, pdf_factory, hwp_bytes, zip_factory, today
):
    source = seed("nts.yearend.guide")
    assert source["config"]["cycle"] == "yearend" and "meta" not in source["config"]
    wolse, leaflet, withholding, summary, booklet = (
        DL + "d68280b905b4d057a1b8ea26039cd832",
        DL + "eb079dcdb9aedea1fe391cc9cbd9569c",
        DL + "b63fd12eec36895fef98e8222a6fb9b0",
        DL + "80f530130ae715e65dd1383b95e59e6e",
        DL + "88c482e8d69eb1653515871654a4ab42",
    )
    booklet_pdf = pdf_factory(["booklet page"])
    site = site_factory(
        {
            source["url"]: (fixture_bytes("nts_guide.html"), "text/html;charset=UTF-8"),
            wolse: (pdf_factory(["wolse"]), "application-download"),
            leaflet: (pdf_factory(["leaflet"]), "application-download"),
            withholding: (pdf_factory(["withholding"]), "application-download"),
            summary: (hwp_bytes, "application-download"),
            # The real download is a zip holding the PDF and a short HWP note.
            booklet: (zip_factory({"수정사항.hwp": hwp_bytes, "책자.pdf": booklet_pdf}), "application-download"),
        }
    )
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert page.format == "html" and page.title == "연말정산 종합 안내"
    assert page.url == source["url"] and page.publisher == "국세청"
    assert [(c.title, c.format) for c in page.children] == [
        ("2025년 연말정산 신고안내(책자)", "pdf"),
        ("월세액 · 주택자금 공제의 이해(2025년)", "pdf"),
        ("근로자를 위한 신고안내(리플릿)", "pdf"),
        ("원천징수의무자를 위한 신고안내(리플릿)", "pdf"),
        ("2026년 개정세법 요약", "hwp"),
    ]
    # The booklet link has no extension and its download is a zip: the PDF inside is stored.
    assert page.children[0].content == booklet_pdf
    assert page.children[0].url == booklet and page.children[0].publisher == "국세청"
    assert len(site.urls) == 1 + 5
    # No meta is written at collection time: the income year is worked out when a file is read.
    assert "basis" not in page.meta and "tax_year" not in page.meta
    assert all("basis" not in c.meta and "tax_year" not in c.meta for c in page.children)
    assert page.children[1].url == wolse


def test_page_adapter_fills_in_year_and_has_no_attachments(site_factory, fixture_bytes, today):
    source = seed("nts.tax-calendar")
    url = f"{NTS}/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear=2026"
    site = site_factory({url: (fixture_bytes("nts_calendar.html"), "text/html")})
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert page.url == url
    assert page.title == "국세청 세무일정 2026"  # the real page has an empty <title>
    assert page.children == []
    assert site.urls == [url]


def test_next_year_placeholder_is_filled_in_url_and_title(site_factory, fixture_bytes, today):
    source = seed("nts.tax-calendar.next")
    url = f"{NTS}/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear=2027"
    site = site_factory({url: (fixture_bytes("nts_calendar.html"), "text/html")})
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert page.url == url
    assert page.title == "국세청 세무일정 2027"
    assert site.urls == [url]


def test_nts_income_page_takes_its_title_from_the_seed(site_factory, fixture_bytes):
    source = seed("nts.income.refund")
    url = f"{NTS}/nts/cm/cntnts/cntntsView.do?mi=41095&cntntsId=239072"
    assert source["url"] == url
    site = site_factory({url: (fixture_bytes("nts_income_refund.html"), "text/html")})
    [page] = list(discover(source, site.client(), is_known=never_known))
    # the real <title> is the menu's first entry, 종합소득세 개요
    assert page.title == "종합소득세 모두채움 신고 안내(환급)"
    assert page.publisher == "국세청" and page.format == "html"
    assert page.children == [] and site.urls == [url]


def test_nts_income_page_text_is_the_contents_block(fixture_bytes):
    from life.apps.benefits.collect.parse import html_to_text

    text = html_to_text(fixture_bytes("nts_income_refund.html"),
                        selectors=seed("nts.income.refund")["config"]["selectors"])
    flat = " ".join(text.split())
    assert "3.3%" in flat and "개인지방소득세 0.3%" in flat
    assert "다음해 5월에 종합소득세를 신고" in flat
    assert "국세청로" not in text and "개인신고안내" not in text  # footer and menu are left out


def test_page_adapter_prefers_pdf_then_hwpx_then_hwp(site_factory, pdf_factory, hwpx_factory, hwp_bytes):
    html = """<html><body>
    <a href="/f/1.hwp">서식 A.hwp</a><a href="/f/1.hwpx">서식 A.hwpx</a>
    <a href="/f/2.hwp">서식 B.hwp</a><a href="/f/2.pdf">서식 B.pdf</a><a href="/f/2.hwpx">서식 B.hwpx</a>
    <a href="/f/3.xlsx">표 C.xlsx</a><a href="/f/4.hwp">서식 D.hwp</a>
    </body></html>"""
    source = {
        "key": "x",
        "name": "n",
        "url": f"{NTS}/p",
        "config": {"adapter": "page", "attachment_patterns": ["서식"]},
    }
    site = site_factory(
        {
            f"{NTS}/p": (html.encode(), "text/html"),
            f"{NTS}/f/1.hwpx": (hwpx_factory([["a"]]), "application/octet-stream"),
            f"{NTS}/f/2.pdf": (pdf_factory(["b"]), "application/pdf"),
            f"{NTS}/f/4.hwp": (hwp_bytes, "application/octet-stream"),
        }
    )
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert [(c.title, c.format) for c in page.children] == [
        ("서식 A", "hwpx"),
        ("서식 B", "pdf"),
        ("서식 D", "hwp"),
    ]
    assert f"{NTS}/f/1.hwp" not in site.urls and f"{NTS}/f/2.hwp" not in site.urls


def test_page_adapter_max_attachments_and_missing_files(site_factory, pdf_factory):
    links = "".join(f'<a href="/f/{i}.pdf">자료 {i}.pdf</a>' for i in range(5))
    source = {
        "key": "x",
        "name": "n",
        "url": f"{NTS}/p",
        "config": {"adapter": "page", "attachment_patterns": ["자료"], "max_attachments": 3},
    }
    routes = {f"{NTS}/p": (f"<body>{links}</body>".encode(), "text/html")}
    for i in range(5):
        routes[f"{NTS}/f/{i}.pdf"] = (pdf_factory([f"p{i}"]), "application/pdf")
    del routes[f"{NTS}/f/1.pdf"]  # a dead link is skipped, not fatal
    site = site_factory(routes)
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert [c.title for c in page.children] == ["자료 0", "자료 2"]
    reasons = {s["title"]: s["reason"] for s in page.meta["skipped_attachments"]}
    assert reasons["자료 1"] == "내려받을 수 없음"
    assert reasons["자료 3"] == "첨부 수 제한"


def test_page_adapter_attachment_server_error_fails_the_page(site_factory):
    source = {
        "key": "x",
        "name": "n",
        "url": f"{NTS}/p",
        "config": {"adapter": "page", "attachment_patterns": ["자료"]},
    }
    site = site_factory({f"{NTS}/p": ('<body><a href="/f/0.pdf">자료.pdf</a></body>'.encode(), "text/html"), f"{NTS}/f/0.pdf": 503})
    with pytest.raises(FetchError):
        list(discover(source, site.client(), is_known=never_known))


def test_page_adapter_does_not_download_a_stored_attachment_again(site_factory, pdf_factory):
    html = '<body><a href="/f/a.pdf">자료 A.pdf</a><a href="/f/a.hwp">자료 A.hwp</a><a href="/f/b.pdf">자료 B.pdf</a></body>'
    source = {"key": "x", "name": "n", "url": f"{NTS}/p",
              "config": {"adapter": "page", "attachment_patterns": ["자료"]}}
    site = site_factory({
        f"{NTS}/p": (html.encode(), "text/html"),
        f"{NTS}/f/b.pdf": (pdf_factory(["b"]), "application/pdf"),
    })
    known = {f"{NTS}/f/a.pdf"}
    [page] = list(discover(source, site.client(), is_known=lambda url: url in known))
    # The page itself is always fetched (it may have changed); the stored file is left alone,
    # and its other format is not taken in its place.
    assert [c.title for c in page.children] == ["자료 B"]
    assert site.urls == [f"{NTS}/p", f"{NTS}/f/b.pdf"]


# --- nts_board adapter -----------------------------------------------------------------------------


def press_site(site_factory, fixture_bytes, pdf_factory, *, extra=None):
    list_url = f"{NTS}/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028"
    post = fixture_bytes("nts_post_1356610.html")
    routes = {
        list_url: (fixture_bytes("nts_press_list1.html"), "text/html"),
        list_url + "&currPage=2": (fixture_bytes("nts_press_list2.html"), "text/html"),
        DL + "7b1302066fba15bc7fe5c129386d07c6": (pdf_factory(["press pdf"]), "application-download"),
    }
    for sn in ("1356610", "1356421", "1355806", "1355774", "1355638", "1355617", "1355434", "1355405"):
        routes[POST_BASE + sn] = (post, "text/html;charset=UTF-8")
    routes.update(extra or {})
    return site_factory(routes)


def test_board_adapter_lists_filters_and_fetches_posts(site_factory, fixture_bytes, pdf_factory, today):
    source = seed("nts.press")
    site = press_site(site_factory, fixture_bytes, pdf_factory)
    posts = list(discover(source, site.client(), is_known=never_known))
    # titles with a keyword and no excluded word, newer than 60 days (since 2026-10-04)
    assert [p.url.rsplit("=", 1)[1] for p in posts] == [
        "1356610", "1356421", "1355806", "1355774", "1355638", "1355617", "1355434", "1355405",
    ]
    first = posts[0]
    assert first.url == POST_BASE + "1356610"
    assert first.format == "html" and first.publisher == "국세청"
    assert first.title == "연말정산을 더 편리하게, 일괄제공 서비스 이용 안내"  # from the post page
    assert first.published_at == "2026-12-02"
    assert first.meta["department"] == "원천세과" and first.meta["post_id"] == "1356610"
    # hwpx, hwp and pdf are offered: only the PDF is downloaded
    assert [(c.format, c.url) for c in first.children] == [("pdf", DL + "7b1302066fba15bc7fe5c129386d07c6")]
    assert first.children[0].published_at == "2026-12-02"
    # list page 2 is read because page 1 has no old post; page 3 is not, page 2 ends in old posts
    list_urls = [u for u in site.urls if "selectNttList" in u]
    assert len(list_urls) == 2 and list_urls[1].endswith("currPage=2")


def test_board_adapter_skips_known_posts_without_fetching(site_factory, fixture_bytes, pdf_factory, today):
    source = seed("nts.press")
    site = press_site(site_factory, fixture_bytes, pdf_factory)
    known = {POST_BASE + "1356610", POST_BASE + "1356421"}
    posts = list(discover(source, site.client(), is_known=lambda url: url in known))
    assert len(posts) == 6
    assert not any(url in known for url in site.urls)


def test_board_adapter_since_days_and_keywords(site_factory, fixture_bytes, pdf_factory, today):
    source = seed("nts.press")
    source["config"]["since_days"] = 10  # cutoff 2026-11-23
    site = press_site(site_factory, fixture_bytes, pdf_factory)
    posts = list(discover(source, site.client(), is_known=never_known))
    assert [p.url.rsplit("=", 1)[1] for p in posts] == ["1356610", "1356421"]
    assert len([u for u in site.urls if "selectNttList" in u]) == 1  # page 1 already reaches old posts

    source["config"]["include"] = ["종합부동산세"]
    source["config"]["since_days"] = 60
    posts = list(discover(source, press_site(site_factory, fixture_bytes, pdf_factory).client(), is_known=never_known))
    assert [p.url.rsplit("=", 1)[1] for p in posts] == ["1356421"]

    source["config"]["exclude"] = ["종합부동산세"]
    assert list(discover(source, press_site(site_factory, fixture_bytes, pdf_factory).client(), is_known=never_known)) == []


def test_board_adapter_one_failing_post_does_not_hide_the_others(site_factory, fixture_bytes, pdf_factory, today):
    source = seed("nts.press")
    site = press_site(site_factory, fixture_bytes, pdf_factory, extra={POST_BASE + "1356421": 500})
    found = []
    with pytest.raises(FetchError, match="1356421"):
        for post in discover(source, site.client(), is_known=never_known):
            found.append(post.url.rsplit("=", 1)[1])
    assert found == ["1356610", "1355806", "1355774", "1355638", "1355617", "1355434", "1355405"]


# --- korea_press adapter ---------------------------------------------------------------------------


def test_korea_press_adapter(site_factory, fixture_bytes, pdf_factory):
    source = seed("korea.tax-reform")
    base = f"{KOREA}/common/download.do?tblKey=GMN&fileId="
    routes = {source["url"]: (fixture_bytes("korea_press.html"), "text/html;charset=UTF-8")}
    pdf_ids = {"198519647": "0. 2026년 세제개편안 보도자료", "198519649": "1. 2026년 세제개편안 개조식",
               "198519651": "2. 2026년 세제개편안 상세본", "198519652": "3. 2026년 세제개편안 문답자료",
               "198519653": "2026 세제개편안 인포그래픽"}
    for file_id in pdf_ids:
        routes[f"{KOREA}/common/download.do?fileId={file_id}&tblKey=GMN"] = (
            pdf_factory([file_id]),
            "application/x-download",
        )
    site = site_factory(routes)
    [page] = list(discover(source, site.client(), is_known=never_known))
    assert page.title == "2026년 세제개편안 발표"
    assert page.published_at == "2026-08-03"
    assert page.publisher == "재정경제부"
    assert page.meta["proposal"] is True
    assert [(c.title, c.format) for c in page.children] == [(t, "pdf") for t in pdf_ids.values()]
    # hwpx versions are never downloaded when a PDF is offered
    assert not any("198519646" in u or "198519648" in u or "198519650" in u or "198519654" in u for u in site.urls)
    assert not any("docViewer" in u for u in site.urls)
    assert all(c.published_at == "2026-08-03" and c.publisher == "재정경제부" for c in page.children)


def test_fetched_defaults():
    item = Fetched(url="u", title="t", format="html", content=b"")
    assert item.meta == {} and item.children == [] and item.publisher is None

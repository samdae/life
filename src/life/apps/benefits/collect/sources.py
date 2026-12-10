"""Seed sources for v1 and the function that registers them. docs/impl/31-apps-benefits-collect.md

Every seed URL was fetched on 2026-12-03 and the structure the adapters rely on was checked
(the 국세청 종합소득세 and 근로·자녀장려금 pages on 2026-12-07).
"""

from __future__ import annotations

from life.apps.benefits.repo import policy as policy_repo

NTS_CONTENT_URL = "https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi={mi}&cntntsId={cntnts_id}"


def nts_content_page(key: str, title: str, mi: int, cntnts_id: int, *, domain: str = "tax") -> dict:
    """One 국세청 guide page (cntntsView.do). The text is in #contents; the page has no files to take.

    The title is given because the <title> of these pages is often the menu's first entry
    (the 환급 page is titled 종합소득세 개요).
    """
    return {
        "key": key,
        "name": f"국세청 {title}",
        "domain": domain,
        "kind": "page",
        "url": NTS_CONTENT_URL.format(mi=mi, cntnts_id=cntnts_id),
        "config": {
            "adapter": "page",
            "title": title,
            "publisher": "국세청",
            "selectors": ["#contents"],
        },
    }


# 종합소득세 (the May filing) for someone with business income, such as a freelancer paid with
# 3.3% withheld, and 근로·자녀장려금, which is applied for in the same season. The year-end
# settlement guide (nts.yearend.guide) is written for employees and says nothing about either.
# Added after the first real run (2026-12-07), where every tax item was judged 비해당 for a
# freelancer without earned income.
NTS_INCOME_PAGES: list[dict] = [
    nts_content_page("nts.income.overview", "종합소득세 개요(신고·납부 기한과 납부기한 연장)", 2224, 7664),
    nts_content_page("nts.income.refund", "종합소득세 모두채움 신고 안내(환급)", 41095, 239072),
    nts_content_page("nts.income.prefilled", "종합소득세 모두채움 신고 안내(납부)", 40483, 238978),
    nts_content_page("nts.income.bookkeeping", "종합소득세 기장의무와 경비율 판단", 2230, 7669),
    nts_content_page("nts.income.simple-books", "간편장부 안내", 2231, 7670),
    nts_content_page("nts.income.interim", "종합소득세 중간예납 안내", 2236, 7673),
    nts_content_page("nts.income.interim-estimate", "종합소득세 중간예납추계액 신고 안내", 2238, 7675),
    nts_content_page("nts.income.housing-rent", "주택임대소득 과세대상과 비과세", 2251, 7682),
    nts_content_page("nts.eitc.intro", "근로장려금 소개", 2450, 7781, domain="benefit"),
    nts_content_page("nts.eitc.child", "자녀장려금 소개", 2451, 7782, domain="benefit"),
    nts_content_page("nts.eitc.eligibility", "근로·자녀장려금 신청자격", 2452, 7783, domain="benefit"),
]

SEED_SOURCES: list[dict] = [
    {
        # The page lists many files without extensions. Only the ones that carry rules are taken.
        # The booklet is taken from this page too (its download is a zip holding the PDF), so that
        # each year's new edition, which has a new download URL, is found. The income year of each
        # file is worked out when it is read (see parse), not written here. Zip bundles (forms,
        # developer material) are not listed.
        "key": "nts.yearend.guide",
        "name": "국세청 연말정산 종합안내",
        "domain": "tax",
        "kind": "page",
        "url": "https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi=2304&cntntsId=238938",
        "config": {
            "adapter": "page",
            "title": "연말정산 종합 안내",
            "publisher": "국세청",
            "selectors": ["#contents"],
            "attachment_href": "nttFileDownload",
            "attachment_patterns": ["책자", "월세액", "리플릿", "개정세법"],
            "max_attachments": 10,
            "cycle": "yearend",
            # The page itself is a list of links (about 550 characters); only the files are read.
            "min_chars": 1000,
        },
    },
    {
        # The list links are JavaScript, but the post page also answers a plain GET:
        # selectNttInfo.do?mi=2201&bbsId=1028&nttSn=<data-id of the list link>.
        "key": "nts.press",
        "name": "국세청 보도자료",
        "domain": "tax",
        "kind": "board",
        "url": "https://www.nts.go.kr/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028",
        "config": {
            "adapter": "nts_board",
            "publisher": "국세청",
            "selectors": [".bbsV_cont"],
            "since_days": 60,
            "max_pages": 5,
            "include": [
                "연말정산", "종합소득세", "부가가치세", "세액공제", "소득공제", "장려금", "신고",
                "납부", "환급", "개정", "간이과세", "원천징수",
            ],
            "exclude": ["간담회", "업무협약", "MOU", "인사", "방문", "세무조사", "국제회의"],
            "max_attachments": 6,
        },
    },
    {
        "key": "korea.tax-reform",
        "name": "2026년 세제개편안 (정부안)",
        "domain": "tax",
        "kind": "page",
        "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156773219",
        "config": {
            "adapter": "korea_press",
            "selectors": [".article_body"],
            "max_attachments": 10,
            "meta": {"proposal": True},
        },
    },
    {
        # The list view of the whole year is rendered in the page itself. The year in the URL
        # is required (an empty year returns an empty table), so {year} is filled in at fetch time.
        "key": "nts.tax-calendar",
        "name": "국세청 세무일정",
        "domain": "tax",
        "kind": "page",
        "url": "https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear={year}",
        "config": {
            "adapter": "page",
            "title": "국세청 세무일정 {year}",
            "publisher": "국세청",
            "selectors": ["#taxSchdulList"],
            "min_chars": 1500,  # an empty calendar is about 800 characters of table headers
        },
    },
    {
        # The whole 정부24 list of public services with their support-condition codes, read
        # through the 공공데이터포털 API (key in secrets/data_go_kr.key). No LLM reads it: items are
        # made by code from the entries that may concern the owner (pipeline/catalog.py).
        "key": "gov24.services",
        "name": "정부24 공공서비스(혜택)",
        "domain": "benefit",
        "kind": "board",
        "url": "https://api.odcloud.kr/api/gov24/v3/serviceList",
        "config": {"adapter": "gov24", "per_page": 1000, "publisher": "행정안전부(정부24)"},
    },
    {
        # Next year's calendar: the NTS publishes it in the autumn.
        "key": "nts.tax-calendar.next",
        "name": "국세청 세무일정 (다음 해)",
        "domain": "tax",
        "kind": "page",
        "url": "https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear={next_year}",
        "config": {
            "adapter": "page",
            "title": "국세청 세무일정 {next_year}",
            "publisher": "국세청",
            "selectors": ["#taxSchdulList"],
            "min_chars": 1500,
        },
    },
    *NTS_INCOME_PAGES,
]


def seed_sources(conn) -> None:
    """Register the seeds and disable (not delete) every source that is no longer a seed."""
    for seed in SEED_SOURCES:
        policy_repo.upsert_source(
            conn,
            key=seed["key"],
            name=seed["name"],
            domain=seed["domain"],
            kind=seed["kind"],
            url=seed["url"],
            config=seed.get("config"),
            enabled=seed.get("enabled", True),
        )
    # A removed seed (e.g. the old booklet source) must stop being collected, but its documents stay.
    policy_repo.disable_sources_except(conn, [seed["key"] for seed in SEED_SOURCES])

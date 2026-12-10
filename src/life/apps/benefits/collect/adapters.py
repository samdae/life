"""Source adapters: turn a configured source into Fetched documents, one adapter for each kind of source
(a page, a file, the 국세청 board, a korea.kr press release). `discover` picks the adapter a source names.

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag

from life.apps.benefits.collect.attachments import fetch_attachments
from life.apps.benefits.collect.fetched import Fetched, classify, response_filename, split_ext
from life.core import config as life_config
from life.core.http import FetchError, PoliteClient

log = logging.getLogger("life.collect.adapters")


# --- helpers ---------------------------------------------------------------------------------------


def _config(source: dict) -> dict:
    return source.get("config") or {}


def _fill_year(text: str) -> str:
    year = life_config.today_local().year
    return text.replace("{year}", str(year)).replace("{next_year}", str(year + 1))


def _page_url(source: dict) -> str:
    return _fill_year(source["url"])


def _parse_date(text: str | None) -> str | None:
    if not text:
        return None
    match = re.search(r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError:
        return None


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ").split()) if node is not None else ""


def _links(root: Tag, base_url: str) -> list[tuple[str, str]]:
    """(absolute url, link text) for every usable anchor under root, in page order."""
    found = []
    for anchor in root.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        found.append((urljoin(base_url, href), _text(anchor)))
    return found


def _merge_meta(item: Fetched, extra: dict) -> None:
    item.meta = {**extra, **item.meta}
    for child in item.children:
        _merge_meta(child, extra)


# --- adapters --------------------------------------------------------------------------------------


def _page(source: dict, client: PoliteClient, *, is_known: Callable[[str], bool]) -> Iterator[Fetched]:
    cfg = _config(source)
    url = _page_url(source)
    response = client.get(url)
    soup = BeautifulSoup(response.content, "html.parser")
    title = _fill_year(cfg.get("title") or "") or _text(soup.title) or source.get("name") or url
    publisher = cfg.get("publisher")
    skipped: list[dict] = []
    children = fetch_attachments(
        client,
        _links(soup, str(response.url)),
        referer=url,
        cfg=cfg,
        publisher=publisher,
        published_at=None,
        skipped=skipped,
        is_known=is_known,
    ) if cfg.get("attachment_patterns") else []
    meta = {"skipped_attachments": skipped} if skipped else {}
    yield Fetched(
        url=url,
        title=title,
        format="html",
        content=response.content,
        publisher=publisher,
        published_at=cfg.get("published_at"),
        meta=meta,
        children=children,
    )


def _file(source: dict, client: PoliteClient, *, is_known: Callable[[str], bool]) -> Iterator[Fetched]:
    cfg = _config(source)
    url = _page_url(source)
    response = client.get(url)
    classified = classify(response.content, response.headers.get("content-type"))
    if classified is None:
        raise FetchError(f"unsupported or empty file content from {url}")
    fmt, data = classified
    title = _fill_year(cfg.get("title") or "")
    if not title:
        name = response_filename(response)
        title = split_ext(name)[0] if name else source.get("name") or url
    yield Fetched(
        url=url,
        title=title,
        format=fmt,
        content=data,
        publisher=cfg.get("publisher"),
        published_at=cfg.get("published_at"),
    )


def _board_rows(soup: BeautifulSoup) -> list[dict]:
    rows = []
    for tr in soup.select("table tbody tr"):
        link = tr.find("a", class_="nttInfoBtn")
        if link is None or not link.get("data-id"):
            continue
        cells = tr.find_all("td")
        date_cell = next((td for td in cells if td.get("data-table") == "date"), None)
        dept_cell = next(
            (td for td in cells if td.get("data-table") == "write" and td.find(class_="file_lyrBox") is None),
            None,
        )
        rows.append(
            {
                "id": link["data-id"].strip(),
                "title": " ".join((link.get("title") or link.get_text()).split()),
                "date": _parse_date(_text(date_cell)),
                "department": _text(dept_cell) or None,
            }
        )
    return rows


def _list_page_url(url: str, param: str, page: int) -> str:
    if page <= 1:
        return url
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != param]
    query.append((param, str(page)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _post_url(list_url: str, post_id: str, cfg: dict) -> str:
    parts = urlsplit(list_url)
    base_path = parts.path.rsplit("/", 1)[0]
    path = f"{base_path}/{cfg.get('post_path', 'selectNttInfo.do')}"
    keep = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k in ("mi", "bbsId")]
    keep.append(("nttSn", post_id))
    return urlunsplit(parts._replace(path=path, query=urlencode(keep)))


def _nts_board(source: dict, client: PoliteClient, *, is_known: Callable[[str], bool]) -> Iterator[Fetched]:
    cfg = _config(source)
    list_url = _page_url(source)
    since_days = int(cfg.get("since_days", 60))
    cutoff = life_config.today_local() - timedelta(days=since_days)
    include = [k.lower() for k in cfg.get("include") or []]
    exclude = [k.lower() for k in cfg.get("exclude") or []]
    max_pages = int(cfg.get("max_pages", 5))
    page_param = cfg.get("page_param", "currPage")
    publisher = cfg.get("publisher")

    wanted: list[dict] = []
    seen_ids: set[str] = set()
    for page in range(1, max_pages + 1):
        response = client.get(_list_page_url(list_url, page_param, page))
        rows = _board_rows(BeautifulSoup(response.content, "html.parser"))
        if not rows:
            break
        reached_old = False
        for row in rows:
            if row["id"] in seen_ids:
                continue
            seen_ids.add(row["id"])
            if row["date"] is not None and date.fromisoformat(row["date"]) < cutoff:
                reached_old = True
                continue
            title = row["title"].lower()
            if include and not any(k in title for k in include):
                continue
            if any(k in title for k in exclude):
                continue
            wanted.append(row)
        if reached_old:
            break

    failures: list[str] = []
    for row in wanted:
        post_url = _post_url(list_url, row["id"], cfg)
        if is_known(post_url):
            continue
        try:
            response = client.get(post_url, referer=list_url)
            soup = BeautifulSoup(response.content, "html.parser")
            area = soup.select_one(".bbs_ViewA") or soup
            title = _text(area.find("h3")) or row["title"]
            attach_root = soup.select_one(".bbsV_atchmnfl")
            links = _links(attach_root, str(response.url)) if attach_root is not None else []
            skipped: list[dict] = []
            children = fetch_attachments(
                client,
                links,
                referer=post_url,
                cfg=cfg,
                publisher=publisher,
                published_at=row["date"],
                skipped=skipped,
                is_known=is_known,
            )
        except FetchError as exc:
            log.warning("post %s failed: %s", post_url, exc)
            failures.append(f"{row['id']}: {exc}")
            continue
        meta = {"post_id": row["id"]}
        if row["department"]:
            meta["department"] = row["department"]
        if skipped:
            meta["skipped_attachments"] = skipped
        yield Fetched(
            url=post_url,
            title=title,
            format="html",
            content=response.content,
            publisher=publisher,
            published_at=row["date"],
            meta=meta,
            children=children,
        )
    if failures:
        raise FetchError(f"{len(failures)} post(s) failed: " + "; ".join(failures[:3]))


def _korea_press(source: dict, client: PoliteClient, *, is_known: Callable[[str], bool]) -> Iterator[Fetched]:
    cfg = _config(source)
    url = _page_url(source)
    response = client.get(url)
    soup = BeautifulSoup(response.content, "html.parser")
    head = soup.select_one(".article_head") or soup
    title = _text(soup.select_one(".view_title h1")) or _text(soup.find("h1")) or source.get("name") or url
    info = head.select_one(".info")
    published_at = _parse_date(_text(info)) or cfg.get("published_at")
    publisher = cfg.get("publisher")
    if info is not None:
        ministry = info.select_one("a.gotosite")
        if ministry is not None:
            for tooltip in ministry.select(".tooltip"):
                tooltip.extract()
            publisher = _text(ministry) or publisher

    base = str(response.url)
    box = soup.select_one(".filedown") or soup
    links = [
        (u, t)
        for (u, t) in _links(box, base)
        if "/download.do" in u and t not in ("내려받기", "바로보기", "")
    ]
    skipped: list[dict] = []
    children = fetch_attachments(
        client, links, referer=url, cfg=cfg, publisher=publisher, published_at=published_at,
        skipped=skipped, is_known=is_known,
    )
    yield Fetched(
        url=url,
        title=title,
        format="html",
        content=response.content,
        publisher=publisher,
        published_at=published_at,
        meta={"skipped_attachments": skipped} if skipped else {},
        children=children,
    )


ADAPTERS: dict[str, Callable[..., Iterator[Fetched]]] = {
    "page": _page,
    "file": _file,
    "nts_board": _nts_board,
    "korea_press": _korea_press,
}


def discover(source: dict, client: PoliteClient, *, is_known: Callable[[str], bool]) -> Iterator[Fetched]:
    cfg = _config(source)
    name = cfg.get("adapter")
    adapter = ADAPTERS.get(name)
    if adapter is None:
        raise ValueError(f"unknown adapter {name!r} for source {source.get('key')}")
    extra = cfg.get("meta") or {}
    for item in adapter(source, client, is_known=is_known):
        if extra:
            _merge_meta(item, extra)
        yield item

"""Source adapters: turn a configured source into Fetched documents. See IMPLEMENTATION.md 7.2."""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup, Tag

from life.core import config as life_config
from life.core.http import FetchError, PoliteClient

log = logging.getLogger("life.collect.adapters")

FORMAT_PREFERENCE = ("pdf", "hwpx", "hwp")
SUPPORTED_FORMATS = ("html", "pdf", "hwpx", "hwp", "txt")
DEFAULT_MAX_ATTACHMENTS = 10
MAX_ARCHIVE_MEMBER_BYTES = 120 * 1024 * 1024
KNOWN_EXTENSIONS = {
    "pdf", "hwpx", "hwp", "zip", "xls", "xlsx", "xlsm", "doc", "docx", "ppt", "pptx", "hwt",
    "jpg", "jpeg", "png", "gif", "mp4", "txt",
}


@dataclass
class Fetched:
    url: str  # canonical URL used for de-duplication
    title: str
    format: str  # 'html' | 'pdf' | 'hwpx' | 'hwp' | 'txt'
    content: bytes
    publisher: str | None = None
    published_at: str | None = None
    meta: dict = field(default_factory=dict)
    children: list["Fetched"] = field(default_factory=list)  # attachments


# --- format detection ------------------------------------------------------------------------------


def sniff_format(content: bytes, content_type: str | None = None) -> str | None:
    """Return 'pdf', 'hwpx', 'hwp', 'html', 'txt', 'zip' (a plain archive) or None."""
    head = content[:2048]
    # Container signatures first: a stored (uncompressed) PDF inside a zip would match "%PDF".
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "hwp"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = archive.namelist()
                if "mimetype" in names:
                    if b"hwp" in archive.read("mimetype").lower():
                        return "hwpx"
                if any(n.startswith("Contents/") for n in names):
                    return "hwpx"
        except zipfile.BadZipFile:
            return None
        return "zip"
    if b"%PDF" in head[:1024]:
        return "pdf"
    lowered = head.lstrip().lower()
    if lowered.startswith((b"<!doctype html", b"<html")):
        return "html"
    if content_type and content_type.lower().startswith("text/plain"):
        return "txt"
    if content_type and content_type.lower().startswith("text/html"):
        return "html"
    return None


def unwrap_archive(content: bytes) -> tuple[str, bytes] | None:
    """Pick the document inside a zip archive: a PDF first, then HWPX. None if there is none."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return None
    with archive:
        for ext in ("pdf", "hwpx"):
            members = [
                i
                for i in archive.infolist()
                if not i.is_dir()
                and i.filename.lower().endswith("." + ext)
                and i.file_size <= MAX_ARCHIVE_MEMBER_BYTES
            ]
            if members:
                biggest = max(members, key=lambda i: i.file_size)
                return ext, archive.read(biggest)
    return None


def _classify(content: bytes, content_type: str | None) -> tuple[str, bytes] | None:
    """(format, bytes) ready to store, or None when the content cannot be used."""
    fmt = sniff_format(content, content_type)
    if fmt == "zip":
        return unwrap_archive(content)
    if fmt in SUPPORTED_FORMATS:
        return fmt, content
    return None


def _filename(response: httpx.Response) -> str | None:
    disposition = response.headers.get("content-disposition") or ""
    match = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", disposition, re.IGNORECASE)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', disposition, re.IGNORECASE)
    return match.group(1).strip() if match else None


def _split_ext(name: str) -> tuple[str, str | None]:
    """('stem', 'pdf') for 'stem.pdf'; the extension is None when it is not a known one."""
    name = " ".join(name.split())
    match = re.match(r"^(.*)\.([A-Za-z0-9]{2,5})$", name)
    if match and match.group(2).lower() in KNOWN_EXTENSIONS:
        return match.group(1).strip(), match.group(2).lower()
    return name, None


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


def _matches_any(patterns: list[str], *haystacks: str) -> bool:
    return any(re.search(p, h) for p in patterns for h in haystacks if h)


def _fetch_attachments(
    client: PoliteClient,
    links: list[tuple[str, str]],
    *,
    referer: str,
    cfg: dict,
    publisher: str | None,
    published_at: str | None,
    skipped: list[dict],
    is_known: Callable[[str], bool] | None = None,
) -> list[Fetched]:
    """Download the attachments among `links` after filtering, de-duplicating and choosing formats.

    A file whose URL is already stored is not downloaded again: these sites give a replaced
    file a new download URL, and fetching tens of megabytes every day to compare hashes would
    be a burden on them for nothing.
    """
    patterns = list(cfg.get("attachment_patterns") or [])
    excludes = list(cfg.get("attachment_exclude") or [])
    href_filter = cfg.get("attachment_href")  # links must also match this regex on the URL
    limit = int(cfg.get("max_attachments") or DEFAULT_MAX_ATTACHMENTS)

    candidates: list[dict] = []
    seen_urls: set[str] = set()
    for url, text in links:
        if href_filter and not re.search(href_filter, url):
            continue
        if patterns and not _matches_any(patterns, url, text):
            continue
        if excludes and _matches_any(excludes, url, text):
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        stem, ext = _split_ext(text) if text else ("", None)
        if ext is None:
            _, ext = _split_ext(urlsplit(url).path.rsplit("/", 1)[-1])
        candidates.append({"url": url, "text": text, "stem": stem or text, "ext": ext})

    # The same file offered in several formats: keep one (PDF, then HWPX, then HWP).
    best: dict[str, dict] = {}
    for cand in candidates:
        if cand["ext"] not in FORMAT_PREFERENCE:
            continue
        current = best.get(cand["stem"])
        if current is None or FORMAT_PREFERENCE.index(cand["ext"]) < FORMAT_PREFERENCE.index(current["ext"]):
            best[cand["stem"]] = cand
    chosen = []
    for cand in candidates:
        if cand["ext"] in FORMAT_PREFERENCE:
            if best[cand["stem"]] is not cand:
                continue
        elif cand["ext"] not in (None, "zip"):
            skipped.append({"title": cand["stem"], "reason": f"지원하지 않는 형식(.{cand['ext']})"})
            continue
        chosen.append(cand)

    attachments: list[Fetched] = []
    for cand in chosen[:limit]:
        if is_known is not None and is_known(cand["url"]):
            continue
        try:
            response = client.get(cand["url"], referer=referer)
        except FetchError as exc:
            status = getattr(exc, "status", None)
            if status is not None and 400 <= status < 500:
                log.warning("attachment skipped (%s): %s", exc, cand["url"])
                skipped.append({"title": cand["stem"], "reason": "내려받을 수 없음"})
                continue
            raise
        classified = _classify(response.content, response.headers.get("content-type"))
        if classified is not None and classified[0] == "html":
            classified = None  # a web page behind a link is not an attachment
        if classified is None:
            log.warning("attachment has no usable format: %s", cand["url"])
            skipped.append({"title": cand["stem"], "reason": "읽을 수 있는 형식이 아님"})
            continue
        fmt, data = classified
        title = cand["stem"]
        if not title:
            name = _filename(response)
            title = _split_ext(name)[0] if name else cand["url"]
        attachments.append(
            Fetched(
                url=cand["url"],
                title=title,
                format=fmt,
                content=data,
                publisher=publisher,
                published_at=published_at,
            )
        )
    for cand in chosen[limit:]:
        skipped.append({"title": cand["stem"], "reason": "첨부 수 제한"})
    return attachments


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
    children = _fetch_attachments(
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
    classified = _classify(response.content, response.headers.get("content-type"))
    if classified is None:
        raise FetchError(f"unsupported or empty file content from {url}")
    fmt, data = classified
    title = _fill_year(cfg.get("title") or "")
    if not title:
        name = _filename(response)
        title = _split_ext(name)[0] if name else source.get("name") or url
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
            children = _fetch_attachments(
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
    children = _fetch_attachments(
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

"""Documents to plain text: HTML, PDF, HWPX and HWP 5 bytes, and plain text in any of the usual Korean
encodings. Used by the benefits' collector (apps/benefits/collect/parse.py) and by the chat's attachments."""

from __future__ import annotations

import io
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections.abc import Sequence
from typing import Any

from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, Tag


log = logging.getLogger("life.doctext")

MIN_TEXT_CHARS = 200

_DROP_TAGS = {"script", "style", "noscript", "nav", "header", "footer", "template", "iframe", "svg"}
# Blocks that end the current line, and blocks that also leave a blank line (paragraph break).
_LINE_TAGS = {
    "div", "li", "dt", "dd", "thead", "tbody", "tfoot", "caption", "aside", "main", "form",
    "fieldset", "figure", "figcaption", "address", "hr",
}
_PARAGRAPH_TAGS = {
    "p", "ul", "ol", "dl", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
    "pre", "blockquote",
}
_PAGE_MARKER = re.compile(r"^\[p\.\d+\]$")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_CHARS.sub("", text)
    return unicodedata.normalize("NFC", text)


# --- html ----------------------------------------------------------------------------------------


def _cell_text(cell: Tag) -> str:
    return " ".join(cell.get_text(" ").split())


def _render(node: Tag, out: list[str]) -> None:
    for child in node.children:
        if isinstance(child, (Comment, Doctype)):
            continue
        if isinstance(child, NavigableString):
            out.append(str(child))
            continue
        if not isinstance(child, Tag) or child.name in _DROP_TAGS:
            continue
        if child.name == "br":
            out.append("\n")
        elif child.name == "tr":
            cells = [_cell_text(c) for c in child.find_all(["td", "th"])]
            cells = [c for c in cells if c]
            if cells:
                out.append("\n" + " | ".join(cells) + "\n")
        elif child.name in ("td", "th"):
            # A cell outside a row (broken markup): keep its text.
            out.append(" " + _cell_text(child) + " ")
        elif child.name in _PARAGRAPH_TAGS:
            out.append("\n\n")
            _render(child, out)
            out.append("\n\n")
        elif child.name in _LINE_TAGS:
            out.append("\n")
            _render(child, out)
            out.append("\n")
        else:
            _render(child, out)


def _collapse_lines(text: str) -> str:
    lines = []
    blank = True  # swallows leading blank lines
    for raw in text.split("\n"):
        line = " ".join(raw.replace("\xa0", " ").replace("　", " ").split())
        if not line:
            if not blank:
                lines.append("")
            blank = True
            continue
        lines.append(line)
        blank = False
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def html_to_text(html: bytes | str, *, selectors: Sequence[str] = ()) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(list(_DROP_TAGS)):
        tag.decompose()
    root: Tag = soup
    for selector in selectors:
        found = soup.select_one(selector)
        if found is not None:
            root = found
            break
    out: list[str] = []
    if isinstance(root, Tag) and root is not soup:
        out.append("\n")
    _render(root, out)
    return _normalize(_collapse_lines("".join(out)))


# --- pdf -----------------------------------------------------------------------------------------


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # font warnings are noise
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        reader.decrypt("")
    pages: list[str] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # one broken page must not lose the whole document
            log.warning("pdf page %d could not be read: %s", number, exc)
            text = ""
        text = _normalize(text)
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")
        pages.append(f"[p.{number}]\n{text}")
    return _normalize("\n\n".join(pages))


# --- hwpx ----------------------------------------------------------------------------------------

_SECTION_NAME = re.compile(r"^Contents/section(\d+)\.xml$", re.IGNORECASE)


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _paragraphs(element: ET.Element, lines: list[str]) -> None:
    if _local(element.tag) != "p":
        for child in element:
            _paragraphs(child, lines)
        return
    parts: list[str] = []
    nested: list[ET.Element] = []

    def collect(parent: ET.Element) -> None:
        for child in parent:
            name = _local(child.tag)
            if name == "t":
                parts.append("".join(child.itertext()))
            elif name == "p":
                nested.append(child)
            elif name == "tab":
                parts.append("\t")
            elif name == "lineBreak":
                parts.append("\n")
            else:
                collect(child)

    collect(element)
    line = "".join(parts)
    if line.strip():
        lines.append(line.strip("\n"))
    for child in nested:
        _paragraphs(child, lines)


def hwpx_to_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        sections = []
        for name in archive.namelist():
            match = _SECTION_NAME.match(name)
            if match:
                sections.append((int(match.group(1)), name))
        if not sections:
            raise ValueError("no Contents/section*.xml in the archive; not a HWPX file")
        lines: list[str] = []
        for _, name in sorted(sections):
            root = ET.fromstring(archive.read(name))
            _paragraphs(root, lines)
    return _normalize("\n".join(lines))


# --- hwp (HWP 5, OLE container) ------------------------------------------------------------------


class UnreadableDocument(Exception):
    """The file is of a kind we knowingly cannot read. The message is a Korean reason for the user."""


_HWPTAG_PARA_TEXT = 67
_HWP_EXTENDED_CONTROLS = frozenset(range(1, 10)) | frozenset(range(11, 13)) | frozenset(range(14, 24))
_HWP_SIGNATURE = b"HWP Document File"
_HWP_SECTION_NAME = re.compile(r"^Section(\d+)$")


def _hwp_para_text(payload: bytes) -> str:
    units = [int.from_bytes(payload[i:i + 2], "little") for i in range(0, len(payload) - 1, 2)]
    out: list[int] = []  # text units, with ASCII replacements for a few controls
    index = 0
    while index < len(units):
        unit = units[index]
        if unit in _HWP_EXTENDED_CONTROLS:
            if unit == 9:
                out.append(9)
            index += 8
            continue
        index += 1
        if unit == 10:
            out.append(10)
        elif unit == 24:
            out.append(ord("-"))
        elif unit in (30, 31):
            out.append(32)
        elif unit < 32:
            continue
        else:
            out.append(unit)
    raw = b"".join(u.to_bytes(2, "little") for u in out)
    return raw.decode("utf-16-le", errors="replace")


def _hwp_paragraphs(stream: bytes) -> list[str]:
    """Paragraph texts of one uncompressed BodyText section stream."""
    paragraphs: list[str] = []
    pos = 0
    total = len(stream)
    while pos + 4 <= total:
        header = int.from_bytes(stream[pos:pos + 4], "little")
        pos += 4
        tag = header & 0x3FF
        size = (header >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > total:
                break
            size = int.from_bytes(stream[pos:pos + 4], "little")
            pos += 4
        if pos + size > total:
            break
        payload = stream[pos:pos + size]
        pos += size
        if tag == _HWPTAG_PARA_TEXT:
            text = _hwp_para_text(payload).strip()
            if text:
                paragraphs.append(text)
    return paragraphs


def hwp_to_text(data: bytes) -> str:
    import olefile

    if not olefile.isOleFile(io.BytesIO(data)):
        raise UnreadableDocument("HWP 5 형식이 아니어서 읽지 못합니다.")
    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception as exc:
        raise UnreadableDocument("HWP 5 형식이 아니어서 읽지 못합니다.") from exc
    with ole:
        if not ole.exists("FileHeader"):
            raise UnreadableDocument("HWP 5 형식이 아니어서 읽지 못합니다.")
        header = ole.openstream("FileHeader").read()
        if not header.startswith(_HWP_SIGNATURE) or len(header) < 40:
            raise UnreadableDocument("HWP 5 형식이 아니어서 읽지 못합니다.")
        props = int.from_bytes(header[36:40], "little")
        if props & 2:
            raise UnreadableDocument("암호가 걸린 HWP 파일이라 읽지 못합니다.")
        if props & 4:
            raise UnreadableDocument("배포용 HWP 파일이라 읽지 못합니다.")
        compressed = bool(props & 1)
        sections: list[tuple[int, list[str]]] = []
        for entry in ole.listdir(streams=True, storages=False):
            if len(entry) == 2 and entry[0] == "BodyText":
                match = _HWP_SECTION_NAME.match(entry[1])
                if match:
                    sections.append((int(match.group(1)), entry))
        if not sections:
            raise UnreadableDocument("HWP 본문을 찾지 못했습니다.")
        paragraphs: list[str] = []
        for _, entry in sorted(sections):
            raw = ole.openstream(entry).read()
            stream = zlib.decompress(raw, -15) if compressed else raw
            paragraphs.extend(_hwp_paragraphs(stream))
    return _normalize("\n".join(paragraphs))


# --- plain text ---------------------------------------------------------------------------------


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return _normalize(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    return _normalize(data.decode("utf-8", errors="replace"))


def _meaningful_chars(text: str) -> int:
    return len("".join(line for line in text.split("\n") if not _PAGE_MARKER.match(line.strip())).strip())

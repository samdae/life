"""What a fetch brings back: a document (Fetched, its attachments as children), and which kind of file some
bytes are (PDF, HWPX, HWP, HTML, text, or a zip to take the document out of).

docs/impl/31-apps-benefits-collect.md"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import unquote

import httpx

SUPPORTED_FORMATS = ("html", "pdf", "hwpx", "hwp", "txt")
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


def classify(content: bytes, content_type: str | None) -> tuple[str, bytes] | None:
    """(format, bytes) ready to store, or None when the content cannot be used."""
    fmt = sniff_format(content, content_type)
    if fmt == "zip":
        return unwrap_archive(content)
    if fmt in SUPPORTED_FORMATS:
        return fmt, content
    return None


def response_filename(response: httpx.Response) -> str | None:
    disposition = response.headers.get("content-disposition") or ""
    match = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", disposition, re.IGNORECASE)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', disposition, re.IGNORECASE)
    return match.group(1).strip() if match else None


def split_ext(name: str) -> tuple[str, str | None]:
    """('stem', 'pdf') for 'stem.pdf'; the extension is None when it is not a known one."""
    name = " ".join(name.split())
    match = re.match(r"^(.*)\.([A-Za-z0-9]{2,5})$", name)
    if match and match.group(2).lower() in KNOWN_EXTENSIONS:
        return match.group(1).strip(), match.group(2).lower()
    return name, None

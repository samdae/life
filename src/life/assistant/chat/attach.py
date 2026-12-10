"""Files sent with a chat message: photos and documents. See docs/IMPLEMENTATION.md section 8.14
("Attachments").

A photo goes to the model as an image (the phone shrinks it to a JPEG first, which also drops
its location data). A document (PDF, 한글 HWP/HWPX, Word DOCX, plain text) is read into text here,
with the parser the daily collection uses, and the text goes into the prompt. Everything is
checked before anything is written, so a refused upload leaves nothing behind. Files live under
`data/uploads/<member id>/` and are deleted after KEEP_DAYS; the turn keeps their names.
"""

from __future__ import annotations

import io
import logging
import re
import secrets
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from life.core import config
from life.apps.benefits.collect import parse

log = logging.getLogger("life.pipeline")

MAX_FILES = 4
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
KEEP_DAYS = 30
TEXT_CHARS_PER_FILE = 20_000
TEXT_CHARS_TOTAL = 40_000
MIN_TEXT_CHARS = 20  # a PDF with fewer readable characters is a scan (pages of pictures)
NAME_CHARS = 80

IMAGE_FORMATS = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
DOCUMENT_FORMATS = {
    "pdf": "application/pdf",
    "hwp": "application/x-hwp",
    "hwpx": "application/hwp+zip",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
}
TEXT_SUFFIXES = (".txt", ".csv", ".md", ".tsv")
KIND_LABELS = {"image": "사진", "document": "문서"}

UNSUPPORTED = "사진(JPG·PNG·WEBP·GIF)이나 문서(PDF·한글·워드·텍스트)만 올릴 수 있어요."


class AttachmentError(ValueError):
    """An upload that cannot be taken; the message is shown to the member."""


def uploads_dir(member_id: int) -> Path:
    path = config.data_dir() / "uploads" / str(int(member_id))
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean_name(name: str | None) -> str:
    text = unicodedata.normalize("NFC", (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    text = re.sub(r"[\x00-\x1f\x7f]", "", text).strip()
    if len(text) > NAME_CHARS:
        stem, dot, ext = text.rpartition(".")
        text = (stem[: NAME_CHARS - len(ext) - 2] + "…." + ext) if dot and len(ext) <= 6 else text[:NAME_CHARS]
    return text or "파일"


def sniff(data: bytes, name: str) -> tuple[str, str]:
    """(kind, format) from the file's first bytes (the name only for plain text)."""
    head = data[:16]
    if head.startswith(b"\xff\xd8\xff"):
        return "image", "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "png"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image", "gif"
    if head.startswith(b"%PDF-"):
        return "document", "pdf"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "document", "hwp"  # an OLE file; hwp_to_text says when it is not HWP 5
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile:
            raise AttachmentError(UNSUPPORTED) from None
        if "word/document.xml" in names:
            return "document", "docx"
        if any(n.lower().startswith("contents/section") for n in names):
            return "document", "hwpx"
        raise AttachmentError(UNSUPPORTED)
    if name.lower().endswith(TEXT_SUFFIXES) and b"\x00" not in data[:4096]:
        return "document", "txt"
    raise AttachmentError(UNSUPPORTED)


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_to_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    lines = []
    for p in root.iter(f"{_W}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{_W}t":
                parts.append(node.text or "")
            elif node.tag == f"{_W}tab":
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def document_text(fmt: str, data: bytes) -> str:
    try:
        if fmt == "pdf":
            text = parse.pdf_to_text(data)
        elif fmt == "hwp":
            text = parse.hwp_to_text(data)
        elif fmt == "hwpx":
            text = parse.hwpx_to_text(data)
        elif fmt == "docx":
            text = docx_to_text(data)
        else:
            text = parse._decode_text(data)
    except parse.UnreadableDocument as exc:
        raise AttachmentError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - a broken file is the member's to fix, not a server error
        log.info("attachment: %s could not be read: %s", fmt, exc)
        raise AttachmentError("문서를 읽지 못했어요. 파일이 깨졌거나 암호가 걸려 있을 수 있어요.") from exc
    chars = parse._meaningful_chars(text)
    if fmt == "pdf" and chars < MIN_TEXT_CHARS:  # pages of pictures: a scan
        raise AttachmentError("이 문서에서 글자를 읽지 못했어요. 스캔한 문서라면 사진으로 찍어 올려 주세요.")
    if chars == 0:
        raise AttachmentError("글자가 없는 문서예요.")
    return text


def save(member_id: int, files: list[tuple[str | None, bytes]]) -> list[dict]:
    """Check every file, then write them. Returns the attachment entries kept on the turn:
    {n, kind, format, name, size, file, text_file, chars} (paths relative to the data folder)."""
    if not files:
        return []
    if len(files) > MAX_FILES:
        raise AttachmentError(f"파일은 한 번에 {MAX_FILES}개까지 올릴 수 있어요.")
    total = sum(len(data) for _, data in files)
    if total > MAX_TOTAL_BYTES:
        raise AttachmentError(f"한 번에 올리는 파일은 모두 합쳐 {MAX_TOTAL_BYTES // 1024 // 1024}MB까지예요.")
    checked = []
    for raw_name, data in files:
        name = clean_name(raw_name)
        if not data:
            raise AttachmentError(f"{name}: 빈 파일이에요.")
        try:
            kind, fmt = sniff(data, name)
        except AttachmentError as exc:
            raise AttachmentError(f"{name}: {exc}") from None
        limit = MAX_IMAGE_BYTES if kind == "image" else MAX_DOCUMENT_BYTES
        if len(data) > limit:
            raise AttachmentError(f"{name}: {KIND_LABELS[kind]}은 {limit // 1024 // 1024}MB까지 올릴 수 있어요.")
        text = None
        if kind == "document":
            try:
                text = document_text(fmt, data)
            except AttachmentError as exc:
                raise AttachmentError(f"{name}: {exc}") from None
        checked.append((name, kind, fmt, data, text))

    folder = uploads_dir(member_id)
    out = []
    for n, (name, kind, fmt, data, text) in enumerate(checked):
        token = secrets.token_hex(8)
        ext = "jpg" if fmt == "jpeg" else fmt
        path = folder / f"{token}.{ext}"
        path.write_bytes(data)
        entry = {"n": n, "kind": kind, "format": fmt, "name": name, "size": len(data),
                 "file": path.relative_to(config.data_dir()).as_posix(), "text_file": None, "chars": None}
        if text is not None:
            text_path = folder / f"{token}.txt"
            text_path.write_text(text, encoding="utf-8", newline="\n")
            entry["text_file"] = text_path.relative_to(config.data_dir()).as_posix()
            entry["chars"] = len(text)
        out.append(entry)
    return out


def _resolve(rel: str | None) -> Path | None:
    """A stored path, only when it is a file inside the uploads folder."""
    if not rel:
        return None
    root = (config.data_dir() / "uploads").resolve()
    path = (config.data_dir() / rel).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return path


def path_of(att: dict) -> Path | None:
    """The file of an attachment, or None when it is gone (older than KEEP_DAYS)."""
    return _resolve(att.get("file"))


def mime_of(att: dict) -> str:
    return IMAGE_FORMATS.get(att.get("format"), DOCUMENT_FORMATS.get(att.get("format"), "application/octet-stream"))


def text_of(att: dict) -> str | None:
    path = _resolve(att.get("text_file"))
    return path.read_text(encoding="utf-8") if path else None


def image_paths(attachments: list[dict] | None) -> list[Path]:
    return [p for a in attachments or [] if a.get("kind") == "image" for p in [path_of(a)] if p is not None]


def label(att: dict) -> str:
    return f"[첨부 {att['n'] + 1}] {KIND_LABELS.get(att.get('kind'), '파일')} {att.get('name') or ''}".rstrip()


def prompt_text(attachments: list[dict] | None) -> str:
    """The chat prompt's `attachments`: one line per file, then each document's text (cut at
    TEXT_CHARS_PER_FILE and TEXT_CHARS_TOTAL in all), or 없음."""
    if not attachments:
        return "없음"
    lines, left, image_no = [], TEXT_CHARS_TOTAL, 0
    for att in attachments:
        if att.get("kind") == "image":
            if path_of(att) is None:
                lines.append(f"{label(att)}: (보관 기간이 지나 볼 수 없음)")
                continue
            image_no += 1
            lines.append(f"{label(att)}: 이 글과 함께 보낸 그림 {image_no}번째")
            continue
        text = text_of(att)
        if text is None:
            lines.append(f"{label(att)}: (보관 기간이 지나 볼 수 없음)")
            continue
        limit = min(TEXT_CHARS_PER_FILE, left)
        cut = text[:limit]
        left -= len(cut)
        note = f" (길어서 앞 {len(cut):,}자만)" if len(cut) < len(text) else ""
        lines.append(f"{label(att)}{note}:\n=== 첨부 {att['n'] + 1} 글자 시작 ===\n{cut}\n=== 첨부 {att['n'] + 1} 글자 끝 ===")
    return "\n".join(lines)


def words_of(attachments: list[dict] | None) -> str:
    """The documents' text, for checking quotes (photos have no text to check against)."""
    return "\n".join(t for a in attachments or [] if a.get("kind") == "document" for t in [text_of(a)] if t)


def history_note(attachments: list[dict] | None) -> str:
    """How an earlier turn's files show in the chat history: names only."""
    if not attachments:
        return ""
    return " (" + ", ".join(f"{KIND_LABELS.get(a.get('kind'), '파일')} {a.get('name')}" for a in attachments) + " 첨부)"


def cleanup(days: int = KEEP_DAYS, now: float | None = None) -> int:
    """Delete uploads older than `days`. Returns how many files went."""
    root = config.data_dir() / "uploads"
    if not root.is_dir():
        return 0
    cutoff = (now if now is not None else time.time()) - days * 86400
    removed = 0
    for path in root.glob("*/*"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed

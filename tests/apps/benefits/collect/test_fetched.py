"""A fetched document and telling which kind of file some bytes are (collect/fetched.py)."""

from life.apps.benefits.collect.fetched import Fetched, sniff_format, unwrap_archive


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


def test_fetched_defaults():
    item = Fetched(url="u", title="t", format="html", content=b"")
    assert item.meta == {} and item.children == [] and item.publisher is None

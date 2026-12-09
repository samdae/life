"""Helpers for the collect tests: fixture loading, a fake site over httpx.MockTransport."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "collect"


@pytest.fixture
def fixture_bytes():
    def load(name: str) -> bytes:
        return (FIXTURES / name).read_bytes()

    return load


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of ASCII text per page (no external tools needed)."""
    objects: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font_id = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


HWPX_NS = (
    'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
)


def make_hwpx(sections: list[list[str]], *, table_cells: list[str] | None = None) -> bytes:
    """A small HWPX (zip) with one section file per list of paragraphs."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("version.xml", "<version/>")
        for index, paragraphs in enumerate(sections):
            body = "".join(
                f'<hp:p id="{n}"><hp:run charPrIDRef="1"><hp:t>{text}</hp:t></hp:run></hp:p>'
                for n, text in enumerate(paragraphs)
            )
            if table_cells and index == 0:
                cells = "".join(
                    f'<hp:tc><hp:subList><hp:p><hp:run><hp:t>{c}</hp:t></hp:run></hp:p></hp:subList></hp:tc>'
                    for c in table_cells
                )
                body += (
                    '<hp:p id="99"><hp:run><hp:tbl><hp:tr>' + cells + "</hp:tr></hp:tbl></hp:run></hp:p>"
                )
            z.writestr(
                f"Contents/section{index}.xml",
                f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {HWPX_NS}>{body}</hs:sec>',
            )
        z.writestr("Contents/header.xml", "<head/>")
    return out.getvalue()


def make_zip(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return out.getvalue()


HWP_BYTES = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64


class FakeSite:
    """Serves {url: (body, content_type, extra_headers)} over httpx.MockTransport and logs requests."""

    def __init__(self, routes: dict[str, tuple[bytes, str] | tuple[bytes, str, dict] | int]):
        self.routes = dict(routes)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = str(request.url)
        route = self.routes.get(key)
        if route is None:
            return httpx.Response(404, content=b"not found")
        if isinstance(route, int):
            return httpx.Response(route)
        body, ctype, *extra = route
        headers = {"content-type": ctype}
        for name, value in (extra[0] if extra else {}).items():
            headers[name] = value.encode("utf-8")  # real servers send UTF-8 file names
        return httpx.Response(200, content=body, headers=headers)

    def client(self, **kwargs):
        from life.collect.http import PoliteClient

        return PoliteClient(delay_sec=0, transport=httpx.MockTransport(self.handler), **kwargs)

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Retries and politeness delays must not slow the tests down."""
    from life.collect import http

    monkeypatch.setattr(http, "_sleep", lambda seconds: None)


@pytest.fixture
def pdf_factory():
    return make_pdf


@pytest.fixture
def hwpx_factory():
    return make_hwpx


@pytest.fixture
def zip_factory():
    return make_zip


@pytest.fixture
def hwp_bytes():
    return HWP_BYTES


@pytest.fixture
def site_factory():
    return FakeSite

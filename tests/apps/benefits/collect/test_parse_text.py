import unicodedata

import pytest

from life.apps.benefits.collect.parse import split_sections
from life.core.doctext import (
    UnreadableDocument,
    _hwp_paragraphs,
    html_to_text,
    hwp_to_text,
    hwpx_to_text,
    pdf_to_text,
)


def test_html_to_text_drops_chrome_and_keeps_tables():
    html = """<html><head><title>t</title><style>p{}</style><script>var x=1;</script></head><body>
    <header>HEADER</header><nav>NAV</nav>
    <div id="main"><h1>제목</h1><p>첫 문단입니다.</p><p>둘째   문단<br>줄바꿈</p>
    <table><tr><th>구분</th><th>금액</th></tr><tr><td>월세</td><td>1,000만원</td></tr></table></div>
    <footer>FOOTER</footer></body></html>"""
    text = html_to_text(html)
    assert "HEADER" not in text and "NAV" not in text and "FOOTER" not in text and "var x" not in text
    assert "구분 | 금액" in text
    assert "월세 | 1,000만원" in text
    assert "둘째 문단\n줄바꿈" in text
    assert "\n\n\n" not in text


def test_html_to_text_uses_first_matching_selector():
    html = "<body><div id=a>A text</div><div class=b>B text</div><div>other</div></body>"
    assert html_to_text(html, selectors=["#missing", ".b", "#a"]) == "B text"
    assert "other" in html_to_text(html, selectors=["#missing"])  # no match: whole page


def test_html_to_text_accepts_bytes_and_normalizes():
    decomposed = unicodedata.normalize("NFD", "한글")
    text = html_to_text(f"<p>{decomposed}</p>\r\n<p>줄</p>".encode("utf-8"))
    assert text == unicodedata.normalize("NFC", "한글") + "\n\n줄"
    assert "\r" not in text


def test_pdf_to_text_marks_pages(pdf_factory):
    text = pdf_to_text(pdf_factory(["first page text", "second page text"]))
    assert text.startswith("[p.1]\n")
    assert "\n\n[p.2]\n" in text
    assert "first page text" in text and "second page text" in text
    assert text.index("first") < text.index("[p.2]") < text.index("second")


def test_pdf_to_text_real_korean_fixture(fixture_bytes):
    text = pdf_to_text(fixture_bytes("korea_press_release.pdf"))
    assert text.startswith("[p.1]\n")
    assert "세제개편안" in text
    assert unicodedata.is_normalized("NFC", text)
    assert "\r" not in text


def test_pdf_to_text_rejects_garbage():
    with pytest.raises(Exception):
        pdf_to_text(b"this is not a pdf")


def test_hwpx_to_text_reads_sections_in_order(hwpx_factory):
    # section10 sorts before section2 as text, but must come after it as a number
    data = hwpx_factory([["첫 문단", "둘째 문단"], ["다음 구역 문단"]], table_cells=["표 칸1", "표 칸2"])
    text = hwpx_to_text(data)
    assert text.splitlines()[:2] == ["첫 문단", "둘째 문단"]
    assert text.index("둘째 문단") < text.index("표 칸1") < text.index("표 칸2") < text.index("다음 구역 문단")


def test_hwpx_section_numbers_sorted_numerically(zip_factory):
    ns = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'

    def sec(text):
        return f'<sec {ns}><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></sec>'.encode()

    data = zip_factory(
        {
            "Contents/section10.xml": sec("열번째"),
            "Contents/section2.xml": sec("두번째"),
            "Contents/section0.xml": sec("첫번째"),
        }
    )
    assert hwpx_to_text(data) == "첫번째\n두번째\n열번째"


def test_hwpx_to_text_rejects_zip_without_sections(zip_factory):
    with pytest.raises(ValueError):
        hwpx_to_text(zip_factory({"a.txt": b"x"}))


# --- split_sections ---------------------------------------------------------------------------


def test_split_sections_single_section_and_heading():
    text = "제목 줄\n\n본문 문단입니다."
    assert split_sections(text, max_chars=1000) == [("제목 줄", text)]


def test_split_sections_long_first_line_has_no_heading():
    text = "가" * 80 + "\n\n본문"
    [(heading, body)] = split_sections(text, max_chars=1000)
    assert heading is None and body == text


def test_split_sections_empty_text():
    assert split_sections("", max_chars=100) == []
    assert split_sections("\n\n  \n", max_chars=100) == []


def test_split_sections_respects_max_chars_and_keeps_every_line():
    paragraphs = [f"문단 {i}\n" + "내용 " * 10 for i in range(30)]
    text = "\n\n".join(paragraphs)
    sections = split_sections(text, max_chars=200)
    assert len(sections) > 1
    assert all(len(body) <= 200 for _, body in sections)
    original = [line for line in text.splitlines() if line.strip()]
    rebuilt = [line for _, body in sections for line in body.splitlines() if line.strip()]
    assert rebuilt == original  # nothing lost, nothing cut inside a line


def test_split_sections_cuts_at_page_markers_before_paragraph_breaks():
    page1 = "[p.1]\n" + "가나다라 " * 20
    page2 = "[p.2]\n" + "마바사아 " * 20
    text = page1 + "\n\n" + page2
    sections = split_sections(text, max_chars=len(page1) + 10)
    assert len(sections) == 2
    assert sections[0][1].startswith("[p.1]")
    assert sections[1][1].startswith("[p.2]")


def test_split_sections_page_marker_is_not_a_heading():
    text = "[p.1]\n개요\n\n내용"
    [(heading, _)] = split_sections(text, max_chars=1000)
    assert heading == "개요"


def test_split_sections_long_paragraph_is_cut_between_lines():
    lines = [f"줄 번호 {i:03d} " + "x" * 20 for i in range(40)]
    text = "\n".join(lines)  # one paragraph, no blank line
    sections = split_sections(text, max_chars=150)
    assert all(len(body) <= 150 for _, body in sections)
    assert [l for _, body in sections for l in body.splitlines()] == lines


def test_split_sections_single_overlong_line_is_cut_at_max_chars():
    text = "a" * 250 + "\n짧은 줄"
    sections = split_sections(text, max_chars=100)
    assert all(len(body) <= 100 for _, body in sections)
    joined = "".join(body.replace("\n", "") for _, body in sections)
    assert joined == "a" * 250 + "짧은 줄"
    assert sections[0][1] == "a" * 100


def test_split_sections_heading_skips_page_numbers_and_garbage():
    [(heading, _)] = split_sections("55\n제1장 총칙\n\n내용", max_chars=1000)
    assert heading == "제1장 총칙"
    [(heading, _)] = split_sections("[p.3]\n- 26 -\n\x01\x02 ##\n개요 안내\n\n내용", max_chars=1000)
    assert heading == "개요 안내"
    [(heading, _)] = split_sections("- 26 -\nSummary\n내용", max_chars=1000)
    assert heading == "Summary"


def test_split_sections_first_meaningful_long_line_has_no_heading():
    [(heading, _)] = split_sections("55\n" + "가" * 70 + "\n짧은 줄", max_chars=1000)
    assert heading is None
    [(heading, _)] = split_sections("55\n- 26 -", max_chars=1000)
    assert heading is None


def test_split_sections_invalid_limit():
    with pytest.raises(ValueError):
        split_sections("x", max_chars=0)


# --- hwp (HWP 5) ------------------------------------------------------------------------------


def _hwp_record(tag: int, payload: bytes, *, level: int = 0, long_form: bool = False) -> bytes:
    size = 0xFFF if long_form else len(payload)
    assert long_form or size < 0xFFF
    header = tag | (level << 10) | (size << 20)
    out = header.to_bytes(4, "little")
    if long_form:
        out += len(payload).to_bytes(4, "little")
    return out + payload


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-le")


def _units(*values: int) -> bytes:
    return b"".join(v.to_bytes(2, "little") for v in values)


def test_hwp_paragraphs_plain_paragraph():
    stream = _hwp_record(67, _utf16("안녕하세요") + _units(13))
    assert _hwp_paragraphs(stream) == ["안녕하세요"]


def test_hwp_paragraphs_controls_in_the_middle():
    extended = _units(2) + b"\x00" * 12 + _units(2)  # 8 units: the control, 6 payload units, the closing code
    tab = _units(9) + b"\x00" * 12 + _units(9)  # a tab is an 8-unit control too
    payload = _utf16("앞") + tab + _utf16("뒤") + extended + _utf16("끝") + _units(30) + _utf16("뒤") + _units(24, 10, 13)
    assert _hwp_paragraphs(_hwp_record(67, payload)) == ["앞\t뒤끝 뒤-"]


def test_hwp_paragraphs_surrogate_pair_survives():
    assert _hwp_paragraphs(_hwp_record(67, _utf16("가😀나"))) == ["가😀나"]


def test_hwp_paragraphs_long_size_form_and_non_text_records():
    long_text = "가" * 3000  # 6000 bytes: needs the 0xFFF escape
    stream = (
        _hwp_record(66, b"\x01\x02\x03")  # not a text record
        + _hwp_record(67, _utf16(long_text), long_form=True)
        + _hwp_record(68, _utf16("무시"), level=1)
        + _hwp_record(67, _utf16("   ") + _units(13))  # blank paragraph is dropped
        + _hwp_record(67, _utf16("둘째"))
    )
    assert _hwp_paragraphs(stream) == [long_text, "둘째"]


def test_hwp_paragraphs_truncated_last_record_is_ignored():
    good = _hwp_record(67, _utf16("완전한 문단"))
    cut = _hwp_record(67, _utf16("잘린 문단"))[:-3]
    assert _hwp_paragraphs(good + cut) == ["완전한 문단"]
    assert _hwp_paragraphs(good + b"\x01\x02") == ["완전한 문단"]
    assert _hwp_paragraphs(b"") == []


def test_hwp_to_text_rejects_non_ole_bytes():
    with pytest.raises(UnreadableDocument) as info:
        hwp_to_text(b"this is not an OLE file")
    assert "HWP" in str(info.value)


def test_hwp_to_text_rejects_broken_ole_header(hwp_bytes):
    with pytest.raises(UnreadableDocument):
        hwp_to_text(hwp_bytes)

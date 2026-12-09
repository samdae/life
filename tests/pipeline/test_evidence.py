from life.pipeline.evidence import (evidence_windows, locate_quote, normalize_text, quote_in_text)


def test_normalize_drops_space_and_unifies():
    assert normalize_text("총급여 8,000만원 ～ 1,2") == "총급여8000만원~1,2".replace("1,2", "12")
    assert normalize_text("ㆍ•‧∙·") == "·····"
    assert normalize_text("\u201cA\u201d \u2018b\u2019") == "\"A\"'b'"
    assert normalize_text("Ａ１，０００") == "A1000"
    assert normalize_text("a, b") == "a,b"


def test_quote_across_line_break_and_fullwidth():
    text = "앞부분\n월세액의\n15%를 세액공제 받을 수 있다.\n뒷부분"
    assert quote_in_text("월세액의 15%를 세액공제", text)
    text2 = "총급여 ８，０００만원 이하"
    assert quote_in_text("총급여 8,000만원 이하", text2)
    assert quote_in_text("총급여 8000만원", text2)


def test_curly_quotes_and_middle_dots():
    text = "‘주택임차차입금’ 원리금 상환액 공제 (근로자ㆍ세대주)"
    assert quote_in_text("'주택임차차입금' 원리금 상환액", text)
    assert quote_in_text("근로자·세대주", text)


def test_short_none_and_missing():
    assert not quote_in_text(None, "abc abc abc")
    assert not quote_in_text("a b", "a b a b")
    assert not quote_in_text("전혀 다른 구절입니다", "원문")
    assert locate_quote("", "x") is None


def test_locate_returns_original_span():
    text = "AB 월세액의\n15% 공제 끝"
    span = locate_quote("월세액의15%공제", text)
    assert span is not None
    assert text[span[0]:span[1]] == "월세액의\n15% 공제"
    text = "가 1,000원 나"
    s, e = locate_quote("1000원", text)
    assert text[s:e] == "1,000원"


def test_windows_short_text_returned_whole():
    assert evidence_windows("짧은 글", ["짧은 글입니다"], max_chars=100) == "짧은 글"


def _long(n=60):
    return "\n".join(f"line {i:03d} filler text here" for i in range(n))


def test_windows_single_span_widened_to_lines():
    text = _long() + "\n금액은 5,000원이다 핵심\n" + _long()
    out = evidence_windows(text, ["금액은 5000원이다 핵심"], max_chars=600, radius=20)
    assert "금액은 5,000원이다 핵심" in out
    assert len(out) <= 600
    assert out.startswith("line") and out.endswith("here")


def test_windows_merges_and_orders_with_gap():
    a, b = "첫번째 핵심 문장입니다", "두번째 핵심 문장입니다"
    text = _long() + "\n" + a + "\n" + _long() + "\n" + b + "\n" + _long()
    out = evidence_windows(text, [b, a], max_chars=3000, radius=10)
    assert out.index(a) < out.index(b)
    assert "\n[…]\n" in out
    near = a + "\n" + b
    merged = evidence_windows(_long() + "\n" + near + "\n" + _long(), [a, b], max_chars=3000, radius=10)
    assert merged.count("[…]") == 0 and a in merged and b in merged


def test_windows_cap_leaves_out_pieces():
    a, b = "첫번째 핵심 문장입니다", "두번째 핵심 문장입니다"
    text = _long() + "\n" + a + "\n" + _long() + "\n" + b + "\n" + _long()
    out = evidence_windows(text, [a, b], max_chars=15, radius=0)
    assert len(out) <= 15 and a in out and b not in out
    assert len(evidence_windows(text, [a, b], max_chars=len(a) + len(b) + 10, radius=0)) <= len(a) + len(b) + 10


def test_windows_no_quote_fallback():
    text = _long()
    assert evidence_windows(text, ["없는 구절입니다"], max_chars=50) == text[:50]
    assert evidence_windows(text, [], max_chars=50) == text[:50]

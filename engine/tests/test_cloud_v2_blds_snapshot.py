"""Validate strict parsing of the pinned electronic Civil Code."""

import json

import pytest

from VietLawAssist_Cloud_V2.data.export_blds2015_snapshot import (
    compare_text,
    decode_document,
    export_snapshot,
    parse_provisions,
)


HEADING = '<p class="prov-chapter"><strong>Chương I<br/>QUY ĐỊNH CHUNG</strong></p>'
ARTICLE = '<p class="prov-article" id="article-{number}"><strong>Điều {number}. Điều thử</strong></p>'
CLAUSE = '<p class="prov-clause">1. Khoản thử</p>'
POINTS = '<p class="prov-item">a) Điểm thử</p><p class="prov-item">b) Điểm tiếp</p>'
CONTINUATION = (
    '<p class="prov-content">Đoạn có <a href="/luat">liên kết</a> hợp lệ.<br/>'
    'Vẫn giữ đoạn tiếp theo.</p>'
)


def test_keeps_clauses_points_continuations_and_merged_article():
    html = (
        HEADING
        + ARTICLE.format(number=1)
        + CLAUSE + POINTS + CONTINUATION
        + '<p class="prov-chapter"><strong>Chương II</strong></p>'
        + '<p class="prov-chapter"><strong>TIÊU ĐỀ TÁCH</strong></p>'
        + ARTICLE.format(number=2)
        + '<p class="prov-article" data-merged="true">Nội dung cả điều.</p>'
    )
    first, second = parse_provisions(html, expected_count=2)
    assert first.chapter_title == "Chương I: QUY ĐỊNH CHUNG"
    assert first.full_text == (
        "1. Khoản thử\na) Điểm thử\nb) Điểm tiếp\nĐoạn có liên kết hợp lệ.\n"
        "Vẫn giữ đoạn tiếp theo."
    )
    assert first.clause_numbers == (1,)
    assert first.points_by_clause == {1: ("a", "b")}
    assert second.chapter_title == "Chương II: TIÊU ĐỀ TÁCH"
    assert second.full_text == "Nội dung cả điều."


@pytest.mark.parametrize("body", [
    HEADING + ARTICLE.format(number=2) + CLAUSE,
    HEADING + ARTICLE.format(number=1) + CLAUSE + ARTICLE.format(number=1) + CLAUSE,
    HEADING + ARTICLE.format(number=1),
    HEADING + ARTICLE.format(number=1) + '<p class="prov-clause">2. Thiếu khoản đầu</p>',
    HEADING + ARTICLE.format(number=1) + CLAUSE + '<p class="prov-item">b) Thiếu điểm a</p>',
    HEADING + ARTICLE.format(number=1) + '<p class="new-kind">Không được bỏ sót đoạn.</p>',
])
def test_malformed_provision_fails_closed(body):
    with pytest.raises(ValueError):
        parse_provisions(body, expected_count=1)


def test_decodes_single_embedded_law_and_rejects_duplicate():
    body = "<table><tr><td>Luật số: 91/2015/QH13</td></tr></table>" + HEADING + ARTICLE.format(number=1) + CLAUSE
    script = "<script>self.__next_f.push(" + json.dumps([1, body]) + ")</script>"
    assert decode_document("<html>" + script + "</html>") == body
    with pytest.raises(ValueError):
        decode_document(script + script)
    with pytest.raises(ValueError):
        decode_document(html="<script>self.__next_f.push([1,\"foreign law\"])</script>")


def test_differentiates_whitespace_spelling_and_changed_text():
    assert compare_text("quyền", "quyền") == "exact"
    assert compare_text("a\nb", "a b") == "whitespace_only"
    assert compare_text("thoả thuận", "thỏa thuận") == "diphthong_only"
    assert compare_text("không phải trả", "phải trả") == "text_differs"


def test_unpinned_html_and_existing_output_are_rejected(tmp_path):
    source = tmp_path / "source.html"
    source.write_text("html tự tạo", encoding="utf-8")
    canonical = tmp_path / "canonical.json"
    output = tmp_path / "output"
    with pytest.raises(ValueError, match="SHA-256"):
        export_snapshot(source, canonical, output)
    assert not output.exists()

    output.mkdir()
    retained = output / "existing.json"
    retained.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_snapshot(source, canonical, output)
    assert retained.read_text(encoding="utf-8") == "keep"

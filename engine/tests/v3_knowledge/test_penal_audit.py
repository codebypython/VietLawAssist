"""Fixture checks for PDF article boundaries and source metadata semantics."""

import json

import pytest

from research.v3.knowledge.official import AuditError, evidence_hash
from research.v3.knowledge.penal_audit import align, parse_pdf_xml, flags


FAKE = """<?xml version="1.0" encoding="UTF-8"?>
<pdf2xml producer="poppler" version="fixture">
<page number="5">
<fontspec id="0" size="21" /><fontspec id="1" size="14"/><fontspec id="2" size="18"/>
<text font="0">5</text>
<text font="0"><b>Điều 9. Tên điều dài</b></text>
<text font="1">5</text>
<text font="0"><b>qua hai dòng</b></text>
<text font="0">1. Nội dung.</text>
<text font="0">Điều 76 của Bộ luật này.</text>
<text font="0">2. </text>
<text font="1">7</text>
<text font="0">Thêm một khoản.</text>
<text font="0"><b>Điều 10</b></text>
<text font="0">.</text>
<text font="0"><b>Điều kế tiếp</b></text>
<text font="0">Xét tiếp</text>
<text font="2">Khoản này được sửa đổi, bổ sung theo quy định</text>
<text font="2">tham chiếu.</text>
</page>
<page number="6">
<text font="0">6</text>
<text font="0">việc chuyển trang.</text>
<text font="0"><b>Mục 1</b></text>
<text font="0"><b>Tiêu đề của mục</b></text>
<text font="0"><b>Điều 12. Tuổi</b></text>
<text font="0">Điều kiện.</text>
<text font="0"><b>Điều 14. Điều kết thúc</b></text>
<text font="0">Phần đuôi.</text>
</page>
</pdf2xml>""".encode()


def test_pdf_headings_exclude_citation_footnotes_and_subdivision():
    rows = parse_pdf_xml(FAKE)
    assert rows['9'].title == 'Điều 9. Tên điều dài qua hai dòng'
    assert rows['9'].body == '1. Nội dung. Điều 76 của Bộ luật này. 2. Thêm một khoản.'
    assert rows['9'].markers == [dict(page=5, marker=5), dict(page=5, marker=7)]
    assert rows['10'].title == 'Điều 10. Điều kế tiếp'
    assert rows['10'].body == 'Xét tiếp việc chuyển trang.'
    assert rows['10'].pages == [5, 6]
    assert rows['12'].body == 'Điều kiện.'


def test_reject_duplicate_official_heading_and_malformed_xml():
    with pytest.raises(AuditError):
        parse_pdf_xml(FAKE.replace('Điều 14.'.encode(), 'Điều 12.'.encode()))
    with pytest.raises(AuditError):
        parse_pdf_xml(b'<pdf2xml>')


def test_evidence_contains_digests_and_keeps_date_review_required():
    articles = parse_pdf_xml(FAKE)
    row = align('9', dict(title='Điều 9. Tên điều dài qua hai dòng',
                          full_text='1. Nội dung. Điều 76 của Bộ luật này.'), articles)
    assert row['body_comparison']['comparison'] == 'DIFF_TRAILING_CLAUSE_OMITTED'
    assert row['title_comparison']['comparison'] == 'MATCH_NFC_WHITESPACE'
    assert row['official_normalized_body_sha256'] == evidence_hash(articles['9'].body)
    assert row['status'] == 'PENDING_REVIEW'
    assert 'Thêm một khoản' not in json.dumps(row, ensure_ascii=False)
    assert align('91', {}, articles)['body_comparison']['comparison'] == 'OFFICIAL_BODY_ABSENT'
    assert 'JUVENILE_TRANSITION_REVIEW' in flags('91')
    assert 'JUVENILE_TRANSITION_REVIEW' in flags('101')
    assert 'LAW86_TRANSITION_REVIEW' in flags('248')
    assert 'APPLICABILITY_REVIEW' in flags('9')

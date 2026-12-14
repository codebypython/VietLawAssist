from hashlib import sha256
import json

import pytest

from research.v3.knowledge.official import AuditError
from research.v3.knowledge.special_laws import capture, compact_result


def html(fragment, heading="Hiến pháp của Quốc hội"):
    fragment = json.dumps([1, fragment], ensure_ascii=False)
    return f"<title>{heading} | CSDL quốc gia về pháp luật</title><script>self.__next_f.push({fragment})</script>"


def test_capture_heading_without_period_and_qualified_sublink():
    page = html(
        '<p class="prov-article" id="article1"><strong>Điều 1</strong></p>'
        '<p id="one">Quốc hội, xem <a href="#">Điều 2</a>.</p>'
        '<p class="prov-section">Mục 2</p>'
        '<p class="prov-article" id="article2">Điều 2. Title</p>'
        '<p id="two">Văn bản.</p><p>Hiến pháp này được Quốc hội thông qua.</p>'
    )
    fragment, result = capture(page, "Hiến pháp của Quốc hội", 2)
    assert len(fragment) > 100
    assert result[1].paragraph_ids == ["one"]
    assert result[2].heading.id == "article2"
    assert result[2].text == "Văn bản."
    assert result[1].text == "Quốc hội, xem Điều 2."


def test_refuse_document_id_and_incomplete_article_inventory():
    body = '<p class="prov-article" id="a">Điều 1</p><p id="a1">Văn bản.</p>'
    with pytest.raises(AuditError):
        capture(html(body), "Luật 52/2014/QH13 của Quốc hội", 1)
    with pytest.raises(AuditError):
        capture(html(body), "Hiến pháp của Quốc hội", 2)
    with pytest.raises(AuditError):
        capture(html(body + body), "Hiến pháp của Quốc hội", 1)
    with pytest.raises(AuditError):
        capture(html(body[:-len('<p id="a1">Văn bản.</p>')]), "Hiến pháp của Quốc hội", 1)


def test_result_keeps_digests_and_drops_actual_bodies():
    page = html('<p class="prov-article" id="a">Điều 1</p><p id="b">Văn bản thử.</p>')
    _, articles = capture(page, "Hiến pháp của Quốc hội", 1)
    key = {"article_number": 1, "title": "Điều 1", "full_text": "Văn bản thử."}
    row = compact_result(key, articles)
    assert row["body_comparison"] == "MATCH_NFC_WHITESPACE"
    assert row["official_body_sha256"] == sha256("Văn bản thử.".encode("utf-8")).hexdigest()
    assert row["heading_comparison"] == "MATCH_NFC_WHITESPACE"
    assert row["official_heading_id"] == "a"
    assert row["official_body_paragraph_ids"] == ["b"]
    assert "Văn bản thử" not in json.dumps(row, ensure_ascii=False)
    key["full_text"] = "Khác."
    assert compact_result(key, articles)["body_comparison"] == "DIFF_CONTENT"



def test_gov_validates_statute_number_article_bounds_and_rejects_tails():
    from research.v3.knowledge.special_laws import capture_gov

    body = (
        '<p>Luật số: 64 /2025/QH15</p><h3>Chương I</h3>'
        '<h4><b>Điều 1. Quy định</b></h4><p><a id="ref1"></a>Nhà <b>nước</b>.</p>'
        '<h3>Chương II</h3><h4>Điều 2. Hiệu lực</h4><p>Ngày 1.</p>'
        '<p>Luật này được Quốc hội thông qua.</p><p>Người ký.</p>'
    )
    page = '<div class="detail-content afcbc-body" data-role="content" itemprop="articleBody">' + body + '<!-- bonewsrelation -->'
    fragment, articles = capture_gov(page, "64/2025/QH15", 2)
    assert fragment == body
    assert articles[1].text == "Nhà nước."
    assert articles[1].paragraph_ids == ["ref1"]
    assert articles[2].text == "Ngày 1."
    with pytest.raises(AuditError):
        capture_gov(page, "87/2025/QH15", 2)
    with pytest.raises(AuditError):
        capture_gov(page, "64/2025/QH15", 3)

def test_amendment_detects_modified_clause_and_effective_date(monkeypatch):
    from research.v3.knowledge import special_laws

    class_source = '<div class="detail-content afcbc-body" itemprop="articleBody">'
    shifts = ("<p>Sửa đổi, bổ sung Điều 9</p><p>Sửa đổi, bổ sung Điều 10</p>"
              "<p>Sửa đổi, bổ sung khoản 1 Điều 84</p><p>Sửa đổi, bổ sung Điều 110</p>"
              "<p>Sửa đổi, bổ sung Điều 111</p>")
    effect = "<p>Nghị quyết này có hiệu lực thi hành từ ngày được thông qua.</p>"
    date = "<p>Nghị quyết được thông qua ngày 16 tháng 6 năm 2025.</p>"
    page = class_source + shifts + effect + date + "<!-- bonewsrelation -->"
    monkeypatch.setattr(special_laws, "download", lambda _url: page)
    result = special_laws.constitution_amendment()
    assert result["revised_articles"] == [9, 10, 84, 110, 111]
    assert result["effective_from"] == "2025-06-16"
    monkeypatch.setattr(special_laws, "download", lambda _url: page.replace(effect, ""))
    with pytest.raises(AuditError):
        special_laws.constitution_amendment()

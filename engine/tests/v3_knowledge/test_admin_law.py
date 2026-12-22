import pytest
from research.v3.knowledge.admin_law import capture, detail, RULES


def test_official_html_checks_identity_and_boundaries():
    from research.v3.knowledge.official import AuditError
    text = "<p>Luật số: 15/2012/QH13</p><p><a name='d2'></a>Điều 2. Từ ngữ</p><p>1. Một</p><p>Chương II</p><p>Điều 3. Nguyên tắc</p><p>Hai</p><p>Luật này được Quốc hội thông qua.</p>"
    result = capture(text, "15/2012/QH13", {2, 3})
    assert result[2]["text"] == "1. Một"
    assert result[2]["anchor"] == "d2"
    assert result[3]["text"] == "Hai"
    with pytest.raises(AuditError):
        capture(text, "80/2015/QH13", {2})
    with pytest.raises(AuditError):
        capture(text, "15/2012/QH13", {4})
    with pytest.raises(AuditError):
        capture(text.replace("<p>Chương II</p>", "<p>Điều 2. Trùng</p>"), "15/2012/QH13", {2})


def test_audit_exports_hashes_and_date_limits():
    doc = RULES["VBQPPL2015"]
    row = detail(doc, {"article_number": 2, "full_text": "Văn bản giả"},
                 {"text":"Văn bản giả", "anchor": "d2", "ordinal": 7})
    assert row["comparison"] == "MATCH_NFC_WHITESPACE"
    assert row["location"]["anchor"] == "d2"
    assert len(row["official_sha256"]) == 64
    assert "Văn bản giả" not in str(row)
    assert "2025-04-01" in str(row["limitations"])
    assert row["review_status"] == "PENDING_REVIEW"



def test_ocr_tolerates_border_artifacts():
    from research.v3.knowledge.admin_law import capture_ocr
    found = capture_ocr([(1, "Điều 1. Phạm vi\nVăn bản thử\n` Điều 2 Văn bản quy phạm\nNội dung một"),
                         (71, "Ị Điều 151. Thời điểm\nNội dung nữa"),
                         (72, "h Điều 152. Hiệu lực\nNội dung mới\nị Điều 153. Ngưng hiệu lực\nNội dung sau")],
                        {2,151,152,153})
    assert set(found) == {2,151,152,153}
    assert found[151]["pdf_pages"] == [71]
    assert found[152]["text"] == "Nội dung mới"

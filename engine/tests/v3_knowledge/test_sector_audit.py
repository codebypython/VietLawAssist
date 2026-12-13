from research.v3.knowledge.official import AuditError
from research.v3.knowledge.sector_audit import extract, compare_provision, article_id
import pytest


def test_extract_preserves_law_and_reference_boundaries():
    sample = """
        <p>BỘ LUẬT</p><p>Số: 101/2015/QH13</p>
        <p><b>Điều 417. Xác minh</b></p><p>1. Nội dung đúng.</p>
        <p>Điều 416 của Bộ luật này được viện dẫn.</p>
        <p><b>Chương VI</b></p><p><b>Điều 418. Lệnh</b></p><p>2. Chấm.</p>
        <p>Bộ luật này được Quốc hội thông qua.</p>
    """
    rows = extract(sample, "101/2015/QH13", {417, 418})
    assert rows[417].text == "1. Nội dung đúng. Điều 416 của Bộ luật này được viện dẫn."
    assert rows[418].text == "2. Chấm."
    assert compare_provision(rows[417], "1. Nội dung đúng.")["comparison"] != "MATCH_NFC_WHITESPACE"
    with pytest.raises(AuditError, match="identity"):
        extract(sample, "31/2024/QH15", {417})


def test_missing_or_duplicate_heading_fails_closed():
    with pytest.raises(AuditError):
        extract("<p>31/2024/QH15</p><p><b>Điều 12. A</b></p>", "31/2024/QH15", {12})
    duplicate = "<p>31/2024/QH15</p>" + ("<p><b>Điều 12. A</b></p><p>Đúng.</p>" * 2)
    with pytest.raises(AuditError):
        extract(duplicate, "31/2024/QH15", {12})


def test_positive_article_id_required():
    assert article_id("417") == 417
    assert article_id(417) == 417
    for number in (True, 12.5, "12a", "-2", "0"):
        with pytest.raises(AuditError):
            article_id(number)

def test_pdf_preserves_pages_and_discards_footer():
    from research.v3.knowledge.sector_audit import extract_pdf

    sample = ("Số 31/2024/QH15\nĐiều 236. Thẩm quyền giải quyết\n"
              "tranh chấp đất đai\n1. Nội dung đúng.\n1\n\f"
              "2. Nội dung tiếp theo.\n2\nĐiều 237. Khác\n1. Sai phạm vi.\n")
    provision, locator = extract_pdf(sample, "31/2024/QH15", 236)
    assert provision.text == "1. Nội dung đúng. 2. Nội dung tiếp theo."
    assert locator["page"] == 1 and locator["body_lines"][-1] == [2, 1]
    with pytest.raises(AuditError, match="identity"):
        extract_pdf(sample, "30/2024/QH15", 236)

def test_pdf_supports_known_unnumbered_heading():
    from research.v3.knowledge.sector_audit import extract_pdf

    sample = ("Số 31/2024/QH15\nĐiều 12. Sở hữu đất đai\n"
              "Quy định về sở hữu.\n\fCÔNG BÁO/Số 363 + 364/Ngày 01-3-2024\n"
              "49\nĐiều 13. Quyền\n1. Sai phạm vi.\n")
    provision, locator = extract_pdf(sample, "31/2024/QH15", 12, unnumbered=True)
    assert provision.text == "Quy định về sở hữu."
    assert locator["body_lines"] == [[1, 3]]

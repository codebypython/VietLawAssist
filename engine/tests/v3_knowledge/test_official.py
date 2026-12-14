"""Policy and extraction tests using authored fixtures."""
from hashlib import sha256

import pytest

from research.v3.knowledge.official import AuditError, capture_blds, capture_blhs, compare, fetch


def test_blds_uses_actual_headings_keeps_misclassified_paragraph_and_inline_text():
    fragment = '<p class="prov-article" id="article-1">Điều 1. A</p>' \
        '<p class="prov-article" id="content-1">Mục đích, xem <a href="#">Điều 2</a>.</p>' \
        '<p class="prov-chapter">Chương 2</p>' \
        '<p class="prov-article" id="article-2">Điều 2. B</p>' \
        '<p id="content-2">Tư liệu</p><p>Luật này được Quốc hội thông qua.</p>'
    payload = [1, fragment]
    import json
    outer = "<script>self.__next_f.push(" + json.dumps(payload, ensure_ascii=False) + ")</script>"
    result = capture_blds(outer, [1, 2])
    assert result[1].heading.id == "article-1"
    assert result[1].paragraph_ids == ["content-1"]
    assert result[1].text == "Mục đích, xem Điều 2."
    assert result[2].text == "Tư liệu"
    with pytest.raises(AuditError, match="inventory"):
        capture_blds(outer, [1, 2, 3])
    with pytest.raises(AuditError, match="ambiguous"):
        capture_blds(outer * 2, [1, 2])


def test_pdf_boundary_preserves_khoan2_and_removes_only_structural_notes():
    pages = {4: "4\nĐiều 7. Hiệu lực\n1. Nhánh một.\nĐiều 8. Chương sau", 5:
             "5\nĐiều 9. Phân loại5\n1. Văn bản đủ.\n2. Về pháp nhân Điều 76.\n"
             "Điều 10. Cố ý\n5 Điều này được sửa đổi",
             6: "6\nĐiều 12. Tuổi\n1. Đủ 16 tuổi.\n2.6 Từ 14 đến dưới 16.\nĐiều 13. Say."}
    rows = capture_blhs(pages)
    assert rows[9].text.endswith("2. Về pháp nhân Điều 76.")
    assert rows[12].text == "1. Đủ 16 tuổi. 2. Từ 14 đến dưới 16."
    assert rows[7].page == 4
    with pytest.raises(AuditError):
        capture_blhs({4: pages[4], 5: pages[5]})
    with pytest.raises(AuditError):
        capture_blhs({**pages, 6: pages[6].split("Điều 13")[0]})


def test_never_collapses_tone_placement_when_adjudicating_text():
    a = compare("Nhà nước", "  Nhà nước\n")
    assert a["comparison"] == "MATCH_NFC_WHITESPACE"
    assert a["sha256"] == sha256("Nhà nước".encode()).hexdigest()
    assert compare("hủy", "huỷ")["comparison"] == "DIFF_TONE_PLACEMENT_ONLY"
    assert compare("Không được hủy.", "Được hủy.")["comparison"] == "DIFF_CONTENT"
    assert compare("Khác", None)["comparison"] == "MISSING_SOURCE_ROW"
    assert compare("1. A. 2. B.", "1. A.")["comparison"] == "DIFF_TRAILING_CLAUSE_OMITTED"
    assert compare("duy nhất", "duý nhất")["comparison"] == "DIFF_CONTENT"


def test_fetch_rejects_unlisted_destination_before_contact():
    with pytest.raises(AuditError, match="unlisted"):
        fetch("https://example.com")

"""
VietLawAssist Unified — Tests for Citation Guardrail (test_citation_guardrail.py)
================================================================================
Covers: Real statute verification, hallucination detection, auto-detection of
law category, multi-citation verification, empty input, and precision calculation.
"""

import pytest
from engine.app.core.guardrail import citation_guardrail, LAW_CODE_VARIANTS


def test_guardrail_verify_valid_citations():
    """Kiểm tra điều luật có thật trong CSDL SQLite."""
    text = "Theo quy định tại Điều 644 Bộ luật Dân sự và Điều 12 Bộ luật Hình sự, các chủ thể phải tuân thủ."
    result = citation_guardrail.verify(text)
    assert result.status == "PASSED"
    assert result.verified_count >= 2
    assert result.precision >= 0.8


def test_guardrail_detect_hallucinated_citation():
    """Kiểm tra phát hiện điều luật bịa đặt không tồn tại trong SQLite."""
    text = "Căn cứ theo Điều 9999 Bộ luật Dân sự, hành vi này bị nghiêm cấm."
    result = citation_guardrail.verify(text)
    assert result.unverified_count > 0
    assert result.status in ["WARNING", "FAILED"]


def test_guardrail_detect_multiple_hallucinations():
    """Kiểm tra tỷ lệ ảo giác khi tất cả điều luật đều bịa đặt."""
    text = "Căn cứ Điều 8888 và Điều 7777 Bộ luật Hình sự."
    result = citation_guardrail.verify(text)
    assert result.status == "FAILED"
    assert result.precision == 0.0


def test_guardrail_no_citations():
    """Kiểm tra văn bản lý luận không chứa số điều luật cụ thể."""
    text = "Quy phạm pháp luật là quy tắc xử sự chung do nhà nước ban hành và bảo đảm thực hiện."
    result = citation_guardrail.verify(text)
    assert result.status == "PASSED"
    assert result.total_citations == 0
    assert result.precision == 1.0


def test_guardrail_extract_citations_regex():
    """Kiểm tra hàm extract_citations bóc tách chính xác số điều và ngành luật."""
    text = "Điều 134 Bộ luật Hình sự 2015 quy định về tội cố ý gây thương tích."
    citations = citation_guardrail.extract_citations(text)
    assert len(citations) >= 1
    raw, num, cat = citations[0]
    assert num == 134


def test_guardrail_auto_detect_category():
    """Kiểm tra tự động truy vấn SQLite khi văn bản chỉ ghi 'Điều X'."""
    text = "Căn cứ theo Điều 644, người thừa kế không phụ thuộc nội dung di chúc được bảo vệ."
    result = citation_guardrail.verify(text)
    assert result.verified_count >= 1
    assert result.precision == 1.0


def test_guardrail_mixed_valid_and_invalid():
    """Kiểm tra tính toán tỷ lệ chính xác khi có cả điều đúng và điều bịa đặt."""
    text = "Căn cứ Điều 644 Bộ luật Dân sự (hợp lệ) và Điều 9999 Bộ luật Dân sự (bịa đặt)."
    result = citation_guardrail.verify(text)
    assert result.total_citations == 2
    assert result.verified_count == 1
    assert result.unverified_count == 1
    assert result.precision == 0.5


def test_guardrail_law_code_variants():
    """Kiểm tra từ điển các biến thể mã luật chuẩn hóa."""
    assert "dân sự" in LAW_CODE_VARIANTS
    assert "hình sự" in LAW_CODE_VARIANTS
    assert "BLDS2015" in LAW_CODE_VARIANTS["dân sự"]


def test_guardrail_semantic_mismatch_detection():
    """Kiểm tra phát hiện mâu thuẫn pháp lý ngữ nghĩa (Hành vi cố ý giết người nhưng trích Điều 128 Vô ý)."""
    text = "Hành vi dùng kim khâu lốp đâm thóp gây tử vong, lỗi cố ý trực tiếp. Căn cứ Điều 128 Bộ luật Hình sự 2015."
    has_mismatch, reason, correct_cite = citation_guardrail.check_semantic_mismatch(text)
    assert has_mismatch is True
    assert "Điều 123" in correct_cite


def test_guardrail_auto_correct_and_assemble():
    """Kiểm tra Two-Pass Auto-Assembly tự động hiệu chỉnh Điều 128 sang Điều 123 và bổ sung Lý trí / Ý chí."""
    raw_answer = """1/ Hành vi là vi phạm pháp luật. Căn cứ Điều 128 Bộ luật Hình sự.
2/ Phân tích cấu thành:
* Mặt khách quan: Đâm kim vào thóp đầu gây tử vong.
* Mặt chủ quan: Lỗi cố ý.
* Mặt chủ thể: Đỗ Thị Kim Hoa, 43 tuổi.
3/ Loại vi phạm: Hình sự. Căn cứ Điều 128 BLHS."""

    corrected_text, guardrail_res, meta = citation_guardrail.auto_correct_and_assemble(raw_answer, archetype="SITUATION_VPPL")
    assert meta["auto_corrected"] is True
    assert "Điều 123" in corrected_text
    assert "Điều 128" not in corrected_text
    assert "lý trí" in corrected_text.lower()
    assert "ý chí" in corrected_text.lower()
    assert "khách thể" in corrected_text.lower()


def test_guardrail_collision_article_16_blds_vs_hp():
    """Kiểm tra triệt tiêu va chạm điều luật trùng số hiệu: Điều 16 BLDS vs Điều 16 Hiến pháp."""
    text_blds = "Căn cứ Điều 16 Bộ luật Dân sự 2015, năng lực pháp luật dân sự của cá nhân là khả năng có quyền dân sự."
    res_blds = citation_guardrail.verify(text_blds)
    assert res_blds.status == "PASSED"
    assert res_blds.verified_count >= 1
    item_blds = [it for it in res_blds.citations if it.article_number == 16][0]
    assert "BLDS" in item_blds.law_code
    assert "HIEN_PHAP" not in item_blds.law_code

    text_hp = "Căn cứ Điều 16 Hiến pháp 2013, mọi người đều bình đẳng trước pháp luật."
    res_hp = citation_guardrail.verify(text_hp)
    assert res_hp.status == "PASSED"
    assert res_hp.verified_count >= 1
    item_hp = [it for it in res_hp.citations if it.article_number == 16][0]
    assert "HP" in item_hp.law_code
    assert "BLDS" not in item_hp.law_code


def test_guardrail_rejects_cross_statute_hallucination():
    """Kiểm tra triệt tiêu ảo giác tráo bộ luật: Điều 644 chỉ có trong BLDS, không được phép xác thực nếu đề trích dẫn Hiến pháp."""
    text_fake_hp = "Căn cứ Điều 644 Hiến pháp 2013, người thừa kế không phụ thuộc nội dung di chúc."
    res = citation_guardrail.verify(text_fake_hp)
    assert res.status in ["WARNING", "FAILED"]
    assert res.verified_count == 0
    assert res.unverified_count >= 1
    assert res.citations[0].is_verified is False


def test_guardrail_verify_nd144_administrative_sanction():
    """Kiểm tra xác thực chính xác Nghị định 144/2021 và không tráo sang Điều 15 BLHS."""
    text_nd144 = "Hành vi gây thiệt hại tài sản nhỏ dưới 2 triệu đồng bị xử phạt theo Điều 15 Nghị định 144/2021/NĐ-CP."
    res = citation_guardrail.verify(text_nd144)
    assert res.status == "PASSED"
    assert res.verified_count >= 1
    item = [it for it in res.citations if it.article_number == 15][0]
    assert "ND144" in item.law_code
    assert "BLHS" not in item.law_code


def test_guardrail_extract_citations_no_redos_on_long_article_list():
    """Đảm bảo extract_citations không bị catastrophic backtracking với danh sách 28 điều luật kèm 'của Bộ luật này'."""
    import time

    text = (
        "Điều 12 Bộ luật Hình sự 2015 quy định: "
        '"Người từ đủ 14 tuổi đến dưới 16 tuổi phải chịu trách nhiệm hình sự về tội phạm rất nghiêm trọng, '
        "tội phạm đặc biệt nghiêm trọng quy định tại một trong các điều 123, 134, 141, 142, 143, 144, 150, 151, "
        "168, 169, 170, 171, 173, 178, 248, 249, 250, 251, 252, 265, 266, 286, 287, 289, 290, 299, 303 và 304 "
        'của Bộ luật này".'
    )
    t0 = time.perf_counter()
    citations = citation_guardrail.extract_citations(text)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.2
    assert any(num == 12 and "hình sự" in cat for _, num, cat in citations)
    assert any(num == 123 for _, num, _ in citations)


def test_guardrail_extract_citations_ignores_clause_numbers_as_articles():
    """Khoản/Điểm đi kèm không được bị bóc nhầm thành số Điều luật."""
    text_multi = "Điều 12 và Khoản 2 Điều 14 Bộ luật Hình sự 2015; Điều 15, Điểm a Khoản 3 Điều 16 Luật Hôn nhân và Gia đình 2014."
    cits_multi = citation_guardrail.extract_citations(text_multi)
    nums_multi = [num for _, num, _ in cits_multi]
    assert 2 not in nums_multi
    assert 3 not in nums_multi
    assert {12, 14, 15, 16}.issubset(set(nums_multi))

    text_comma_clause = "Điều 12, Khoản 2 Bộ luật Dân sự 2015 quy định về năng lực."
    cits_comma = citation_guardrail.extract_citations(text_comma_clause)
    assert len(cits_comma) == 1
    assert cits_comma[0][1] == 12
    assert cits_comma[0][2] == "dân sự"





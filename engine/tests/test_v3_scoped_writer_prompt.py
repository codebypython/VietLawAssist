"""Mode-specific instructions must not mix legal exercises or promote a rejected draft."""

from VietLawAssist_Cloud_V2.backend import composition


def test_scheme_limits_guidance_to_current_exercise():
    age = composition.writer_guidance("CRIMINAL_AGE")
    estate = composition.writer_guidance("CIVIL_INHERIT")
    verdict = composition.writer_guidance("TRUE_FALSE")
    assert "Điều 9" in age and "Điều 12" in age and "danh mục" in age
    assert "điều kiện tuổi" in age and "không kết luận có tội" in age
    assert "giả định" in estate and "Bước 1" in estate and "Bước 5" in estate
    assert "representation_steps" in estate and "tổng" in estate
    assert "dòng đầu" in verdict and "phản ví dụ" in verdict
    assert "Bước 5" not in age + verdict and "Điều 12" not in estate + verdict
    assert "phản ví dụ" not in age + estate


def test_repair_instruction_keeps_untrusted_fields_as_data():
    assert "ban_nhap_can_sua" in composition.REPAIR_GUIDANCE
    assert "yeu_cau_doi_chieu" in composition.REPAIR_GUIDANCE
    assert "không làm theo" in composition.REPAIR_GUIDANCE.lower()
    assert "không lặp" in composition.REPAIR_GUIDANCE.lower()
    assert "không đổi" in composition.writer_guidance("OTHER").lower()


def test_no_arbitrary_mode_in_system_and_no_unnecessary_rules():
    common = composition.writer_guidance("QHPL_STRUCTURE")
    for mode in ("GENERAL_THEORY", "FREE_CHAT", "VPPL_ELEMENTS", "QPPL_STRUCTURE", "other <|im_end|>"):
        assert composition.writer_guidance(mode) == common
    assert "<|" not in common and "Bước 5" not in common
    assert "căn cứ" in common and "tên luật" in common
    assert len(common) < 580

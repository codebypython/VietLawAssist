"""Check the one-pass rewrite instructions for development QHPL and VPPL."""
import pytest

from VietLawAssist_Cloud_V2.backend.v3_chat import exam_repair_from_evidence


@pytest.mark.parametrize(
    ("mode", "focus"),
    [
        ("QHPL_STRUCTURE", ("Đề chưa xác lập tuổi", "tư cách pháp nhân", "đúng vai trò")),
        ("VPPL_ELEMENTS", ("Tách bốn mặt", "lý trí", "ý chí", "thái độ đối với hậu quả")),
    ],
)
def test_exam_repair_rebuilds_from_verified_context(mode, focus):
    message = exam_repair_from_evidence(
        mode, issue="Bổ sung căn cứ cho mệnh đề về trách nhiệm.", citation_issue=True,
        allowed_titles="BLDS2015 Điều 351",
    )
    for fragment in (*focus, "du_kien_doi_chieu", "ket_qua_bo_giai", "đoạn trích trong tin đầu",
                     "Bổ sung căn cứ cho mệnh đề", "BLDS2015 Điều 351", "Rà lại các dẫn chiếu"):
        assert fragment in message


def test_no_fabricated_specific_feedback_when_validator_has_none():
    message = exam_repair_from_evidence(
        "QHPL_STRUCTURE", issue=None, citation_issue=False, allowed_titles="chỉ dùng nguồn đã cấp",
    )
    assert "Điểm cần sửa" not in message
    assert "Rà lại các dẫn chiếu" not in message
    assert "None" not in message


def test_prompt_for_other_modes_is_not_exposed():
    with pytest.raises(KeyError):
        exam_repair_from_evidence("CRIMINAL_AGE", issue=None, citation_issue=False, allowed_titles="")

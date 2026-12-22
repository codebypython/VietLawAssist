"""Regression cases for evidence-based retries in the study flow."""
from dataclasses import dataclass
from datetime import date

import pytest

from VietLawAssist_Cloud_V2.backend.v3_chat import study_guidance, study_repair_from_evidence


@dataclass
class Source:
    doc_id: str
    doc_type: str
    content: str
    law_code: str = ""
    article_number: int | None = None
    source_doc: str = ""
    title: str = ""
    source_id: str = ""
    chapter: str = ""
    section: str = ""
    page_start: int | None = None
    page_end: int | None = None


MORALS = "Phân biệt pháp luật và đạo đức theo cơ chế hình thành, cách bảo đảm thực hiện và phạm vi điều chỉnh. Minh họa bằng việc một người không giữ lời hứa giúp bạn ôn tập."
STATE = "Phân tích hai chiều của mối quan hệ giữa nhà nước và pháp luật. Nêu một ví dụ pháp luật quy định phạm vi hành động của cơ quan nhà nước."
COURSE = Source("F-LEARNING:section:2.1.1", "textbook", "Pháp luật và đạo đức.")
LAW = Source("HP2013_D35", "article", "Công dân có quyền làm việc.", "HP2013", 35)


def instruction(question, draft, *, evidence=(COURSE,), mode="GENERAL_THEORY", issue=None):
    return study_repair_from_evidence(
        mode=mode, question=question, draft=draft, issue=issue,
        allowed_titles="HP2013 Điều 35", sources=evidence, required=set(),
    )


def test_missing_requested_example_restarts_cleanly():
    draft = "Pháp luật được nhà nước ban hành. Đạo đức hình thành trong xã hội."
    actual = instruction(MORALS, draft)
    assert "Viết lại từ cau_hoi" in actual
    assert "Bổ sung một ví dụ cụ thể" in actual
    assert "Giữ đúng người, hành vi và dữ kiện minh họa đã nêu trong đề." in actual
    assert "Không dẫn điều luật khi chỉ có học liệu." in actual


def test_missing_two_way_example_with_incidental_statute_keeps_theory_scope():
    draft = "Nhà nước ban hành quy tắc và tổ chức bảo đảm thực hiện. Pháp luật giới hạn thẩm quyền cơ quan nhà nước."
    actual = instruction(STATE, draft, evidence=(COURSE, LAW))
    assert "Viết lại từ cau_hoi" in actual
    assert "Bổ sung ví dụ cụ thể" in actual
    assert "không tự gán tên cơ quan thật, số điều hay văn bản" in actual
    assert "trực tiếp liên quan" in actual


def test_complete_example_does_not_restart():
    draft = (
        "Pháp luật ban hành theo thủ tục, đạo đức hình thành qua quan niệm của cộng đồng. "
        "Ví dụ người hứa giúp bạn ôn tập nhưng thất hứa có thể bị chê trách về đạo đức."
    )
    assert instruction(MORALS, draft) == ""


@pytest.mark.parametrize("mode", ["CRIMINAL_AGE", "CIVIL_INHERIT", "TRUE_FALSE"])
def test_retry_is_limited_to_open_study_modes(mode):
    assert instruction(MORALS, "Bỏ ví dụ.", mode=mode) == ""


@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
def test_illustration_compares_scopes_and_keeps_legal_consequences_conditional(mode):
    question = "So sánh pháp luật với đạo đức. Minh họa bằng việc một người đến muộn buổi gặp bạn."
    guide = study_guidance(mode, question, date(2026, 12, 15))
    correction = instruction(question, "Pháp luật có tính bắt buộc. Đạo đức dựa vào lương tâm.", mode=mode)
    for text in (guide, correction):
        assert "giao thoa" in text
        assert "chưa đủ dữ kiện" in text
        assert "nghĩa vụ pháp lý" in text


def test_study_only_correction_excludes_numbered_law_in_theory_passage():
    theory = Source("F-LEARNING:section:1.1", "textbook", "Xem thêm Điều 8 Hiến pháp 2013.")
    reminder = instruction(STATE, "Nhà nước ban hành quy tắc.", evidence=(theory,))
    assert "dù số điều xuất hiện trong đoạn học liệu" in reminder
    assert "việc được giao" in reminder
    assert "Điều 8" not in reminder
    with_law = instruction(STATE, "Nhà nước ban hành quy tắc.", evidence=(theory, LAW))
    assert "dù số điều xuất hiện" not in with_law
    assert "HP2013 Điều 35" in with_law


def test_comparison_guidance_preserves_the_question_and_does_not_prejudge_liability():
    specific = "So sánh pháp luật và đạo đức, nêu ví dụ theo Điều 351 Bộ luật Dân sự 2015."
    unrelated = "Minh họa sự khác nhau giữa pháp luật và tập quán bằng ví dụ."
    for prompt in (specific, unrelated):
        assert "giao thoa" not in study_guidance("GENERAL_THEORY", prompt, date(2026, 12, 15))
    assert "giao thoa" not in study_guidance("VPPL_ELEMENTS", MORALS, date(2026, 12, 15))

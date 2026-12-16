"""Regression cases for evidence-based retries in the study flow."""
from dataclasses import dataclass
import pytest

from VietLawAssist_Cloud_V2.backend.v3_chat import study_repair_from_evidence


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

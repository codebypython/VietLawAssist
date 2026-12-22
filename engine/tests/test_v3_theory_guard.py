import pytest
from VietLawAssist_Cloud_V2.backend.v3_chat import rubric_issue

ASK = "Trình bày khái niệm thực hiện pháp luật và cho ví dụ."
DEFINITION = "Thực hiện pháp luật là hành vi hợp pháp của chủ thể nhằm đưa quy định vào đời sống."
GOOD = DEFINITION + " Ví dụ, người lái xe dừng lại khi đèn đỏ."


@pytest.mark.parametrize("draft", [
    "Bản thử lỗi mô hình.", "Tôi không biết câu trả lời cho vấn đề này.",
    "Ví dụ, nước bốc hơi khi nhiệt độ tăng lên cao. Các phân tử chuyển động.",
    DEFINITION, DEFINITION + " Ví dụ:", ASK, "Thực hiện pháp luật. Ví dụ, ví dụ, ví dụ."
])
def test_reject_empty_or_irrelevant_theory_and_missing_example(draft):
    assert rubric_issue("GENERAL_THEORY", draft, question=ASK)


@pytest.mark.parametrize("draft", [
    GOOD, GOOD.replace("Ví dụ", "Chẳng hạn"), GOOD.replace("Ví dụ", "Minh họa"),
    GOOD.replace("Ví dụ", "VD"), GOOD.replace("Ví dụ", "Ví dụ minh họa"),
])
def test_vietnamese_example_markers(draft):
    assert rubric_issue("GENERAL_THEORY", draft, question=ASK) is None


def test_no_forced_example_for_definition_or_negative_request():
    for query in ["Thực hiện pháp luật là gì?", "Giải thích thực hiện pháp luật, không cần ví dụ."]:
        assert rubric_issue("GENERAL_THEORY", DEFINITION, question=query) is None
    assert rubric_issue("GENERAL_THEORY", "Nhà nước thừa nhận và bảo đảm thực hiện phong tục ấy.",
                        question="Khi nào một phong tục được gọi là tập quán pháp?") is None
    assert rubric_issue("GENERAL_THEORY", DEFINITION, question="Phân tích thêm",
                        evidence_text="Thực hiện pháp luật là hiện thực hóa quy định.") is None

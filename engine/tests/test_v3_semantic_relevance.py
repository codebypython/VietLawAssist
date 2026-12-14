"""The V3 draft check requires content relevant to an open question."""
import pytest

from VietLawAssist_Cloud_V2.backend.v3_chat import rubric_issue


@pytest.mark.parametrize("mode", ["GENERAL_THEORY", "FREE_CHAT"])
@pytest.mark.parametrize("draft", [
    "Nội dung này không trả lời câu hỏi. Hãy tự đọc lại tài liệu để giải bài.",
    "Đây là ví dụ trong tài liệu. Hãy tìm hiểu nội dung và xem lại bài học.",
    "Tôi không biết trả lời câu hỏi này. Có thể tìm thêm thông tin trên mạng.",
])
def test_generic_overlap_with_course_instructions_does_not_validate_an_answer(mode, draft):
    issue = rubric_issue(
        mode, draft, question="Vì sao tập quán còn có thể trở thành nguồn của pháp luật?",
        evidence_text="Đọc nội dung trong tài liệu để giải bài. "
                      "Hãy tìm hiểu nội dung và xem lại bài học. Tập quán được Nhà nước thừa nhận.",
    )
    assert issue


def test_short_free_chat_answer_can_address_the_question_directly():
    assert rubric_issue(
        "FREE_CHAT", "Đây là tuân thủ pháp luật.",
        question="Dừng xe trước đèn đỏ là tuân thủ pháp luật hay thi hành pháp luật?",
    ) is None


def test_source_based_paraphrase_of_a_follow_up_remains_eligible():
    assert rubric_issue(
        "FREE_CHAT", "Bên giữ tài sản có thể giữ xe theo thỏa thuận.",
        question="Trường hợp vừa hỏi thì sao?",
        evidence_text="Người giữ tài sản có thể là người thứ ba do các bên thỏa thuận.",
    ) is None


def test_contrasting_both_concepts_needs_more_than_repeating_the_question():
    query = "So sánh thi hành pháp luật và áp dụng pháp luật."
    assert rubric_issue("GENERAL_THEORY", query, question=query)
    assert rubric_issue(
        "GENERAL_THEORY",
        "Thi hành pháp luật là chủ động thực hiện nghĩa vụ. Áp dụng pháp luật là việc chủ thể có thẩm quyền "
        "căn cứ vào quy phạm để quyết định đối với trường hợp cụ thể.",
        question=query,
    ) is None

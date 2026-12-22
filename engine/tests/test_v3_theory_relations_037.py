"""Regression tests for grounded explanations of the state and law relationship."""
import pytest

from VietLawAssist_Cloud_V2.backend.theory_relations import relation_guidance, relation_issue


QUESTION = (
    "Nhà nước và pháp luật tác động qua lại như thế nào? "
    "Hãy minh họa việc luật giới hạn cơ quan nhà nước."
)
STATE_ROLE = (
    "Nhà nước ban hành hoặc thừa nhận pháp luật. "
    "Nhà nước tổ chức thi hành và bảo đảm pháp luật được thực hiện."
)
LAW_ROLE = (
    "Pháp luật quy định tổ chức, thẩm quyền của bộ máy nhà nước "
    "và giới hạn cách cơ quan nhà nước sử dụng quyền lực."
)
EXAMPLE = (
    "Chẳng hạn, giả sử quy định giao cơ quan hành chính chỉ tiếp nhận hồ sơ "
    "thuộc thẩm quyền của mình, theo quy trình đã công bố."
)


@pytest.mark.parametrize("question", [
    QUESTION,
    "Giải thích mối quan hệ biện chứng giữa pháp luật và Nhà nước.",
    "Pháp luật và nhà nước có mối liên hệ thế nào với nhau?",
    "Vai trò của Nhà nước đối với pháp luật và ngược lại là gì?",
    "Nha nuoc anh huong den phap luat the nao? Phap luat tac dong ra sao den nha nuoc?",
])
def test_recognizes_two_way_questions(question):
    guidance = relation_guidance(question)
    assert "thẩm quyền" in guidance and "học liệu" in guidance
    assert "đoạn" in guidance and "trực tiếp" in guidance


@pytest.mark.parametrize("question", [
    "",
    "Phân biệt Nhà nước và hiệp hội tự nguyện, kèm ví dụ.",
    "Trình bày đặc điểm của pháp luật và chức năng của Nhà nước.",
    "Quy phạm pháp luật là gì? Cho ví dụ Nhà nước ban hành một quy tắc.",
    "Vì sao Nhà nước cần dùng pháp luật để quản lý xã hội?",
    "Nhà nước tác động thế nào đến sự hình thành của pháp luật?",
    "So sánh quan hệ pháp luật dân sự với quan hệ pháp luật hành chính.",
])
def test_ignores_other_questions(question):
    assert relation_guidance(question) == ""
    assert relation_issue(question, "Giải thích khác.") == ""


def test_accepts_both_directions_and_a_hypothetical_example():
    assert relation_issue(QUESTION, " ".join((STATE_ROLE, LAW_ROLE, EXAMPLE))) == ""
    guidance = relation_guidance(QUESTION)
    assert "ví dụ" in guidance and "giả định" in guidance


@pytest.mark.parametrize("answer", [
    STATE_ROLE,
    LAW_ROLE + " " + EXAMPLE,
    "Nhà nước và pháp luật tác động qua lại. Chúng có quan hệ biện chứng.",
    "Nhà nước ban hành pháp luật. " + LAW_ROLE + " " + EXAMPLE,
    "Nhà nước không ban hành pháp luật nhưng tổ chức thi hành. " + LAW_ROLE + " " + EXAMPLE,
    STATE_ROLE + " Pháp luật giúp nhà nước điều hành xã hội. " + EXAMPLE,
])
def test_requires_substance_in_both_directions(answer):
    assert relation_issue(QUESTION, answer)


@pytest.mark.parametrize("example", [
    "",
    "Ví dụ pháp luật giới hạn hoạt động của Nhà nước.",
    "Ví dụ, người mua giao tiền và người bán chuyển giao hàng đúng hạn.",
    "Ví dụ, Nhà nước bảo đảm quy định về trật tự công cộng được thực hiện.",
])
def test_requires_a_concrete_example_of_legal_limits_when_requested(example):
    assert "ví dụ" in relation_issue(QUESTION, " ".join((STATE_ROLE, LAW_ROLE, example)))


@pytest.mark.parametrize("question", [
    "Phân tích mối quan hệ giữa Nhà nước và pháp luật.",
    "Quan hệ giữa Nhà nước và pháp luật như thế nào? Không cần nêu ví dụ.",
])
def test_example_optional_unless_requested(question):
    assert relation_issue(question, STATE_ROLE + " " + LAW_ROLE) == ""
    assert "ví dụ" not in relation_guidance(question)


def test_unqualified_example_can_illustrate_either_direction():
    question = "Hãy giải thích quan hệ giữa Nhà nước và pháp luật, kèm ví dụ."
    example = (
        "Ví dụ giả định, cơ quan có thẩm quyền ban hành quy tắc yêu cầu "
        "mọi cơ sở niêm yết lối thoát hiểm và kiểm tra việc thực hiện."
    )
    assert relation_issue(question, " ".join((STATE_ROLE, LAW_ROLE, example))) == ""


def test_does_not_require_fixed_order_or_fixed_vocabulary():
    answer = (
        "Thẩm quyền của cơ quan nhà nước do pháp luật xác lập. "
        "Việc thực thi quyền lực công phải trong khuôn khổ luật định. "
        "Pháp luật do Nhà nước đặt ra hay công nhận và Nhà nước bảo đảm thi hành. "
        "Giả sử một cơ quan công quyền chỉ được giải quyết hồ sơ trong phạm vi được giao."
    )
    assert relation_issue(QUESTION, answer) == ""
"""Regression tests for the evidence required in a fault-classification exercise."""
import unicodedata

import pytest

from VietLawAssist_Cloud_V2.backend.study_fault import fault_guidance, fault_issue


REQUEST = (
    "Chỉ cách phân biệt vô ý do cẩu thả với vô ý vì quá tự tin qua lý trí và ý chí. "
    "Tạo tình huống để mình tự phân loại trước khi xem đáp án."
)
THEORY = (
    "Vô ý vì cẩu thả là không thấy trước hậu quả dù phải và có thể thấy trước. "
    "Vô ý vì quá tự tin là thấy trước hậu quả nhưng tin có thể ngăn ngừa hoặc hậu quả sẽ không xảy ra. "
    "Cố ý gián tiếp là thấy trước hậu quả, không mong muốn nhưng có ý thức để mặc."
)
TASK = (
    "### Em thử trước\n"
    "1. Lý trí: Chủ thể có thấy trước hậu quả không? Nếu không, họ có phải và có thể thấy trước không?\n"
    "2. Ý chí: Chủ thể tin có thể ngăn hậu quả hay vẫn chấp nhận để mặc hậu quả?\n"
    "3. Em xếp dạng lỗi nào?\n"
)
OVERCONFIDENT = (
    "Lan thấy trước thùng hàng có thể rơi, nhưng tin mình có thể ngăn ngừa hậu quả bằng dây buộc."
)
CARELESS = (
    "Minh không thấy trước nguy cơ thùng hàng rơi, dù phải thấy trước theo hướng dẫn an toàn và có thể thấy trước vì nhìn rõ giá đỡ lỏng."
)
INDIRECT = (
    "Phương biết rõ thao tác nguy hiểm và thấy trước thùng hàng có thể rơi, nhưng không mong muốn hậu quả và vẫn để mặc nó xảy ra."
)


def exercise(facts, verdict="vô ý vì quá tự tin", *, tasks=TASK, before="", after=None):
    solution = after or f"### Đáp án\nĐây là lỗi {verdict}. Lý trí và ý chí cần đối chiếu theo chính dữ kiện bài tập."
    return f"{before}### Tình huống tự luyện\n{facts}\n{tasks}\n{solution}\n\n{THEORY}"


@pytest.mark.parametrize(("facts", "verdict"), [
    (OVERCONFIDENT, "vô ý vì quá tự tin"),
    (CARELESS, "vô ý do cẩu thả"),
    (INDIRECT, "cố ý gián tiếp"),
    ("Lan thấy trước thùng hàng có thể rơi. Lan tin có thể ngăn ngừa hậu quả bằng dây buộc.", "vô ý vì quá tự tin"),
    ("Lan thấy trước thùng hàng có thể rơi. Cô tin dây buộc ngăn được thùng rơi.", "vô ý vì quá tự tin"),
    ("Một kỹ thuật viên thấy trước tủ có thể đổ. Người này tin đai an toàn ngăn được tủ đổ.", "vô ý vì quá tự tin"),
])
def test_accepts_supported_conclusion_after_questions(facts, verdict):
    assert fault_guidance(REQUEST)
    assert fault_issue(REQUEST, exercise(facts, verdict)) is None


@pytest.mark.parametrize("facts", [
    "Lan có kinh nghiệm đóng hàng, tự tin vào tay nghề rồi buộc hàng sơ sài. Thùng hàng rơi.",
    "Lan có thể thấy trước thùng hàng rơi và tin có thể ngăn ngừa hậu quả bằng dây buộc.",
    "Lan nghĩ mình có thể thấy trước thùng hàng rơi và tin có thể ngăn ngừa hậu quả bằng dây buộc.",
    "Lan thấy trước thùng hàng có thể rơi và có thể tin dây buộc ngăn được hàng rơi.",
    "Lan không thấy trước thùng hàng rơi nhưng tin mình có thể ngăn ngừa hậu quả bằng dây buộc.",
    "Lan đã thấy trước thùng hàng có thể rơi.",
    "Lan thấy trước thùng hàng có thể rơi, nhưng tin mình có thể ngăn cháy.",
    "Lan thấy trước thùng hàng có thể rơi, Nam tin mình có thể ngăn ngừa hậu quả bằng dây buộc.",
    "Lan thấy trước thùng hàng có thể rơi. Nam tin có thể ngăn ngừa hậu quả bằng dây buộc.",
    "Lan thấy trước thùng hàng có thể rơi. Nam muốn kiểm tra, nhưng cậu tin có thể ngăn ngừa hậu quả.",
    "Lan thấy trước thùng hàng có thể rơi nhưng biết dây buộc không có tác dụng và để mặc thùng rơi.",
    "Lan thấy trước thùng hàng có thể rơi. Sau khi xe chạy, Lan mới tin mình có thể ngăn ngừa hậu quả.",
    "Lan thấy trước thùng hàng có thể rơi, nhưng không tin mình có thể ngăn ngừa hậu quả.",
    "Giả sử Lan đã thấy trước thùng hàng có thể rơi, nếu sau này cô tin có thể ngăn ngừa hậu quả thì hãy xét tiếp.",
])
def test_rejects_unsupported_or_conflicting_overconfidence(facts):
    assert fault_issue(REQUEST, exercise(facts))


def test_rejects_carelessness_based_on_omission_alone():
    assert fault_issue(REQUEST, exercise("Minh quên đọc hướng dẫn nên làm rơi thùng.", "vô ý do cẩu thả"))


def test_rejects_absent_new_scenario_or_unanswered_comparison():
    assert fault_issue(REQUEST, THEORY)
    assert fault_issue(REQUEST, exercise(OVERCONFIDENT).removesuffix(THEORY))


@pytest.mark.parametrize("facts", [
    "Ví dụ vô ý vì quá tự tin: Lan thấy trước thùng hàng có thể rơi, nhưng tin có thể ngăn ngừa hậu quả.",
    OVERCONFIDENT + " Vì vậy, đó là lỗi vô ý vì quá tự tin.",
])
def test_rejects_answer_revealed_as_part_of_the_exercise(facts):
    assert fault_issue(REQUEST, exercise(facts))


def test_allows_theory_before_exercise_and_named_options_in_question():
    prompt = TASK + "A. Vô ý do cẩu thả\nB. Vô ý vì quá tự tin\nC. Cố ý gián tiếp\n"
    assert fault_issue(REQUEST, exercise(OVERCONFIDENT, before=THEORY + "\n\n", tasks=prompt)) is None


def test_needs_a_specific_question_for_each_axis_before_the_key():
    assert fault_issue(REQUEST, exercise(OVERCONFIDENT, tasks="Bạn thử phân loại lỗi nào?\n"))
    assert fault_issue(REQUEST, exercise(OVERCONFIDENT, tasks=TASK.split("2.")[0]))


def test_allows_explicit_uncertainty_when_learner_provides_incomplete_facts():
    question = (
        "Giữ nguyên tình huống: Bình không buộc chặt hàng. Thùng đã rơi. "
        "Giúp mình tự phân biệt vô ý vì cẩu thả với vô ý vì quá tự tin trước khi xem lời giải."
    )
    conditional = (
        "### Giải thích sau khi thử\n"
        "Chưa đủ căn cứ xác định lỗi vì đề chưa nêu Bình đã thấy trước hậu quả hay chưa. "
        "Cần hỏi thêm về thái độ của Bình với hậu quả. "
    )
    facts = "Bình không buộc chặt hàng. Thùng đã rơi."
    assert fault_issue(question, exercise(facts, after=conditional)) is None
    assert fault_issue(question, exercise(OVERCONFIDENT)) is not None


def test_rejects_inventing_missing_mental_state_in_the_key():
    facts = "Lan tin vào tay nghề. Thùng đã rơi."
    after = (
        "### Đáp án\nLan đã thấy trước thùng có thể rơi và tin có thể ngăn hậu quả, "
        "cho nên đây là lỗi vô ý vì quá tự tin."
    )
    assert fault_issue(REQUEST, exercise(facts, after=after))


def test_can_omit_answer_when_learner_asks_no_spoiler():
    q = REQUEST + " Đừng tiết lộ đáp án ngay bây giờ."
    response = f"### Tình huống\n{OVERCONFIDENT}\n{TASK}"
    assert fault_issue(q, response) is None
    assert fault_issue(q, exercise(OVERCONFIDENT))


def test_out_of_scope_responses_are_unchanged():
    q = "Hải đi sai làn, đối chiếu Điều 6 và phân loại trách nhiệm hành chính."
    assert fault_guidance(q) is None
    assert fault_issue(q, "") is None
    q = "Vô ý vì cẩu thả là gì?"
    assert fault_guidance(q) is None
    assert fault_issue(q, THEORY) is None


def test_theory_comparison_does_not_require_exercise_when_not_requested():
    q = "So sánh vô ý vì cẩu thả và vô ý vì quá tự tin."
    assert fault_guidance(q) is not None
    assert fault_issue(q, THEORY) is None


def test_accepts_decomposed_vietnamese_and_markdown_key():
    answer = exercise(OVERCONFIDENT).replace("### Đáp án", "**Đáp án (đọc sau khi thử)**")
    assert fault_issue(REQUEST, unicodedata.normalize("NFD", answer)) is None


@pytest.mark.parametrize("facts", [
    "Lan không thấy trước thùng hàng rơi. Lan không phải thấy trước nhưng có thể thấy trước.",
    "Lan không thấy trước thùng hàng rơi. Lan phải thấy trước nhưng không thể thấy trước.",
])
def test_rejects_carelessness_when_duty_or_capability_explicitly_missing(facts):
    assert fault_issue(REQUEST, exercise(facts, "vô ý do cẩu thả"))


def test_rejects_reported_foresight_as_a_proven_fact():
    facts = "Theo lời khai, Lan thấy trước đồ đổ và tin có thể ngăn đồ đổ."
    assert fault_issue(REQUEST, exercise(facts))

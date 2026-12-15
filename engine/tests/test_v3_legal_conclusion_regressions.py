"""Regression coverage for verified conclusions in the age and estate reviewers."""
import re

import pytest

from engine.tests.test_v3_age_classification_scope import GOOD, review as review_age
from engine.tests.test_v3_inheritance_assumption_feedback import BASE, PREFIX, review as review_estate
from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import ArchetypeMode, resolve_symbolic_reply


@pytest.mark.parametrize("assertion", [
    "Tội này có tính chất ít nghiêm trọng.",
    "Hành vi này ở mức độ ít nghiêm trọng.",
    "Khung hình phạt rơi vào nhóm ít nghiêm trọng.",
    "Hành vi đang xét rất nghiêm trọng và cũng ở mức độ ít nghiêm trọng.",
    "Khung hình phạt không rơi vào nhóm rất nghiêm trọng.",
])
def test_age_rejects_conflicting_applied_severity_paraphrases(assertion):
    assert review_age(GOOD + " " + assertion)


@pytest.mark.parametrize("applied", [
    "Tội này có tính chất rất nghiêm trọng.",
    "Hành vi này ở mức độ rất nghiêm trọng.",
    "Khung hình phạt rơi vào nhóm rất nghiêm trọng.",
    "Hành vi đang xét rất nghiêm trọng.",
])
def test_age_accepts_correct_applied_severity_paraphrases(applied):
    draft = GOOD.replace("Đây là tội phạm rất nghiêm trọng.", applied)
    assert review_age(draft) is None
    assert review_age(draft + " Khung hình phạt không rơi vào nhóm ít nghiêm trọng.") is None


def test_age_rejects_negated_age_requirement_and_guilt_paraphrase():
    assert review_age(GOOD.replace("An đáp ứng", "An không hề đáp ứng"))
    assert review_age(GOOD + " An chắc chắn phải gánh trách nhiệm hình sự.")
    assert review_age(GOOD + " An bị truy tố hình sự.")
    assert review_age(GOOD + " Chưa thể kết luận An bị truy tố hình sự.") is None


def test_age_requirement_requires_an_age_of_the_person():
    draft = GOOD.replace("An 15 tuổi khi thực hiện hành vi.", "Tại thời điểm xảy ra sự việc, 15 tuổi là mốc quy định.")
    assert review_age(draft)


@pytest.mark.parametrize("claim", [
    "Toàn bộ các phần cộng lại là 400 triệu đồng.",
    "Tổng số tiền chia cho các thừa kế khoảng 400 triệu đồng.",
    "Tổng số tiền chia cho các thừa kế là khoảng 400 triệu đồng.",
    "Kết quả cũng đúng khi các giả định trên sai.",
])
def test_single_estate_table_does_not_allow_contradictory_prose(claim):
    assert review_estate(PREFIX + BASE + "\n" + claim)


def test_estate_accepts_matching_total_with_variant_label():
    assert review_estate(PREFIX + BASE + "\nToàn bộ các phần cộng lại là 800 triệu đồng.") is None


UNBORN = (
    "Chị Cẩm mất năm 2022, không để lại di chúc. Di sản riêng là 745 triệu đồng, "
    "chi phí mai táng hợp lý 25 triệu đồng. Không có nợ hoặc chi phí khác. "
    "Cha mẹ đều đã chết. Những người thuộc hàng thừa kế thứ nhất là chồng Minh, "
    "con trai Lộc và một thai nhi đã thành thai trước khi Cẩm mất. "
    "Hãy chia di sản khi thai nhi chưa sinh, tính trường hợp sinh ra còn sống "
    "và trường hợp chết trước khi sinh."
)
WORK_ABILITY = (
    "Ông Dũng qua đời. Di sản ròng 1,5 tỷ đồng. Ông Dũng lập di chúc hợp pháp "
    "cho ông Minh hưởng 1/2 di sản, phần còn lại không định đoạt. "
    "Hàng thừa kế thứ nhất chỉ còn vợ là bà Lan và con trai Hùng (19 tuổi, khỏe mạnh). "
    "Hãy chia thừa kế của ông Dũng."
)


@pytest.mark.parametrize("question, expected_field", [
    (UNBORN, "if_not_live_born"),
    (WORK_ABILITY, "scenarios"),
])
def test_conditional_estate_preserves_both_verified_outcomes(question, expected_field):
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, question)
    assert reply.source == "symbolic"
    assert reply.anchor["status"] == "CONDITIONAL"
    assert expected_field in reply.anchor
    answer = reply.answer

    def review(draft):
        return review_draft(
            mode="CIVIL_INHERIT", question=question,
            draft=draft, reference=answer, anchor=reply.anchor,
        )

    assert review(answer) is None
    assert review("\r\n" + answer.replace("\n\n", "\n\n\n").replace("\n", "\r\n") + "\r\n") is None
    last_caption = re.findall(r"^\*\*Nếu [^\n]+\*\*$", answer, re.M)[-1]
    first_table_only = answer.split(last_caption, 1)[0].rstrip()
    assert first_table_only != answer
    assert review(first_table_only)
    assert review(answer.replace(last_caption, "**Khi bất kỳ điều kiện nào xảy ra**"))
    if expected_field == "if_not_live_born":
        wrong = re.sub(
            r"(?m)^Bước 5\..+$",
            "Bước 5. Phần 240,000,000 đồng luôn thuộc về người con cho dù không sinh ra còn sống.",
            first_table_only,
        )
        assert wrong != first_table_only
        assert review(wrong)
        assert review(answer.replace("360,000,000 đồng", "240,000,000 đồng", 1))

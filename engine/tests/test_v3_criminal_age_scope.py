"""Scope age conclusions and distinguish possible penalties from a single maximum."""

import pytest

from VietLawAssist_Cloud_V2.backend import model_review as reviewer

ANCHOR = {
    "age_years": 15,
    "subject_name": "An",
    "age_requirement_met": False,
    "criminal_liability_determined": False,
    "severity_resolved": "EXTREMELY_SERIOUS",
}
REFERENCE = (
    "An 15 tuổi. Đây là tội phạm đặc biệt nghiêm trọng. "
    "Mức cao nhất của khung là tù chung thân. An không đáp ứng điều kiện tuổi."
)


def review(text, *, anchor=ANCHOR, reference=REFERENCE, question="Xét riêng điều kiện tuổi."):
    return reviewer.review_draft(
        mode="CRIMINAL_AGE", question=question, draft=text, reference=reference, anchor=anchor,
    )


@pytest.mark.parametrize("claim", [
    "An không chịu trách nhiệm hình sự theo dữ kiện đã xác minh.",
    "An không phải chịu TNHS.",
    "An không bị truy cứu trách nhiệm hình sự.",
])
def test_bare_exoneration_stays_scoped(claim):
    assert review(REFERENCE + " " + claim)


@pytest.mark.parametrize("claim", [
    "Chỉ xét về tuổi, An không chịu trách nhiệm hình sự.",
    "An không phải chịu trách nhiệm hình sự vì chưa đủ tuổi.",
    "Người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự.",
    "Chưa thể kết luận An có tội.",
])
def test_qualified_or_general_statement_is_allowed(claim):
    assert review(REFERENCE + " " + claim) is None


@pytest.mark.parametrize("bad", [
    "20 năm tù hoặc tù chung thân",
    "tù chung thân hoặc 20 năm tù",
    "20 năm tù",
])
def test_declared_exact_maximum_is_checked_against_same_bracket(bad):
    assert review(REFERENCE.replace("là tù chung thân", "là " + bad))


def test_correctly_separates_possible_penalties_from_maximum():
    assert review(REFERENCE + " Khung cho phép 12 năm đến 20 năm tù hoặc tù chung thân.") is None


def test_does_not_confuse_article_9_band_with_bracket_maximum():
    good = REFERENCE.replace(
        "là tù chung thân.",
        "là tù chung thân, thuộc phạm vi trên 15 năm đến 20 năm tù, tù chung thân hoặc tử hình "
        "theo điểm d khoản 1 Điều 9 BLHS 2015.",
    )
    assert review(good) is None


def test_age_calculation_heading_works_without_subject_name():
    anchor = {**ANCHOR, "subject_name": None}
    answer = REFERENCE.replace("An 15 tuổi.", "Tuổi khi phạm tội: 2025 - 2010 = 15 tuổi.")

    assert review(answer, anchor=anchor) is None
    assert review(answer.replace("= 15 tuổi", "= 16 tuổi"), anchor=anchor) == (
        "Giữ nguyên tuổi đã tính tại thời điểm thực hiện hành vi."
    )
    assert review(answer + " An đã phạm tội và phải chịu TNHS.", anchor=anchor)


def test_statutory_age_threshold_is_not_an_age_calculation():
    anchor = {**ANCHOR, "subject_name": None}
    answer = REFERENCE.replace("An 15 tuổi.", (
        "Theo khoản 1 Điều 12, người từ đủ 16 tuổi phải chịu TNHS về mọi tội phạm, "
        "trừ trường hợp có quy định khác."
    ))

    assert review(answer, anchor=anchor) == "Nêu tuổi đã tính tại thời điểm thực hiện hành vi."


@pytest.mark.parametrize("heading", [
    "Giả sử tuổi khi phạm tội là 15 tuổi.",
    "Tuổi khi phạm tội có thể là 15 tuổi.",
])
def test_hypothetical_age_does_not_establish_the_case_age(heading):
    answer = REFERENCE.replace("An 15 tuổi.", heading)

    assert review(answer, anchor={**ANCHOR, "subject_name": "Chủ thể"}) == (
        "Nêu tuổi đã tính tại thời điểm thực hiện hành vi."
    )


@pytest.mark.parametrize("equation", [
    r"\(2031 - 2016 + 1 = 15\) tuổi",
    "2029 – 2013 = 15 tuổi",
    "**2028 − 2013 − 1 = 15** tuổi",
    "2028 - 2014 + 1 = 15 tuổi",
])
def test_wrong_written_age_calculation_cannot_pass_with_right_age(equation):
    assert "phép tính" in review(f"Tuổi của An khi thực hiện hành vi là {equation}. " + REFERENCE)


@pytest.mark.parametrize("equation", [
    r"\(2031 - 2016 = 15\) tuổi",
    "2029 – 2013 – 1 = 15 tuổi",
    "2028 − 2013 = 15 tuổi 0 tháng",
])
def test_completed_age_equation_with_correct_birthday_adjustment(equation):
    assert review(f"Tuổi của An khi thực hiện hành vi là {equation}. " + REFERENCE) is None


def test_age_guidance_uses_completed_years_and_omits_the_question():
    from VietLawAssist_Cloud_V2.backend.composition import writer_guidance
    instructions = writer_guidance("CRIMINAL_AGE")
    assert "Không chép lại đề" in instructions
    assert "chưa đến sinh nhật" in instructions
    assert "chưa đến sinh nhật" not in writer_guidance("TRUE_FALSE")

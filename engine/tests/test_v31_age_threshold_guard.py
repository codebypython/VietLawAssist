"""Personal age statements and Article 12 age cutoffs are distinct facts."""

import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft


QUESTION = (
    "A 13 tuổi khi thực hiện hành vi. Giả định áp dụng khoản 1 Điều 123 BLHS 2015. "
    "Xác định điều kiện tuổi và phân loại tội phạm."
)
AGE_CLASSIFICATION_AND_RESULT = (
    "Đây là tội phạm đặc biệt nghiêm trọng theo Điều 9 BLHS 2015. "
    "A không đáp ứng điều kiện tuổi theo Điều 12 BLHS 2015."
)
REFERENCE = "A 13 tuổi. " + AGE_CLASSIFICATION_AND_RESULT
ANCHOR = {
    "status": "VERIFIED",
    "assessment_scope": "age_requirement_only",
    "age_years": 13,
    "subject_name": "A",
    "severity_resolved": "EXTREMELY_SERIOUS",
    "criminal_liability_determined": False,
    "age_requirement_met": False,
    "offense_article_number": 123,
    "in_art_12_clause_2_catalog": True,
}


def assess(text):
    return review_draft(
        mode="CRIMINAL_AGE",
        question=QUESTION,
        draft=f"{text} {AGE_CLASSIFICATION_AND_RESULT}",
        reference=REFERENCE,
        anchor=ANCHOR,
    )


@pytest.mark.parametrize("text", [
    "Chủ thể (13 tuổi) chưa đủ 14 tuổi tại thời điểm được nêu.",
    "A 13 tuổi nên chưa đủ 14 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi, vẫn không đủ 14 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi tại thời điểm thực hiện hành vi và vẫn chưa đủ 14 tuổi.",
    "A 13 tuổi. A dưới 14 tuổi khi thực hiện hành vi.",
    "A 13 tuổi. A đã đủ 13 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi. A không dưới 13 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi. A không quá 13 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi. Điều 12 đặt mốc từ đủ 14 tuổi đến dưới 16 tuổi.",
    "A 13 tuổi. Điều 12 đặt mốc từ đủ 14 đến dưới 16 tuổi.",
    "A 13 tuổi. Nếu A chưa đủ 13 tuổi thì cũng chưa đạt ngưỡng tuổi.",
    "A 13 tuổi. A chưa đủ 13 tuổi 6 tháng.",
])
def test_threshold_is_not_reported_as_a_wrong_exact_age(text):
    assert assess(text) is None


@pytest.mark.parametrize("text", [
    "A 12 tuổi, chưa đủ 14 tuổi tại thời điểm thực hiện hành vi.",
    "Chủ thể (12 tuổi) chưa đủ 14 tuổi tại thời điểm được nêu.",
    "A 13 tuổi chưa đủ 14 tuổi. A 12 tuổi tại thời điểm thực hiện hành vi.",
    "A 13 tuổi. Tuổi A lúc thực hiện hành vi là 12 tuổi, chưa đủ 14 tuổi.",
    "A 13 tuổi nhưng khi thực hiện hành vi A 12 tuổi.",
])
def test_wrong_exact_age_still_triggers_repair(text):
    assert "Giữ nguyên tuổi" in assess(text)


@pytest.mark.parametrize("text", [
    "A 13 tuổi nên chưa đủ 13 tuổi.",
    "A 13 tuổi chưa đủ 12 tuổi tại thời điểm thực hiện hành vi.",
    "Chủ thể (13 tuổi) không đủ 13 tuổi tại thời điểm được nêu.",
    "A 13 tuổi tại thời điểm thực hiện hành vi và vẫn chưa đủ 13 tuổi.",
    "A 13 tuổi. A chưa đủ 13 tuổi.",
    "A 13 tuổi. A chưa đủ 13 tuổi 0 tháng 0 ngày.",
    "A 13 tuổi. A không dưới 14 tuổi.",
    "A 13 tuổi. A dưới 13 tuổi.",
    "A 13 tuổi. A trên 14 tuổi.",
    "A 13 tuổi. A đã đủ 14 tuổi.",
    "A 13 tuổi. A không quá 12 tuổi.",
])
def test_direct_negative_bound_conflicts_with_verified_age(text):
    assert "Giữ nguyên tuổi" in assess(text)


@pytest.mark.parametrize("text", [
    "A chưa đủ 14 tuổi tại thời điểm thực hiện hành vi.",
    "A chưa đủ 13 tuổi 6 tháng tại thời điểm thực hiện hành vi.",
    "A dưới 14 tuổi tại thời điểm thực hiện hành vi.",
    "Điều 12 có mốc từ đủ 13 tuổi.",
    "A đã đủ 13 tuổi.",
    "A không dưới 13 tuổi.",
])
def test_threshold_never_substitutes_for_the_required_case_age(text):
    assert assess(text) == "Nêu tuổi đã tính tại thời điểm thực hiện hành vi."

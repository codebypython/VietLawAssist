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

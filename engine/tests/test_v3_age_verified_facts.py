"""Verify dated age, Article 9 boundaries and Article 12 catalogue independently."""

from pathlib import Path
import os

import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import _render_criminal_age, run_criminal_age_verification


QUESTION = (
    "Mai sinh ngày 13/02/2010, thực hiện hành vi ngày 18/06/2025. "
    "Giả định áp dụng khoản 2 Điều 134 BLHS 2015. Xác định điều kiện tuổi và phân loại theo Điều 9."
)
GOOD = (
    "Tuổi của Mai khi thực hiện hành vi là 2025 − 2010 = 15 tuổi 4 tháng 5 ngày. "
    "Đây là tội phạm nghiêm trọng. Mức cao nhất của khung là 6 năm tù, thuộc phạm vi "
    "trên 3 năm đến 7 năm tù theo điểm b khoản 1 Điều 9 BLHS. "
    "Điều 134 thuộc danh mục khoản 2 Điều 12. Mai không đáp ứng điều kiện tuổi, "
    "vì khung này chưa đạt mức rất nghiêm trọng hoặc đặc biệt nghiêm trọng."
)
ANCHOR = {
    "status": "VERIFIED",
    "assessment_scope": "age_requirement_only",
    "age_years": 15.35,
    "subject_name": "Mai",
    "severity_resolved": "SERIOUS",
    "criminal_liability_determined": False,
    "age_requirement_met": False,
    "in_art_12_clause_2_catalog": True,
    "offense_article_number": 134,
    "birth_date": "2010-02-13",
    "incident_date": "2025-06-18",
}
REFERENCE = GOOD.replace("2025 − 2010 = ", "")


def check(text, anchor=ANCHOR, reference=REFERENCE):
    return review_draft(mode="CRIMINAL_AGE", question=QUESTION, draft=text, anchor=anchor, reference=reference)


@pytest.mark.parametrize("equation", ["2026 − 2011", "2026 - 2010 - 1"])
def test_wrong_calendar_years_even_when_result_is_right(equation):
    issue = check(GOOD.replace("2025 − 2010", equation))
    assert issue and "18/06/2025" in issue and "13/02/2010" in issue


def test_wrong_calendar_days_even_when_months_are_right():
    assert "ngày lẻ" in check(GOOD.replace("5 ngày", "7 ngày"))


@pytest.mark.parametrize("statement", [
    "Điều 134 không thuộc danh mục khoản 2 Điều 12.",
    "Tội danh này không có trong danh sách tại Khoản 2 Điều 12.",
    "Tội cố ý gây thương tích không được liệt kê trong danh mục tại khoản 2 Điều 12.",
    "Tội danh giả định là tội cố ý gây thương tích không thuộc danh mục tội phạm "
    "rất nghiêm trọng hoặc đặc biệt nghiêm trọng theo Điều 12 Khoản 2 BLHS 2015.",
])
def test_catalogue_membership_and_severity_are_independent(statement):
    issue = check(GOOD + " " + statement)
    assert issue and "Điều 134 thuộc danh mục" in issue


def test_general_catalogue_statement_and_other_articles_are_not_case_claims():
    other = (
        "Điều 260 không thuộc danh mục khoản 2 Điều 12. "
        "Người từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu TNHS về các tội rất nghiêm trọng "
        "hoặc đặc biệt nghiêm trọng và thuộc danh mục."
    )
    assert check(GOOD + " " + other) is None


@pytest.mark.parametrize("range_text", [
    "từ 3 năm đến 7 năm", "từ đủ 3 năm đến 7 năm", "trên 3 năm đến dưới 7 năm",
    "trên 3 năm đến 8 năm", "trên 4 năm đến 7 năm",
])
def test_article_9_boundaries_in_classification_statement(range_text):
    issue = check(GOOD.replace("trên 3 năm đến 7 năm", range_text))
    assert issue and "trên 3 năm tù đến 7 năm tù" in issue


@pytest.mark.parametrize("severity, label, upper, lower, valid_high, invalid_high", [
    ("VERY_SERIOUS", "rất nghiêm trọng", 10, 7, 15, 14),
    ("EXTREMELY_SERIOUS", "đặc biệt nghiêm trọng", 18, 15, 20, 19),
])
def test_exclusive_lower_and_inclusive_upper_in_higher_bands(severity, label, upper, lower, valid_high, invalid_high):
    anchor = {**ANCHOR, "severity_resolved": severity, "age_requirement_met": True}
    answer = (
        "Mai 15 tuổi 4 tháng 5 ngày. "
        f"Đây là tội phạm {label}. Mức cao nhất của khung là {upper} năm tù, "
        f"thuộc phạm vi trên {lower} năm tù đến {valid_high} năm tù theo Điều 9 BLHS. "
        "Điều 134 thuộc danh mục khoản 2 Điều 12. Mai đáp ứng điều kiện tuổi."
    )
    assert check(answer, anchor=anchor, reference=answer) is None
    assert "Điều 9" in check(answer.replace(f"trên {lower}", f"từ {lower}"), anchor=anchor, reference=answer)
    assert "Điều 9" in check(answer.replace(f"đến {valid_high}", f"đến {invalid_high}"), anchor=anchor, reference=answer)


def test_article_9_guard_does_not_reject_a_distinct_actual_penalty_range():
    assert check(GOOD + " Khoản 2 Điều 134 phạt tù từ 2 năm đến 6 năm.") is None
    assert check(GOOD.replace("trên 3", "từ trên 3")) is None


def test_repair_contains_all_independent_conflicts_at_once():
    issue = check(GOOD.replace("2025 − 2010", "2026 − 2011")
                  .replace("trên 3 năm", "từ 3 năm")
                  .replace("Điều 134 thuộc", "Điều 134 không thuộc"))
    assert all(part in issue for part in ("18/06/2025", "trên 3 năm tù", "Điều 134 thuộc danh mục"))


def test_verified_render_uses_the_solved_subject_dates_and_article():
    db = Path(os.environ["VLA_V2_CIVIL_LEGAL_DB"])
    answer, anchor = _render_criminal_age(run_criminal_age_verification(query=QUESTION, db_path=db))
    assert {key: anchor[key] for key in ("birth_date", "incident_date", "offense_article_number")} == {
        key: ANCHOR[key] for key in ("birth_date", "incident_date", "offense_article_number")
    }
    assert anchor["in_art_12_clause_2_catalog"] is True
    assert "Điều 134 thuộc danh mục" in answer
    assert check(GOOD, anchor=anchor, reference=answer) is None



def test_excludes_unknown_months_on_exact_birthday_without_requiring_zero_months():
    anchor = {**ANCHOR, "age_years": 15, "incident_date": "2025-02-13"}
    reference = REFERENCE.replace(" 4 tháng 5 ngày", "")
    answer = GOOD.replace(" 4 tháng 5 ngày", "")
    assert check(answer, anchor=anchor, reference=reference) is None
    assert check(answer.replace("15 tuổi", "15 tuổi 0 tháng 0 ngày"), anchor=anchor, reference=reference) is None
    assert check(answer.replace("15 tuổi", "15 tuổi 4 tháng"), anchor=anchor, reference=reference)


def test_rejects_positive_claim_for_an_unlisted_offense():
    anchor = {**ANCHOR, "offense_article_number": 260, "in_art_12_clause_2_catalog": False}
    answer = GOOD.replace("Điều 134 thuộc", "Điều 260 thuộc")
    assert "Điều 260 không thuộc danh mục" in check(answer, anchor=anchor)
    assert check(answer.replace("Điều 260 thuộc", "Điều 260 không thuộc"), anchor=anchor) is None


def test_writer_receives_calendar_facts_but_never_fractional_age_or_private_fields():
    from VietLawAssist_Cloud_V2.backend.composition import writer_anchor

    facts = dict(ANCHOR, mode="CRIMINAL_AGE", host_trace="do not relay", age_str="15 tuổi 4 tháng 5 ngày")
    sent = writer_anchor(facts)
    assert sent["age_str"] == facts["age_str"]
    assert all(sent[key] == facts[key] for key in (
        "birth_date", "incident_date", "offense_article_number", "in_art_12_clause_2_catalog"
    ))
    assert "host_trace" not in sent and "age_years" not in sent
    assert "birth_date" not in writer_anchor(dict(facts, mode="CIVIL_INHERIT"))

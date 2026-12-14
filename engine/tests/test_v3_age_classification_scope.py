"""Focused verification cases for criminal-age explanations."""
import pytest

from VietLawAssist_Cloud_V2.backend.model_review import review_draft


SEVERE = "Tội phạm rất nghiêm trọng"
LESS = "Tội phạm ít nghiêm trọng"
SERIOUS = "Tội phạm nghiêm trọng"
RULE_2 = (
    "Người từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự về "
    "tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS."
)
RULE_1 = (
    "Người từ đủ 16 tuổi trở lên phải chịu trách nhiệm hình sự về mọi tội phạm, "
    "trừ những tội phạm mà Bộ luật này có quy định khác."
)
PROOF_15 = {
    "status": "VERIFIED", "subject_name": "An", "age_years": 15,
    "age_requirement_met": True, "criminal_liability_determined": False,
    "severity_resolved": "VERY_SERIOUS",
}
GOOD = "An 15 tuổi khi thực hiện hành vi. Đây là tội phạm rất nghiêm trọng. An đáp ứng điều kiện tuổi."
PROOF_16 = {**PROOF_15, "age_years": 16, "severity_resolved": "LESS_SERIOUS"}
GOOD_16 = "An 16 tuổi khi thực hiện hành vi. Theo Điều 9, đây là tội phạm ít nghiêm trọng. An đáp ứng điều kiện tuổi."
PROOF_NO = {**PROOF_15, "age_requirement_met": False, "severity_resolved": "SERIOUS"}
GOOD_NO = "An 15 tuổi khi thực hiện hành vi. Khoản đang xét là tội phạm nghiêm trọng. An không đáp ứng điều kiện tuổi."


def review(text, anchor=PROOF_15, reference=GOOD):
    return review_draft(
        mode="CRIMINAL_AGE", question="Phân loại và xét riêng điều kiện tuổi của An.",
        draft=text, reference=reference, anchor=anchor,
    )


@pytest.mark.parametrize("rule", [
    RULE_2, RULE_2.replace("hoặc", "và"),
    "Theo khoản 2 Điều 12 BLHS 2015, " + RULE_2,
    "Theo quy định tại khoản 2 Điều 12, " + RULE_2,
    "Theo Điều 12 Khoản 2 BLHS 2015:\n- " + RULE_2,
    "Điều 12 giới hạn người từ đủ 14 tuổi đến dưới 16 tuổi ở nhóm tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục khoản 2 Điều 12.",
])
def test_general_under_16_rule_with_qualifiers_is_allowed(rule):
    assert review(f"{GOOD} {rule}") is None


def test_general_over_16_rule_with_statutory_exception_is_allowed():
    assert review(f"{GOOD_16} {RULE_1}", PROOF_16, GOOD_16) is None


@pytest.mark.parametrize("rule", [
    RULE_2.replace(" hoặc đặc biệt nghiêm trọng", ""),
    RULE_2.replace(" thuộc danh mục khoản 2 Điều 12 BLHS", ""),
    RULE_2.replace("thuộc danh mục", "ngoài danh mục"),
    RULE_2.replace("thuộc danh mục", "không thuộc danh mục"),
    RULE_2.replace("chỉ phải", "phải"),
    RULE_2.replace("dưới 16 tuổi", "đủ 16 tuổi"),
    RULE_2.replace("đủ 14 tuổi", "đủ 13 tuổi"),
    RULE_2.replace("rất nghiêm trọng", "nghiêm trọng"),
    RULE_2.replace("khoản 2 Điều 12", "khoản 1 Điều 12"),
])
def test_general_under_16_rule_requires_accurate_qualifiers(rule):
    assert review(f"{GOOD} {rule}")


def test_general_over_16_rule_preserves_statutory_exception():
    assert review(f"{GOOD_16} {RULE_1.split(',')[0]}.", PROOF_16, GOOD_16)


@pytest.mark.parametrize("assertion", [
    "An phải chịu trách nhiệm hình sự.",
    "An chịu TNHS.",
    "An bị truy cứu trách nhiệm hình sự.",
    "An có tội.",
    "An không có tội.",
    "Chưa thể kết luận An có tội, nhưng vẫn phải chịu trách nhiệm hình sự.",
    "Chưa thể kết luận An có tội, An phải chịu trách nhiệm hình sự.",
    "Nếu đã đủ 15 tuổi thì An phải chịu trách nhiệm hình sự.",
    "An không thiếu tuổi nên phải chịu trách nhiệm hình sự.",
    "Vì không có căn cứ khác, người này vẫn phải chịu TNHS.",
    "Theo khoản 2 Điều 12, An chắc chắn phải chịu TNHS.",
    "Chủ thể từ đủ 14 tuổi đến dưới 16 tuổi chỉ phải chịu trách nhiệm hình sự về tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục khoản 2 Điều 12 BLHS.",
])
def test_individual_liability_cannot_hide_behind_generic_rule(assertion):
    assert review(f"{GOOD} {RULE_2} {assertion}")


@pytest.mark.parametrize("join", [", do đó ", ", và ", " nhưng "])
def test_individual_liability_after_generic_rule_same_sentence(join):
    assert review(f"{GOOD} {RULE_2.rstrip('.')}{join}An phải chịu trách nhiệm hình sự.")


@pytest.mark.parametrize("statement", [
    "Chưa thể kết luận An có tội.",
    "Chưa đủ căn cứ để khẳng định An phải chịu trách nhiệm hình sự.",
    "An có đủ điều kiện tuổi chịu trách nhiệm hình sự.",
    "An đáp ứng điều kiện tuổi để chịu trách nhiệm hình sự.",
    "**Bước 3: Đối chiếu quy định độ tuổi chịu TNHS trong căn cứ**",
])
def test_age_requirement_and_express_uncertainty_remain_allowed(statement):
    assert review(f"{GOOD} {statement}") is None


@pytest.mark.parametrize("prefix", [
    "Tội phạm rất nghiêm trọng là tội phạm có mức cao nhất của khung hình phạt trên 7 năm đến 15 năm tù.",
    "Điều 9 phân thành tội ít nghiêm trọng, tội nghiêm trọng, tội rất nghiêm trọng và tội đặc biệt nghiêm trọng.",
    RULE_2,
])
def test_generic_severity_never_confirms_the_applied_bracket(prefix):
    draft = f"An 15 tuổi khi thực hiện hành vi. {prefix} An đáp ứng điều kiện tuổi."
    issue = review(draft)
    assert issue and SEVERE.casefold() in issue.casefold() and "khung" in issue


def test_true_definition_and_correct_applied_label_can_coexist():
    definition = "Tội phạm ít nghiêm trọng là tội phạm có mức cao nhất của khung hình phạt là phạt tù đến 3 năm."
    assert review(f"{GOOD} {definition}") is None
    assert review(f"{GOOD} {definition.rstrip('.')}, còn khung đang xét là tội rất nghiêm trọng.") is None


@pytest.mark.parametrize("assertion", [
    "Đây là tội phạm đặc biệt nghiêm trọng.",
    "Đây là tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng.",
    "Khung này thuộc loại tội ít nghiêm trọng.",
    "Khung này không thuộc loại tội rất nghiêm trọng.",
    "Chưa đạt đặc biệt nghiêm trọng nhưng đây là tội phạm ít nghiêm trọng.",
    "Tội phạm đặc biệt nghiêm trọng. Điều 12 quy định rất nghiêm trọng hoặc đặc biệt nghiêm trọng.",
    "Tội phạm rất nghiêm trọng là tội phạm có mức cao nhất trên 7 đến 15 năm tù, còn khung này là tội ít nghiêm trọng.",
    "Tội phạm rất nghiêm trọng là tội phạm có mức cao nhất trên 7 đến 15 năm tù và khung này là tội ít nghiêm trọng.",
])
def test_applied_contradiction_cannot_hide_behind_generic_rule(assertion):
    issue = review(f"{GOOD} {assertion}")
    assert issue and SEVERE.casefold() in issue.casefold()


def test_accurate_applied_exclusion_does_not_count_as_applied_label():
    extra = "Hành vi giả định không thuộc tội phạm rất nghiêm trọng hoặc đặc biệt nghiêm trọng."
    assert review(f"{GOOD_NO} {extra}", PROOF_NO, GOOD_NO) is None
    draft = f"An 15 tuổi khi thực hiện hành vi. {extra} An không đáp ứng điều kiện tuổi."
    assert SERIOUS.casefold() in (review(draft, PROOF_NO, GOOD_NO) or "").casefold()


@pytest.mark.parametrize("suffix", [
    "An 16 tuổi khi thực hiện hành vi.",
    "An chưa đủ điều kiện tuổi.",
])
def test_valid_general_rule_does_not_mask_conflicting_age_facts(suffix):
    assert review(f"{GOOD} {RULE_2} {suffix}")


def test_mismatched_maximum_is_still_blocked():
    reference = GOOD + " Mức cao nhất của khung là 10 năm tù."
    assert review(f"{GOOD} {RULE_2} Mức cao nhất của khung là 12 năm tù.", reference=reference)


def test_general_lower_age_rule_and_scoped_exoneration_are_allowed():
    draft = (
        "An 13 tuổi khi thực hiện hành vi. Đây là tội phạm rất nghiêm trọng. "
        "Người chưa đủ 14 tuổi không phải chịu trách nhiệm hình sự. An không đáp ứng điều kiện tuổi."
    )
    anchor = {**PROOF_15, "age_years": 13, "age_requirement_met": False}
    assert review(draft, anchor, draft) is None
    assert review(draft + " An không phải chịu trách nhiệm hình sự.", anchor, draft)


@pytest.mark.parametrize("subject", ["Tú", "Chủ thể"])
def test_name_tu_and_statutory_lower_bound_remain_distinct(subject):
    name = {**PROOF_NO, "subject_name": subject}
    example = GOOD_NO.replace("An", "Tú")
    assert review(example + " Điều 12 có một mốc từ 14 tuổi.", name, example) is None
    assert review(example + " Tú 16 tuổi khi thực hiện hành vi.", name, example)
    no_case_age = example.replace("Tú 15 tuổi khi thực hiện hành vi.", "Điều luật đặt mốc từ 15 tuổi.")
    assert review(no_case_age, name, example)

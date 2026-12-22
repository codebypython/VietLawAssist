from fractions import Fraction

import pytest

from research.v3.unified.judge_checks import _check_arithmetic
from research.v3.unified.judge_schema import Case, Prediction
from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import _render_inheritance
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, HeirRelation, InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


def grade(answer, expected, total):
    case = Case(id="new-case", family_id="new-family", mode="CIVIL_INHERIT",
                question="Tính phần thừa kế.", gold="Đáp án tham chiếu.",
                required_sources=[], rubric=["Kiểm số học"],
                oracle={"numeric": [{"label": name, "value": str(value), "unit": "VND"}
                                    for name, value in expected.items()], "estate_total": str(total)})
    return _check_arithmetic(case, Prediction(id=case.id, answer=answer))


def test_currency_unit_in_header_separates_beneficiary_from_amount():
    answer = """| Người hưởng | Tỷ lệ di sản | Căn cứ | Phần được nhận (đồng) |
| --- | --- | --- | ---: |
| Bích | 1/3 | theo luật | 300,000,000 |
| Điền | 2/3 | di chúc | 600.000.000 |
| Tổng cộng | 1 | | 900.000.000 |
"""
    assert grade(answer, {"Bích": 300_000_000, "Điền": 600_000_000}, 900_000_000) == "pass"
    assert grade(answer.replace("600.000.000", "500.000.000"), {"Bích": 300_000_000, "Điền": 600_000_000}, 900_000_000) == "fail"
    assert grade(answer.replace("900.000.000", "800.000.000"), {"Bích": 300_000_000, "Điền": 600_000_000}, 900_000_000) == "fail"


def test_exact_fraction_and_rounded_ledger():
    answer = """| Người hưởng | Tỷ lệ di sản | Số tiền chính xác (đồng) | Phân bổ làm tròn (đồng) |
| --- | ---: | ---: | ---: |
| Lan | 1/3 | 7/3 | 3 |
| Tiến | 1/3 | 7/3 | 2 |
| My | 1/3 | 7/3 | 2 |
| Tổng cộng | 1 | 7 | 7 |
"""
    values = dict.fromkeys(["Lan", "Tiến", "My"], Fraction(7, 3))
    assert grade(answer, values, 7) == "pass"
    assert grade(answer.replace("7/3 | 3", "7/3 | 4"), values, 7) == "fail"
    assert grade(answer.replace("7/3 | 3", "7/3 | 2"), values, 7) == "fail"
    assert grade(answer.replace("Phân bổ làm tròn", "Phân bổ"), values, 7) == "fail"
    assert grade(answer.replace("1/3 | 7/3 | 3", "1/2 | 7/3 | 3"), values, 7) == "fail"
    assert grade(answer.replace("1 | 7 | 7", "1 | 7 | 6"), values, 7) == "fail"


def test_ratio_with_approximation_is_not_the_same_as_plain_rounded_figure():
    answer = """| Người hưởng | Tỷ lệ di sản | Số tiền (đồng) |
| --- | ---: | ---: |
| Lan | 1/2 | ≈ 2 |
| Tiến | 1/2 | ≈ 3 |
"""
    values = dict.fromkeys(["Lan", "Tiến"], Fraction(5, 2))
    assert grade(answer, values, 5) == "pass"
    assert grade(answer.replace("≈ ", ""), values, 5) == "fail"
    assert grade(answer.replace("1/2", "50%", 1), values, 5) == "pass"
    assert grade(answer.replace("1/2", "49%", 1), values, 5) == "fail"


def test_zero_share_exclusion_needs_a_conclusion_about_the_named_person():
    expected = {"Nhân": 0, "Tâm": 100}
    answer = "Tâm hưởng 100 đồng. Nhân chết cùng thời điểm và không nhận trực tiếp di sản."
    assert grade(answer, expected, 100) == "pass"
    assert grade(answer.replace(" và không nhận trực tiếp di sản", ""), expected, 100) == "unverifiable"
    assert grade(answer + " Nhân nhận 100 đồng.", expected, 100) == "fail"
    assert grade(answer.replace("chết cùng thời điểm và ", "không bị loại trừ và đồng thời "), expected, 100) == "unverifiable"


def test_consistent_displayed_totals_do_not_hide_wrong_arithmetic():
    answer = "Lan hưởng 40 đồng. Minh hưởng 40 đồng. Tổng phân bổ là 90 đồng."
    assert grade(answer, {"Lan": 40, "Minh": 40}, 80) == "fail"


def make_state(gross, funeral=0, debt=0, names=("Lan",)):
    return InheritanceCaseState(deceased_name="An", tai_san_rieng_vnd=gross,
                                chi_phi_mai_tang_vnd=funeral, no_rieng_vnd=debt,
                                heirs=[HeirNode(id=str(i), name=name, relation=HeirRelation.CHILD)
                                       for i, name in enumerate(names, 1)])


def render(state):
    result = solve_inheritance(state)
    return _render_inheritance({"v2_result": result.model_dump(mode="json"),
                                "case_state": state.model_dump(mode="json")})


def test_underfunded_estate_states_priority_and_payment_limit():
    answer, anchor = render(make_state(60_000_000, 20_000_000, 90_000_000))
    assert anchor["structured_table"][0]["amount_vnd"] == 0
    assert "trước 20,000,000 đ tiền mai táng" in answer
    assert "trả được 40,000,000 đ cho nợ riêng" in answer
    assert "50,000,000 đ nợ riêng chưa được thanh toán" in answer
    assert "không tự động dùng tài sản riêng" in answer
    assert review_draft(mode="CIVIL_INHERIT", draft=answer, reference=answer,
                        question="Chia di sản có chi phí mai táng và nợ.", anchor=anchor) is None


def test_funeral_cost_can_exhaust_estate_before_ordinary_debts():
    answer, _ = render(make_state(60, 80, 40))
    assert "trước 60 đ tiền mai táng" in answer
    assert "trả được 0 đ cho nợ riêng" in answer
    assert "20 đ chi phí mai táng chưa được thanh toán" in answer
    assert "40 đ nợ riêng chưa được thanh toán" in answer


def test_positive_result_uses_verified_settlement_values():
    answer, _ = render(make_state(90, 20, 30))
    assert "trước 20 đ tiền mai táng" in answer
    assert "trả được 30 đ cho nợ riêng" in answer
    assert "Di sản ròng E = 40 đ" in answer
    assert "chưa được thanh toán" not in answer


def test_rendered_ledger_discloses_exact_and_rounded_amounts():
    answer, anchor = render(make_state(7, names=("Lan", "Tiến", "My")))
    assert "Số tiền chính xác (đồng)" in answer
    assert "Phân bổ làm tròn (đồng)" in answer
    assert answer.count("| 7/3 |") == 3
    assert sum(row["amount_vnd"] for row in anchor["structured_table"]) == 7
    assert grade(answer, dict.fromkeys(["Lan", "Tiến", "My"], Fraction(7, 3)), 7) == "pass"
    payload = dict(mode="CIVIL_INHERIT", reference=answer, question="Chia 7 đồng.", anchor=anchor)
    assert review_draft(draft=answer, **payload) is None
    assert review_draft(draft=answer.replace("7/3 |", "5/3 |", 1), **payload)
    assert review_draft(draft=answer.replace("Phân bổ làm tròn", "Số tiền"), **payload)


def test_exact_joint_estate_is_calculated_before_rounding_to_vnd():
    state = InheritanceCaseState(deceased_name="Hà", spouse_name="Mai", tai_san_chung_vnd=5,
                                 heirs=[HeirNode(id="mai", name="Mai", relation=HeirRelation.SPOUSE),
                                         HeirNode(id="loan", name="Loan", relation=HeirRelation.CHILD)])
    answer, anchor = render(state)
    assert "Di sản ròng E = 5/2 đ" in answer
    assert answer.count("| 5/4 |") == 2
    assert anchor["exact_net_estate_vnd"] == "5/2"
    assert sum(row["amount_vnd"] for row in anchor["structured_table"]) == 3
    assert grade(answer, {"Mai": Fraction(5, 4), "Loan": Fraction(5, 4)}, Fraction(5, 2)) == "pass"
    assert review_draft(mode="CIVIL_INHERIT", question="Chia 5 đồng tài sản chung.", reference=answer,
                        draft=answer, anchor=anchor) is None


def test_inheritance_replay_handles_full_named_roster_and_zero_organization():
    template = """| Người hoặc tổ chức | Căn cứ | Phần nhận |
|---|---|---:|
| Hồng | Điểm a | 99 đồng |
| Tổ chức | Không còn tồn tại | 0 đồng |
| Tổng | | 99 đồng |
"""
    assert grade(template, {"Hồng": 99}, 99) == "pass"
    assert grade(template.replace("0 đồng", "1 đồng"), {"Hồng": 99}, 99) == "fail"


def test_wrong_denominator_and_conditional_zero_fail_closed():
    assert grade("Lan nhận 50 đồng. Minh nhận 50 đồng. Tổng phân bổ = 100 đ / 120 đ.",
                 {"Lan": 50, "Minh": 50}, 100) == "fail"
    assert grade("Lan nhận 100 đồng. Nếu Nhân không hưởng di sản, phải xét người thế vị.",
                 {"Lan": 100, "Nhân": 0}, 100) == "unverifiable"


def test_negative_amounts_are_not_interpreted_as_positive_shares():
    assert grade("Lan nhận −10 đồng. Minh nhận 20 đồng.", {"Lan": 10, "Minh": 20}, 30) == "fail"
    assert grade("Lan nhận -10 đồng. Minh nhận 20 đồng.", {"Lan": 10, "Minh": 20}, 30) == "fail"

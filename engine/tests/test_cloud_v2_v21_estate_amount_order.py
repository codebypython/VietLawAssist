"""Recognize financial amounts preceding their labels in an estate exercise."""

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    extract_inheritance_state_from_query,
)


OPENING = "Bà Uyên qua đời không lập di chúc."
HEIRS = (
    "Hàng thừa kế thứ nhất chỉ có hai người con. "
    "Cả hai đều đủ điều kiện hưởng di sản. Hãy chia thừa kế theo pháp luật."
)


@pytest.mark.parametrize("amounts", [
    "Bà Uyên để lại 750 triệu tài sản riêng và 40 triệu nợ riêng.",
    "750 triệu tài sản riêng, 40 triệu nợ riêng.",
    "750 triệu tài sản riêng và nợ riêng 40 triệu.",
    "Tài sản riêng 750 triệu và 40 triệu nợ riêng.",
    "Bà Uyên để lại 750 triệu đồng tài sản riêng và 0,04 tỷ đồng nợ riêng.",
    "Bà Uyên để lại 750.000.000 đồng tài sản riêng. Nợ riêng 40 triệu.",
])
def test_extracts_estate_amounts_before_their_labels(amounts):
    state = extract_inheritance_state_from_query(f"{OPENING} {amounts} {HEIRS}")

    assert state.tai_san_rieng_vnd == 750_000_000
    assert state.no_rieng_vnd == 40_000_000
    assert state.no_chung_vo_chong_vnd == 0
    assert state.compute_net_estate_fraction() == 710_000_000


def test_distinguishes_common_and_private_debts():
    query = (
        "Bà Uyên qua đời không lập di chúc. Vợ chồng có tài sản chung 1 tỷ. "
        "750 triệu tài sản riêng, 40 triệu nợ riêng và 100 triệu nợ chung. "
        "Chồng là Minh. Con gái Lam. Hãy chia thừa kế theo pháp luật."
    )
    state = extract_inheritance_state_from_query(query)

    assert state.no_rieng_vnd == 40_000_000
    assert state.no_chung_vo_chong_vnd == 100_000_000
    assert state.compute_net_estate_fraction() == 1_160_000_000


def test_unclassified_debt_still_requires_its_scope():
    with pytest.raises(IncompleteLegalFacts) as exc:
        extract_inheritance_state_from_query(
            f"{OPENING} Bà Uyên để lại 750 triệu tài sản riêng và 40 triệu nợ. {HEIRS}"
        )

    assert exc.value.fields == ("khoản nợ là nợ chung hay nghĩa vụ riêng",)


@pytest.mark.parametrize(("debt_label", "missing"), [
    ("nợ", "khoản nợ là nợ chung hay nghĩa vụ riêng"),
    ("nợ riêng", "người mất có để lại di chúc hợp pháp hay không"),
])
def test_open_development_exercise_keeps_the_missing_facts(debt_label, missing):
    with pytest.raises(IncompleteLegalFacts) as exc:
        extract_inheritance_state_from_query(
            f"Ánh để lại 451 triệu tài sản riêng và 23 triệu {debt_label}. "
            "Con và mẹ của Ánh còn sống. Hãy xét hai trường hợp về di chúc."
        )

    assert exc.value.fields == (missing,)


def test_conflicting_label_first_and_amount_first_values_remain_unverified():
    with pytest.raises(IncompleteLegalFacts) as exc:
        extract_inheritance_state_from_query(
            f"{OPENING} 750 triệu tài sản riêng. Tài sản riêng 900 triệu. {HEIRS}"
        )

    assert exc.value.fields == ("số tiền duy nhất cho tài sản riêng",)


@pytest.mark.parametrize("amount", [
    "Bà Lan để lại 750 triệu tài sản riêng.",
    "750 triệu tài sản riêng của bà Lan.",
    "Nếu có 750 triệu tài sản riêng thì chia thế nào?",
    "750 triệu tài sản riêng hoặc 800 triệu tài sản riêng.",
    "Không có 750 triệu tài sản riêng.",
])
def test_does_not_attach_other_or_hypothetical_property_to_estate(amount):
    with pytest.raises(IncompleteLegalFacts, match="số tiền"):
        extract_inheritance_state_from_query(f"{OPENING} {amount} {HEIRS}")


def _inheritance_with_debt(label):
    return (
        f"Bà Hoa mất không có di chúc, để lại 500 triệu đồng tài sản riêng, {label} 50 triệu đồng. "
        "Hàng thừa kế thứ nhất chỉ có hai con đã thành niên đủ điều kiện hưởng. "
        "Hãy chia thừa kế theo pháp luật."
    )


def test_mixed_cash_list_does_not_ask_for_an_already_stated_amount():
    with pytest.raises(IncompleteLegalFacts) as exc:
        extract_inheritance_state_from_query(_inheritance_with_debt("khoản nợ"))
    assert exc.value.fields == ("khoản nợ là nợ chung hay nghĩa vụ riêng",)


@pytest.mark.parametrize("death", ["mất không có di chúc", "qua đời không lập di chúc", "chết không để lại di chúc"])
def test_mixed_cash_list_in_intestate_opening(death):
    query = _inheritance_with_debt("khoản nợ riêng").replace("mất không có di chúc", death)
    state = extract_inheritance_state_from_query(query)
    assert state.tai_san_rieng_vnd == 500_000_000
    assert state.no_rieng_vnd == 50_000_000
    assert state.compute_net_estate_fraction() == 450_000_000


def test_intestate_opening_does_not_capture_property_of_another_person():
    with pytest.raises(IncompleteLegalFacts):
        extract_inheritance_state_from_query(
            f"{OPENING} Bà Mai mất không có di chúc, để lại 300 triệu đồng tài sản riêng, "
            f"nợ riêng 20 triệu đồng. {HEIRS}"
        )


def test_joint_declaration_is_not_a_second_estate():
    state = extract_inheritance_state_from_query(
        "Ông Khôi và bà An có tài sản chung là 1,2 tỷ đồng. Ông Khôi chết không để lại di chúc. "
        "Hàng thừa kế thứ nhất còn vợ là bà An, 2 con thành niên (C1, C2) và mẹ đẻ của ông Khôi là bà M. "
        "Hãy chia di sản thừa kế."
    )
    assert state.compute_net_estate_fraction() == 600_000_000


def test_joint_declaration_with_a_third_party_is_not_marital_property():
    with pytest.raises(IncompleteLegalFacts):
        extract_inheritance_state_from_query(
            "Ông Khôi và bà Lan có tài sản chung là 1,2 tỷ đồng. Ông Khôi chết không để lại di chúc. "
            "Hàng thừa kế thứ nhất còn vợ là bà An, 2 con thành niên (C1, C2) và mẹ đẻ của ông Khôi là bà M. "
            "Hãy chia di sản thừa kế."
        )


def test_a_closed_list_of_children_does_not_prove_divorce_or_single_status():
    from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance

    state = extract_inheritance_state_from_query(_inheritance_with_debt("nợ riêng"))
    result = solve_inheritance(state)
    assert "độc thân" not in str(result)
    assert "ly hôn" not in str(result)

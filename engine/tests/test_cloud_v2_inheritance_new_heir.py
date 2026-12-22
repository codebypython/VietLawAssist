"""Post-distribution payments to a newly confirmed heir under Article 662(1)."""
from fractions import Fraction

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.symbolic.ast_sandbox import check_fraction_identity


UNEQUAL = (
    "Năm 2022, di sản ròng 960 triệu đồng của bà Yến đã chia theo pháp luật. "
    "Tại thời điểm chia, Bình nhận 600 triệu đồng, Hoài nhận 360 triệu đồng. "
    "Sau đó bản án có hiệu lực xác định Hạnh là con đẻ của bà Yến, còn sống khi mở thừa kế, "
    "đủ điều kiện thuộc hàng thừa kế thứ nhất. Không có người khác cùng hàng, "
    "không có thỏa thuận khác và yêu cầu còn thời hiệu. "
    "Tài sản của Bình nay trị giá 900 triệu đồng. Hãy tính số tiền Hạnh nhận và từng khoản phải trả."
)
EQUAL = (
    "Di sản ròng 870 triệu đồng của ông Quý đã được chia theo pháp luật và giao bằng hiện vật "
    "cho hai người con Mai và Hiền, mỗi người nhận tài sản trị giá 435 triệu đồng tại thời điểm chia. "
    "Sau đó bản án đã có hiệu lực công nhận Dung cũng là con đẻ của ông Quý, còn sống tại thời điểm mở thừa kế "
    "và thuộc hàng thứ nhất. Không có ai khác cùng hàng, không có thỏa thuận xử lý khác, chưa hết thời hiệu. "
    "Hãy tính phần Dung được nhận và nghĩa vụ mỗi người."
)


def solve(question):
    return resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, question)


@pytest.mark.parametrize(("question", "amount", "payers", "beneficiary"), [
    (UNEQUAL, 320_000_000, {"Bình": 200_000_000, "Hoài": 120_000_000}, "Hạnh"),
    (EQUAL, 290_000_000, {"Mai": 145_000_000, "Hiền": 145_000_000}, "Dung"),
    (EQUAL.replace("Sau đó bản án đã có hiệu lực công nhận Dung cũng là", "Sau khi chia mới xác định Dung là")
          .replace(", không có thỏa thuận xử lý khác, chưa hết thời hiệu", ""),
     290_000_000, {"Mai": 145_000_000, "Hiền": 145_000_000}, "Dung"),
])
def test_662_apportions_by_value_at_distribution(question, amount, payers, beneficiary):
    reply = solve(question)
    assert reply.source == "symbolic"
    assert reply.anchor["scope"] == "post_distribution_new_heir"
    assert reply.anchor["new_heir_amount_vnd"] == amount
    assert reply.anchor["estate_conservation"]["passed"]
    rows = {row["heir_name"]: row for row in reply.anchor["structured_table"]}
    assert {name: rows[name]["payment_vnd"] for name in payers} == payers
    assert rows[beneficiary]["received_vnd"] == amount
    assert "không chia lại hiện vật" in reply.answer.lower()
    assert "khoản 1 Điều 662" in reply.answer
    assert all(f"Bước {step}" in reply.answer for step in range(1, 6))


def test_662_rounding_uses_the_same_exact_fractions_and_retains_every_dong():
    q = UNEQUAL.replace("960 triệu", "13").replace("600 triệu", "9").replace("360 triệu", "4")
    reply = solve(q)
    assert reply.source == "symbolic"
    rows = reply.anchor["structured_table"]
    assert len(rows) == 3
    assert sum(row["amount_vnd"] for row in rows) == 13
    assert sum(row["payment_vnd"] for row in rows) == reply.anchor["new_heir_amount_vnd"]
    assert reply.anchor["new_heir_exact_vnd"] == "13/3"


@pytest.mark.parametrize("question", [
    UNEQUAL.replace("360 triệu đồng", "350 triệu đồng"),
    UNEQUAL.replace("Tại thời điểm chia, Bình nhận 600 triệu đồng, Hoài nhận 360 triệu đồng.",
                    "Hiện tại Bình giữ tài sản 600 triệu đồng, Hoài giữ tài sản 360 triệu đồng."),
    UNEQUAL.replace("không có thỏa thuận khác", "các bên đã thỏa thuận chia lại bằng hiện vật"),
    UNEQUAL.replace("còn sống khi mở thừa kế", "đã mất trước khi mở thừa kế"),
    UNEQUAL.replace("còn sống khi mở thừa kế", "không còn sống khi mở thừa kế"),
    UNEQUAL.replace("thuộc hàng thừa kế thứ nhất", "không thuộc hàng thừa kế thứ nhất"),
    UNEQUAL.replace("yêu cầu còn thời hiệu", "yêu cầu không còn thời hiệu"),
    UNEQUAL.replace("con đẻ của bà Yến", "con đẻ của bà Oanh"),
    UNEQUAL.replace("không có thỏa thuận khác", "có thỏa thuận khác về thanh toán"),
    UNEQUAL.replace("Không có người khác cùng hàng", "Chưa biết có người khác cùng hàng không"),
    UNEQUAL.replace("bản án có hiệu lực", "bản án chưa có hiệu lực"),
    UNEQUAL.replace("đã chia theo pháp luật", "đã chia theo di chúc"),
    UNEQUAL.replace("yêu cầu còn thời hiệu", "đã hết thời hiệu"),
])
def test_662_does_not_guess_a_money_settlement_when_decisive_fact_is_missing(question):
    reply = solve(question)
    assert reply.source == "clarification"
    assert reply.anchor is None


def test_inheritance_sandbox_checks_proportions_without_evaluating_user_expressions():
    assert check_fraction_identity(Fraction(13, 3), [(Fraction(13), Fraction(1, 3))])
    assert not check_fraction_identity(Fraction(14, 3), [(Fraction(13), Fraction(1, 3))])
    assert not check_fraction_identity(Fraction(13, 3), [("13", Fraction(1, 3))])

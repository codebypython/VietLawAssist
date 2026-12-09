"""Independent examples for the facts required by the Cloud V2 inheritance bridge."""

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


def _solve(query: str) -> dict:
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply is not None and reply.source == "symbolic" and reply.anchor
    assert [f"Bước {step}" in reply.answer for step in range(1, 6)] == [True] * 5
    return reply.anchor


def _amounts(anchor: dict) -> dict[str, int]:
    return {item["heir_name"]: item["amount_vnd"] for item in anchor["structured_table"]}


@pytest.mark.parametrize(("earlier_orders", "remaining", "expected"), [
    ("không còn người thuộc hàng thừa kế thứ nhất", "ông nội Bách và em gái ruột Hòa",
     {"Bách": 300_000_000, "Hòa": 300_000_000}),
    ("không còn người thuộc hàng thừa kế thứ nhất và thứ hai", "dì ruột Hạnh và cậu ruột Hùng",
     {"Hạnh": 300_000_000, "Hùng": 300_000_000}),
])
def test_explicit_later_order(
    earlier_orders: str, remaining: str, expected: dict[str, int],
) -> None:
    anchor = _solve(
        f"Bà My có tài sản riêng 600 triệu đồng, {earlier_orders}, chỉ còn {remaining}. "
        "Bà My qua đời không để lại di chúc."
    )
    assert _amounts(anchor) == expected
    assert "Điều 651 BLDS 2015" in anchor["citations"]


def test_child_refusal_and_ineligibility_apply_to_named_children() -> None:
    anchor = _solve(
        "Bà My chết không để lại di chúc. Bà có tài sản riêng 450 triệu đồng. "
        "Hàng thừa kế gồm 3 con là Lưu, Hạ, Nam. "
        "Lưu có văn bản từ chối nhận di sản hợp lệ. "
        "Hạ thuộc trường hợp không được quyền hưởng di sản theo Điều 621."
    )
    assert _amounts(anchor) == {"Lưu": 0, "Hạ": 0, "Nam": 450_000_000}
    assert {"Điều 620 BLDS 2015", "Điều 621 BLDS 2015"} <= set(anchor["citations"])


def test_named_biological_and_adoptive_parents_count_as_separate_heirs() -> None:
    anchor = _solve(
        "Ông Bảo có tài sản riêng 750 triệu đồng và qua đời không để lại di chúc. "
        "Hàng thừa kế thứ nhất gồm mẹ đẻ Ngân, cha đẻ Sơn, mẹ nuôi là bà Hằng, và con gái Đào."
    )
    assert _amounts(anchor) == {name: 187_500_000 for name in ("Ngân", "Sơn", "Hằng", "Đào")}


def test_will_beneficiary_declining_uses_article_650_without_article_643() -> None:
    anchor = _solve(
        "Ông Bảo có tài sản riêng 600 triệu đồng, lập di chúc hợp pháp để lại toàn bộ di sản cho bạn là ông Tùng. "
        "Khi ông Bảo mất, hàng thừa kế gồm vợ là bà Hoài và con gái Huệ. "
        "Ông Tùng có văn bản từ chối nhận di sản hợp lệ."
    )
    assert _amounts(anchor) == {"Hoài": 300_000_000, "Huệ": 300_000_000, "Tùng": 0}
    assert {"Điều 620 BLDS 2015", "Điều 650 BLDS 2015"} <= set(anchor["citations"])
    assert "Điều 643 BLDS 2015" not in anchor["citations"]


def test_fixed_amount_to_named_organization() -> None:
    anchor = _solve(
        "Bà My độc thân, không có con, cha mẹ đều đã mất. "
        "Bà có tài sản riêng 500 triệu đồng, lập di chúc hợp pháp tặng 500 triệu đồng cho Quỹ Học tập Sao Mai. "
        "Quỹ Học tập Sao Mai vẫn tồn tại vào thời điểm mở thừa kế."
    )
    assert _amounts(anchor) == {"Quỹ Học tập Sao Mai": 500_000_000}
    assert "Điều 646 BLDS 2015" in anchor["citations"]


def test_named_testamentary_beneficiary_predeceased() -> None:
    anchor = _solve(
        "Ông Bảo có tài sản riêng 360 triệu đồng, lập di chúc hợp pháp để lại toàn bộ di sản cho bạn là ông Nam. "
        "Ông Nam chết trước ông Bảo. Khi ông Bảo mất, hàng thừa kế gồm vợ là bà Cúc và con là chị Đào."
    )
    assert _amounts(anchor) == {"Cúc": 180_000_000, "Đào": 180_000_000, "Nam": 0}
    assert "Điều 643 BLDS 2015" in anchor["citations"]


def test_deceased_child_branch_keeps_one_share() -> None:
    anchor = _solve(
        "Ông Bảo có tài sản riêng 900 triệu đồng và chết không để lại di chúc. "
        "Hàng thừa kế gồm vợ là bà Cúc, con gái Đào còn sống và con trai Bình đã chết trước ông Bảo "
        "(Bình để lại 2 con đẻ là cháu Mai và cháu Trúc)."
    )
    assert _amounts(anchor) == {"Cúc": 300_000_000, "Đào": 300_000_000, "Mai": 150_000_000, "Trúc": 150_000_000}
    assert "Điều 652 BLDS 2015" in anchor["citations"]


@pytest.mark.parametrize("query", [
    "Ông Bảo có tài sản riêng 900 triệu đồng, chết không để lại di chúc, còn ông nội Bách.",
    "Ông Bảo có tài sản riêng 900 triệu đồng, chết không để lại di chúc, còn cháu Mai (13 tuổi).",
    "Ông Bảo có tài sản riêng 900 triệu đồng, chết không để lại di chúc. "
    "Hàng thừa kế gồm con gái Đào và con trai Bình. Có người từ chối nhận di sản.",
    "Ông Bảo có tài sản riêng 900 triệu đồng, chết không để lại di chúc. "
    "Có một con là Bình và có em trai ruột Nam. Bình có văn bản từ chối nhận di sản hợp lệ.",
    "Ông Bảo có tài sản riêng 900 triệu đồng, chết không để lại di chúc. "
    "Có con gái Đào và con trai Bình chết trước ông Phong (Bình có hai con đẻ là Mai và Trúc).",
    "Bà My độc thân, không có con, cha mẹ đều đã mất. "
    "Bà có tài sản riêng 500 triệu đồng, lập di chúc hợp pháp tặng 500 triệu đồng cho Quỹ Học tập Sao Mai.",
])
def test_missing_earlier_order_or_ambiguous_entity_clarifies(query: str) -> None:
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply is not None and reply.source == "clarification" and reply.anchor is None

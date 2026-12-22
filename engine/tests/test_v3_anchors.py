"""Open inheritance regressions for binding the decedent before the Fraction solver."""

from fractions import Fraction

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    build_symbolic_anchor,
    extract_inheritance_state_from_query,
    run_inheritance_verification,
)
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


@pytest.mark.parametrize(
    ("question", "deceased", "estate", "expected"),
    [
        pytest.param(
            "Ông Nam và vợ là bà Xuân có tài sản chung 710 triệu đồng, "
            "nhưng có nợ chung vợ chồng là 980 triệu đồng. "
            "Ông Nam có tài sản riêng 480 triệu đồng. Ông Nam chết không để lại di chúc, "
            "để lại vợ Xuân và 1 con là anh Tuấn. Chia di sản của ông Nam.",
            "Nam",
            Fraction(710_000_000 - 980_000_000, 2) + 480_000_000,
            {"Xuân": Fraction(1, 2), "Tuấn": Fraction(1, 2)},
            id="spouse-apposition-and-joint-debt-overflow",
        ),
        pytest.param(
            "Bà Lan (đã ly hôn) có tài sản riêng 610,000,002 đồng, không di chúc, "
            "để lại cha là ông Vân và con là chị Linh.",
            "Lan",
            Fraction(610_000_002),
            {"Vân": Fraction(1, 2), "Linh": Fraction(1, 2)},
            id="parenthesized-status-with-intestate-roster",
        ),
    ],
)
def test_open_inheritance_anchors_conserve_the_verified_estate(question, deceased, estate, expected):
    state = extract_inheritance_state_from_query(question)
    assert state.deceased_name == deceased
    assert not state.has_valid_will
    assert state.compute_net_estate_fraction() == estate
    result = run_inheritance_verification(query=question)
    assert result["estate_conservation"]["is_conserved"]
    assert result["estate_conservation"]["delta_vnd"] == 0

    anchor = build_symbolic_anchor(ArchetypeMode.CIVIL_INHERIT, question)
    assert anchor is not None
    assert anchor["status"] == "VERIFIED"
    assert len(anchor["arithmetic_steps"]) == 5
    assert "reasoning_summary" not in anchor
    assert {"Điều 612 BLDS 2015", "Điều 650 BLDS 2015", "Điều 651 BLDS 2015"} <= set(anchor["citations"])
    observed = {
        row["heir_name"]: (Fraction(row["exact_fraction"]), row["amount_vnd"])
        for row in anchor["structured_table"]
    }
    assert observed == {name: (share, estate * share) for name, share in expected.items()}


@pytest.mark.parametrize(
    "question",
    [
        "Bà Lan (độc thân) có tài sản riêng 610 triệu đồng, không di chúc. "
        "Cha là ông Vân và con là chị Linh.",
        "Bà Lan (độc thân) có tài sản riêng 610 triệu đồng, không di chúc, "
        "để lại cha là ông Vân chăm sóc tài sản trong lúc Lan đi xa.",
        "Bà Lan (độc thân) có tài sản riêng 610 triệu đồng, chưa rõ có di chúc, "
        "để lại cha là ông Vân và con là chị Linh.",
        "Bà Lan (độc thân) có tài sản riêng 610 triệu đồng, không di chúc, "
        "để lại cha là ông Vân và con là chị Linh. Bà Mai chết.",
        "Ông Nam và vợ là bà Xuân có tài sản chung 710 triệu đồng. "
        "Ông Nam chết không để lại di chúc, để lại vợ Nhung và 1 con là anh Tuấn. "
        "Chia di sản của ông Nam.",
    ],
)
def test_open_inheritance_anchor_needs_unambiguous_owner_will_and_roster(question):
    assert build_symbolic_anchor(ArchetypeMode.CIVIL_INHERIT, question) is None


@pytest.mark.parametrize(
    ("question", "shares", "article"),
    [
        (
            "Ngân chết năm 2024 không di chúc. Tài sản riêng 470 triệu đồng, "
            "chi phí mai táng hợp lý 30 triệu, nợ 20 triệu. "
            "Hàng thứ nhất chỉ có chồng Tâm và con Khoa đều đủ điều kiện. Hãy chia.",
            {"Tâm": Fraction(210_000_000), "Khoa": Fraction(210_000_000)}, 658,
        ),
        (
            "Tú mất năm 2024. Tài sản chung vợ chồng 1,4 tỉ đồng đã xác định phần Tú bằng một nửa. "
            "Tú có thêm 100 triệu tài sản riêng, không di chúc hay nghĩa vụ. "
            "Chỉ có chồng Phong và cha Sơn đủ điều kiện ở hàng thứ nhất. Chia.",
            {"Phong": Fraction(400_000_000), "Sơn": Fraction(400_000_000)}, 651,
        ),
        (
            "Bà Linh chết năm 2024, để lại 300 triệu đồng di sản ròng. "
            "Di chúc hợp lệ để cả khối cho bạn An. Nếu chia theo luật chỉ có chồng Kha, "
            "con chưa thành niên Vy và con đã thành niên có khả năng lao động Lan. Hãy chia.",
            {"An": Fraction(500_000_000, 3), "Vy": Fraction(200_000_000, 3),
             "Kha": Fraction(200_000_000, 3), "Lan": Fraction(0)}, 644,
        ),
        (
            "Ông Toàn có 800 triệu đồng tài sản riêng, không có nghĩa vụ. "
            "Di chúc hợp lệ chỉ dành 200 triệu di tặng bạn Huy. "
            "Hai con Tuyết và Lộc đều đủ điều kiện, đã thành niên, có khả năng lao động "
            "và là toàn bộ hàng thứ nhất. Chia di sản.",
            {"Huy": Fraction(200_000_000), "Tuyết": Fraction(300_000_000),
             "Lộc": Fraction(300_000_000)}, 646,
        ),
        (
            "Bà Lan chết năm 2024, di sản ròng 640 triệu đồng, không di chúc. "
            "Hàng thứ nhất nếu mọi người còn sống gồm con Duyên và con Minh. "
            "Minh chết trước Lan, có con Bình và Nam còn sống. Chia di sản.",
            {"Duyên": Fraction(320_000_000), "Bình": Fraction(160_000_000),
             "Nam": Fraction(160_000_000)}, 652,
        ),
        (
            "Hai mẹ con Lâm và Châu chết cùng thời điểm năm 2024. "
            "Lâm để 520 triệu đồng di sản ròng, không di chúc. Chồng và cha mẹ Lâm chết trước. "
            "Hai con của Lâm là Châu và Hà. Châu có con duy nhất Lê, đủ điều kiện thế vị. "
            "Chỉ chia di sản Lâm.",
            {"Lê": Fraction(260_000_000), "Hà": Fraction(260_000_000)}, 619,
        ),
        (
            "Bà Tâm có 560 triệu đồng di sản ròng, không di chúc. "
            "Con duy nhất Hương từ chối bằng văn bản và gửi đúng đối tượng trước khi chia, "
            "không trốn tránh nghĩa vụ. Chồng, cha mẹ Tâm đều mất. "
            "Hàng thứ hai chỉ có bà ngoại Mi và anh ruột Vân đủ điều kiện. Chia.",
            {"Hương": Fraction(0), "Mi": Fraction(280_000_000), "Vân": Fraction(280_000_000)}, 620,
        ),
        (
            "Người chết chỉ có 100 triệu tài sản riêng. Chi phí mai táng hợp lý 30 triệu, "
            "nợ không bảo đảm 140 triệu, không có nghĩa vụ khác. "
            "Con duy nhất đủ điều kiện hưởng di sản. Tính phần chia cho người con.",
            {"Người con": Fraction(0)}, 615,
        ),
    ],
)
def test_supported_inheritance_phrasing_uses_exact_money_and_share(question, shares, article):
    reply = build_symbolic_anchor(ArchetypeMode.CIVIL_INHERIT, question)
    assert reply is not None and reply["status"] == "VERIFIED"
    total = sum(shares.values(), Fraction(0))
    assert f"Điều {article} BLDS 2015" in reply["citations"]
    assert sum(r["amount_vnd"] for r in reply["structured_table"]) == total
    observed = {
        row["heir_name"]: Fraction(row["exact_fraction"]) * total
        for row in reply["structured_table"]
    }
    assert observed == shares


@pytest.mark.parametrize("question", [
    "Lan chết. Tài sản riêng 460 triệu, nợ 60 triệu. Khoản nợ có thể là nghĩa vụ liên đới. "
    "Lan không để lại di chúc, hàng thứ nhất còn vợ Hạnh và con Dũng. Chia.",
    "Bà Yến có 480 triệu đồng di sản ròng, không di chúc. Con duy nhất Duy "
    "từ chối bằng văn bản nhưng không rõ đã gửi đúng đối tượng trước khi chia hay chưa. "
    "Chồng, cha mẹ Yến đều mất. Hàng thứ hai chỉ có ông ngoại Đạt. Chia.",
    "Người chết chỉ có 300 triệu tài sản riêng. Chi phí mai táng hợp lý 20 triệu, "
    "nợ không bảo đảm 90 triệu, không có nghĩa vụ khác. Con duy nhất đủ điều kiện "
    "hưởng di sản. Tính phần chia cho người con.",
    "Tú mất năm 2024. Tài sản chung vợ chồng 1,4 tỉ đồng đã xác định phần Tú bằng 3/4. "
    "Tú có thêm 100 triệu tài sản riêng, không di chúc hay nghĩa vụ. "
    "Chỉ có chồng Phong và cha Sơn đủ điều kiện ở hàng thứ nhất. Chia.",
])
def test_inheritance_shorthand_requires_a_complete_decisive_fact(question):
    assert build_symbolic_anchor(ArchetypeMode.CIVIL_INHERIT, question) is None

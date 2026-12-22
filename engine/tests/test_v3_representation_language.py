import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import IncompleteLegalFacts, run_inheritance_verification


PREFIX = ("Bà Xuân chết năm 2025, di sản ròng 720 triệu đồng, không di chúc. "
          "Hàng thứ nhất nếu mọi người còn sống gồm con Sương và con Lộc. ")
INLINE = ("Lộc chết trước Xuân, có hai con là Mạnh và Bích. Mạnh còn sống. "
          "Bích chết trước Xuân, có hai con là Minh và Tuệ còn sống.")
NAMED = ("Lộc có 2 con là Mạnh và Bích. Lộc chết trước Xuân. Mạnh còn sống. "
         "Bích qua đời trước Xuân. Bích có hai con là Minh và Tuệ đều còn sống.")
SUFFIX = " Không có tình tiết loại trừ. Chia di sản."


@pytest.mark.parametrize("details", [INLINE, NAMED])
def test_nested_paraphrases_take_the_same_shares(details):
    out = run_inheritance_verification(query=PREFIX + details + SUFFIX)
    data = out["v2_result"]
    assert {row["heir_name"]: row["amount_vnd"] for row in data["allocations"]} == {
        "Sương": 360_000_000, "Mạnh": 180_000_000, "Minh": 90_000_000, "Tuệ": 90_000_000,
    }
    assert {item["parent"] for item in data["representation_basis"]["represented"]} == {"Lộc", "Bích"}


@pytest.mark.parametrize(("before", "after"), [
    ("Bích chết trước Xuân", "Bích chết"),
    ("Bích chết trước Xuân", "Bích chết sau Xuân"),
    ("Bích chết trước Xuân", "Bích còn sống. Bích chết trước Xuân"),
    ("Mạnh còn sống. ", ""),
    ("hai con là Minh và Tuệ còn sống", "ba con là Minh và Tuệ còn sống"),
    ("hai con là Minh và Tuệ còn sống", "hai con là Sương và Tuệ còn sống"),
    ("hai con là Minh và Tuệ còn sống", "hai con là Minh và Tuệ"),
    ("Minh và Tuệ còn sống.", "Minh và Tuệ. Tuệ chết trước Xuân, có 1 con là Hà còn sống."),
])
def test_nested_parser_keeps_uncertainty_visible(before, after):
    with pytest.raises(IncompleteLegalFacts):
        run_inheritance_verification(query=PREFIX + INLINE.replace(before, after, 1) + SUFFIX)

"""AUTO tests for missing financial facts alongside will validity."""
import pytest

from engine.tests.test_cloud_v2_inheritance_e_estate import (
    api,
    ask,
    assert_shares,
    assert_will_clarification,
    corpus,
)


@pytest.mark.parametrize("reverse", [False, True])
def test_unresolved_joint_debt_is_kept_alongside_will_validity(api, reverse):
    parts = [
        "Ông Bách qua đời. Ông Bách không có nợ riêng và không có chi phí mai táng.",
        "Tài sản chung vợ chồng trị giá 1,2 tỷ đồng. Hai vợ chồng còn nợ chung chưa rõ số tiền.",
        "Ông Bách lập di chúc cho bà Lụa hưởng toàn bộ di sản.",
        "Hàng thừa kế thứ nhất chỉ còn vợ là bà Hảo.",
    ]
    if reverse:
        parts = [parts[0], parts[3], parts[2], parts[1]]
    body = ask(api, " ".join(parts) + " Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields and "số tiền nợ chung" in fields
    assert "nghĩa vụ tài sản" not in fields
    assert "chi phí mai táng" not in fields and "điều 644" not in fields
    assert "số tiền tài sản chung" not in fields


def test_already_stated_joint_and_private_amounts_reach_exact_division(api):
    body = ask(api, "Ông Bách qua đời. Ông Bách không có nợ riêng và không có chi phí mai táng. "
                    "Hàng thừa kế thứ nhất chỉ còn vợ là bà Hảo. "
                    "Ông Bách lập di chúc hợp pháp để lại toàn bộ di sản cho bà Lụa. "
                    "Tài sản chung vợ chồng trị giá 1,2 tỷ đồng. Nợ chung 120 triệu đồng. Hãy chia di sản.")
    assert_shares(body, {"Hảo": 360_000_000, "Lụa": 180_000_000})


def test_unpriced_joint_property_and_known_private_property_are_distinct(api):
    body = ask(api, "Bà Chi mất. Tài sản chung của vợ chồng chưa định giá. "
                    "Bà Chi có tài sản riêng trị giá 360 triệu đồng và không có nợ. Không có chi phí mai táng. "
                    "Hàng thừa kế thứ nhất chỉ còn chồng là ông Đôn. "
                    "Bà Chi lập di chúc cho bà Uyên hưởng toàn bộ di sản. Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields and "số tiền tài sản chung" in fields
    assert "tài sản riêng" not in fields
    assert "nghĩa vụ tài sản" not in fields and "chi phí mai táng" not in fields


def test_priced_joint_property_and_known_private_property_reach_exact_division(api):
    body = ask(api, "Bà Chi mất. Bà Chi có tài sản riêng trị giá 360 triệu đồng và không có nợ. "
                    "Không có chi phí mai táng. Hàng thừa kế thứ nhất chỉ còn chồng là ông Đôn. "
                    "Bà Chi lập di chúc hợp pháp để lại toàn bộ di sản cho bà Uyên. "
                    "Tài sản chung vợ chồng trị giá 780 triệu đồng. Hãy chia di sản.")
    assert_shares(body, {"Đôn": 500_000_000, "Uyên": 250_000_000})


@pytest.mark.parametrize(("negative", "estate_debt_missing"), [
    ("Bà Gấm không có nợ riêng.", True),
    ("Bà Gấm không có nợ và ông Ích không có chi phí mai táng.", True),
    ("Ông Ích không có nợ riêng.", False),
    ("Ông Ích có tài sản riêng 720 triệu đồng và không còn nợ.", False),
])
def test_a_debt_denial_binds_to_the_estate_owner(api, negative, estate_debt_missing):
    body = ask(api, "Ông Ích mất. Ông Ích có tài sản riêng 720 triệu đồng. Không có chi phí mai táng. "
                    "Hàng thừa kế thứ nhất chỉ còn vợ là bà Thắm. "
                    f"Ông Ích lập di chúc cho bà Gấm hưởng toàn bộ di sản. {negative} Hãy chia di sản.")
    fields = assert_will_clarification(body)
    assert "di chúc hợp pháp" in fields
    assert ("nghĩa vụ tài sản" in fields) is estate_debt_missing
    assert "số tiền nợ chung" not in fields and "chi phí mai táng" not in fields

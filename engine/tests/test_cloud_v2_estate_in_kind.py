"""Verify that a will's in-kind distribution keeps proceeds and principal distinct."""
import pytest

from VietLawAssist_Cloud_V2.backend.estate_in_kind import in_kind_reply
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    _expand_legal_text,
    _money_vnd,
)


CASE = (
    "Ông Định mất năm 2023, di chúc hợp pháp ghi rõ bạn Diệp nhận chiếc xe của riêng ông, "
    "bạn Quỳnh nhận 125 triệu đồng tiền riêng. "
    "Không có người hưởng bắt buộc, không còn tài sản, nghĩa vụ hay chi phí khác. "
    "Xe trị giá 175 triệu tại lúc mở thừa kế và còn 140 triệu do hao mòn tự nhiên tại lúc chia. "
    "Trong thời gian quản lý, xe tạo ra 12 triệu đồng lợi tức ròng chưa chia. "
    "Diệp và Quỳnh đồng ý nhận phần mình. "
    "Theo khoản 2 Điều 659 BLDS 2015, hãy tính mỗi người nhận gì và ai chịu giảm giá."
)


def solve(text):
    return in_kind_reply(_expand_legal_text(text), _money_vnd, IncompleteLegalFacts)


def assert_allocation(anchor, recipient, amount, cash_recipient, cash):
    assert {r["heir_name"]: r["amount_vnd"] for r in anchor["structured_table"]} == {
        recipient: amount, cash_recipient: cash,
    }
    assert anchor["estate_conservation"]["passed"]
    assert anchor["estate_conservation"]["allocation_total_vnd"] == amount + cash


def test_depreciation_stays_with_asset_recipient():
    answer, anchor = solve(CASE)
    assert_allocation(anchor, "Diệp", 152_000_000, "Quỳnh", 125_000_000)
    valuation = anchor["in_kind_valuation"]
    assert valuation == {
        "opening_principal_vnd": 300_000_000,
        "distribution_principal_vnd": 265_000_000,
        "opening_asset_vnd": 175_000_000,
        "distribution_asset_vnd": 140_000_000,
        "depreciation_vnd": 35_000_000,
        "proceeds_vnd": 12_000_000,
    }
    assert len(anchor["arithmetic_steps"]) == 5
    assert all(f"Điều {n}" in answer for n in (612, 644, 659))
    assert "Quỳnh không phải bù" in answer
    assert "**277,000,000 đồng**" in answer


def test_other_asset_and_swapped_recipients_conserve_a_different_total():
    altered = (CASE.replace("xe", "đàn ghi-ta").replace("Xe", "Đàn ghi-ta")
               .replace("Diệp", "Hạnh").replace("Quỳnh", "Long")
               .replace("bạn Hạnh nhận chiếc", "bạn Long nhận chiếc")
               .replace("bạn Long nhận 125 triệu", "bạn Hạnh nhận 55 triệu"))
    answer, anchor = solve(altered)
    assert_allocation(anchor, "Long", 152_000_000, "Hạnh", 55_000_000)
    assert "đàn ghi-ta" in answer


def test_no_depreciation_or_proceeds_changes_only_in_kind_award():
    altered = (CASE.replace("140 triệu do hao mòn tự nhiên", "175 triệu")
               .replace("xe tạo ra 12 triệu đồng lợi tức ròng chưa chia", "xe không phát sinh hoa lợi, lợi tức"))
    answer, anchor = solve(altered)
    assert_allocation(anchor, "Diệp", 175_000_000, "Quỳnh", 125_000_000)
    assert anchor["in_kind_valuation"]["depreciation_vnd"] == 0
    assert "không giảm sút" in answer


def test_appreciation_uses_value_at_distribution():
    altered = CASE.replace("còn 140 triệu do hao mòn tự nhiên", "trị giá 180,5 triệu")
    _, anchor = solve(altered)
    assert_allocation(anchor, "Diệp", 192_500_000, "Quỳnh", 125_000_000)
    assert anchor["in_kind_valuation"]["depreciation_vnd"] == 0


def test_first_day_code_is_effective():
    _, anchor = solve(CASE.replace("năm 2023", "ngày 01/01/2017"))
    assert_allocation(anchor, "Diệp", 152_000_000, "Quỳnh", 125_000_000)


@pytest.mark.parametrize(("old", "new", "expected"), [
    ("tại lúc chia", "sau khi chia một tháng", "thời điểm chia"),
    ("lợi tức ròng chưa chia", "doanh thu chưa trừ chi phí", "hoa lợi"),
    ("đồng ý nhận phần mình", "đồng ý nhận phần mình, riêng Diệp đã chết trước ông Định", "nhận"),
    ("Không có người hưởng bắt buộc", "Có người hưởng bắt buộc chưa xác định", "Điều 644"),
    ("đồng tiền riêng", "đồng tiền chung", "sở hữu"),
    ("của riêng ông", "của riêng bà", "sở hữu"),
    ("năm 2023", "năm 2016", "chuyển tiếp"),
    ("năm 2023", "ngày 31/12/2016", "chuyển tiếp"),
    ("năm 2023", "ngày 31/02/2024", "ngày mở thừa kế"),
    ("175 triệu", "từ 175 triệu đến 195 triệu", "định giá"),
    ("tại lúc mở thừa kế", "trước khi chết một năm", "mở thừa kế"),
    ("xe tạo ra", "nhà tạo ra", "hiện vật nào"),
    ("chiếc xe", "hai chiếc xe", "một hiện vật"),
    ("chưa chia.", "chưa chia. Xe còn có thêm 6 triệu tiền cho thuê.", "làm rõ"),
    ("do hao mòn tự nhiên", "do bị phá hủy bởi người khác", "bồi thường"),
])
def test_incomplete_or_out_of_scope_facts_do_not_allocate(old, new, expected):
    assert old in CASE
    with pytest.raises(IncompleteLegalFacts, match=expected):
        solve(CASE.replace(old, new))


def test_unrelated_estate_is_left_to_the_existing_solver():
    assert solve("Ông Định mất, tài sản riêng 50 triệu đồng và không có di chúc. Hãy chia thừa kế.") is None

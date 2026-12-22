"""Allocation depends on each beneficiary's eligibility when inheritance opens."""
import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import (
    IncompleteLegalFacts,
    _expand_legal_text,
    _money_vnd,
)
from VietLawAssist_Cloud_V2.backend import estate_organization


FACTS = (
    "Chị Diệp mất năm 2023, để lại 960 triệu đồng tài sản riêng, không có nghĩa vụ tài sản hay chi phí. "
    "Di chúc hợp pháp để lại 630 triệu đồng cho Công ty M, 330 triệu đồng cho người bạn Ngọc. "
    "M đã chấm dứt tồn tại hợp pháp trước ngày chị mất, không có đơn vị thay thế được chỉ định. "
    "Ngọc còn sống và nhận phần mình. Chỉ có hai con đẻ của Diệp ở hàng thừa kế thứ nhất, "
    "đều thành niên, có khả năng lao động và nhận di sản. Hãy chia từng phần di chúc."
)


def solve(text):
    return estate_organization.organization_reply(_expand_legal_text(text), _money_vnd, IncompleteLegalFacts)


def distribution(response):
    assert response is not None
    answer, anchor = response
    assert len(anchor["arithmetic_steps"]) == 5
    assert anchor["estate_conservation"]["passed"]
    return answer, {row["heir_name"]: row["amount_vnd"] for row in anchor["structured_table"]}


def test_lapsed_gift_while_other_bequest_stands():
    answer, amounts = distribution(solve(FACTS))
    assert amounts == {
        "Công ty M": 0,
        "Ngọc": 330_000_000,
        "Người con thứ nhất": 315_000_000,
        "Người con thứ hai": 315_000_000,
    }
    assert "khoản 2 Điều 643" in answer
    assert "điểm c khoản 2 Điều 650" in answer
    assert "Điều 644" in answer


def test_names_values_and_child_count_are_data():
    query = FACTS.replace("960", "1100").replace("630", "750").replace("330", "350")
    query = query.replace("Công ty M", "Quỹ Q").replace("M đã", "Q đã").replace("Ngọc", "Đoan")
    query = query.replace("hai con đẻ", "ba con đẻ")
    _, amounts = distribution(solve(query))
    assert amounts == {
        "Quỹ Q": 0,
        "Đoan": 350_000_000,
        "Người con thứ nhất": 250_000_000,
        "Người con thứ hai": 250_000_000,
        "Người con thứ ba": 250_000_000,
    }


@pytest.mark.parametrize(
    "when",
    [
        "M vẫn còn tồn tại tại thời điểm mở thừa kế",
        "M chấm dứt tồn tại sau ngày chị mất",
    ],
)
def test_opening_controls_organization_eligibility(when):
    query = FACTS.replace("M đã chấm dứt tồn tại hợp pháp trước ngày chị mất", when)
    _, amounts = distribution(solve(query))
    assert amounts == {
        "Công ty M": 630_000_000,
        "Ngọc": 330_000_000,
        "Người con thứ nhất": 0,
        "Người con thứ hai": 0,
    }


@pytest.mark.parametrize(
    ("old", "new", "missing"),
    [
        ("mất năm 2023", "mất năm 2016", "BLDS"),
        ("mất năm 2023", "lập di chúc năm 2023", "mở thừa kế"),
        ("trước ngày chị mất", "cùng ngày chị mất", "tồn tại"),
        ("không có đơn vị thay thế được chỉ định", "có đơn vị thay thế được chỉ định", "thay thế"),
        ("có khả năng lao động", "chưa rõ khả năng lao động", "lao động"),
        ("Ngọc còn sống và nhận phần mình", "Ngọc đã qua đời trước ngày chị mất", "còn sống"),
        ("330 triệu đồng cho người bạn Ngọc", "320 triệu đồng cho người bạn Ngọc", "tổng"),
    ],
)
def test_asks_for_the_decisive_unverified_fact(old, new, missing):
    with pytest.raises(IncompleteLegalFacts, match=missing):
        solve(FACTS.replace(old, new))


def test_insufficient_statutory_portion_uses_protected_share_of_whole_estate():
    query = FACTS.replace("630", "180").replace("330", "780").replace(
        "đều thành niên, có khả năng lao động", "đều chưa thành niên"
    )
    answer, amounts = distribution(solve(query))
    assert amounts == {
        "Công ty M": 0,
        "Ngọc": 320_000_000,
        "Người con thứ nhất": 320_000_000,
        "Người con thứ hai": 320_000_000,
    }
    assert "2/3" in answer


def test_unrelated_will_returns_to_existing_solver():
    assert solve("Ông Trung mất năm 2023. Di chúc cho vợ một nửa di sản.") is None

@pytest.mark.parametrize(
    "extra",
    ["Sau đó xác định còn 100 triệu đồng thuế.",
     "Một người con đẻ từ chối nhận di sản.",
     "Di chúc còn một phụ lục chỉ định một người thụ hưởng khác."],
)
def test_additional_material_facts_are_not_discarded(extra):
    with pytest.raises(IncompleteLegalFacts, match="dữ kiện phát sinh"):
        solve(FACTS.replace("Hãy chia", extra + " Hãy chia"))


def test_only_no_debt_does_not_establish_no_expenses():
    with pytest.raises(IncompleteLegalFacts, match="nghĩa vụ"):
        solve(FACTS.replace("nghĩa vụ tài sản hay chi phí", "nợ"))


def test_alive_status_does_not_override_an_explicit_objection():
    query = FACTS.replace(
        "M đã chấm dứt tồn tại hợp pháp trước ngày chị mất, không có đơn vị thay thế được chỉ định",
        "M vẫn còn tồn tại tại thời điểm mở thừa kế, nhưng M từ chối nhận di sản",
    )
    with pytest.raises(IncompleteLegalFacts, match="tổ chức"):
        solve(query)

def test_explicit_old_civil_code_in_question_needs_the_legal_basis():
    with pytest.raises(IncompleteLegalFacts, match="BLDS"):
        solve(FACTS + " Áp dụng BLDS 2005.")


def test_separate_claim_about_other_living_heir_blocks_closed_roster():
    query = FACTS.replace("Hãy chia", "Mẹ của người để lại di sản còn sống. Hãy chia")
    with pytest.raises(IncompleteLegalFacts, match="dữ kiện phát sinh"):
        solve(query)

def test_single_organization_does_not_require_a_second_beneficiary():
    assert solve("Di chúc hợp pháp để lại 210 triệu đồng cho Quỹ R.") is None

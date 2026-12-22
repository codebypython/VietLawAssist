"""Clarify an explicitly missing co-ownership share before trying to divide an estate."""

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from engine.tests.test_cloud_v2_inheritance_e_estate import api, ask, assert_shares, corpus


NO_SHARE = (
    "Đề ghi người chết có “nhà chung” trị giá 900 triệu và hai con. "
    "Chưa có tỷ lệ sở hữu, nghĩa vụ, di chúc, thông tin cha mẹ hoặc vợ chồng. "
    "Hãy tính chính xác phần từng con."
)


def test_auto_requests_only_decisive_facts_about_shared_estate(api):
    body = ask(api, NO_SHARE)
    assert body["telemetry"]["outcome"] == "clarification"
    assert body["symbolic_anchor"] is None
    assert not body["telemetry"]["raw_llm_used"]
    answer = body["answer"].casefold()
    for detail in (
        "phần quyền sở hữu", "nghĩa vụ tài sản", "di chúc", "phạm vi", "hiệu lực",
        "cha mẹ", "vợ hoặc chồng",
    ):
        assert detail in answer
    assert "số tiền và loại tài sản" not in answer


def test_unknown_share_blocks_allocation_even_with_a_separate_estate():
    query = (
        "Ông Phúc mất không để lại di chúc. Tài sản riêng 120 triệu đồng. Ông Phúc "
        "đồng sở hữu một căn hộ trị giá 720 triệu đồng với ông Minh. "
        "Chưa rõ phần sở hữu của ông Phúc trong căn hộ. Không có nợ và không có chi phí mai táng. "
        "Hàng thừa kế thứ nhất chỉ còn con trai Dũng. Hãy tính di sản của ông Phúc."
    )
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply.source == "clarification"
    assert reply.anchor is None
    assert len(reply.missing_fields) == 1
    assert "phần quyền sở hữu" in reply.missing_fields[0]


@pytest.mark.parametrize("unknown", ["Chưa rõ tỉ lệ sở hữu.", "Chưa xác định phần quyền sở hữu."])
def test_concrete_joint_amount_does_not_resolve_explicitly_unknown_share(unknown):
    query = (
        "Ông Phúc và bà Mai có tài sản chung hợp nhất trị giá 900 triệu đồng. "
        "Ông Phúc mất không để lại di chúc. Ông Phúc có vợ là bà Mai. "
        "Hàng thừa kế thứ nhất chỉ còn bà Mai. Không có nợ và không có chi phí mai táng. "
        f"{unknown} Hãy chia di sản của ông Phúc."
    )
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply.source == "clarification"
    assert "phần quyền sở hữu" in reply.answer


def test_stated_matrimonial_half_and_complete_deductions_still_solve(api):
    body = ask(
        api,
        "Ông Phúc và bà Mai có tài sản chung hợp nhất trị giá 900 triệu đồng. "
        "Ông Phúc mất không để lại di chúc. Ông Phúc có vợ là bà Mai. "
        "Hàng thừa kế thứ nhất chỉ còn vợ là bà Mai. Nợ riêng 30 triệu đồng. "
        "Chi phí mai táng 20 triệu đồng. Hãy chia di sản của ông Phúc.",
    )
    assert_shares(body, {"Mai": 400_000_000})



def test_explicit_net_estate_removes_need_to_reconstruct_gross_asset_share():
    query = (
        "Ông Phúc mất không để lại di chúc. Di sản ròng của ông Phúc là 180 triệu đồng. "
        "Ông Phúc có nhà chung, chưa rõ tỷ lệ sở hữu. "
        "Hàng thừa kế thứ nhất chỉ còn một con trai là Dũng. Hãy chia di sản của ông Phúc."
    )
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply.source == "symbolic", reply.answer
    assert {
        row["heir_name"]: row["amount_vnd"] for row in reply.anchor["structured_table"]
    } == {"Dũng": 180_000_000}


def test_affirmative_clause_after_contrast_does_not_add_unnecessary_questions():
    query = (
        "Ông Phúc mất. Ông Phúc đồng sở hữu căn hộ trị giá 720 triệu đồng. "
        "Chưa rõ tỷ lệ sở hữu, nhưng ông Phúc có di chúc hợp pháp. "
        "Hãy chia di sản của ông Phúc."
    )
    reply = resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, query)
    assert reply.source == "clarification"
    assert len(reply.missing_fields) == 1
    assert "phần quyền sở hữu" in reply.missing_fields[0]

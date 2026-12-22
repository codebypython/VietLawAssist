"""Resolve separate property and family roles against the current estate owner."""
import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply, run_inheritance_verification
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


CASE = (
    "Ông Kiệt qua đời năm 2024, không lập di chúc. Cha mẹ ông đã qua đời trước ông. "
    "Ông có vợ là bà Nguyệt và ba người con ruột là Vi, Loan và Vinh. "
    "Tài sản chung vợ chồng là 1,2 tỷ đồng, mỗi bên một nửa, tài sản riêng của ông là 260 triệu đồng. "
    "Ông có khoản nợ riêng 60 triệu đồng. Chia di sản theo pháp luật."
)


def resolve(question):
    return resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, question)


@pytest.mark.parametrize("case", [
    CASE,
    CASE.replace("Cha mẹ ông đã qua đời trước ông", "Cha mẹ ông đều đã chết trước")
        .replace("Tài sản chung vợ chồng", "Không có người thừa kế nào khác. Tài sản chung vợ chồng"),
    CASE.replace("Ông Kiệt", "Bà Kiều").replace("Cha mẹ ông", "Cha mẹ bà").replace("trước ông", "trước bà")
        .replace("Ông có vợ là bà Nguyệt", "Bà có chồng là ông Nguyệt")
        .replace("riêng của ông", "riêng của bà").replace("Ông có khoản nợ", "Bà có khoản nợ"),
    CASE.replace("Ông có khoản nợ riêng 60 triệu đồng.",
                 "Bà Nguyệt có tài sản riêng 500 triệu đồng. Ông có khoản nợ riêng 60 triệu đồng."),
    CASE.replace("Ông có khoản nợ riêng 60 triệu đồng.",
                 "Tài sản riêng của bà Nguyệt là 500 triệu đồng. Ông có khoản nợ riêng 60 triệu đồng."),
    CASE.replace("Ông có khoản nợ riêng 60 triệu đồng.",
                 "Ông có khoản nợ riêng 60 triệu đồng. Bà Nguyệt có nợ riêng 50 triệu đồng."),
])
def test_single_estate_includes_only_its_own_separate_property(case):
    reply = resolve(case)
    assert reply.source == "symbolic", reply.answer
    assert {row["heir_name"]: row["amount_vnd"] for row in reply.anchor["structured_table"]} == {
        "Nguyệt": 200_000_000, "Vi": 200_000_000, "Loan": 200_000_000, "Vinh": 200_000_000,
    }
    audit = run_inheritance_verification(query=case)["estate_conservation"]
    assert audit["is_conserved"] and audit["delta_vnd"] == 0


def test_amount_belonging_to_the_spouse_is_excluded():
    case = CASE.replace("tài sản riêng của ông", "tài sản riêng của bà Nguyệt")
    reply = resolve(case)
    assert reply.source == "symbolic", reply.answer
    assert {row["amount_vnd"] for row in reply.anchor["structured_table"]} == {135_000_000}


@pytest.mark.parametrize("case", [
    CASE.replace("riêng của ông", "riêng của họ"),
    CASE.replace("Cha mẹ ông đã qua đời trước ông", "Cha mẹ ông đều đã chết trước bà"),
    CASE.replace("Cha mẹ ông đã qua đời trước ông", "Cha mẹ ông đều đã chết trước. Cha đẻ là Huy"),
    CASE.replace("riêng của ông", "riêng của ông và bà Nguyệt"),
    CASE.replace("Tài sản chung", "Ông Quân là người láng giềng. Tài sản chung"),
    CASE.replace("Ông có vợ", "Ông Quân đứng tên hộ. Ông có vợ"),
    CASE.replace("Ông có khoản nợ", "Ông Quân đứng tên hộ. Ông có khoản nợ"),
    CASE.replace("260 triệu đồng.", "260 triệu đồng hoặc 360 triệu đồng."),
    CASE.replace("Ông có khoản nợ riêng 60 triệu đồng.", "Nợ riêng của họ là 60 triệu đồng."),
])
def test_ambiguous_ownership_does_not_become_an_estate_amount(case):
    reply = resolve(case)
    assert reply.source == "clarification", reply.answer
    assert reply.anchor is None


@pytest.mark.parametrize("joint_debt,owned,share,total", [
    ("", "600,000,000", "200,000,000", "800,000,000"),
    ("nợ chung vợ chồng là 160 triệu đồng, ", "520,000,000", "180,000,000", "700,000,000"),
])
def test_spouses_property_is_outside_the_balanced_estate(joint_debt, owned, share, total):
    q = CASE.replace("tài sản riêng của ông", joint_debt + "tài sản riêng của ông")
    reply = resolve(q)
    assert reply.source == "symbolic"
    assert f"{owned} đồng thuộc phần của Nguyệt" in reply.answer
    assert f"Nguyệt nhận thêm {share} đồng" in reply.answer
    assert f"cộng hai phần là {total} đồng" in reply.answer
    assert "| Người hưởng |" in reply.answer
    assert sum(a["amount_vnd"] for a in reply.anchor["structured_table"]) == 4 * int(share.replace(",", ""))


def test_no_spouse_total_on_single_owner_estate():
    q = CASE.replace("Ông có vợ là bà Nguyệt và ba", "Ông chỉ có ba")
    q = q.replace("Tài sản chung vợ chồng là 1,2 tỷ đồng, mỗi bên một nửa, tài sản", "Tài sản")
    reply = resolve(q)
    assert "cộng hai phần" not in reply.answer

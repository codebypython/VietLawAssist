"""Verify the scope and meaning of the Article 657 permission."""
import pytest

from VietLawAssist_Cloud_V2.backend.qppl_roles import concurrent_role_sections


CLAUSE = (
    "Người phân chia di sản có thể đồng thời là người quản lý di sản được chỉ định "
    "trong di chúc hoặc được những người thừa kế thoả thuận cử ra."
)


@pytest.mark.parametrize("text", [
    CLAUSE,
    CLAUSE.replace("thoả thuận", "thỏa thuận"),
    CLAUSE.replace("đồng thời là", "đồng thời\nlà"),
])
def test_same_person_may_hold_two_distinct_roles(text):
    condition, disposition, sanction = concurrent_role_sections(text)
    assert "người phân chia di sản" in condition.lower()
    assert "di chúc" in condition and "người thừa kế" in condition
    assert "thỏa thuận" in condition and "hoặc" in condition
    assert "người quản lý di sản" in disposition and "có thể" in disposition
    assert "hai vai trò riêng" in disposition
    assert "không quy định chế tài" in sanction


@pytest.mark.parametrize("text", [
    CLAUSE.replace("có thể", "phải"),
    CLAUSE.replace("đồng thời là", "mặc nhiên là"),
    CLAUSE.replace("được những người thừa kế thoả thuận cử ra", "do một người thừa kế tự quyết định"),
    CLAUSE.split(" hoặc ")[0] + ".",
    CLAUSE.replace("hoặc", "và"),
    CLAUSE + "\n2. Người phân chia di sản phải chia theo đúng di chúc.",
    CLAUSE + "\n3. Người phân chia được hưởng thù lao.",
    "Người quản lý di sản có thể được chỉ định trong di chúc hoặc do người thừa kế thỏa thuận.",
    "Khoản 1. " + CLAUSE,
])
def test_requires_the_verified_whole_provision(text):
    assert concurrent_role_sections(text) is None

"""Settlement before distribution and reservations under Articles 613, 658 and 660."""
from collections import Counter
from dataclasses import dataclass

from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, HeirRelation, InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.ast_sandbox import check_sum
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


@dataclass(frozen=True)
class Payment:
    priority: int
    label: str
    due_vnd: int
    paid_vnd: int
    unpaid_vnd: int


PRIORITIES = {
    1: "Chi phí mai táng hợp lý",
    2: "Cấp dưỡng còn thiếu",
    3: "Bảo quản di sản",
    4: "Trợ cấp cho người sống nương nhờ",
    5: "Tiền công lao động",
    6: "Bồi thường thiệt hại",
    7: "Thuế và khoản phải nộp ngân sách",
    8: "Nợ khác đối với cá nhân, pháp nhân",
    9: "Tiền phạt",
    10: "Chi phí khác",
}


def check_total(total: int, amounts: list[int]) -> None:
    """Use only solver-produced integers, never an expression from a prompt."""
    if any(type(n) is not int or n < 0 for n in (total, *amounts)):
        raise ValueError("Số tiền phải là số nguyên đồng không âm.")
    if not check_sum(total, amounts):
        raise ValueError("Chưa đối soát được tổng tiền.")


def settle(gross: int, claims: list[tuple[int, int]]) -> tuple[list[Payment], int]:
    """Pay categories in order. Do not invent priorities within one category."""
    grouped = Counter()
    for rank, amount in claims:
        if rank not in PRIORITIES or type(amount) is not int or amount < 0:
            raise ValueError("Phải xác định loại và số tiền của từng nghĩa vụ.")
        grouped[rank] += amount
    remaining = gross
    payments = []
    for rank, due in sorted(grouped.items()):
        paid = min(remaining, due)
        payments.append(Payment(rank, PRIORITIES[rank], due, paid, due - paid))
        remaining -= paid
    state = InheritanceCaseState(
        deceased_name="Người để lại di sản", tai_san_rieng_vnd=gross,
        chi_phi_mai_tang_vnd=grouped[1], no_rieng_vnd=sum(grouped.values()) - grouped[1],
    )
    if remaining != state.compute_net_estate_fraction():
        raise ValueError("Hai phép tính di sản ròng khác nhau.")
    check_total(gross, [p.paid_vnd for p in payments] + [remaining])
    check_total(sum(grouped.values()), [p.paid_vnd for p in payments] + [p.unpaid_vnd for p in payments])
    return payments, remaining


def first_order_shares(net: int, people: list[tuple[str, HeirRelation]]) -> list[dict]:
    if not people or len({name.casefold() for name, _ in people}) != len(people):
        raise ValueError("Cần phân biệt từng người ở hàng thứ nhất.")
    heirs = [HeirNode(id=f"heir_{i}", name=name, relation=rel) for i, (name, rel) in enumerate(people)]
    state = InheritanceCaseState(
        deceased_name="Người để lại di sản", stated_net_estate_vnd=net, heirs=heirs
    )
    result = solve_inheritance(state)
    rows = [a.model_dump(mode="json") for a in result.allocations]
    if len(rows) != len(heirs) or any(
        abs(r["amount_vnd"] * len(heirs) - net) >= len(heirs) for r in rows
    ):
        raise ValueError("Chưa thể kiểm chứng các suất bằng nhau.")
    check_total(net, [r["amount_vnd"] for r in rows])
    return rows

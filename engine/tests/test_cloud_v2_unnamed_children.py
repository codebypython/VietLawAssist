"""Closed intestate child counts give individual shares without invented names."""

import pytest

from VietLawAssist_Cloud_V2.backend.symbolic_bridge import resolve_symbolic_reply
from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode


def solve(roster, facts=""):
    question = (
        "Bà Minh qua đời không để lại di chúc, có tài sản riêng 840 triệu đồng và nợ riêng 60 triệu đồng. "
        f"{roster}. {facts} Chia thừa kế theo pháp luật."
    )
    return resolve_symbolic_reply(ArchetypeMode.CIVIL_INHERIT, question)


@pytest.mark.parametrize(("roster", "count", "amount"), [
    ("Hàng thừa kế thứ nhất chỉ có hai con trưởng thành, đều đủ điều kiện nhận di sản", 2, 390_000_000),
    ("Hàng thừa kế thứ nhất chỉ gồm ba người con đã thành niên, cả ba đều đủ điều kiện hưởng di sản", 3, 260_000_000),
    ("Hàng thừa kế thứ nhất chỉ có 4 con, tất cả đều đủ điều kiện nhận di sản", 4, 195_000_000),
    ("Hàng thừa kế thứ nhất chỉ có 13 con, đều đủ điều kiện nhận di sản", 13, 60_000_000),
])
def test_closed_anonymous_intestate_children_get_equal_shares(roster, count, amount):
    reply = solve(roster)
    assert reply.source == "symbolic", reply.answer
    rows = reply.anchor["structured_table"]
    assert len(rows) == count
    assert [row["heir_name"] for row in rows] == [f"Người con {n}" for n in range(1, count + 1)]
    assert [row["amount_vnd"] for row in rows] == [amount] * count


@pytest.mark.parametrize(("roster", "facts"), [
    ("Hàng thừa kế thứ nhất gồm hai con đã thành niên, đều đủ điều kiện nhận di sản", ""),
    ("Hàng thừa kế thứ nhất chỉ có ba con", ""),
    ("Hàng thừa kế thứ nhất chỉ có 0 con, đều đủ điều kiện nhận di sản", ""),
    ("Hàng thừa kế thứ nhất chỉ có 51 con, đều đủ điều kiện nhận di sản", ""),
    ("Hàng thừa kế thứ nhất chỉ có hai con, đều đủ điều kiện nhận di sản", "Một người con đã chết trước bà Minh."),
    ("Hàng thừa kế thứ nhất chỉ có hai con, đều đủ điều kiện nhận di sản", "Một người con là Thái."),
    ("Hàng thừa kế thứ nhất chỉ có hai con, đều đủ điều kiện nhận di sản", "Người chồng là Thái."),
    ("Hàng thừa kế thứ nhất chỉ có hai con, đều đủ điều kiện nhận di sản", "Có tranh chấp về tư cách người thừa kế."),
    ("Hàng thừa kế thứ nhất chỉ có hai con, đều đủ điều kiện nhận di sản", "Sau đó tìm được di chúc của bà Minh."),
])
def test_open_or_conflicting_rosters_require_clarification(roster, facts):
    reply = solve(roster, facts)
    assert reply.source == "clarification", reply.answer
    assert reply.anchor is None

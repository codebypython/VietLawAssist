"""Tests for Neuro-Symbolic V2 Inheritance Solver (Fraction + Hamilton + Art. 620/621/644/651/652)."""

from __future__ import annotations

from fractions import Fraction

from VietLawAssist_Cloud_V2.contracts.solver_models import (
    HeirNode,
    HeirRelation,
    HeirStatus,
    InheritanceCaseState,
    PatchOperation,
    PatchOpType,
)
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import (
    apply_patches,
    hamilton_allocate_vnd,
    solve_inheritance,
)


def test_joint_debt_overflow_with_spouse() -> None:
    # tai_san_chung = 200M, no_chung = 300M -> half of -100M = -50M deducts from tai_san_rieng (400M) -> 350M
    state = InheritanceCaseState(
        deceased_name="Ông A",
        spouse_name="Bà B",
        tai_san_chung_vnd=200_000_000,
        no_chung_vo_chong_vnd=300_000_000,
        tai_san_rieng_vnd=400_000_000,
        no_rieng_vnd=0,
        chi_phi_mai_tang_vnd=0,
        heirs=[
            HeirNode(id="b", name="Bà B", relation=HeirRelation.SPOUSE),
            HeirNode(id="c1", name="Con C1", relation=HeirRelation.CHILD, age=25),
        ],
    )
    assert state.compute_net_estate_fraction() == Fraction(350_000_000, 1)
    res = solve_inheritance(state)
    assert res.net_estate_vnd == 350_000_000
    assert res.conservation_verified is True
    assert [a.amount_vnd for a in res.allocations] == [175_000_000, 175_000_000]


def test_single_or_divorced_spouse_none_no_halving() -> None:
    # spouse_name=None -> tai_san_chung and no_chung are NOT halved
    state = InheritanceCaseState(
        deceased_name="Ông A",
        spouse_name=None,
        tai_san_chung_vnd=500_000_000,
        no_chung_vo_chong_vnd=100_000_000,
        tai_san_rieng_vnd=200_000_000,
        chi_phi_mai_tang_vnd=50_000_000,
        heirs=[
            HeirNode(id="c1", name="Con C1", relation=HeirRelation.CHILD, age=22),
            HeirNode(id="c2", name="Con C2", relation=HeirRelation.CHILD, age=20),
        ],
    )
    assert state.compute_net_estate_fraction() == Fraction(550_000_000, 1)
    res = solve_inheritance(state)
    assert res.net_estate_vnd == 550_000_000
    assert res.conservation_verified is True
    assert sum(a.amount_vnd for a in res.allocations) == 550_000_000


def test_net_estate_floored_at_zero() -> None:
    state = InheritanceCaseState(
        deceased_name="Ông A",
        spouse_name="Bà B",
        tai_san_chung_vnd=100_000_000,
        no_chung_vo_chong_vnd=500_000_000,
        tai_san_rieng_vnd=50_000_000,
        heirs=[HeirNode(id="b", name="Bà B", relation=HeirRelation.SPOUSE)],
    )
    res = solve_inheritance(state)
    assert res.net_estate_vnd == 0
    assert res.conservation_verified is True
    assert res.allocations[0].amount_vnd == 0


def test_hamilton_three_way_conservation() -> None:
    alloc = hamilton_allocate_vnd(
        {"h1": Fraction(1, 3), "h2": Fraction(1, 3), "h3": Fraction(1, 3)},
        1_000_000_000,
    )
    assert sum(alloc.values()) == 1_000_000_000
    assert alloc == {"h1": 333_333_334, "h2": 333_333_333, "h3": 333_333_333}


def test_representation_art_652_and_unworthy_exclusion() -> None:
    # Estate = 900M; 3 children: C1 (alive), C2 (predeceased with 2 children G1, G2), C3 (UNWORTHY_621 with child G3)
    # Only C1 and C2's branch count -> N = 2 -> C1=450M, G1=225M, G2=225M; G3 gets 0!
    state = InheritanceCaseState(
        deceased_name="Ông A",
        tai_san_rieng_vnd=900_000_000,
        heirs=[
            HeirNode(id="c1", name="Con C1", relation=HeirRelation.CHILD, age=30),
            HeirNode(
                id="c2",
                name="Con C2",
                relation=HeirRelation.CHILD,
                status=HeirStatus.PREDECEASED,
                children=[
                    HeirNode(id="g1", name="Cháu G1", relation=HeirRelation.GRANDCHILD_REPRESENTATION, age=10),
                    HeirNode(id="g2", name="Cháu G2", relation=HeirRelation.GRANDCHILD_REPRESENTATION, age=8),
                ],
            ),
            HeirNode(
                id="c3",
                name="Con C3",
                relation=HeirRelation.CHILD,
                status=HeirStatus.UNWORTHY_621,
                children=[
                    HeirNode(id="g3", name="Cháu G3", relation=HeirRelation.GRANDCHILD_REPRESENTATION, age=5),
                ],
            ),
        ],
    )
    res = solve_inheritance(state)
    by_id = {a.heir_id: a for a in res.allocations}
    assert res.conservation_verified is True
    assert by_id["c1"].amount_vnd == 450_000_000
    assert by_id["g1"].amount_vnd == 225_000_000
    assert by_id["g2"].amount_vnd == 225_000_000
    assert by_id["c3"].amount_vnd == 0
    assert "g3" not in by_id


def test_forced_heir_art_644_two_thirds_and_disclaimed_620() -> None:
    # Estate = 900M. Valid will gives 100% to adult child C1.
    # Spouse B (alive, disinherited by omission), minor child C2 (age 12, disinherited), adult child C3 (DISCLAIMED_620).
    # C3 is excluded by Art. 620 -> N = 3 (B, C1, C2). 1 intestate share = 300M, 2/3 = 200M each for B and C2.
    # C1 gets 900M - 400M = 500M.
    state = InheritanceCaseState(
        deceased_name="Ông A",
        spouse_name="Bà B",
        tai_san_rieng_vnd=900_000_000,
        has_valid_will=True,
        heirs=[
            HeirNode(id="b", name="Bà B", relation=HeirRelation.SPOUSE, status=HeirStatus.DISINHERITED),
            HeirNode(id="c1", name="Con C1", relation=HeirRelation.CHILD, age=28, will_share_fraction="1"),
            HeirNode(id="c2", name="Con C2", relation=HeirRelation.CHILD, age=12, is_minor=True, status=HeirStatus.DISINHERITED),
            HeirNode(id="c3", name="Con C3", relation=HeirRelation.CHILD, age=25, status=HeirStatus.DISCLAIMED_620),
        ],
    )
    res = solve_inheritance(state)
    by_id = {a.heir_id: a for a in res.allocations}
    assert res.conservation_verified is True
    assert by_id["b"].amount_vnd == 200_000_000
    assert by_id["b"].forced_heir_644_topup_vnd == 200_000_000
    assert by_id["c2"].amount_vnd == 200_000_000
    assert by_id["c2"].forced_heir_644_topup_vnd == 200_000_000
    assert by_id["c1"].amount_vnd == 500_000_000
    assert by_id["c3"].amount_vnd == 0


def test_apply_patches_what_if_immutability() -> None:
    base = InheritanceCaseState(
        deceased_name="Ông A",
        tai_san_rieng_vnd=600_000_000,
        heirs=[
            HeirNode(id="c1", name="Con C1", relation=HeirRelation.CHILD, age=25),
            HeirNode(id="c2", name="Con C2", relation=HeirRelation.CHILD, age=22),
        ],
    )
    patched = apply_patches(
        base,
        [
            PatchOperation(op=PatchOpType.SET_FIELD, field="tai_san_rieng_vnd", value=900_000_000),
            PatchOperation(op=PatchOpType.UPDATE_HEIR_STATUS, target_id="c2", value="DISCLAIMED_620"),
            PatchOperation(
                op=PatchOpType.ADD_HEIR,
                value={"id": "c3", "name": "Con C3", "relation": "CHILD", "age": 19},
            ),
            PatchOperation(op=PatchOpType.REMOVE_HEIR, target_id="c1"),
        ],
    )
    assert base.tai_san_rieng_vnd == 600_000_000
    assert len(base.heirs) == 2
    assert patched.tai_san_rieng_vnd == 900_000_000
    res = solve_inheritance(patched)
    by_id = {a.heir_id: a for a in res.allocations}
    assert by_id["c3"].amount_vnd == 900_000_000
    assert by_id["c2"].amount_vnd == 0

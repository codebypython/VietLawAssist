"""Neuro-Symbolic V2 Inheritance Solver (Pure Fraction + Hamilton Largest Remainder).

Implements Civil Code 2015:
  - Art. 612 / 615 / 658: Net estate (with Hybrid Master V2 joint-debt overflow & spouse_name=None fix)
  - Art. 620: Disclaimed inheritance (DISCLAIMED_620)
  - Art. 621: Unworthy heirs (UNWORTHY_621)
  - Art. 644: Compulsory 2/3 share (forced heirs)
  - Art. 651: Intestate 1st-order heirs
  - Art. 652: Representation inheritance (Thừa kế thế vị)
"""

from __future__ import annotations

import calendar
from copy import deepcopy
from fractions import Fraction
import math
from typing import Dict, List, Optional, Sequence, Tuple

from VietLawAssist_Cloud_V2.contracts.solver_models import (
    HeirNode,
    HeirRelation,
    HeirShareAllocation,
    HeirStatus,
    InheritanceCaseState,
    InheritanceSolverResult,
    PatchOperation,
    PatchOpType,
)

_FIRST_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.SPOUSE,
        HeirRelation.CHILD,
        HeirRelation.FATHER,
        HeirRelation.MOTHER,
    }
)
_SECOND_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.PATERNAL_GRANDFATHER,
        HeirRelation.PATERNAL_GRANDMOTHER,
        HeirRelation.MATERNAL_GRANDFATHER,
        HeirRelation.MATERNAL_GRANDMOTHER,
        HeirRelation.SIBLING,
        HeirRelation.GRANDCHILD_DIRECT,
    }
)
_THIRD_ORDER_RELATIONS = frozenset(
    {
        HeirRelation.GREAT_GRANDPARENT,
        HeirRelation.UNCLE_AUNT,
        HeirRelation.NEPHEW_NIECE,
    }
)


def _round_half_up_fraction(value: Fraction) -> int:
    """Round non-negative Fraction to nearest integer (half-up) without float."""
    if value <= 0:
        return 0
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def hamilton_allocate_vnd(shares: Dict[str, Fraction], total_vnd: int) -> Dict[str, int]:
    """Allocate integer VND using Largest Remainder (Hamilton) method in pure Fractions."""
    if total_vnd < 0:
        raise ValueError("total_vnd must be non-negative")
    if not shares or total_vnd == 0:
        return {k: 0 for k in shares}

    total_weight = sum(shares.values(), Fraction(0, 1))
    if total_weight <= 0:
        return {k: 0 for k in shares}

    floors: Dict[str, int] = {}
    remainders: List[Tuple[Fraction, str]] = []
    for heir_id, weight in shares.items():
        if weight <= 0:
            floors[heir_id] = 0
            remainders.append((Fraction(0, 1), heir_id))
            continue
        exact = (weight / total_weight) * total_vnd
        fl = math.floor(exact)
        floors[heir_id] = fl
        remainders.append((exact - fl, heir_id))

    leftover = total_vnd - sum(floors.values())
    remainders.sort(key=lambda item: (-item[0], item[1]))
    for i in range(leftover):
        _, heir_id = remainders[i]
        floors[heir_id] += 1

    if sum(floors.values()) != total_vnd:
        raise AssertionError("Hamilton conservation invariant violated")
    return floors


def _find_heir_recursive(nodes: List[HeirNode], target_id: str) -> Optional[HeirNode]:
    for node in nodes:
        if node.id == target_id:
            return node
        found = _find_heir_recursive(node.children, target_id)
        if found is not None:
            return found
    return None


def _collect_all_heir_ids(nodes: Sequence[HeirNode]) -> set[str]:
    ids: set[str] = set()
    for n in nodes:
        ids.add(n.id)
        ids.update(_collect_all_heir_ids(n.children))
    return ids


def _remove_heir_recursive(nodes: List[HeirNode], target_id: str) -> bool:
    for idx, node in enumerate(nodes):
        if node.id == target_id:
            del nodes[idx]
            return True
        if _remove_heir_recursive(node.children, target_id):
            return True
    return False


def apply_patches(state: InheritanceCaseState, patches: Sequence[PatchOperation]) -> InheritanceCaseState:
    """Apply deterministic What-If PatchOperations to a deep copy of InheritanceCaseState."""
    data = deepcopy(state.model_dump())
    mutated = InheritanceCaseState.model_validate(data)

    for patch in patches:
        if patch.op == PatchOpType.SET_FIELD:
            if not patch.field:
                raise ValueError("SET_FIELD requires 'field'")
            if patch.target_id:
                node = _find_heir_recursive(mutated.heirs, patch.target_id)
                if node is None:
                    raise ValueError(f"Heir '{patch.target_id}' not found")
                if patch.field not in HeirNode.model_fields:
                    raise ValueError(f"Unknown or forbidden HeirNode field '{patch.field}'")
                setattr(node, patch.field, patch.value)
            else:
                if patch.field not in InheritanceCaseState.model_fields:
                    raise ValueError(f"Unknown or forbidden InheritanceCaseState field '{patch.field}'")
                setattr(mutated, patch.field, patch.value)

        elif patch.op == PatchOpType.UPDATE_HEIR_STATUS:
            if not patch.target_id:
                raise ValueError("UPDATE_HEIR_STATUS requires 'target_id'")
            node = _find_heir_recursive(mutated.heirs, patch.target_id)
            if node is None:
                raise ValueError(f"Heir '{patch.target_id}' not found")
            node.status = HeirStatus(patch.value)

        elif patch.op == PatchOpType.ADD_HEIR:
            new_node = HeirNode.model_validate(patch.value)
            existing_ids = _collect_all_heir_ids(mutated.heirs)
            if new_node.id in existing_ids:
                raise ValueError(f"Duplicate heir id '{new_node.id}'")
            if patch.target_id:
                parent = _find_heir_recursive(mutated.heirs, patch.target_id)
                if parent is None:
                    raise ValueError(f"Parent heir '{patch.target_id}' not found")
                parent.children.append(new_node)
            else:
                mutated.heirs.append(new_node)

        elif patch.op == PatchOpType.REMOVE_HEIR:
            if not patch.target_id:
                raise ValueError("REMOVE_HEIR requires 'target_id'")
            if not _remove_heir_recursive(mutated.heirs, patch.target_id):
                raise ValueError(f"Heir '{patch.target_id}' not found")

    return InheritanceCaseState.model_validate(mutated.model_dump())


def _representation_weights(node: HeirNode, *, child_depth: int = 1) -> Dict[str, Fraction]:
    """Divide each eligible branch by per stirpes under Art. 652, through great-grandchildren."""
    subbranches: List[Dict[str, Fraction]] = []
    for child in node.children:
        if child.status == HeirStatus.ALIVE:
            subbranches.append({child.id: Fraction(1)})
        elif child.status == HeirStatus.PREDECEASED and child_depth == 1:
            if weights := _representation_weights(child, child_depth=2):
                subbranches.append(weights)
        # A living parent takes the share. Refusal and disqualification do
        # not make a descendant eligible to represent a parent under Art. 652.
    return {leaf: share / len(subbranches) for weights in subbranches for leaf, share in weights.items()}


def _is_art_644_forced_heir(node: HeirNode) -> bool:
    """Check eligibility under Art. 644 BLDS 2015 (forced 2/3 share)."""
    if node.status in (HeirStatus.UNWORTHY_621, HeirStatus.DISCLAIMED_620, HeirStatus.PREDECEASED):
        return False
    if node.relation in (HeirRelation.SPOUSE, HeirRelation.FATHER, HeirRelation.MOTHER):
        return True
    if node.relation == HeirRelation.CHILD:
        is_minor = node.is_minor or (node.age is not None and node.age < 18)
        return is_minor or node.is_incapable_of_work
    return False


def _flatten_all_nodes(nodes: Sequence[HeirNode]) -> List[HeirNode]:
    result: List[HeirNode] = []
    for n in nodes:
        result.append(n)
        result.extend(_flatten_all_nodes(n.children))
    return result


def _collect_intestate_order_branches(
    *,
    heirs: Sequence[HeirNode],
    relations: frozenset[HeirRelation],
    order_num: int,
    legal_basis_map: Dict[str, List[str]],
    allow_representation: bool,
) -> Tuple[List[Tuple[str, Dict[str, Fraction]]], bool, bool, bool]:
    """Collect statutory branches for a given inheritance order (1, 2, or 3)."""
    branches: List[Tuple[str, Dict[str, Fraction]]] = []
    rep_used = False
    has_620 = False
    has_621 = False

    order_clause = {1: "a", 2: "b", 3: "c"}[order_num]
    order_label = {1: "thứ nhất", 2: "thứ hai", 3: "thứ ba"}[order_num]

    for h in heirs:
        if h.relation not in relations:
            continue
        if h.status == HeirStatus.DISCLAIMED_620:
            has_620 = True
            legal_basis_map[h.id].append("Điều 620 BLDS 2015 (Từ chối nhận di sản)")
            continue
        if h.status == HeirStatus.UNWORTHY_621:
            has_621 = True
            legal_basis_map[h.id].append("Điều 621 BLDS 2015 (Không được quyền hưởng di sản)")
            continue

        if h.status == HeirStatus.ALIVE:
            branches.append((h.id, {h.id: Fraction(1)}))
            legal_basis_map[h.id].append(
                f"Điều 651(1)({order_clause}) BLDS 2015 (Hàng thừa kế {order_label})"
            )
        elif h.status == HeirStatus.DISINHERITED:
            # Counts in N for Art. 644 intestate baseline, receives 0 from intestate remainder
            branches.append((h.id, {}))
            legal_basis_map[h.id].append("Bị truất quyền hưởng di sản theo di chúc")
        elif (
            allow_representation
            and h.status == HeirStatus.PREDECEASED
            and h.relation == HeirRelation.CHILD
        ):
            weights = _representation_weights(h)
            if weights:
                rep_used = True
                branches.append((h.id, weights))
                legal_basis_map[h.id].append("Chết trước/cùng thời điểm (phát sinh thừa kế thế vị)")
                for leaf in weights:
                    legal_basis_map[leaf].append(
                        f"Điều 652 BLDS 2015 (Thừa kế thế vị phần của {h.name})"
                    )
            else:
                legal_basis_map[h.id].append("Chết trước/cùng thời điểm (không có người thế vị)")
        elif h.status == HeirStatus.PREDECEASED:
            legal_basis_map[h.id].append("Chết trước/cùng thời điểm người để lại di sản")

    return branches, rep_used, has_620, has_621


def estate_money_text(amount: Fraction) -> str:
    return f"{amount.numerator:,}" if amount.denominator == 1 else str(amount)


def settlement_explanation(state: InheritanceCaseState) -> str:
    if state.stated_net_estate_vnd is not None or not (state.chi_phi_mai_tang_vnd or state.no_rieng_vnd):
        return ""
    ownership = 2 if state.spouse_name is not None else 1
    gross = max(Fraction(), state.tai_san_rieng_vnd
                + Fraction(state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd, ownership))
    funeral = min(gross, state.chi_phi_mai_tang_vnd)
    debt = min(gross - funeral, state.no_rieng_vnd)
    text = (
        f"Theo thứ tự Điều 658 BLDS 2015, thanh toán trước {estate_money_text(funeral)} đ tiền mai táng "
        f"hợp lý, sau đó trả được {estate_money_text(debt)} đ cho nợ riêng."
    )
    if funeral < state.chi_phi_mai_tang_vnd:
        text += f" Còn {estate_money_text(state.chi_phi_mai_tang_vnd - funeral)} đ chi phí mai táng chưa được thanh toán từ di sản."
    if debt < state.no_rieng_vnd:
        text += f" Còn {estate_money_text(state.no_rieng_vnd - debt)} đ nợ riêng chưa được thanh toán từ di sản."
    if funeral < state.chi_phi_mai_tang_vnd or debt < state.no_rieng_vnd:
        text += (
            " Theo Điều 615 BLDS 2015, người thừa kế thực hiện nghĩa vụ trong phạm vi di sản, trừ trường hợp có "
            "thỏa thuận khác. Người thừa kế không tự động dùng tài sản riêng để trả phần thiếu."
        )
    return text


def _explain_gross_estate(state: InheritanceCaseState, net_estate_vnd: int, steps: List[str]) -> None:
    if state.spouse_name is not None:
        joint_net = state.tai_san_chung_vnd - state.no_chung_vo_chong_vnd
        joint_half = Fraction(joint_net, 2)
        displayed_half = f"{joint_half.numerator:,}" if joint_half.denominator == 1 else str(joint_half)
        joint_note = f"1/2 * ({state.tai_san_chung_vnd:,} - {state.no_chung_vo_chong_vnd:,}) = {displayed_half} đ"
        if state.no_chung_vo_chong_vnd > state.tai_san_chung_vnd:
            joint_note += (
                " (giả định mỗi bên chịu một nửa phần nợ chung vượt tài sản chung, "
                "nên trừ phần của người mất vào tài sản riêng)"
            )
    else:
        joint_note = (
            f"({state.tai_san_chung_vnd:,} - {state.no_chung_vo_chong_vnd:,}) "
            "(không có thông tin về người phối ngẫu trong phép tính này)"
        )
    exact_net = state.compute_net_estate_fraction()
    settlement = settlement_explanation(state)
    rounding = (f" Phân bổ đến đồng theo tổng làm tròn {net_estate_vnd:,} đ."
                if exact_net.denominator != 1 else "")
    steps.append(
        f"Bước 1 (Xác định di sản ròng): Phần từ tài sản chung [{joint_note}] "
        f"và tài sản riêng {state.tai_san_rieng_vnd:,} đ. "
        f"{settlement + ' ' if settlement else ''}Di sản ròng E = {estate_money_text(exact_net)} đ.{rounding}"
    )


def _compulsory_floor(estate: Fraction, statutory_branches: int) -> Fraction:
    return Fraction(2, 3) * (estate / statutory_branches)


def compulsory_share_floors(state: InheritanceCaseState) -> dict[str, Fraction]:
    """Return Article 644 minima by heir ID for an effective will."""
    heirs = [node for node in state.heirs if _is_art_644_forced_heir(node)]
    if not heirs:
        return {}
    branches, _, _, _ = _collect_intestate_order_branches(
        heirs=state.heirs,
        relations=_FIRST_ORDER_RELATIONS,
        order_num=1,
        legal_basis_map={node.id: [] for node in _flatten_all_nodes(state.heirs)},
        allow_representation=True,
    )
    floor = _compulsory_floor(state.compute_net_estate_fraction(), len(branches))
    return {node.id: floor for node in heirs}


def solve_inheritance(state: InheritanceCaseState) -> InheritanceSolverResult:
    """Solve CIVIL_INHERIT deterministically using exact Fractions and Hamilton rounding."""
    net_fraction = state.compute_net_estate_fraction()
    net_estate_vnd = _round_half_up_fraction(net_fraction)
    E = net_fraction

    steps: List[str] = []
    citations: List[str] = ["Điều 612 BLDS 2015", "Điều 615 BLDS 2015", "Điều 658 BLDS 2015"]

    if state.stated_net_estate_vnd is not None:
        steps.append(f"Bước 1 (Xác định di sản ròng): Đề đã xác định di sản ròng E = {net_estate_vnd:,} đ.")
    else:
        _explain_gross_estate(state, net_estate_vnd, steps)

    all_nodes = _flatten_all_nodes(state.heirs)
    node_by_id: Dict[str, HeirNode] = {n.id: n for n in all_nodes}
    if len(node_by_id) != len(all_nodes) or "__STATE_622__" in node_by_id:
        raise ValueError("Mã từng người thừa kế phải duy nhất và không trùng mã nội bộ.")
    legal_basis_map: Dict[str, List[str]] = {n.id: [] for n in all_nodes}

    for n in all_nodes:
        if n.status == HeirStatus.DISCLAIMED_620:
            citations.append("Điều 620 BLDS 2015")
        elif n.status == HeirStatus.UNWORTHY_621:
            citations.append("Điều 621 BLDS 2015")

    # Step 2: Statutory inheritance order cascade (Order 1 -> Order 2 -> Order 3)
    order1_branches, rep_used, has_620_1, has_621_1 = _collect_intestate_order_branches(
        heirs=state.heirs,
        relations=_FIRST_ORDER_RELATIONS,
        order_num=1,
        legal_basis_map=legal_basis_map,
        allow_representation=True,
    )
    active_branches = order1_branches
    order_used: Optional[int] = 1 if order1_branches else None
    has_620 = has_620_1
    has_621 = has_621_1

    if not active_branches:
        order2_branches, _, has_620_2, has_621_2 = _collect_intestate_order_branches(
            heirs=state.heirs,
            relations=_SECOND_ORDER_RELATIONS,
            order_num=2,
            legal_basis_map=legal_basis_map,
            allow_representation=False,
        )
        has_620 = has_620 or has_620_2
        has_621 = has_621 or has_621_2
        if order2_branches:
            active_branches = order2_branches
            order_used = 2

    if not active_branches:
        order3_branches, _, has_620_3, has_621_3 = _collect_intestate_order_branches(
            heirs=state.heirs,
            relations=_THIRD_ORDER_RELATIONS,
            order_num=3,
            legal_basis_map=legal_basis_map,
            allow_representation=False,
        )
        has_620 = has_620 or has_620_3
        has_621 = has_621 or has_621_3
        if order3_branches:
            active_branches = order3_branches
            order_used = 3

    if has_620:
        citations.append("Điều 620 BLDS 2015")
    if has_621:
        citations.append("Điều 621 BLDS 2015")
    if active_branches:
        citations.append("Điều 651 BLDS 2015")
    if rep_used:
        citations.append("Điều 652 BLDS 2015")

    n_order1 = len(order1_branches)
    N = len(active_branches)
    if order_used == 1:
        order_desc = f"Hàng thừa kế thứ nhất gồm N = {N} suất"
    elif order_used in (2, 3):
        order_desc = (
            f"Hàng thừa kế thứ nhất không còn người hưởng nên chuyển sang "
            f"hàng thừa kế thứ {order_used} (Điều 651) gồm N = {N} suất"
        )
    else:
        order_desc = "Không còn người thừa kế theo pháp luật ở cả 3 hàng (N = 0)"

    statutory_share = f" Một suất theo luật bằng {E / N} đ trước khi làm tròn." if N else ""
    representation = (
        "Có thừa kế thế vị theo Điều 652 BLDS 2015." if rep_used else "Không áp dụng thừa kế thế vị."
    )
    steps.append(f"Bước 2 (Hàng thừa kế & Thế vị): {order_desc}. {representation}{statutory_share}")

    # Trivial zero-estate fast path
    if net_estate_vnd == 0:
        allocations = [
            HeirShareAllocation(
                heir_id=n.id,
                heir_name=n.name,
                relation=n.relation,
                exact_fraction="0",
                amount_vnd=0,
                forced_heir_644_topup_vnd=0,
                legal_basis=legal_basis_map[n.id] or ["Di sản ròng bằng 0"],
            )
            for n in state.heirs
        ]
        steps.append("Bước 3-5: Di sản ròng bằng 0 đ nên không phát sinh phân chia tài sản.")
        return InheritanceSolverResult(
            net_estate_vnd=0,
            intestate_order_used=order_used,
            art_644_applied=False,
            state_escheat_622_vnd=0,
            allocations=allocations,
            conservation_verified=True,
            steps=steps,
            citations=list(dict.fromkeys(citations)),
        )

    # Step 3: Will, Ineffective Bequest (Art. 643/646), & Intestate Remainder (Art. 650/660/622)
    will_shares: Dict[str, Fraction] = {n.id: Fraction(0, 1) for n in all_nodes}
    intestate_shares: Dict[str, Fraction] = {n.id: Fraction(0, 1) for n in all_nodes}
    redirected_will_found = False

    if state.has_valid_will:
        citations.append("Điều 626 BLDS 2015")
        citations.append("Điều 659 BLDS 2015")
        raw_will: Dict[str, Fraction] = {}
        for n in all_nodes:
            has_bequest = (n.will_share_fraction is not None) or (
                n.will_amount_vnd is not None and n.will_amount_vnd > 0
            )
            if not has_bequest:
                continue
            if n.status != HeirStatus.ALIVE:
                redirected_will_found = True
                basis = {
                    HeirStatus.PREDECEASED: ("Điều 643 BLDS 2015", "Người hưởng chết trước/cùng thời điểm"),
                    HeirStatus.DISCLAIMED_620: ("Điều 620 BLDS 2015", "Từ chối nhận di sản"),
                    HeirStatus.UNWORTHY_621: ("Điều 621 BLDS 2015", "Không được quyền hưởng di sản"),
                }.get(n.status)
                if basis is None:
                    raise ValueError("Cùng một người vừa được định đoạt phần hưởng vừa bị truất quyền trong di chúc.")
                citation, reason = basis
                citations.append(citation)
                legal_basis_map[n.id].append(f"{citation} ({reason})")
                continue

            amt = Fraction(0, 1)
            if n.will_share_fraction is not None:
                amt += Fraction(n.will_share_fraction) * E
            if n.will_amount_vnd is not None:
                amt += Fraction(n.will_amount_vnd, 1)
            if amt > 0:
                raw_will[n.id] = amt
                if n.is_di_tang_646:
                    citations.append("Điều 646 BLDS 2015")
                    legal_basis_map[n.id].append("Điều 646 BLDS 2015 (Người được di tặng)")
                else:
                    legal_basis_map[n.id].append("Điều 659 BLDS 2015 (Hưởng theo di chúc)")

        total_raw_will = sum(raw_will.values(), Fraction(0, 1))
        if total_raw_will > E:
            raise ValueError("Tổng phần định đoạt vượt di sản ròng. Cần làm rõ cách xử lý các phần vượt.")
        will_shares.update(raw_will)

        total_will_used = sum(will_shares.values(), Fraction(0, 1))
        remainder = max(Fraction(0, 1), E - total_will_used)
        if remainder > 0:
            citations.append("Điều 650 BLDS 2015")
        ineff_note = (
            " (bao gồm phần được chuyển sang thừa kế theo pháp luật theo Điều 650)"
            if redirected_will_found
            else ""
        )
        steps.append(
            f"Bước 3 (Phân chia theo di chúc): Tổng phần di chúc có hiệu lực = "
            f"{estate_money_text(total_will_used)} đ; Phần di sản chia theo pháp luật "
            f"= {estate_money_text(remainder)} đ{ineff_note}."
        )
    else:
        remainder = E
        if state.will_is_invalid:
            citations.append("Điểm b khoản 1 Điều 650 BLDS 2015")
            steps.append(
                "Bước 3 (Di chúc): Theo dữ kiện đề bài, di chúc không hợp pháp. "
                "Toàn bộ di sản được chia theo pháp luật theo điểm b khoản 1 Điều 650."
            )
        else:
            citations.append("Điều 650 BLDS 2015")
            steps.append("Bước 3 (Di chúc): Không có di chúc hợp pháp — toàn bộ di sản chia theo pháp luật (Điều 650).")

    state_escheat_frac = Fraction(0, 1)
    represented = []
    direct = []
    if remainder > 0:
        receiving_branches = [(bid, leaves) for bid, leaves in active_branches if leaves]
        if receiving_branches:
            citations.append("Điều 660 BLDS 2015")
            branch_share = remainder / len(receiving_branches)
            has_representation = any(branch not in weights for branch, weights in receiving_branches)
            for branch, weights in receiving_branches:
                root = node_by_id[branch]
                if has_representation and branch in weights:
                    direct.append({"name": root.name, "amount": estate_money_text(branch_share)})
                for heir_id, weight in weights.items():
                    portion = branch_share * weight
                    intestate_shares[heir_id] += portion
                    if branch != heir_id:
                        parent = next(
                            (child.name for child in root.children if any(node.id == heir_id for node in child.children)),
                            root.name,
                        )
                        represented.append({
                            "name": node_by_id[heir_id].name, "root": root.name, "parent": parent,
                            "amount": estate_money_text(portion), "branch_amount": estate_money_text(branch_share),
                        })
        else:
            state_escheat_frac = remainder
            citations.append("Điều 622 BLDS 2015")
            steps.append(
                f"Lưu ý Điều 622 BLDS 2015: Không còn người thừa kế thuộc 3 hàng nên phần còn lại "
                f"{estate_money_text(state_escheat_frac)} đ thuộc về Nhà nước."
            )

    # Combine pre-644 shares
    pre_644: Dict[str, Fraction] = {
        nid: will_shares[nid] + intestate_shares[nid] for nid in node_by_id
    }

    # A will can affect the distribution through a bequest or disinheritance.
    # Check Article 644 even when no additional money needs to be allocated.
    topup_frac: Dict[str, Fraction] = {nid: Fraction(0, 1) for nid in node_by_id}
    final_shares: Dict[str, Fraction] = dict(pre_644)
    art_644_applied = False
    has_effective_will = state.has_valid_will and (
        any(will_shares.values()) or any(h.status == HeirStatus.DISINHERITED for h in state.heirs)
    )
    forced_heirs = [h for h in state.heirs if _is_art_644_forced_heir(h)]

    if has_effective_will and forced_heirs:
        citations.append("Điều 644 BLDS 2015")
    if not has_effective_will:
        steps.append("Bước 4 (Xác nhận phương thức chia): Chia thuần theo pháp luật, không phát sinh kỷ phần bắt buộc.")
    elif not forced_heirs:
        steps.append(
            "Bước 4 (Kỷ phần bắt buộc): Theo dữ kiện đề bài, không có người thuộc diện hưởng bắt buộc "
            "theo Điều 644 BLDS 2015, nên không phải trích bù."
        )
    else:
        one_intestate_share = E / n_order1
        M = _compulsory_floor(E, n_order1)

        deficits: Dict[str, Fraction] = {}
        for fh in forced_heirs:
            if pre_644[fh.id] < M:
                deficits[fh.id] = M - pre_644[fh.id]

        total_deficit = sum(deficits.values(), Fraction(0, 1))
        if total_deficit > 0:
            art_644_applied = True
            # Primary funding: proportional deduction from testamentary beneficiaries' surplus above their floor
            donor_surplus: Dict[str, Fraction] = {}
            for nid, w_amt in will_shares.items():
                if w_amt <= 0 or nid in deficits:
                    continue
                node = node_by_id[nid]
                floor = M if _is_art_644_forced_heir(node) else Fraction(0, 1)
                surplus = max(Fraction(0, 1), final_shares[nid] - floor)
                if surplus > 0:
                    donor_surplus[nid] = surplus

            total_surplus = sum(donor_surplus.values(), Fraction(0, 1))
            if total_surplus > 0:
                take_total = min(total_deficit, total_surplus)
                for nid, surp in donor_surplus.items():
                    final_shares[nid] -= take_total * (surp / total_surplus)

            remaining_deficit = total_deficit - min(total_deficit, total_surplus)
            if remaining_deficit > 0:
                extra_surplus: Dict[str, Fraction] = {}
                for nid, amt in final_shares.items():
                    if nid in deficits or amt <= 0:
                        continue
                    node = node_by_id[nid]
                    floor = M if _is_art_644_forced_heir(node) else Fraction(0, 1)
                    surp = max(Fraction(0, 1), amt - floor)
                    if surp > 0:
                        extra_surplus[nid] = surp
                tot_extra = sum(extra_surplus.values(), Fraction(0, 1))
                if tot_extra > 0:
                    take_extra = min(remaining_deficit, tot_extra)
                    for nid, surp in extra_surplus.items():
                        final_shares[nid] -= take_extra * (surp / tot_extra)

            for fh_id, df in deficits.items():
                final_shares[fh_id] += df
                topup_frac[fh_id] = df
                legal_basis_map[fh_id].append("Điều 644 BLDS 2015 (Kỷ phần bắt buộc 2/3 suất)")

            steps.append(
                f"Bước 4 (Kỷ phần bắt buộc): Theo Điều 644 BLDS 2015, "
                f"một suất nếu chia toàn bộ theo luật là {estate_money_text(one_intestate_share)} đ, "
                f"ngưỡng 2/3 suất là {estate_money_text(M)} đ. Tổng bù trích cho {len(deficits)} người là "
                f"{estate_money_text(total_deficit)} đ."
            )
        else:
            steps.append(
                f"Bước 4 (Kỷ phần bắt buộc): Theo Điều 644 BLDS 2015, "
                f"ngưỡng 2/3 suất nếu chia toàn bộ theo luật là {estate_money_text(M)} đ. "
                "Mọi người thuộc diện hưởng bắt buộc đã được phân bổ ít nhất mức này, nên không phải trích bù."
            )

    # Step 5: Hamilton pure-Fraction rounding (including Art. 622 state escheat if any)
    positive_shares: Dict[str, Fraction] = {nid: frac for nid, frac in final_shares.items() if frac > 0}
    if state_escheat_frac > 0:
        positive_shares["__STATE_622__"] = state_escheat_frac

    vnd_alloc = hamilton_allocate_vnd(positive_shares, net_estate_vnd)
    state_escheat_vnd = vnd_alloc.get("__STATE_622__", 0)

    # Determine which nodes to emit in allocations:
    # All top-level heirs + any leaf descendants with positive share or Art. 652 representation
    emit_ids: List[str] = []
    seen_emit: set[str] = set()
    for h in state.heirs:
        if h.status == HeirStatus.PREDECEASED and h.relation == HeirRelation.CHILD:
            leaves = _representation_weights(h)
            if leaves:
                for heir_id in leaves:
                    if heir_id not in seen_emit:
                        emit_ids.append(heir_id)
                        seen_emit.add(heir_id)
                continue
        if h.id not in seen_emit:
            emit_ids.append(h.id)
            seen_emit.add(h.id)

    for nid in positive_shares:
        if nid != "__STATE_622__" and nid not in seen_emit:
            emit_ids.append(nid)
            seen_emit.add(nid)

    allocations: List[HeirShareAllocation] = []
    for nid in emit_ids:
        node = node_by_id[nid]
        share_frac = final_shares.get(nid, Fraction(0, 1))
        rel_frac = (share_frac / E) if E > 0 else Fraction(0, 1)
        exact_frac_str = "0" if rel_frac == 0 else (str(rel_frac.numerator) if rel_frac.denominator == 1 else f"{rel_frac.numerator}/{rel_frac.denominator}")
        amount = vnd_alloc.get(nid, 0)
        topup_vnd = _round_half_up_fraction(topup_frac.get(nid, Fraction(0, 1)))
        allocations.append(
            HeirShareAllocation(
                heir_id=node.id,
                heir_name=node.name,
                relation=node.relation,
                exact_fraction=exact_frac_str,
                amount_vnd=amount,
                forced_heir_644_topup_vnd=topup_vnd,
                legal_basis=list(dict.fromkeys(legal_basis_map[nid])),
            )
        )

    total_allocated = sum(a.amount_vnd for a in allocations) + state_escheat_vnd
    conservation_ok = total_allocated == net_estate_vnd
    summary = "Tổng phân bổ làm tròn" if E != net_estate_vnd else "Tổng phân bổ"
    steps.append(
        f"Bước 5 (Tổng kết & Làm tròn Hamilton): {summary} = {total_allocated:,} đ / {net_estate_vnd:,} đ "
        f"(Bảo toàn di sản: {'ĐẠT' if conservation_ok else 'LỖI'})."
    )

    return InheritanceSolverResult(
        net_estate_vnd=net_estate_vnd,
        intestate_order_used=order_used,
        art_644_applied=art_644_applied,
        state_escheat_622_vnd=state_escheat_vnd,
        allocations=allocations,
        conservation_verified=conservation_ok,
        steps=steps,
        citations=list(dict.fromkeys(citations)),
        representation_basis={'direct': direct, 'represented': represented} if represented else None,
    )

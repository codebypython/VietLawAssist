from fractions import Fraction

import pytest

from VietLawAssist_Cloud_V2.backend.composition import writer_anchor
from VietLawAssist_Cloud_V2.backend.model_review import review_draft
from VietLawAssist_Cloud_V2.backend.symbolic_bridge import _render_inheritance
from VietLawAssist_Cloud_V2.contracts.solver_models import HeirNode, HeirRelation, HeirStatus, InheritanceCaseState
from VietLawAssist_Cloud_V2.symbolic.inheritance_v2 import solve_inheritance


def heir(name, children=(), *, dead=False, relation=HeirRelation.CHILD, status=None):
    return HeirNode(id=name, name=name, relation=relation, children=list(children),
                    status=status or (HeirStatus.PREDECEASED if dead else HeirStatus.ALIVE))


def estate(*heirs, **kwargs):
    return InheritanceCaseState(deceased_name="Bà Xuân", stated_net_estate_vnd=720, heirs=list(heirs), **kwargs)


def render(state):
    result = solve_inheritance(state)
    return _render_inheritance({"v2_result": result.model_dump(mode="json"), "case_state": state.model_dump(mode="json")})


def amounts(state):
    return {allocation.heir_name: allocation.amount_vnd for allocation in solve_inheritance(state).allocations}


def test_grandchildren_share_one_root_branch_by_subbranch():
    result = amounts(estate(heir("Sương"), heir("Lộc", (
        heir("Mạnh"), heir("Bích", (heir("Minh"), heir("Tuệ")), dead=True),
    ), dead=True)))
    assert result == {"Sương": 360, "Mạnh": 180, "Minh": 90, "Tuệ": 90}


def test_article_652_stops_at_great_grandchildren():
    result = amounts(estate(heir("Sương"), heir("Lộc", (
        heir("Mạnh"), heir("Bích", (heir("Tuệ", (heir("Vy"),), dead=True),), dead=True),
    ), dead=True)))
    assert result == {"Sương": 360, "Mạnh": 360}


def test_disclaimer_and_wrongful_conduct_do_not_create_representative_subbranches():
    l = heir("Lam", (heir("Vy"),), status=HeirStatus.DISCLAIMED_620)
    v = heir("Vũ", (heir("Bảo"),), status=HeirStatus.UNWORTHY_621)
    result = amounts(estate(heir("Sương"), heir("Lộc", (l, v, heir("Tuệ")), dead=True)))
    assert result == {"Sương": 360, "Tuệ": 360}


def test_inheritance_by_will_does_not_receive_representation():
    state = estate(heir("Sương"), heir("Lộc", (heir("Vy"),), dead=True), has_valid_will=True)
    l = state.heirs[1]
    l.will_amount_vnd = 720
    solution, anchor = render(state)
    assert amounts(state) == {"Sương": 360, "Vy": 360}
    assert "Điều 652" in solution and "Theo di chúc" not in anchor["representation_steps"][-1]
    assert writer_anchor(anchor)["representation_steps"] == anchor["representation_steps"]


def test_review_rejects_correct_table_with_wrong_child_or_representative():
    solution, anchor = render(estate(heir("Sương"), heir("Lộc", (heir("Mạnh"), heir("Bích")), dead=True)))
    payload = dict(mode="CIVIL_INHERIT", question="Hãy chia di sản.", reference=solution, anchor=anchor)
    assert "Sương" in anchor["representation_steps"][0]
    assert "Bích" in " ".join(anchor["representation_steps"])
    assert review_draft(draft=solution, **payload) is None
    assert review_draft(draft=solution.replace("Bước 3.", "Bước 3.", 1)
                         + "\nSương là con của Lộc và được thừa kế thế vị.", **payload)
    assert review_draft(draft=solution + "\nMạnh không được thế vị Lộc.", **payload)
    assert review_draft(draft=solution + "\nLộc trực tiếp nhận 360 đồng.", **payload)
    assert review_draft(draft=solution + "\nMạnh nhận 360 đồng.", **payload)
    broken = solution.replace(anchor["representation_steps"][-1], "Hai cháu cùng được cả di sản.")
    assert review_draft(draft=broken, **payload)
    # A writer can still add instructional context or restate the verified allocation.
    assert review_draft(draft=solution + "\nĐiều 652 BLDS 2015 áp dụng tại thời điểm mở thừa kế.", **payload) is None


@pytest.mark.parametrize("dead", [False, True])
def test_live_child_cuts_off_descendants(dead):
    value = amounts(estate(heir("Mai"), heir("Lan", (heir("Quyên"),), dead=dead)))
    expected = {"Mai": 360, ("Quyên" if dead else "Lan"): 360}
    assert value == expected

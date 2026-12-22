from copy import deepcopy

import pytest

from research.v3.knowledge.inheritance_consistency import (
    verify_age_branches, verify_ownership_formula, verify_roles,
)


def ownership_proof(sentence):
    return {"decision": "clarify", "final": None, "steps": [{"stage": "net", "reason": sentence}]}


def test_ownership_formula_uses_exact_coefficients():
    proof = ownership_proof("Với tỷ lệ r, di sản ròng bằng 13/2 × r + 3 triệu.")
    assert verify_ownership_formula(proof, common_asset="13/2", private_assets=["4"], debts=["1"]) == []


@pytest.mark.parametrize("text", [
    "Với tỷ lệ r, di sản ròng bằng 3 × r + 13/2 triệu.",
    "Với tỷ lệ r, di sản ròng bằng 13/2 × r + 4 triệu.",
    "Với tỷ lệ r, di sản ròng bằng 13/2 × r + 3 × r triệu.",
    "Với tỷ lệ r, di sản ròng bằng 13/2 × r + 3 triệu. Di sản ròng bằng 700 triệu.",
    "Với tỷ lệ r, di sản ròng bằng 25/4 triệu.",
    "Với tỷ lệ r, di sản ròng bằng 13/2 × r + 3 triệu?",
])
def test_ownership_formula_fails_closed_for_changed_prose(text):
    assert verify_ownership_formula(ownership_proof(text), common_asset="13/2", private_assets=["4"], debts=["1"])


def test_ownership_formula_rejects_numeric_final():
    proof = ownership_proof("Với tỷ lệ r, di sản ròng bằng 13/2 × r + 3 triệu.")
    proof["final"] = {"heir": "25/4"}
    assert "UNSUPPORTED_ALLOCATION" in verify_ownership_formula(
        proof, common_asset="13/2", private_assets=["4"], debts=["1"],
    )


def test_role_comparison_uses_identified_recipients():
    case = {"lawful_branches": [["spouse"], ["g1", "g2"]], "excluded": ["refuser"],
            "protected_by_644": ["spouse"]}
    facts = {"branches": [["spouse"], ["g1", "g2"]], "refusals": ["refuser"],
             "disqualified": [], "protected": ["spouse"]}
    assert verify_roles(case, facts) == []
    wrong = deepcopy(case)
    wrong["lawful_branches"] = [["spouse"], ["g1", "refuser"]]
    assert verify_roles(wrong, facts) == ["RECIPIENT_ROLES"]
    wrong = deepcopy(facts)
    wrong["disqualified"] = ["refuser"]
    assert verify_roles(case, wrong) == ["EXCLUSION_STATUS"]


def test_age_boundary_is_inclusive_and_branch_results_are_bound_to_conditions():
    fact = {
        "opening": "2025-06-10", "birth_year": 2007, "birth_month": 6, "child": "child",
        "always_protected": ["parent"], "conditions": {"minor": "Minor", "adult": "Adult"},
        "adult_can_work": True,
    }
    rules = [
        {"condition": "Minor", "changes": {"protected_by_644": ["parent", "child"]}},
        {"condition": "Adult", "changes": {"protected_by_644": ["parent"]}},
    ]
    case = {"as_of": "2025-06-10", "scenarios": rules}
    proof = {"branches": [
        {"condition": "Minor", "result": {"mandatory_minimum": {"parent": "2", "child": "2"}}},
        {"condition": "Adult", "result": {"mandatory_minimum": {"parent": "2"}}},
    ]}
    outcome = verify_age_branches(case, proof, fact)
    assert outcome == {"errors": [], "birth_days": {"minor": [11, 30], "adult": [1, 10]}}
    changed = deepcopy(proof)
    changed["branches"][0]["result"], changed["branches"][1]["result"] = (
        changed["branches"][1]["result"], changed["branches"][0]["result"],
    )
    assert verify_age_branches(case, changed, fact)["errors"] == ["CONDITIONAL_RECIPIENTS"]
    assert "CONDITIONAL_DATES" in verify_age_branches({**case, "as_of": "2025-06-30"}, proof, fact)["errors"]


def test_predeceased_parent_is_distinct_from_refusal_and_disqualification():
    case = {"lawful_branches": [["grandchild"]], "excluded": ["parent"]}
    facts = {"branches": [["grandchild"]], "refusals": [], "disqualified": [],
             "predeceased": ["parent"], "protected": []}
    assert verify_roles(case, facts) == []
    facts["refusals"].append("parent")
    assert verify_roles(case, facts) == ["EXCLUSION_STATUS"]

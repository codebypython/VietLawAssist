"""Synthetic checks for explicit inheritance branch and clarification annotations."""

from copy import deepcopy

import pytest

from research.v3.knowledge import oracle
from research.v3.knowledge.branch_checks import verify_annotated


def fixture(kind="direct", members=None, *, protected=True):
    members = ["a"] if members is None else members
    case = {
        "as_of": "2026-12-14",
        "required_articles": ["fixture-ref"],
        "estate": {"assets": [{"asset": "120", "owned": "1"}], "debts": []},
        "lawful_branches": [{"kind": kind, "recipients": members}],
        "legacy_before_adjustment": {"outside": "90"},
        "protected_by_644": ["a"] if protected else [],
        "excluded": [],
    }
    allocation = {
        "decision": "allocate",
        "refs": ["fixture-ref"],
        "steps": [dict(stage=stage, points=2, reason="Giả lập") for stage in oracle.STAGES],
        "net": "120",
        "statutory_share": "120",
        "intestate": {"a": "30"},
        "legacy_before_adjustment": {"outside": "90"},
        "legacy_after_adjustment": {"outside": "40" if protected else "90"},
        "mandatory_minimum": {"a": "80"} if protected else {},
        "top_up": {"a": "50"} if protected else {},
        "final": {"a": "80" if protected else "30", "outside": "40" if protected else "90"},
    }
    return case, allocation


def clarification():
    case, proof = fixture()
    case["missing"] = ["capacity", "ownership_share"]
    case["scenarios"] = [{"condition": "fit_to_work", "changes": {}}]
    return case, {
        "decision": "clarify",
        "steps": proof["steps"],
        "refs": proof["refs"],
        "requires": "Cần làm rõ dữ kiện đã liệt kê.",
        "requires_keys": ["ownership_share", "capacity"],
        "final": None,
        "branches": [{"condition": "fit_to_work", "result": proof}],
    }


def test_one_direct_recipient_with_protection():
    case, proof = fixture()
    copy = deepcopy((case, proof))
    assert verify_annotated(case, proof) == []
    assert (case, proof) == copy


def test_single_representation_recipient_cannot_reuse_direct_protection():
    case, proof = fixture("representation")
    legacy = dict(case, lawful_branches=[["a"]])
    assert oracle.verify(legacy, proof) == []
    assert verify_annotated(case, proof) == ["INELIGIBLE_PROTECTED_RECIPIENT"]


@pytest.mark.parametrize("members", [["a"], ["a", "b"]])
def test_representation_members_keep_equal_branch_weight(members):
    case, proof = fixture("representation", members, protected=False)
    if len(members) == 2:
        proof.update(intestate={"a": "15", "b": "15"},
                     final={"a": "15", "b": "15", "outside": "90"})
    assert verify_annotated(case, proof) == []
    proof["final"]["a"] = "10"
    assert verify_annotated(case, proof) == ["CONSERVATION", "RECIPIENT_MISMATCH"]


@pytest.mark.parametrize("branches", [
    [["a"]], [{"recipients": ["a"]}], [{"kind": "unknown", "recipients": ["a"]}],
    [{"kind": "direct", "recipients": ["a", "b"]}], [],
    [{"kind": "representation", "recipients": []}],
    [{"kind": "representation", "recipients": ["a", "a"]}],
    [{"kind": "direct", "recipients": ["a"]}, {"kind": "representation", "recipients": ["a"]}],
    [{"kind": "representation", "recipients": "a"}],
    [{"kind": "representation", "recipients": [None]}],
    [{"kind": "direct", "recipients": ["a"], "hint": "ignored"}],
])
def test_branch_annotations_must_be_explicit_and_unambiguous(branches):
    case, proof = fixture()
    case["lawful_branches"] = branches
    assert "BRANCH_ANNOTATION" in verify_annotated(case, proof)


@pytest.mark.parametrize("protected", ["a", ["a", "a"], ["other"], [None]])
def test_protected_recipient_list_has_no_implicit_values(protected):
    case, proof = fixture()
    case["protected_by_644"] = protected
    assert "INELIGIBLE_PROTECTED_RECIPIENT" in verify_annotated(case, proof)


def test_exact_clarification_key_set_is_order_independent():
    case, proof = clarification()
    assert verify_annotated(case, proof) == []


@pytest.mark.parametrize("answered", [
    None, "capacity", ["capacity"], ["capacity", "tax_status"],
    ["capacity", "ownership_share", "tax_status"], ["capacity", "capacity"],
    ["capacity", " ownership_share"], ["capacity", 7],
])
def test_clarification_requires_exact_key_inventory(answered):
    case, proof = clarification()
    proof["requires_keys"] = answered
    assert "MISSING_FACT_KEYS" in verify_annotated(case, proof)


def test_missing_fact_inventory_validates_canonical_unique_keys():
    case, proof = clarification()
    case["missing"] = ["capacity", "capacity"]
    proof["requires_keys"] = ["capacity", "capacity"]
    assert "MISSING_FACT_KEYS" in verify_annotated(case, proof)


def test_no_scenarios_allows_missing_facts_without_estate_inputs():
    case, proof = clarification()
    partial = {k:case[k] for k in ("as_of", "required_articles", "missing")}
    proof.pop("branches")
    assert verify_annotated(partial, proof) == []
    proof["final"] = {"a": "120"}
    assert "UNSUPPORTED_ALLOCATION" in verify_annotated(partial, proof)


def test_clarification_validates_effective_scenario_branch_instead_of_root():
    case, proof = clarification()
    branches = [{"kind": "representation", "recipients": ["a"]}]
    case["scenarios"][0]["changes"]["lawful_branches"] = branches
    assert "CONDITIONAL_INELIGIBLE_PROTECTED_RECIPIENT" in verify_annotated(case, proof)
    case["scenarios"][0]["changes"]["protected_by_644"] = []
    proof["branches"][0]["result"] = fixture("representation", protected=False)[1]
    assert verify_annotated(case, proof) == []


def test_duplicate_scenario_condition_is_ambiguous_even_with_expected_proofs():
    case, proof = clarification()
    case["scenarios"] *= 2
    proof["branches"] *= 2
    assert "CONDITIONAL_COMPLETENESS" in verify_annotated(case, proof)


def test_allocation_cannot_report_unresolved_factual_keys():
    case, proof = fixture()
    proof["requires_keys"] = ["capacity"]
    assert "MISSING_FACT_KEYS" in verify_annotated(case, proof)

from copy import deepcopy
from fractions import Fraction
import os
from pathlib import Path

import pytest

from research.v3.knowledge import inheritance_sensitivity as sensitivity
from research.v3.knowledge.recovery import load_json


HOME = Path(os.environ["VLA_K05_HOME"])
WORKSPACE = Path(__file__).resolve().parents[3]


def draft(case_id):
    oracle = HOME / "drafts/oracle"
    case = next(row for row in load_json(oracle / "exercises.json") if row["id"] == case_id)
    proof = load_json(oracle / "candidate-key.json")[case_id]
    facts = load_json(HOME / "drafts/inheritance-014/bindings-v2.json")["cases"][case_id]
    return case, proof, facts


def test_offline_report_is_deterministic_and_keeps_missing_cases_unallocated():
    report = sensitivity.verify(HOME, WORKSPACE)
    assert report == sensitivity.verify(HOME, WORKSPACE)
    assert report["plan_sha256"] == "7b07ca923d338a820d5f0506272d14569e43bb472a30c982c67e2f60d6dd44ca"
    assert report["scope"] == "SYNTHETIC_DIAGNOSTIC_ONLY"
    assert report["human_signatures"] == 0
    assert report["training_eligible"] is report["release_eligible"] is False
    assert [row["id"] for row in report["cases"]] == [sensitivity.AGE, sensitivity.OWNERSHIP]
    for row, missing in zip(report["cases"], ("ngay_sinh", "phan_quyen"), strict=True):
        assert row["baseline"] == {"missing": [missing], "decision": "clarify", "final": None}
        variants = {record["id"] for record in row["variants"]}
        assert len(variants) == 3
        assert all(record["witness"] in variants for record in row["counterexamples"])


def test_inheritance_age_cutoff_is_inclusive_and_changes_only_child_and_payee():
    row = sensitivity.age_cases(*draft(sensitivity.AGE))
    before, birthday, after = row["variants"]
    assert [record["birth_date"] for record in row["variants"]] == [
        "2007-04-09", "2007-04-10", "2007-04-11",
    ]
    assert [record["age_state"] for record in row["variants"]] == ["adult", "adult", "minor"]
    assert before["result"] == birthday["result"]
    assert after["result"]["final"] == {"me": "152", "con": "152", "nguoi_ban": "152"}
    assert birthday["result"]["final"] == {"me": "152", "nguoi_ban": "304"}
    assert row["branch_delta_minor_minus_adult"] == {"con": "152", "me": "0", "nguoi_ban": "-152"}
    assert [item["witness"] for item in row["counterexamples"]] == [birthday["id"], after["id"]]


def test_ownership_midpoint_is_a_probe_and_one_point_changes_estate_exactly():
    row = sensitivity.ownership_cases(*draft(sensitivity.OWNERSHIP))
    assert row["reference"] == {"ratio": "1/2", "role": "comparison_only", "step": "1/100"}
    assert [record["ratio"] for record in row["variants"]] == ["49/100", "1/2", "51/100"]
    assert [record["net"] for record in row["variants"]] == ["5783/20", "587/2", "5957/20"]
    assert [record["delta_from_reference"] for record in row["variants"]] == ["-87/20", "0", "87/20"]
    for record in row["variants"]:
        assert Fraction(record["final"]["con"]) == Fraction(record["net"])
        assert Fraction(record["common_asset_in_estate"]) + Fraction(record["common_asset_outside_estate"]) == 435
    assert {item["witness"] for item in row["counterexamples"]} == {
        row["variants"][0]["id"], row["variants"][2]["id"],
    }


def test_age_crosscheck_rejects_swapped_arithmetic_even_when_both_sums_balance():
    case, proof, facts = draft(sensitivity.AGE)
    altered = deepcopy(proof)
    left, right = altered["branches"]
    left["result"], right["result"] = right["result"], left["result"]
    with pytest.raises(ValueError, match="age candidate arithmetic"):
        sensitivity.age_cases(case, altered, facts)


def test_ownership_crosscheck_rejects_formula_and_imputed_baseline():
    case, proof, facts = draft(sensitivity.OWNERSHIP)
    altered = deepcopy(proof)
    altered["steps"][0]["reason"] = altered["steps"][0]["reason"].replace("435", "436")
    with pytest.raises(ValueError, match="ownership candidate"):
        sensitivity.ownership_cases(case, altered, facts)
    with pytest.raises(ValueError, match="missing data"):
        sensitivity.ownership_cases(case, {**proof, "final": {"con": "587/2"}}, facts)

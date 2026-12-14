"""Replay two counterfactual checks for the public K02 development drafts."""

from datetime import date, timedelta
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path

from .exercise_review import PINS
from .inheritance_consistency import verify_ownership_formula
from .recovery import PLAN, checked_path, digest, load_json, no_links, publish, require, unique


AGE = "ORACLE-K02-004"
OWNERSHIP = "ORACLE-K02-005"
EXERCISES = "drafts/oracle/exercises.json"
CANDIDATE = "drafts/oracle/candidate-key.json"
BINDINGS = "drafts/inheritance-014/bindings-v2.json"
INPUTS = {
    EXERCISES: PINS[EXERCISES],
    CANDIDATE: PINS[CANDIDATE],
    BINDINGS: "e1c99b3d92e1ecb9e86fe8e29dcb40376900ecfb23afc5ab30145a830348a1ca",
}
SOURCE = "research/v3/knowledge/inheritance_sensitivity.py"
AUDIT = "evidence/evidence-018/civil/audit.json"


def _read_pinned(root, relative, expected):
    raw = checked_path(root, relative).read_bytes()
    require(sha256(raw).hexdigest() == expected, f"pinned input changed: {relative}")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def _baseline(case, proof, field):
    require(case.get("missing") == [field] and proof.get("decision") == "clarify"
            and "final" in proof and proof["final"] is None and proof.get("requires", "").strip(),
            f"{case['id']}: missing data must remain unresolved")
    return {"missing": [field], "decision": "clarify", "final": None}


def _amounts(values):
    return {person: str(amount) for person, amount in values.items()}


def _age_result(net, statutory, protected, payee):
    floor = statutory * Fraction(2, 3)
    mandatory = {person: floor for person in protected}
    balance = net - sum(mandatory.values())
    require(balance > 0, "age scenario exceeds full-estate legacy")
    return {
        "net": str(net),
        "statutory_share": str(statutory),
        "intestate": {},
        "mandatory_minimum": _amounts(mandatory),
        "top_up": _amounts(mandatory),
        "legacy_before_adjustment": {payee: str(net)},
        "legacy_after_adjustment": {payee: str(balance)},
        "final": _amounts({**mandatory, payee: balance}),
    }


def age_cases(case, proof, facts):
    """Compare independent birthday witnesses against both authored branches."""
    baseline = _baseline(case, proof, "ngay_sinh")
    age = facts["age"]
    opening = date.fromisoformat(case["as_of"])
    cutoff = opening.replace(year=opening.year - 18)
    preceding = cutoff - timedelta(days=1)
    following = cutoff + timedelta(days=1)
    require(case["as_of"] == age["opening"] and age["adult_can_work"] is True
            and all((day.year, day.month) == (age["birth_year"], age["birth_month"])
                    for day in (preceding, cutoff, following)),
            "age witness dates or work-capacity assumption changed")

    child = age["child"]
    protected = age["always_protected"]
    branches = facts["roles"]["branches"]
    require(len(protected) == 1 and child not in protected and case["excluded"] == []
            and branches == [[*protected], [child]] == case["lawful_branches"],
            "age case is limited to two eligible direct heirs")
    assets = case["estate"]["assets"]
    net = sum(Fraction(item["asset"]) * Fraction(item["owned"]) for item in assets)
    net -= sum(map(Fraction, case["estate"]["debts"]))
    require(net > 0 and len(case["legacy_before_adjustment"]) == 1, "age legacy scope")
    (payee, legacy), = case["legacy_before_adjustment"].items()
    require(Fraction(legacy) == net and payee not in [*protected, child],
            "age case requires a full-estate legacy to a third party")
    statutory = net / len(branches)
    protection = {"adult": protected, "minor": [*protected, child]}
    results = {
        state: _age_result(net, statutory, people, payee)
        for state, people in protection.items()
    }
    for stage, key, entries in (
        ("age case conditions", "changes", case["scenarios"]),
        ("age candidate arithmetic", "result", proof.get("branches", [])),
    ):
        expected = [
            {"condition": age["conditions"][state],
             key: {"protected_by_644": protection[state]} if key == "changes" else results[state]}
            for state in ("minor", "adult")
        ]
        require(entries == expected, stage)

    variants = []
    for label, birth in (("day_before", preceding), ("birthday", cutoff), ("day_after", following)):
        state = "adult" if birth <= cutoff else "minor"
        variants.append({"id": label, "birth_date": birth.isoformat(),
                         "age_state": state, "result": results[state]})
    delta = {}
    for person in sorted({*protected, child, payee}):
        delta[person] = str(Fraction(results["minor"]["final"].get(person, "0"))
                            - Fraction(results["adult"]["final"].get(person, "0")))
    return {
        "id": case["id"],
        "baseline": baseline,
        "source_articles": case["required_articles"],
        "assumptions": {
            "opening_date": opening.isoformat(),
            "adult_if_born_on_or_before": cutoff.isoformat(),
            "date_granularity": "calendar_day",
            "adult_child_can_work": age["adult_can_work"],
            "direct_heirs": [*protected, child],
            "always_protected": protected,
            "full_legacy_payee": payee,
            "net_estate": str(net),
            "mandatory_fraction_of_statutory_share": "2/3",
        },
        "variants": variants,
        "branch_delta_minor_minus_adult": delta,
        "counterexamples": [
            {"rule": "adult_only_after_eighteenth_birthday", "witness": "birthday",
             "would_classify": "minor", "expected": "adult"},
            {"rule": "adult_as_soon_as_birth_year_difference_is_eighteen", "witness": "day_after",
             "would_classify": "adult", "expected": "minor"},
        ],
    }


def ownership_cases(case, proof, facts):
    """Test degree of ownership without imputing a share to the unresolved case."""
    baseline = _baseline(case, proof, "phan_quyen")
    require(not case.get("scenarios") and not proof.get("branches"), "ownership candidate has a fixed branch")
    ownership = facts["ownership"]
    require(not verify_ownership_formula(proof, **ownership), "ownership candidate formula")
    asset = Fraction(ownership["common_asset"])
    private = sum(map(Fraction, ownership["private_assets"]))
    debts = sum(map(Fraction, ownership["debts"]))
    reference, step = Fraction(1, 2), Fraction(1, 100)
    reference_net = asset * reference + private - debts

    variants = []
    counterexamples = []
    for label, ratio in (("below", reference - step), ("at", reference), ("above", reference + step)):
        included = asset * ratio
        net = included + private - debts
        variants.append({
            "id": label,
            "ratio": str(ratio),
            "common_asset_in_estate": str(included),
            "common_asset_outside_estate": str(asset - included),
            "net": str(net),
            "delta_from_reference": str(net - reference_net),
            "final": {"con": str(net)},
        })
        if ratio != reference:
            counterexamples.append({
                "rule": "impute_one_half_regardless_of_documented_share",
                "witness": label,
                "would_net": str(reference_net),
                "expected_net": str(net),
            })
    return {
        "id": case["id"],
        "baseline": baseline,
        "source_articles": case["required_articles"],
        "assumptions": {
            "common_asset": str(asset),
            "private_assets_total": str(private),
            "debts_total": str(debts),
            "has_will": False,
            "sole_eligible_intestate_heir": "con",
        },
        "reference": {"ratio": str(reference), "role": "comparison_only", "step": str(step)},
        "variants": variants,
        "counterexamples": counterexamples,
    }


def verify(home, workspace):
    """Recompute the local diagnostic report. No write or network access."""
    home, workspace = Path(home), Path(workspace)
    source = checked_path(workspace, SOURCE)
    require(source.samefile(__file__), "run from the supplied knowledge workspace")
    _read_pinned(home.parent, "02-planning/PLAN-MANIFEST.json", PLAN)
    cases = {case["id"]: case for case in _read_pinned(home, EXERCISES, INPUTS[EXERCISES])}
    proof = _read_pinned(home, CANDIDATE, INPUTS[CANDIDATE])
    bindings = _read_pinned(home, BINDINGS, INPUTS[BINDINGS])
    require(bindings["status"] == "PENDING_INDEPENDENT_REVIEW", "unexpected bindings status")
    facts = bindings["cases"]
    return {
        "owner": "03",
        "task": "K02",
        "scope": "SYNTHETIC_DIAGNOSTIC_ONLY",
        "review_status": "PENDING_INDEPENDENT_REVIEW",
        "human_signatures": 0,
        "training_eligible": False,
        "release_eligible": False,
        "plan_sha256": PLAN,
        "source_sha256": digest(source),
        "inputs": dict(INPUTS),
        "money_unit": "million_VND",
        "cases": [age_cases(cases[AGE], proof[AGE], facts[AGE]),
                  ownership_cases(cases[OWNERSHIP], proof[OWNERSHIP], facts[OWNERSHIP])],
    }


def main():
    home = Path(os.environ["VLA_K05_HOME"])
    report = verify(home, Path.cwd())
    target = home / AUDIT
    no_links(target)
    if target.exists():
        require(load_json(target) == report, "stored sensitivity audit differs from replay")
    else:
        publish(target, report)
    print(json.dumps({"cases": len(report["cases"]), "audit_sha256": digest(target)}))


if __name__ == "__main__":
    main()

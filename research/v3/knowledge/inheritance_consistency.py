"""Supplemental checks for the open K02 inheritance exercises."""

from calendar import monthrange
from datetime import date
from fractions import Fraction
from pathlib import Path
import json
import re

from .exercise_review import PINS
from .oracle import case_digest, verify
from .recovery import checked_path, digest, load_json, no_links, publish, require


_AMOUNT = r"(?:0|[1-9][0-9]{0,11})(?:/[1-9][0-9]{0,11})?"
_NET_CLAIM = "di sản ròng bằng"
_FORMULA = re.compile(
    rf"{_NET_CLAIM} (?P<coefficient>{_AMOUNT}) (?:×|\*) r "
    rf"(?P<sign>[+-]) (?P<constant>{_AMOUNT}) triệu\."
)


def verify_ownership_formula(proof, *, common_asset, private_assets, debts):
    """Check the net line against independently transcribed ownership facts.

    This parser applies to the authored K02 format. Unrecognized wording
    needs review. Text elsewhere cannot provide a second value for the net.
    """
    errors = []
    if proof.get("decision") != "clarify" or "final" not in proof or proof["final"] is not None:
        errors.append("UNSUPPORTED_ALLOCATION")
    steps = proof.get("steps", [])
    net_reasons = [step["reason"] for step in steps if step["stage"] == "net"]
    reasons = " ".join(step["reason"].casefold() for step in steps)
    matches = _FORMULA.findall(net_reasons[0].casefold()) if len(net_reasons) == 1 else []
    if len(matches) != 1 or reasons.count(_NET_CLAIM) != 1:
        return [*errors, "OWNERSHIP_FORMULA_FORMAT"]
    coefficient, sign, constant = matches[0]
    expected_constant = sum(map(Fraction, private_assets)) - sum(map(Fraction, debts))
    parsed_constant = Fraction(constant) * (-1 if sign == "-" else 1)
    if (Fraction(coefficient) != Fraction(common_asset) or parsed_constant != expected_constant):
        errors.append("OWNERSHIP_FORMULA_COEFFICIENTS")
    return errors


def verify_roles(case, facts):
    errors = []
    if case.get("lawful_branches", []) != facts["branches"]:
        errors.append("RECIPIENT_ROLES")
    statuses = [set(facts.get(status, [])) for status in ("refusals", "disqualified", "predeceased")]
    excluded = set().union(*statuses)
    recipients = {person for branch in facts["branches"] for person in branch}
    if (len(excluded) != sum(map(len, statuses)) or (recipients & excluded)
            or set(case.get("excluded", [])) != excluded):
        errors.append("EXCLUSION_STATUS")
    if set(case.get("protected_by_644", [])) != set(facts["protected"]):
        errors.append("PROTECTED_RECIPIENTS")
    return errors


def verify_age_branches(case, proof, facts):
    """Bind the structured protected recipients to each condition and date."""
    opening = date.fromisoformat(facts["opening"])
    year, month = facts["birth_year"], facts["birth_month"]
    last = monthrange(year, month)[1]
    days = {"minor": [], "adult": []}
    for day in range(1, last + 1):
        adult = (opening.year, opening.month, opening.day) >= (year + 18, month, day)
        days["adult" if adult else "minor"].append(day)
    intervals = {label: [values[0], values[-1]] if values else None for label, values in days.items()}
    errors = set()
    if case.get("as_of") != opening.isoformat() or not all(days.values()):
        errors.add("CONDITIONAL_DATES")
    cases, replies = case.get("scenarios", []), proof.get("branches", [])
    conditions = facts["conditions"]
    expected_labels = list(conditions.values())
    if ([scenario["condition"] for scenario in cases] != expected_labels
            or [reply["condition"] for reply in replies] != expected_labels):
        errors.add("CONDITIONAL_LABELS")
    else:
        for label, scenario, reply in zip(conditions, cases, replies):
            protected = set(facts["always_protected"])
            if label == "minor" or not facts["adult_can_work"]:
                protected.add(facts["child"])
            if (set(scenario["changes"]["protected_by_644"]) != protected
                    or set(reply["result"]["mandatory_minimum"]) != protected):
                errors.add("CONDITIONAL_RECIPIENTS")
    return {"errors": sorted(errors), "birth_days": intervals}


def assemble(owner):
    facts_file = checked_path(owner, "drafts/inheritance-014/bindings-v2.json")
    authorship = load_json(facts_file)
    require(authorship["status"] == "PENDING_INDEPENDENT_REVIEW", "unexpected bindings status")
    for relative, pin in PINS.items():
        require(digest(checked_path(owner, relative)) == pin, "K02 input drift")
    cases = load_json(checked_path(owner, "drafts/oracle/exercises.json"))
    candidate = load_json(checked_path(owner, "drafts/oracle/candidate-key.json"))
    bindings = authorship["cases"]
    require(set(bindings) == set(candidate) == {row["id"] for row in cases}, "K02 case coverage")
    rows = []
    for case in cases:
        case_id = case["id"]
        proof, facts = candidate[case_id], bindings[case_id]
        checks = {"roles": verify_roles(case, facts["roles"])} if "roles" in facts else {}
        detects_prose_only_mutation = False
        if "ownership" in facts:
            checks["ownership"] = verify_ownership_formula(proof, **facts["ownership"])
            altered = {**proof, "steps": [dict(step) for step in proof["steps"]]}
            for step in altered["steps"]:
                if step["stage"] == "net":
                    step["reason"] = _FORMULA.sub("di sản ròng bằng 1 × r + 1 triệu.", step["reason"])
            detects_prose_only_mutation = (not verify(case, altered)
                and bool(verify_ownership_formula(altered, **facts["ownership"])))
            require(detects_prose_only_mutation, "prose mutation probe failed")
        if "age" in facts:
            checks["conditional"] = verify_age_branches(case, proof, facts["age"])["errors"]
        rows.append({
            "id": case_id, "case_sha256": case_digest(case), "checks": checks,
            "detects_prose_only_mutation": detects_prose_only_mutation,
        })
    return {
        "owner": "03", "task": "K02", "status": "PENDING_INDEPENDENT_REVIEW",
        "inputs": {**PINS, "drafts/inheritance-014/bindings-v2.json": digest(facts_file)},
        "rows": rows, "errors": sum(len(errors) for r in rows for errors in r["checks"].values()),
        "human_signatures": 0, "human_verified": False, "release_eligible": False,
    }


def main():
    owner = Path.home()/".codex/vietlaw-v3/03-knowledge"
    report = assemble(owner)
    final = owner/"evidence/inheritance-014/qa/audit-v2.json"
    no_links(final)
    if final.exists():
        require(load_json(final) == report, "K02 report drift")
    else:
        publish(final, report)
    print(json.dumps({"cases": len(report["rows"]), "errors": report["errors"], "sha256": digest(final)}))
    return int(report["errors"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())

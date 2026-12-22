"""Check branch annotations before running the K02 arithmetic oracle.

For new inputs, `lawful_branches` contains records with a `kind` of
`direct` or `representation` and a list of `recipients`. A direct branch
has one recipient, while a representation branch can have one or more.
Cases declare canonical missing fact keys in `missing`. A clarification
includes the same keys in `requires_keys` and a human-readable `requires`.
An empty result certifies only this technical check. Eligibility and the
completeness of the authored facts require separate review.
"""

import re

from . import oracle

FACT_KEY = re.compile(r"[a-z][a-z0-9_]{0,63}")
SCENARIO_FIELDS = frozenset({
    "estate", "excluded", "lawful_branches", "legacy_before_adjustment", "protected_by_644",
})


def _text(value):
    return type(value) is str and bool(value) and value.strip() == value


def _unique_list(values, valid):
    return (type(values) is list and all(valid(value) for value in values)
            and len(set(values)) == len(values))


def _fact_keys(values):
    return _unique_list(values, lambda value: _text(value) and FACT_KEY.fullmatch(value))


def _legacy_branches(inputs, errors, prefix=""):
    declared = inputs.get("lawful_branches")
    if type(declared) is not list or not declared:
        errors.add(prefix + "BRANCH_ANNOTATION")
        return None

    branches = []
    direct = set()
    seen = set()
    for branch in declared:
        if type(branch) is not dict or branch.keys() != {"kind", "recipients"}:
            errors.add(prefix + "BRANCH_ANNOTATION")
            return None
        kind = branch["kind"]
        recipients = branch["recipients"]
        if (kind not in ("direct", "representation")
                or not _unique_list(recipients, _text) or not recipients
                or (kind == "direct" and len(recipients) != 1)
                or seen.intersection(recipients)):
            errors.add(prefix + "BRANCH_ANNOTATION")
            return None
        seen.update(recipients)
        if kind == "direct":
            direct.add(recipients[0])
        branches.append(list(recipients))

    protected = inputs.get("protected_by_644")
    if not _unique_list(protected, _text) or not direct.issuperset(protected):
        errors.add(prefix + "INELIGIBLE_PROTECTED_RECIPIENT")
        return None
    return branches


def _legacy_scenarios(case, errors):
    scenarios = case.get("scenarios", [])
    if type(scenarios) is not list:
        errors.add("CONDITIONAL_COMPLETENESS")
        return None
    converted = []
    conditions = set()
    for scenario in scenarios:
        if type(scenario) is not dict or scenario.keys() != {"condition", "changes"}:
            errors.add("CONDITIONAL_COMPLETENESS")
            return None
        condition, changes = scenario["condition"], scenario["changes"]
        if (not _text(condition) or condition in conditions or type(changes) is not dict
                or not changes.keys() <= SCENARIO_FIELDS):
            errors.add("CONDITIONAL_COMPLETENESS")
            return None
        conditions.add(condition)
        branches = _legacy_branches({**case, **changes}, errors, "CONDITIONAL_")
        if branches is None:
            continue
        converted.append({"condition": condition, "changes": {**changes, "lawful_branches": branches}})
    return converted if len(converted) == len(scenarios) else None


def verify_annotated(case, proof):
    """Return sorted diagnostics without changing inputs or older exercise formats."""
    if type(case) is not dict or type(proof) is not dict:
        return ["INCOMPLETE"]
    missing, response = case.get("missing", []), proof.get("requires_keys", [])
    if not _fact_keys(missing) or not _fact_keys(response):
        return ["MISSING_FACT_KEYS"]

    errors = set()
    if set(missing) != set(response):
        errors.add("MISSING_FACT_KEYS")
    if missing:
        scenarios = _legacy_scenarios(case, errors)
        if scenarios is not None:
            errors.update(oracle.verify({**case, "scenarios": scenarios}, proof))
    else:
        branches = _legacy_branches(case, errors)
        if branches is not None:
            errors.update(oracle.verify({**case, "lawful_branches": branches}, proof))
    return sorted(errors)

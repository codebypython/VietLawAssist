"""Validate the V1 inheritance and criminal age examples before external scoring."""
from collections import Counter
from fractions import Fraction
import unicodedata

import pytest

from research.v3.unified.dev_release import CANONICAL, compile_cases, supported_source_ids
from research.v3.unified.judge_checks import _check_age_verdict, _check_arithmetic
from research.v3.unified.judge_schema import Case, Prediction
from research.v3.unified.pilot_civil import CASE_ROWS
from research.v3.unified.splits import check_cross_split


def test_pilot_composition_and_separation():
    assert Counter((row["mode"], row["split"]) for row in CASE_ROWS) == {
        ("CIVIL_INHERIT", "train"): 20,
        ("CIVIL_INHERIT", "validation"): 4,
        ("CRIMINAL_AGE", "train"): 20,
        ("CRIMINAL_AGE", "validation"): 4,
    }
    assert len({row["id"] for row in CASE_ROWS}) == 48
    pilot = [dict(row, family_id=row["id"]) for row in CASE_ROWS]
    assert not check_cross_split(compile_cases() + pilot, include_same_split=True)


def test_sources_exist_in_canonical_seed():
    known_sources = supported_source_ids(CANONICAL)
    assert all(set(row["required_sources"]) <= known_sources for row in CASE_ROWS)


@pytest.mark.parametrize("row", CASE_ROWS, ids=lambda row: row["id"])
def test_authored_key_is_parseable_and_conserves_the_estate(row):
    case = Case.model_validate(dict(row, family_id=row["id"]))
    prediction = Prediction(id=case.id, answer=case.gold)
    expected = "pass" if case.oracle.action == "answer" else "not_applicable"
    assert _check_arithmetic(case, prediction) == expected
    assert unicodedata.is_normalized("NFC", row["question"])
    assert unicodedata.is_normalized("NFC", row["gold"])
    if case.oracle.estate_total is not None:
        assert sum((fact.fraction for fact in case.oracle.numeric), Fraction()) == Fraction(case.oracle.estate_total)
        assert len(case.rubric) == 5
    failures = []
    unresolved = []
    _check_age_verdict(case, case.gold, failures, unresolved)
    assert failures == unresolved == []

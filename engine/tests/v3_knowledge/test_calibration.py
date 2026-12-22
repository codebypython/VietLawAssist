"""Synthetic reviewer calibration fixtures for the 16-case DEV protocol."""
from dataclasses import asdict, replace
from decimal import Decimal
from fractions import Fraction
import json

import pytest

from research.v3.knowledge.calibration import (
    CalibrationError, Judgment, MODES, calibration_summary, synthetic_demo,
)


def inputs():
    left = []
    right = []
    for i, mode in enumerate(MODES):
        for j in range(2):
            case = f"SIM-{i}-{j}"
            left.append(Judgment(case, mode, not bool(j), bool(j), Fraction(13, 2)))
            right.append(Judgment(case, mode, not bool(j), bool(j), Decimal("6.5")))
    return left, right


def grade(left, right, **options):
    return calibration_summary(left, right, **({"judges": ("SIM-A","SIM-B")} | options))


def test_perfect_independent_coverage():
    a, b = inputs()
    result = grade(a, reversed(b))
    assert result.n == 16
    assert result.mode_counts == {mode: 2 for mode in MODES}
    assert result.correct.counts == ((8, 0), (0, 8))
    assert result.severe.counts == ((8, 0), (0, 8))
    assert result.correct.kappa == result.severe.kappa == 1
    assert result.correct.agreement == result.severe.agreement == result.both_label_agreement == 1
    assert not result.repeat_calibration and result.third_reviewer_labels == ()
    assert result.needs_adjudication_count == 0
    assert result.adjudication_rate == result.mean_absolute_score_difference == 0
    dumped = json.dumps(asdict(result))
    assert "SIM-" not in dumped and "ready" not in dumped and "verified" not in dumped


def test_known_contingency_tables_and_scores():
    a, b = inputs()
    for i in (0, 1, 3):
        b[i] = replace(b[i], correct=not b[i].correct)
    b[2] = replace(b[2], severe=True, score=Decimal("4.9"))
    b[3] = replace(b[3], score=Fraction(9, 2))
    result = grade(a, b)
    assert result.correct.counts == ((6, 2), (1, 7))
    assert result.severe.counts == ((7, 1), (0, 8))
    assert result.correct.agreement == 13/16 and result.correct.kappa == 0.625
    assert result.severe.agreement == 15/16 and result.severe.kappa == 0.875
    assert result.both_label_agreement == 12/16
    assert result.needs_adjudication_count == 4
    assert result.adjudication_rate == 4/16
    assert result.mean_absolute_score_difference == pytest.approx(3.6/16)
    assert result.max_absolute_score_difference == 2
    assert not result.repeat_calibration and result.third_reviewer_labels == ()


def test_score_only_difference_needs_adjudication():
    a, b = inputs()
    b[-1] = replace(b[-1], score=0)
    result = grade(a, b)
    assert result.needs_adjudication_count == 1 and result.adjudication_rate == 1/16
    assert result.max_absolute_score_difference == 6.5


def test_raw_agreement_below_threshold_requires_recalibration():
    a, b = inputs()
    for i in range(4):
        b[i] = replace(b[i], correct=not b[i].correct)
    result = grade(a, b)
    assert result.correct.agreement == 0.75 and result.correct.kappa == 0.5
    assert result.repeat_calibration


def test_low_kappa_can_require_recalibration_with_high_agreement():
    a, b = inputs()
    a = [replace(row, correct=i == 0) for i,row in enumerate(a)]
    b = [replace(row, correct=i == 1) for i,row in enumerate(b)]
    result = grade(a, b)
    assert result.correct.agreement == 0.875
    assert result.correct.kappa == pytest.approx(-1/15)
    assert result.repeat_calibration


def test_undefined_kappa_preserves_counts_and_requests_third_reviewer():
    a, b = inputs()
    a = [replace(row, severe=False) for row in a]
    b = [replace(row, severe=False) for row in b]
    result = grade(a, b)
    assert result.severe.counts == ((16, 0), (0, 0))
    assert result.severe.agreement == 1 and result.severe.kappa is None
    assert result.third_reviewer_labels == ("severe",)
    assert not result.repeat_calibration
    for i in range(4):
        b[i] = replace(b[i], correct=not b[i].correct)
    result = grade(a, b)
    assert result.repeat_calibration and result.third_reviewer_labels == ("severe",)


def test_one_constant_reviewer_has_defined_kappa_with_variable_peer():
    a, b = inputs()
    a = [replace(row, severe=False) for row in a]
    result = grade(a, b)
    assert result.severe.counts == ((8, 8), (0, 0))
    assert result.severe.kappa == 0 and result.repeat_calibration
    assert result.third_reviewer_labels == ()


@pytest.mark.parametrize("failure", [
    "missing", "extra", "duplicate", "disjoint", "different_mode", "wrong_quota",
    "invalid_mode", "invalid_id", "equal_judges", "invalid_judges", "invalid_label",
    "invalid_score_nan", "invalid_score_infinite", "invalid_score_below", "invalid_score_above",
    "invalid_score_bool", "invalid_score_text",
])
def test_fail_closed_incomplete_or_invalid(failure):
    a, b = inputs()
    opts = {}
    bad_scores = dict(nan=float("nan"), infinite=Decimal("Infinity"), below=-0.1, above=10.01,
                      bool=True, text="4.0")
    if failure == "missing":
        b.pop()
    elif failure == "extra":
        b.append(replace(b[0], case_id="SIM-X"))
    elif failure == "duplicate":
        b[-1] = b[0]
    elif failure == "disjoint":
        b = [replace(row, case_id=row.case_id.replace("SIM", "LEFT")) for row in b]
    elif failure == "different_mode":
        b[0], b[-1] = replace(b[0], mode=b[-1].mode), replace(b[-1], mode=b[0].mode)
    elif failure == "wrong_quota":
        a[-1] = replace(a[-1], mode=MODES[0])
        b[-1] = replace(b[-1], mode=MODES[0])
    elif failure == "invalid_mode":
        b[-1] = replace(b[-1], mode="sim-unknown")
    elif failure == "invalid_id":
        b[-1] = replace(b[-1], case_id="  ")
    elif failure == "equal_judges":
        opts["judges"] = ("SIM-A","sim-a")
    elif failure == "invalid_judges":
        opts["judges"] = ("SIM-A","")
    elif failure == "invalid_label":
        b[-1] = replace(b[-1], correct=1)
    else:
        b[-1] = replace(b[-1], score=bad_scores[failure.removeprefix("invalid_score_")])
    with pytest.raises(CalibrationError):
        grade(a, b, **opts)


def test_demo_is_synthetic_and_reports_cases_for_gate_outcomes():
    demo = synthetic_demo()
    assert demo["scope"] == "synthetic_only"
    assert demo["release_eligible"] is False
    assert demo["perfect"]["n"] == 16
    assert demo["recalibration"]["repeat_calibration"] is True
    assert demo["no_variance"]["third_reviewer_labels"] == ("severe",)

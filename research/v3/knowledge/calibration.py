"""CPU summary of paired, pre-discussion calibration judgments.

The command-line entry point runs fixed synthetic examples. The library
accepts in-memory scores and emits aggregates. Authentication and deciding
whether a later grading lock may be issued belong to the human workflow.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from fractions import Fraction
import json
import re

MODES = (
    "QPPL_STRUCTURE", "QHPL_STRUCTURE", "VPPL_ELEMENTS", "CIVIL_INHERIT",
    "CRIMINAL_AGE", "TRUE_FALSE", "GENERAL_THEORY", "FREE_CHAT",
)
CASES_PER_MODE = 2
CASE_COUNT = CASES_PER_MODE * len(MODES)
MIN_KAPPA = Fraction(3, 5)
MIN_AGREEMENT = Fraction(4, 5)
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Judgment:
    case_id: str
    mode: str
    correct: bool
    severe: bool
    score: int | float | Decimal | Fraction


@dataclass(frozen=True, slots=True)
class LabelAgreement:
    # Rows are the first reviewer's false/true, columns the second's false/true.
    counts: tuple[tuple[int, int], tuple[int, int]]
    agreement: float
    kappa: float | None


@dataclass(frozen=True, slots=True)
class CalibrationSummary:
    n: int
    mode_counts: dict[str, int]
    correct: LabelAgreement
    severe: LabelAgreement
    both_label_agreement: float
    mean_absolute_score_difference: float
    max_absolute_score_difference: float
    needs_adjudication_count: int
    adjudication_rate: float
    repeat_calibration: bool
    third_reviewer_labels: tuple[str, ...]


def _identifier(value: str) -> bool:
    return type(value) is str and bool(_IDENTIFIER.fullmatch(value))


def _score(value: int | float | Decimal | Fraction) -> Fraction:
    if type(value) not in (int, float, Decimal, Fraction):
        raise CalibrationError("INVALID_SCORE")
    if isinstance(value, Decimal) and not value.is_finite():
        raise CalibrationError("INVALID_SCORE")
    if not 0 <= value <= 10:
        raise CalibrationError("INVALID_SCORE")
    # Decimal rendering preserves the input's decimal meaning on float input.
    return Fraction(str(value)) if type(value) is float else Fraction(value)


def _index(rows: Iterable[Judgment]) -> dict[str, tuple[Judgment, Fraction]]:
    result = {}
    seen = set()
    for row in rows:
        if len(result) == CASE_COUNT:
            raise CalibrationError("INVALID_CASE_COUNT")
        if type(row) is not Judgment or not _identifier(row.case_id) or row.mode not in MODES:
            raise CalibrationError("INVALID_CASE")
        key = row.case_id.casefold()
        if key in seen:
            raise CalibrationError("DUPLICATE_CASE")
        if type(row.correct) is not bool or type(row.severe) is not bool:
            raise CalibrationError("INVALID_LABEL")
        seen.add(key)
        result[row.case_id] = (row, _score(row.score))
    if len(result) != CASE_COUNT:
        raise CalibrationError("INVALID_CASE_COUNT")
    return result


def _metrics(pairs: Iterable[tuple[bool, bool]]) -> tuple[LabelAgreement, bool]:
    counts = Counter(pairs)
    both_false = counts[False, False]
    first_false = counts[False, True]
    second_false = counts[True, False]
    both_true = counts[True, True]
    n = sum(counts.values())
    agreement = Fraction(both_false + both_true, n)
    chance_agreement = Fraction(
        (both_false + first_false) * (both_false + second_false)
        + (second_false + both_true) * (first_false + both_true),
        n * n,
    )
    kappa = (agreement - chance_agreement) / (1 - chance_agreement) if chance_agreement < 1 else None
    below_minimum = agreement < MIN_AGREEMENT or (kappa is not None and kappa < MIN_KAPPA)
    return (
        LabelAgreement(((both_false, first_false), (second_false, both_true)),
                       float(agreement), float(kappa) if kappa is not None else None),
        below_minimum,
    )


def calibration_summary(
    first: Iterable[Judgment], second: Iterable[Judgment], *, judges: tuple[str, str],
) -> CalibrationSummary:
    """Pair two independently collected sets of 16 judgments by registered ID.

    Each set contains two cases in each of the eight modes. The correct label
    means raw correctness and the severe label means a severe error. Apply
    the plan's thresholds per label and report combined label agreement
    descriptively. Count each case with a label or score disagreement once
    in the adjudication rate. Call the function on the pre-discussion copies.
    Distinct judge identifiers are a consistency check only.
    """
    if (type(judges) is not tuple or len(judges) != 2 or not all(map(_identifier, judges))
            or judges[0].casefold() == judges[1].casefold()):
        raise CalibrationError("DISTINCT_JUDGES_REQUIRED")

    left, right = _index(first), _index(second)
    if left.keys() != right.keys() or any(left[key][0].mode != right[key][0].mode for key in left):
        raise CalibrationError("JUDGED_CASES_DO_NOT_MATCH")
    coverage = Counter(row.mode for row, _ in left.values())
    if any(coverage[mode] != CASES_PER_MODE for mode in MODES):
        raise CalibrationError("INVALID_MODE_COVERAGE")

    paired = [(left[key], right[key]) for key in left]
    correct, repeat_correct = _metrics((a.correct, b.correct) for (a, _), (b, _) in paired)
    severe, repeat_severe = _metrics((a.severe, b.severe) for (a, _), (b, _) in paired)
    differences = [abs(x - y) for (_, x), (_, y) in paired]
    agreement = [a.correct == b.correct and a.severe == b.severe for (a, _), (b, _) in paired]
    disagreements = sum(
        not labels_match or gap != 0 for labels_match, gap in zip(agreement, differences, strict=True)
    )
    return CalibrationSummary(
        n=CASE_COUNT,
        mode_counts={mode: coverage[mode] for mode in MODES},
        correct=correct,
        severe=severe,
        both_label_agreement=sum(agreement) / CASE_COUNT,
        mean_absolute_score_difference=float(sum(differences) / CASE_COUNT),
        max_absolute_score_difference=float(max(differences)),
        needs_adjudication_count=disagreements,
        adjudication_rate=disagreements / CASE_COUNT,
        repeat_calibration=repeat_correct or repeat_severe,
        third_reviewer_labels=tuple(
            label for label, result in (("correct", correct), ("severe", severe)) if result.kappa is None
        ),
    )


def synthetic_demo() -> dict:
    baseline = [
        Judgment(f"SIM-{i}-{j}", mode, j == 0, j == 1, 8 - j)
        for i, mode in enumerate(MODES) for j in (0, 1)
    ]
    other = [
        replace(row, correct=not row.correct, score=0) if i < 4 else row
        for i, row in enumerate(baseline)
    ]
    no_variance = [replace(row, severe=False) for row in baseline]
    judges = ("SIM-A", "SIM-B")
    return dict(
        scope="synthetic_only",
        release_eligible=False,
        perfect=asdict(calibration_summary(baseline, baseline, judges=judges)),
        recalibration=asdict(calibration_summary(baseline, other, judges=judges)),
        no_variance=asdict(calibration_summary(no_variance, no_variance, judges=judges)),
    )


if __name__ == "__main__":
    print(json.dumps(synthetic_demo(), allow_nan=False))

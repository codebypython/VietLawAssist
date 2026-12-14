"""Paired binary outcomes and family-stratified confidence intervals on CPU."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from collections.abc import Iterable


class ScorePairError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PairedRow:
    family_id: str
    mode: str
    baseline: int
    compared: int


@dataclass(frozen=True, slots=True)
class PairedResult:
    n: int
    gains: int
    losses: int
    both_correct: int
    both_wrong: int
    delta: float
    p_value: float
    ci: tuple[float, float]
    confidence: float
    repetitions: int
    seed: int


def paired_summary(
    rows: Iterable[PairedRow], *, repetitions: int = 10_000, seed: int = 917, confidence: float = 0.975,
) -> PairedResult:
    """Summarize one recorded primary response per independent family.

    Use exact two-sided McNemar and percentile bootstrap with replacement.
    Sample the original number of families inside each mode. All modes
    keep their observed size, so the summary is a micro-average.
    """
    from numpy import asarray, int64, quantile, zeros
    from numpy.random import default_rng
    from scipy.stats import binomtest

    ordered = sorted(rows, key=lambda r: (r.mode, r.family_id))
    if not ordered:
        raise ScorePairError("NO_PAIRS")
    if repetitions < 1 or not 0 < confidence < 1:
        raise ScorePairError("INVALID_BOOTSTRAP_PARAMETERS")

    gains = losses = both_correct = both_wrong = 0
    family_ids = set()
    strata: dict[str, list[int]] = {}
    for row in ordered:
        if not row.family_id or not row.mode or row.family_id in family_ids:
            raise ScorePairError("INVALID_OR_DUPLICATE_FAMILY")
        if row.baseline not in (0, 1) or row.compared not in (0, 1):
            raise ScorePairError("MISSING_OR_INVALID_PAIR")
        family_ids.add(row.family_id)
        delta = int(row.compared) - int(row.baseline)
        if delta == 1:
            gains += 1
        elif delta == -1:
            losses += 1
        elif row.compared:
            both_correct += 1
        else:
            both_wrong += 1
        strata.setdefault(row.mode, []).append(delta)

    rng = default_rng(seed)
    sample_sums = zeros(repetitions, dtype=int64)
    # Bound temporary memory even when probe inputs are larger than pilot.
    for values in strata.values():
        deltas = asarray(values, dtype=int64)
        n = len(values)
        block_size = max(1, 1_000_000 // n)
        for start in range(0, repetitions, block_size):
            stop = min(start + block_size, repetitions)
            indices = rng.integers(0, n, size=(stop - start, n))
            sample_sums[start:stop] += deltas[indices].sum(axis=1)
    n = len(ordered)
    alpha = (1 - confidence) / 2
    lo, hi = (float(v) for v in quantile(sample_sums / n, [alpha, 1 - alpha], method="linear"))
    p_value = binomtest(gains, n=gains + losses, p=0.5).pvalue if gains + losses else 1.0
    return PairedResult(
        n, gains, losses, both_correct, both_wrong, (gains - losses) / n, float(p_value),
        (lo, hi), confidence, repetitions, seed,
    )


def holm_adjust(p_values: Iterable[float]) -> list[float]:
    """Return Holm-adjusted p-values in original comparison order."""
    p = list(p_values)
    if any(not isfinite(value) or not 0 <= value <= 1 for value in p):
        raise ScorePairError("INVALID_P_VALUE")
    adjusted = [0.0] * len(p)
    running = 0.0
    for rank, index in enumerate(sorted(range(len(p)), key=p.__getitem__)):
        running = min(1.0, max(running, (len(p) - rank) * p[index]))
        adjusted[index] = running
    return adjusted

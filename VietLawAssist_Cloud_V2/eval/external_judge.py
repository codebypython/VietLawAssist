"""Rubric validator, Validity Gate enforcer, 20% Spot-Check Sampler, Cohen's Kappa, and Error Taxonomy."""

from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import random
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

_CLOUD_V2_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUBRIC_PATH = _CLOUD_V2_ROOT / "contracts" / "eval_rubric_schema.json"

OFFICIAL_MODES: Tuple[str, ...] = (
    "QPPL_STRUCTURE",
    "QHPL_STRUCTURE",
    "VPPL_ELEMENTS",
    "CIVIL_INHERIT",
    "CRIMINAL_AGE",
    "TRUE_FALSE",
    "GENERAL_THEORY",
    "FREE_CHAT",
)

ERROR_TAXONOMY_CODES: Tuple[str, ...] = (
    "NONE",
    "HALLUCINATED_STATUTE",
    "MISSED_ABSTAIN",
    "FALSE_ABSTAIN",
    "ARITHMETIC_ERROR",
    "BAREM_STRUCTURE_MISSING",
    "WRONG_VERDICT",
    "WRONG_MODE_ROUTING",
    "INCOMPLETE_CITATIONS",
    "LLM_FALLBACK_OR_EMPTY",
)

_ALLOWED_TAXONOMY_SET = frozenset(ERROR_TAXONOMY_CODES)


def load_rubric(rubric_path: Path = DEFAULT_RUBRIC_PATH) -> Dict[str, Any]:
    """Load frozen eval_rubric_schema.json."""
    return json.loads(rubric_path.read_text(encoding="utf-8"))


def check_validity_gates(run_meta: Dict[str, Any], rubric: Dict[str, Any]) -> Dict[str, Any]:
    """Enforce server_online == true, raw_llm_rate >= 0.95, and non-mock run."""
    gates = rubric.get("validity_gates", {})
    require_online = bool(gates.get("require_server_online", True))
    min_raw_rate = float(gates.get("min_raw_llm_rate", 0.95))

    is_mock = bool(run_meta.get("is_mock", False))
    server_online = bool(run_meta.get("server_online", False))
    raw_llm_rate = float(run_meta.get("raw_llm_rate", 0.0))

    reasons: List[str] = []
    if is_mock:
        reasons.append("Run used --dry-run/--mock (cannot pass official Cloud Decision Gate).")
    if require_online and not server_online:
        reasons.append("server_online is false (Cloud vLLM/llama-server was offline).")
    if raw_llm_rate < min_raw_rate:
        reasons.append(
            f"raw_llm_rate={raw_llm_rate:.4f} is below required minimum {min_raw_rate:.2f}."
        )

    return {
        "valid": len(reasons) == 0,
        "reasons": reasons,
        "is_mock": is_mock,
        "server_online": server_online,
        "raw_llm_rate": round(raw_llm_rate, 4),
        "min_raw_llm_rate": min_raw_rate,
        "abstain_short_circuit_count": int(run_meta.get("abstain_short_circuit_count", 0)),
    }


def validate_item_score(
    score_entry: Dict[str, Any],
    expected_mode: str,
    rubric: Dict[str, Any],
) -> Tuple[bool, List[str]]:
    """Validate one graded item against mode_rubrics and ERROR_TAXONOMY_CODES."""
    errors: List[str] = []
    item_id = str(score_entry.get("id", "<unknown>"))
    mode_rubrics = rubric.get("mode_rubrics", {})
    if expected_mode not in mode_rubrics:
        return False, [f"{item_id}: unknown expected_mode '{expected_mode}'"]

    entry_mode = str(score_entry.get("mode", expected_mode)).strip()
    if entry_mode != expected_mode:
        errors.append(f"{item_id}: mode mismatch (expected {expected_mode}, got {entry_mode})")

    rubric_def = mode_rubrics[expected_mode]
    criteria_defs = rubric_def.get("criteria", [])
    criteria_scores = score_entry.get("criteria_scores")
    if not isinstance(criteria_scores, dict):
        errors.append(f"{item_id}: criteria_scores must be an object")
        criteria_scores = {}

    calc_sum = 0.0
    for c in criteria_defs:
        cid = c["id"]
        max_pts = float(c["max_points"])
        if cid not in criteria_scores:
            errors.append(f"{item_id}: missing criterion '{cid}'")
            continue
        try:
            val = float(criteria_scores[cid])
        except (TypeError, ValueError):
            errors.append(f"{item_id}: non-numeric score for '{cid}'")
            continue
        if val < 0.0 or val > max_pts + 1e-6:
            errors.append(f"{item_id}: criterion '{cid}' score {val} out of [0, {max_pts}]")
        calc_sum += val

    try:
        total_score = float(score_entry["total_score"])
    except (KeyError, TypeError, ValueError):
        errors.append(f"{item_id}: missing or invalid total_score")
        total_score = -1.0

    max_score = float(rubric.get("max_score", 10.0))
    if total_score < 0.0 or total_score > max_score + 1e-6:
        errors.append(f"{item_id}: total_score {total_score} out of [0, {max_score}]")
    elif criteria_scores and len(criteria_scores) == len(criteria_defs) and abs(total_score - calc_sum) > 0.1:
        errors.append(
            f"{item_id}: total_score {total_score:.2f} != sum(criteria_scores) {calc_sum:.2f}"
        )

    tags = score_entry.get("error_tags")
    if not isinstance(tags, list) or not tags:
        errors.append(f"{item_id}: error_tags must be a non-empty list (use ['NONE'] if clean)")
    else:
        for tag in tags:
            if tag not in _ALLOWED_TAXONOMY_SET:
                errors.append(f"{item_id}: invalid error_tag '{tag}'")

    return len(errors) == 0, errors


def sample_spotcheck_items(
    items: Sequence[Dict[str, Any]],
    *,
    ratio: float = 0.2,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """Deterministic stratified sampler across modes for 20% human spot-check."""
    if not items:
        return []
    target_total = max(1, round(len(items) * ratio))
    rng = random.Random(seed)
    by_mode: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_mode[str(it.get("mode", "UNKNOWN"))].append(dict(it))

    for mode_list in by_mode.values():
        mode_list.sort(key=lambda x: str(x.get("id", "")))
        rng.shuffle(mode_list)

    selected: List[Dict[str, Any]] = []
    selected_ids: set[str] = set()
    modes_order = [m for m in OFFICIAL_MODES if m in by_mode] + [
        m for m in sorted(by_mode) if m not in OFFICIAL_MODES
    ]

    # Round-robin across modes so every mode is represented in small samples (e.g., 5/24)
    idx_by_mode = {m: 0 for m in modes_order}
    while len(selected) < target_total:
        progressed = False
        for m in modes_order:
            if len(selected) >= target_total:
                break
            pos = idx_by_mode[m]
            pool = by_mode[m]
            if pos < len(pool):
                cand = pool[pos]
                idx_by_mode[m] += 1
                cid = str(cand.get("id", ""))
                if cid not in selected_ids:
                    selected.append(cand)
                    selected_ids.add(cid)
                    progressed = True
        if not progressed:
            break

    selected.sort(key=lambda x: str(x.get("id", "")))
    return selected


def score_to_band(score: float, *, binary_threshold: Optional[float] = None) -> str:
    """Map continuous [0, 10] score to binary PASS/FAIL or 4-tier academic band."""
    if binary_threshold is not None:
        return "PASS" if score >= binary_threshold else "FAIL"
    if score < 5.0:
        return "FAIL"
    if score < 7.0:
        return "FAIR"
    if score < 8.5:
        return "GOOD"
    return "EXCELLENT"


def compute_cohens_kappa(rater_a: Sequence[str], rater_b: Sequence[str]) -> float:
    """Compute exact unweighted Cohen's Kappa between two categorical raters."""
    if len(rater_a) != len(rater_b):
        raise ValueError("Rater sequences must have equal length")
    n = len(rater_a)
    if n == 0:
        return 0.0

    agreements = sum(1 for a, b in zip(rater_a, rater_b) if a == b)
    p_o = agreements / n

    counts_a = Counter(rater_a)
    counts_b = Counter(rater_b)
    labels = set(counts_a) | set(counts_b)
    p_e = sum((counts_a[lbl] / n) * (counts_b[lbl] / n) for lbl in labels)

    if abs(1.0 - p_e) < 1e-12:
        return 1.0 if abs(p_o - 1.0) < 1e-12 else 0.0
    return round((p_o - p_e) / (1.0 - p_e), 4)


def compute_weighted_kappa(
    scores_a: Sequence[float],
    scores_b: Sequence[float],
    *,
    max_score: int = 10,
) -> float:
    """Compute Quadratic Weighted Cohen's Kappa on integer-rounded [0..max_score] ratings."""
    if len(scores_a) != len(scores_b):
        raise ValueError("Score sequences must have equal length")
    n = len(scores_a)
    if n == 0:
        return 0.0

    k = max_score + 1
    bins_a = [max(0, min(max_score, int(round(s)))) for s in scores_a]
    bins_b = [max(0, min(max_score, int(round(s)))) for s in scores_b]

    obs = [[0.0] * k for _ in range(k)]
    hist_a = [0.0] * k
    hist_b = [0.0] * k
    for a, b in zip(bins_a, bins_b):
        obs[a][b] += 1.0
        hist_a[a] += 1.0
        hist_b[b] += 1.0

    num = 0.0
    den = 0.0
    denom_sq = float(max_score * max_score) if max_score > 0 else 1.0
    for i in range(k):
        for j in range(k):
            w = ((i - j) ** 2) / denom_sq
            expected = (hist_a[i] * hist_b[j]) / n
            num += w * obs[i][j]
            den += w * expected

    if abs(den) < 1e-12:
        return 1.0 if abs(num) < 1e-12 else 0.0
    return round(1.0 - (num / den), 4)


def aggregate_scores_and_taxonomy(
    outputs: Sequence[Dict[str, Any]],
    scores_by_id: Dict[str, Dict[str, Any]],
    run_meta: Dict[str, Any],
    rubric: Dict[str, Any],
    *,
    human_scores_by_id: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Aggregate Decision Gate metrics, per-mode scores, Error Taxonomy, and Cohen's Kappa."""
    validity = check_validity_gates(run_meta, rubric)

    all_scores: List[float] = []
    mode_scores: Dict[str, List[float]] = defaultdict(list)
    taxonomy_counts: Counter[str] = Counter()
    taxonomy_by_mode: Dict[str, Counter[str]] = defaultdict(Counter)
    taxonomy_examples: Dict[str, List[str]] = defaultdict(list)

    abstain_tp = abstain_fp = abstain_fn = abstain_tn = 0

    for row in outputs:
        item_id = row["id"]
        mode = row["mode"]
        sc_entry = scores_by_id[item_id]
        total = float(sc_entry["total_score"])
        all_scores.append(total)
        mode_scores[mode].append(total)

        tags = [t for t in sc_entry.get("error_tags", ["NONE"]) if t != "NONE"]
        if not tags:
            taxonomy_counts["NONE"] += 1
        for tag in tags:
            taxonomy_counts[tag] += 1
            taxonomy_by_mode[mode][tag] += 1
            if len(taxonomy_examples[tag]) < 8:
                taxonomy_examples[tag].append(item_id)

        exp_abs = bool(row.get("expect_abstain", False))
        act_abs = bool(row.get("actual_abstain", False))
        if exp_abs and act_abs:
            abstain_tp += 1
        elif not exp_abs and act_abs:
            abstain_fp += 1
        elif exp_abs and not act_abs:
            abstain_fn += 1
        else:
            abstain_tn += 1

    n_total = len(all_scores)
    mean_score = round(sum(all_scores) / n_total, 3) if n_total else 0.0
    med_score = round(float(median(all_scores)), 3) if n_total else 0.0
    pass_7 = sum(1 for s in all_scores if s >= 7.0)
    pass_8 = sum(1 for s in all_scores if s >= 8.0)

    per_mode: Dict[str, Dict[str, Any]] = {}
    for m in OFFICIAL_MODES:
        vals = mode_scores.get(m, [])
        if not vals:
            continue
        per_mode[m] = {
            "count": len(vals),
            "mean_score": round(sum(vals) / len(vals), 3),
            "min_score": round(min(vals), 2),
            "max_score": round(max(vals), 2),
            "pass_at_7_rate": round(sum(1 for s in vals if s >= 7.0) / len(vals), 4),
            "top_errors": dict(taxonomy_by_mode[m]),
        }

    abs_prec = round(abstain_tp / (abstain_tp + abstain_fp), 4) if (abstain_tp + abstain_fp) else 1.0
    abs_rec = round(abstain_tp / (abstain_tp + abstain_fn), 4) if (abstain_tp + abstain_fn) else 1.0

    kappa_report: Optional[Dict[str, Any]] = None
    if human_scores_by_id:
        paired_ids = [iid for iid in scores_by_id if iid in human_scores_by_id]
        if paired_ids:
            j_vals = [float(scores_by_id[iid]["total_score"]) for iid in paired_ids]
            h_vals = [float(human_scores_by_id[iid]) for iid in paired_ids]
            j_bin = [score_to_band(v, binary_threshold=7.0) for v in j_vals]
            h_bin = [score_to_band(v, binary_threshold=7.0) for v in h_vals]
            j_4band = [score_to_band(v) for v in j_vals]
            h_4band = [score_to_band(v) for v in h_vals]
            mae = round(sum(abs(a - b) for a, b in zip(j_vals, h_vals)) / len(paired_ids), 3)
            kappa_report = {
                "paired_count": len(paired_ids),
                "binary_kappa_at_7": compute_cohens_kappa(j_bin, h_bin),
                "four_band_kappa": compute_cohens_kappa(j_4band, h_4band),
                "quadratic_weighted_kappa": compute_weighted_kappa(j_vals, h_vals),
                "mean_absolute_error": mae,
            }

    taxonomy_ranked = [
        {
            "error_code": code,
            "count": cnt,
            "rate": round(cnt / max(1, n_total), 4),
            "sample_ids": taxonomy_examples.get(code, []),
        }
        for code, cnt in taxonomy_counts.most_common()
        if code != "NONE"
    ]

    if not validity["valid"]:
        decision = "INVALID_RUN_RERUN_REQUIRED"
    elif (abstain_fn > 0 or abstain_fp > 1) and (abs_rec < 0.7 or abs_prec < 0.7):
        decision = "FIX_ABSTAIN_OR_RETRIEVAL_BEFORE_FT"
    else:
        decision = "READY_FOR_PHASE4_TARGETED_FT"

    return {
        "config": run_meta.get("config", "UNKNOWN"),
        "scope": run_meta.get("scope", "UNKNOWN"),
        "model": run_meta.get("model", ""),
        "validity_gate": validity,
        "decision_gate_status": decision,
        "overall": {
            "total_items": n_total,
            "mean_score": mean_score,
            "median_score": med_score,
            "pass_at_7_count": pass_7,
            "pass_at_7_rate": round(pass_7 / max(1, n_total), 4),
            "pass_at_8_count": pass_8,
            "pass_at_8_rate": round(pass_8 / max(1, n_total), 4),
        },
        "abstain_gate": {
            "tp": abstain_tp,
            "fp": abstain_fp,
            "fn": abstain_fn,
            "tn": abstain_tn,
            "precision": abs_prec,
            "recall": abs_rec,
        },
        "per_mode": per_mode,
        "error_taxonomy": {
            "clean_items_count": taxonomy_counts.get("NONE", 0),
            "ranked_errors": taxonomy_ranked,
        },
        "human_spotcheck_kappa": kappa_report,
        "run_telemetry": {
            "corpus_sha256": run_meta.get("corpus_sha256", ""),
            "holdout_sha256": run_meta.get("holdout_sha256", ""),
            "ttft_p50_ms": run_meta.get("ttft_p50_ms"),
            "ttft_p95_ms": run_meta.get("ttft_p95_ms"),
            "abstain_rate": run_meta.get("abstain_rate"),
            "abstain_short_circuit_count": int(run_meta.get("abstain_short_circuit_count", 0)),
        },
    }

"""Summarize terminal timings from a predeclared latency run, without release decisions.

A run document declares its origin (real or synthetic), profile, observers,
cohort targets and wave identifiers before listing attempted requests. All
durations are elapsed milliseconds from monotonic clocks. Per-phase points
such as TTFT and first paint must be measured from their observer's request
start; other phases are elapsed spans measured inside their observer.
Observer identifiers describe an observation method and endpoint, not a user.
Account and state reference identifiers must be anonymized. Prompts,
responses, access tokens and personal identifiers are outside this schema.
"""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from statistics import median
from tempfile import NamedTemporaryFile


OBSERVATION = {"clock": "monotonic", "unit": "ms"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
DIGEST = re.compile("[0-9a-f]{64}")
COHORTS = ("cold", "warm", "load")
STATUSES = ("success", "http_429", "timeout", "http_error", "stream_error", "cancelled", "other_error")
PHASES = (
    "gpu_allocation", "weight_load", "retrieval", "prompt_processing",
    "web_startup", "model_startup", "queue", "prefill", "ttft_first_sse", "ttft_first_token",
    "generation", "guardrail", "repair", "persist", "network", "render", "first_visible",
)
SAMPLE_KEYS = {
    "sample_id", "run_id", "cohort", "origin", "wave_id", "account_id", "status",
    "persisted", "isolation_verified", "worker_state", "worker_state_ref", "elapsed", "phases",
}
STATES = {"cold": "scale_to_zero", "warm": "warm_ready", "load": None}


class LatencyError(ValueError):
    """Timing data is inconsistent with its measurement design."""


def _require(condition, message):
    if not condition:
        raise LatencyError(message)


def _shape(value, fields, message):
    _require(isinstance(value, dict) and set(value) == fields, message)


def _identifier(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def _positive_count(value):
    return type(value) is int and 0 < value <= 100_000


def _duration(value, observers):
    _shape(value, {"observer", "ms"}, "duration must identify its observer and elapsed ms")
    method, milliseconds = value["observer"], value["ms"]
    _require(_identifier(method) and method in observers, "unknown observer")
    _require(
        type(milliseconds) in (float, int) and 0 <= milliseconds <= 1e15 and math.isfinite(milliseconds),
        "invalid elapsed duration",
    )
    return method, milliseconds


def _design(run):
    design = run["design"]
    _shape(design, {"cold", "warm", "wave_size", "waves"}, "invalid run design")
    for key in ("cold", "warm", "wave_size"):
        omitted = (key != "wave_size" and run["origin"] == "synthetic"
                   and type(design[key]) is int and design[key] == 0)
        _require(omitted or _positive_count(design[key]), f"invalid planned {key} denominator")
    ids = design["waves"]
    _require(isinstance(ids, list) and ids and all(map(_identifier, ids)), "invalid planned waves")
    _require(len(set(ids)) == len(ids), "duplicate planned wave")
    if run["origin"] == "real":
        _require(
            design["cold"] >= 20 and design["warm"] >= 20
            and design["wave_size"] == 10 and len(ids) >= 5,
            "real protocol requires at least 20 cold, 20 warm and five waves of 10 accounts",
        )
    return design


def _check_sample(sample, run, design):
    _shape(sample, SAMPLE_KEYS, "invalid sample fields")
    _require(_identifier(sample["sample_id"]), "invalid sample identifier")
    _require(_identifier(sample["account_id"]), "invalid anonymized account identifier")
    _require(sample["origin"] == run["origin"], "sample origin does not match run")
    _require(sample["run_id"] == run["run_id"], "sample run does not match run")
    _require(sample["status"] in STATUSES, "unknown terminal status")
    cohort = sample["cohort"]
    _require(isinstance(cohort, str) and cohort in COHORTS, "unknown sample cohort")
    _require(sample["worker_state"] == STATES[cohort], "worker state does not match cold/warm cohort")
    reference = sample["worker_state_ref"]
    if cohort == "load":
        _require(sample["wave_id"] in design["waves"], "sample has undeclared wave")
        _require(reference is None, "load worker state reference must be null")
    else:
        _require(sample["wave_id"] is None, "single-user sample cannot be assigned to a wave")
        _require(
            _identifier(reference) and (run["origin"] == "synthetic" or DIGEST.fullmatch(reference)),
            "cold/warm sample requires a telemetry state reference",
        )
    for key in ("persisted", "isolation_verified"):
        _require(sample[key] is None or type(sample[key]) is bool, f"{key} must be true, false or null")
    terminal_observer, terminal_ms = _duration(sample["elapsed"], run["observers"])
    phases = sample["phases"]
    _require(isinstance(phases, dict) and set(phases) <= set(PHASES), "unknown phase")
    measured = {}
    for phase, value in phases.items():
        if value is None:
            continue
        observer, milliseconds = _duration(value, run["observers"])
        if observer == terminal_observer:
            _require(milliseconds <= terminal_ms, f"{phase} exceeds terminal duration")
        measured[phase] = (observer, milliseconds)
    ordered = ("ttft_first_sse", "ttft_first_token")
    if all(name in measured for name in ordered):
        first, content = (measured[name] for name in ordered)
        if first[0] == content[0]:
            _require(first[1] <= content[1], "invalid SSE phase order")


def _stats(values):
    values = sorted(values)
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None}
    return {
        "n": len(values),
        "p50": median(values),
        "p95": values[(95 * len(values) + 99) // 100 - 1],
        "max": values[-1],
    }


def _phase_stats(samples, phase):
    groups = {}
    for sample in samples:
        record = sample["phases"].get(phase)
        if record is not None:
            groups.setdefault(record["observer"], []).append(record["ms"])
    n = sum(map(len, groups.values()))
    # Additional counts and strata retain data without pooling distinct observation methods.
    single = _stats(next(iter(groups.values()))) if len(groups) == 1 else _stats([])
    return {
        **single, "n": n, "unobserved": len(samples) - n,
        "by_observer": {observer: _stats(groups[observer]) for observer in sorted(groups)},
    }


def _verification(samples, field):
    observations = Counter(sample[field] for sample in samples)
    return {"verified": observations[True], "failed": observations[False], "unknown": observations[None]}


def _group(samples, planned, state=None):
    count = len(samples)
    _require(count <= planned, "cohort exceeds its predeclared denominator")
    successes = [sample for sample in samples if sample["status"] == "success"]
    counts = Counter(sample["status"] for sample in samples)
    return {
        "planned": planned,
        "attempts": count,
        "missing": planned - count,
        "cold_worker_state": state,
        "statuses": {status: counts[status] for status in STATUSES},
        "failures": count - len(successes),
        "completion_rate_over_attempts": len(successes) / count if count else None,
        "http_429_rate_over_attempts": counts["http_429"] / count if count else None,
        "timeout_rate_over_attempts": counts["timeout"] / count if count else None,
        "duration_to_terminal_ms": _stats(sample["elapsed"]["ms"] for sample in samples),
        "duration_success_ms": _stats(sample["elapsed"]["ms"] for sample in successes),
        "persistence": _verification(samples, "persisted"),
        "isolation": _verification(samples, "isolation_verified"),
        "phases": {phase: _phase_stats(samples, phase) for phase in PHASES},
    }


def summarize(run):
    """Validate and summarize a single origin/profile/run. Missing samples stay missing."""
    keys = {"schema_version", "run_id", "profile_id", "origin", "unit", "clock", "observers", "design", "samples"}
    if isinstance(run, dict) and "terminal_method" in run:
        keys.add("terminal_method")
    _shape(
        run, keys,
        "invalid run fields",
    )
    _require(type(run["schema_version"]) is int and run["schema_version"] == 1, "unsupported schema version")
    _require(_identifier(run["run_id"]) and _identifier(run["profile_id"]), "invalid run or profile identifier")
    _require(run["origin"] in ("synthetic", "real"), "unknown run origin")
    _require(
        (run["clock"], run["unit"]) == ("monotonic", "ms"),
        "run clock and unit must be monotonic elapsed ms",
    )
    _require(isinstance(run["observers"], dict) and run["observers"], "expected explicit observers")
    for name, observer in run["observers"].items():
        _require(_identifier(name) and observer == OBSERVATION, "invalid observer clock or unit")
    method = run.get("terminal_method", "unspecified")
    _require(method in ("unspecified", "post_to_dom", "backend", "browser_submit_to_full_render"),
             "unknown terminal measurement method")
    browser_run = run["origin"] == "real" and method == "browser_submit_to_full_render"
    design = _design(run)
    _require(isinstance(run["samples"], list), "sample inventory must be an array")
    seen = set()
    state_refs = set()
    terminal_observers = set()
    groups = {cohort: [] for cohort in COHORTS}
    waves = {wave: [] for wave in design["waves"]}
    wave_accounts = {wave: set() for wave in waves}
    for sample in run["samples"]:
        _check_sample(sample, run, design)
        sample_id, cohort = sample["sample_id"], sample["cohort"]
        _require(sample_id not in seen, "duplicate sample identifier")
        seen.add(sample_id)
        terminal_observers.add(sample["elapsed"]["observer"])
        groups[cohort].append(sample)
        if cohort in ("cold", "warm"):
            reference = sample["worker_state_ref"]
            _require(reference not in state_refs, "duplicate worker state reference")
            state_refs.add(reference)
        elif cohort == "load":
            wave, account = sample["wave_id"], sample["account_id"]
            _require(account not in wave_accounts[wave], "duplicate account in a wave")
            wave_accounts[wave].add(account)
            waves[wave].append(sample)
    _require(len(terminal_observers) <= 1, "terminal duration uses mixed observers")
    targets = {"cold": design["cold"], "warm": design["warm"], "load": design["wave_size"] * len(waves)}
    cohorts = {cohort: _group(groups[cohort], targets[cohort], STATES[cohort]) for cohort in COHORTS}
    wave_reports = {wave: _group(rows, design["wave_size"]) for wave, rows in waves.items()}
    wave_coverage = {
        "planned": len(waves),
        "observed": sum(bool(rows) for rows in waves.values()),
        "complete": sum(report["missing"] == 0 for report in wave_reports.values()),
    }
    complete = all(cohorts[cohort]["missing"] == 0 for cohort in COHORTS) and (
        wave_coverage["complete"] == wave_coverage["planned"]
    )
    return {
        "schema_version": 1, "run_id": run["run_id"], "profile_id": run["profile_id"],
        "origin": run["origin"], "measurements_are_real": run["origin"] == "real",
        "clock": run["clock"], "unit": run["unit"],
        "observers": dict(run["observers"]),
        "terminal_observer": next(iter(terminal_observers), None),
        "cohorts": cohorts, "waves": wave_reports, "wave_coverage": wave_coverage,
        "all_samples_collected": complete,
        "reported_cold_max_over_attempts_ms": cohorts["cold"]["duration_to_terminal_ms"]["max"],
        "terminal_method": method,
        "cold_max_threshold_ms": 90_000 if browser_run else None,
        "single_user_p50_target_ms": 30_000 if browser_run else None,
        "scope": "measurement_summary",
        "limitations": [
            "Origin, terminal method, cold/warm and wave membership are input assertions. The summary does not authenticate telemetry or prove wave concurrency.",
            "Persistence and isolation summarize observed input assertions. Missing phases are null and phase values are not additive.",
            "A real-origin label, sample count or latency number alone does not establish acceptance.",
        ],
    }


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise LatencyError(f"invalid JSON constant {value}")


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="run JSON")
    parser.add_argument("--output", required=True, type=Path, help="new summary JSON")
    args = parser.parse_args(argv)
    raw = args.input.read_bytes()
    parsed = json.loads(raw, object_pairs_hook=_unique_json, parse_constant=_invalid_constant)
    report = summarize(parsed)
    report["input_sha256"] = sha256(raw).hexdigest()
    with NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False, dir=args.output.parent) as sink:
        temporary = Path(sink.name)
        try:
            json.dump(report, sink, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            sink.write("\n")
            sink.flush()
            os.fsync(sink.fileno())
        except BaseException:
            sink.close()
            temporary.unlink()
            raise
    try:
        os.link(temporary, args.output)
    finally:
        temporary.unlink()
    print(args.output)


if __name__ == "__main__":
    main()

import json
from pathlib import Path

import pytest

from research.v3.execution.latency import LatencyError, main, summarize


@pytest.fixture
def sample():
    common_origin = "browser-emulator"
    session = {
      "schema_version": 1,
      "run_id": "CPU-DEMO",
      "profile_id": "synthetic-ui",
      "origin": "synthetic",
      "unit": "ms",
      "clock": "monotonic",
      "observers": {common_origin: {"clock": "monotonic", "unit": "ms"}},
      "design": {"cold": 2, "warm": 1, "wave_size": 2, "waves": ["A", "B"]},
      "samples": [],
    }

    def row(sample_id, cohort, terminal_status, duration, **kwargs):
        base = {
          "sample_id": sample_id, "run_id": session["run_id"], "cohort": cohort,
          "origin": "synthetic", "wave_id": None, "account_id": f"acct-{sample_id}",
          "status": terminal_status, "persisted": None, "isolation_verified": None,
          "worker_state": {"cold": "scale_to_zero", "warm": "warm_ready", "load": None}[cohort],
          "worker_state_ref": {"cold": f"fixture-start-{sample_id}", "warm": f"fixture-ready-{sample_id}", "load": None}[cohort],
          "elapsed": {"observer": common_origin, "ms": duration},
          "phases": {},
        }
        return {**base, **kwargs}

    session["samples"] = [
        row("1", "cold", "success", 10, persisted=True, phases={"ttft_first_sse": {"observer": common_origin, "ms": 0}}),
        row("2", "cold", "timeout", 90),
        row("3", "warm", "success", 20, persisted=False),
        row("4", "load", "http_429", 40, wave_id="A", account_id="wave-acct-A"),
        row("5", "load", "success", 50, wave_id="A", account_id="wave-acct-B", persisted=True, isolation_verified=True),
        row("6", "load", "success", 60, wave_id="B", account_id="wave-acct-A", persisted=True, isolation_verified=False),
    ]
    return session


def test_failures_count_in_attempt_denominator_and_elapsed(sample):
    report = summarize(sample)
    cold = report["cohorts"]["cold"]
    assert cold["attempts"] == cold["planned"] == 2
    assert cold["failures"] == 1
    assert cold["statuses"]["timeout"] == 1
    assert cold["duration_to_terminal_ms"] == {"n": 2, "p50": 50, "p95": 90, "max": 90}
    assert cold["duration_success_ms"]["max"] == 10
    assert cold["phases"]["ttft_first_sse"]["p50"] == 0
    assert cold["phases"]["ttft_first_sse"]["unobserved"] == 1
    assert cold["phases"]["ttft_first_token"]["unobserved"] == 2
    assert cold["phases"]["ttft_first_token"]["p50"] is None
    assert report["measurements_are_real"] is False


def test_incomplete_waves_are_visible_and_isolation_is_separate(sample):
    report = summarize(sample)
    assert report["cohorts"]["load"]["statuses"]["http_429"] == 1
    assert report["wave_coverage"] == {"planned": 2, "observed": 2, "complete": 1}
    assert report["waves"]["B"]["missing"] == 1
    assert report["waves"]["B"]["persistence"]["verified"] == 1
    assert report["waves"]["B"]["isolation"]["failed"] == 1
    assert report["waves"]["A"]["persistence"]["unknown"] == 1
    assert report["waves"]["A"]["cold_worker_state"] is None
    assert report["all_samples_collected"] is False


def test_rejects_duplicate_sample_ids_and_load_accounts(sample):
    sample["samples"][1]["sample_id"] = sample["samples"][0]["sample_id"]
    with pytest.raises(LatencyError, match="duplicate sample"):
        summarize(sample)
    sample["samples"][1]["sample_id"] = "2"
    sample["samples"][4]["account_id"] = sample["samples"][3]["account_id"]
    with pytest.raises(LatencyError, match="duplicate account"):
        summarize(sample)


def test_real_requires_planned_counts_and_valid_state_references(sample):
    sample["origin"] = "real"
    for row in sample["samples"]:
        row["origin"] = "real"
    with pytest.raises(LatencyError, match="real protocol"):
        summarize(sample)
    sample["design"] = {"cold": 20, "warm": 20, "wave_size": 10, "waves": list("ABCDE")}
    with pytest.raises(LatencyError, match="state reference"):
        summarize(sample)
    sample["origin"] = "synthetic"
    for row in sample["samples"]:
        row["origin"] = "synthetic"
    sample["samples"][0]["worker_state"] = "warm_ready"
    with pytest.raises(LatencyError, match="worker state"):
        summarize(sample)


@pytest.mark.parametrize("field,value,pattern", [
    ("origin", "real", "sample origin"),
    ("run_id", "OTHER", "sample run"),
    ("status", "successful", "status"),
    ("elapsed", {"observer": "rogue-clock", "ms": 5}, "observer"),
    ("elapsed", {"observer": "browser-emulator", "ms": float("nan")}, "duration"),
    ("elapsed", {"observer": "browser-emulator", "ms": True}, "duration"),
])
def test_origin_clock_duration_and_status_are_validated(sample, field, value, pattern):
    sample["samples"][0][field] = value
    with pytest.raises(LatencyError, match=pattern):
        summarize(sample)


def test_missing_phases_and_cross_clock_order(sample):
    row = sample["samples"][0]
    sample["observers"]["server-emulator"] = {"clock": "monotonic", "unit": "ms"}
    row["phases"]["ttft_first_sse"]["ms"] = 7
    row["phases"]["ttft_first_token"] = {"observer": "server-emulator", "ms": 5}
    report = summarize(sample)
    assert report["cohorts"]["cold"]["phases"]["ttft_first_token"]["p50"] == 5
    row["phases"]["ttft_first_token"]["observer"] = "browser-emulator"
    with pytest.raises(LatencyError, match="phase order"):
        summarize(sample)
    row["phases"]["ttft_first_token"] = None
    report = summarize(sample)
    assert report["cohorts"]["cold"]["phases"]["ttft_first_token"]["p50"] is None


def test_unknown_units_or_undeclared_wave_rejected(sample):
    sample["observers"]["browser-emulator"]["unit"] = "ns"
    with pytest.raises(LatencyError, match="unit"):
        summarize(sample)
    sample["observers"]["browser-emulator"]["unit"] = "ms"
    sample["samples"][5]["wave_id"] = "X"
    with pytest.raises(LatencyError, match="wave"):
        summarize(sample)


def test_cli_pins_exact_input_and_is_replay_safe(tmp_path: Path, sample):
    source = tmp_path / "run.json"
    report = tmp_path / "summary.json"
    source.write_text(json.dumps(sample), encoding="utf-8")
    main(["--input", str(source), "--output", str(report)])
    after = report.read_bytes()
    assert len(json.loads(after)["input_sha256"]) == 64
    with pytest.raises(FileExistsError):
        main(["--input", str(source), "--output", str(report)])
    assert report.read_bytes() == after


def test_gpu_allocation_weights_retrieval_and_prompt_are_distinct(sample):
    timings = {"gpu_allocation": 4, "weight_load": 3, "retrieval": 2, "prompt_processing": 1}
    sample["samples"][0]["phases"].update({
        key: {"observer": "browser-emulator", "ms": ms} for key, ms in timings.items()
    })
    report = summarize(sample)
    for phase, value in timings.items():
        observed = report["cohorts"]["cold"]["phases"][phase]
        assert observed["n"] == observed["unobserved"] == 1
        assert observed["max"] == value


def test_warm_state_reference_cannot_reuse_cold_proof(sample):
    sample["samples"][2]["worker_state_ref"] = sample["samples"][0]["worker_state_ref"]
    with pytest.raises(LatencyError, match="state reference"):
        summarize(sample)


def test_synthetic_browser_only_profile_preserves_unmeasured_cohorts(sample):
    sample["samples"] = sample["samples"][3:]
    sample["design"].update(cold=0, warm=0)
    report = summarize(sample)
    assert report["cohorts"]["cold"]["planned"] == 0
    assert report["reported_cold_max_over_attempts_ms"] is None
    assert report["cohorts"]["warm"]["duration_to_terminal_ms"]["p50"] is None
    sample["design"]["cold"] = False
    with pytest.raises(LatencyError):
        summarize(sample)


def test_only_submit_to_full_render_can_be_compared_to_cold_goal(sample):
    report = summarize(sample)
    assert report["cold_max_threshold_ms"] is None
    assert report["single_user_p50_target_ms"] is None
    sample["terminal_method"] = "post_to_dom"
    assert summarize(sample)["cold_max_threshold_ms"] is None
    sample["terminal_method"] = "browser_submit_to_full_render"
    assert summarize(sample)["cold_max_threshold_ms"] is None
    sample["terminal_method"] = "wrong"
    with pytest.raises(LatencyError):
        summarize(sample)
    sample["terminal_method"] = "browser_submit_to_full_render"
    sample["design"] = {"cold": 20, "warm": 20, "wave_size": 10, "waves": list("ABCDE")}
    sample["origin"] = "real"
    for idx, row in enumerate(sample["samples"]):
        row["origin"] = "real"
        if row["cohort"] != "load":
            row["worker_state_ref"] = f"{idx+1:064x}"
    report = summarize(sample)
    assert report["cold_max_threshold_ms"] == 90000
    assert report["single_user_p50_target_ms"] == 30000
    assert report["all_samples_collected"] is False

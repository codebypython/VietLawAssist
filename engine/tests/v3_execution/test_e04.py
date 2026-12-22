"""E04 checks that the CPU gate cannot be satisfied by a partial run."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from research.v3.execution.rehearsal import CASES, summarize, run_simulation, check_results


def sample():
    return {"arms": {arm: {"resume_matches_uninterrupted": True, "isolated_resume": True,
                          "next_step_loss_relative_error": 0.0} for arm in ("C3", "C4")},
            "gpu_steps": 0, "scope": {"target_tokens_lost": 0, "rows": 16, "rejected": 0}}


def test_coverage_rejects_skips_and_incomplete_cases(tmp_path):
    path = tmp_path / "result.xml"
    for body in ("", '<testcase name="unrelated"/>', '<testcase name="ok"><skipped/></testcase>',
                 '<testcase name="ok"><failure/></testcase>'):
        path.write_text("<testsuite>" + body + "</testsuite>", encoding="utf-8")
        with pytest.raises(ValueError):
            check_results(path, list(CASES))


def test_acceptance_keys_are_locked():
    assert len(CASES) == 17
    with pytest.raises(ValueError):
        check_results(Path("unused"), list(CASES)[:-1])


def test_cost_quota_and_revocation(tmp_path):
    report = run_simulation(tmp_path)
    assert report["simulation"] and report["revoked_stopped"]
    assert report["missing_cap_rejected"] and report["contention_blocked"]
    assert report["release_confirmed"] and report["real_jobs"] == 0


def test_restore_both_arms_and_reject_loss(tmp_path, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    dest = tmp_path / "sft"
    subprocess.run([sys.executable, "-B", "-m", "VietLawAssist_Cloud_V2.training.v3.dry_run",
                    "--output-dir", str(dest)], check=True, capture_output=True)
    raw = json.loads((dest / "training-dry-run.json").read_bytes())
    assert summarize(raw)["paired_rows"] == 16
    for arm in ("C3", "C4"):
        data = sample()
        data["arms"][arm]["next_step_loss_relative_error"] = .002
        with pytest.raises(ValueError):
            summarize(data)
    raw["scope"]["target_tokens_lost"] = 1
    with pytest.raises(ValueError):
        summarize(raw)


def test_runner_lock_rejects_byte_change_and_ignores_unrelated_files(tmp_path):
    from research.v3.execution.rehearsal import capture, verify_inputs

    source = tmp_path / "source.py"
    source.write_text("one", encoding="utf8")
    locked = capture(tmp_path, ["source.py"])
    (tmp_path / "other.py").write_text("extra", encoding="utf8")
    verify_inputs(tmp_path, locked)
    source.write_text("two", encoding="utf8")
    with pytest.raises(ValueError):
        verify_inputs(tmp_path, locked)

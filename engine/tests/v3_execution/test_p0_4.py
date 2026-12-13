from pathlib import Path

import pytest

from research.v3.execution import legacy


def test_normalizes_historical_count_summaries():
    assert legacy.parse_counts("5 failed, 21 passed, 1 deselected in 20.84s") == {
        "failed": 5, "passed": 21, "deselected": 1
    }
    assert legacy.parse_counts("6 failed in 7.75s") == {"failed": 6}
    with pytest.raises(ValueError, match="malformed"):
        legacy.parse_counts("complete")
    with pytest.raises(ValueError, match="duplicate"):
        legacy.parse_counts("5 failed, 6 failed")


def test_rejects_missing_failure_nodes_in_a_completed_suite():
    raw = {"exit": 1, "summary": "2 failed", "failed": ["FAILED path.py::test_first"],
           "sha": "0" * 40, "log_sha256": "0" * 64, "targets": ["path.py"]}
    with pytest.raises(ValueError, match="expects 2"):
        legacy.collect_run("fixture-suite", raw, fixtures={}, input_name="experiment.json")


def test_records_timeout_without_inventing_results():
    raw = {"exit": 124, "command": ["python", "-m", "pytest"], "seconds": 330.05,
           "sha256": "0" * 64}
    run = legacy.collect_run("engine", raw, fixtures={}, input_name="experiment.json")
    assert run["state"] == "TIMEOUT"
    assert run["counts"] is None
    assert run["seconds"] == 330.05
    assert run["failed_nodes"] == []


def test_legacy_source_assets_are_anchored_without_reading_content():
    repo = Path(__file__).resolve().parents[3]
    archives = legacy.archive_inventory(repo)
    assert "academic_governance/notebooks/03_qlora_vietlaw_15k_7b_stage1.ipynb" in archives
    assert "academic_governance/notebooks/03_qlora_vietlaw_15k_3b_stage1.ipynb" in archives
    assert "engine/tests/test_enterprise_webapp_services.py" in archives
    assert all(len(row["git_object"]) == 40 for row in archives.values())

"""No D80 or real-worker claim can follow from browser fixtures."""
from research.v3.execution.preconditions import missing_release


def test_dev_unavailable(tmp_path):
    row = missing_release(tmp_path, "DEV")
    assert row["state"] == "BLOCKED"
    assert row["ack"] is False and row["jobs"] == 0
    assert set(row["required"]) >= {"K09", "rights", "gpu", "meter"}
    assert row["load"] == dict(cold=0, warm=0, bursts=0)


def test_dev_pending_requires_independent_review(tmp_path):
    import pytest

    (tmp_path / "03-knowledge/releases/dev/dev_001").mkdir(parents=True)
    with pytest.raises(ValueError, match="inspect"):
        missing_release(tmp_path, "DEV")

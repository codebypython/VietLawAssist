"""V1 acceptance has no GPU, V2 or E05 dependency."""
from research.v3.execution.preconditions import missing_release


def test_await_v1_without_opening_other_datasets(tmp_path):
    (tmp_path / "03-knowledge/releases/v2/v2_001").mkdir(parents=True)
    report = missing_release(tmp_path, "V1")
    assert report["state"] == "BLOCKED" and report["ack"] is False
    assert report["required"] == ["K12"]
    assert not (tmp_path / "04-execution").exists()


def test_only_publisher_event_needs_review(tmp_path):
    import pytest

    (tmp_path / "coordination/03/events/v1_001").mkdir(parents=True)
    with pytest.raises(ValueError, match="inspect"):
        missing_release(tmp_path, "V1")

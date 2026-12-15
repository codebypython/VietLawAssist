import pytest

from research.v3.unified.exam_dev_route import compare_routes


def test_scoring_requires_exact_order_and_keeps_operating_scope():
    cases = [{"id": "mixed", "demands": [
        {"mode": "QPPL_STRUCTURE", "label": "1"}, {"mode": "CIVIL_INHERIT", "label": "2"},
    ]}, {"id": "single", "demands": [{"mode": "CIVIL_INHERIT", "label": "a"}]}]
    rows = [{"id": "mixed", "modes": ["CIVIL_INHERIT", "QPPL_STRUCTURE"], "labels": ["1", "2"]},
            {"id": "single", "modes": ["CIVIL_INHERIT"]}]
    result = compare_routes(cases, rows)
    assert result["case_count"] == 2
    assert result["exact_counts"] == 2
    assert result["exact_modes"] == 1
    assert result["exact_labels"] == result["label_observation_count"] == 1
    assert result["acceptance_evidence"] is False


def test_scoring_rejects_duplicate_missing_or_extra_runtime_rows():
    cases = [{"id": "one", "demands": [{"mode": "CIVIL_INHERIT", "label": "a"}]}]
    known = {"id": "one", "modes": ["CIVIL_INHERIT"]}
    unexpected = {"id": "another", "modes": ["CIVIL_INHERIT"]}
    with pytest.raises(ValueError, match="duplicate"):
        compare_routes(cases, [known, known])
    with pytest.raises(ValueError, match="missing"):
        compare_routes(cases, [])
    with pytest.raises(ValueError, match="unexpected"):
        compare_routes(cases, [known, unexpected])

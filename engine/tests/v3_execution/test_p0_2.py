"""Metadata-only quarantine. No holdout, answer key or solver is opened."""
import pytest

from research.v3.execution.preconditions import quarantine


def test_two_failures_at_both_shas():
    from research.v3.execution.evidence import FOUNDATION

    base = "4a366391c89bfc61ef4bcbc5906dac3357c23413"
    names = ["test_inheritance_parent_and_named_heir_extraction_on_holdout_cases",
             "test_v22_prompt_hygiene_and_v3_task_a_slot_schemas"]
    history = {rev: ["file.py::" + name for name in names] for rev in (base, FOUNDATION)}
    report = quarantine(history, "a" * 64)
    assert len(report["failed_nodes"]) == 2
    assert not report["automatic_labels"] and not report["holdout_opened"]
    assert report["state"] == "QUARANTINED"
    history[base].pop()
    with pytest.raises(ValueError):
        quarantine(history, "a" * 64)

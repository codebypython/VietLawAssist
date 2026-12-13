"""Only the final accepted text counts as a model answer in browser measurements."""

from pathlib import Path

import pytest


def test_model_answer_accounting(monkeypatch):
    tests = (
        Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/frontend/tests"
    )
    monkeypatch.syspath_prepend(str(tests))
    from model_measurement import classify

    good = dict(
        model_attempted=True,
        raw_llm_used=True,
        model_fallback=False,
        outcome="answer",
        answer_source="llm",
    )
    assert classify(good, 1) == "model"
    assert classify(dict(good, answer_source="llm_repaired"), 2) == "model"
    fallback = dict(
        good,
        answer_source="symbolic",
        model_fallback=True,
        model_fallback_reason="rejected",
    )
    assert classify(fallback, 2) == "fallback"
    assert (
        classify(dict(fallback, raw_llm_used=False, model_fallback_reason="timeout"), 1)
        == "fallback"
    )
    assert (
        classify(dict(good, outcome="error", answer_source="unavailable"), 1)
        == "unanswered"
    )
    for changed, calls in [
        ({}, 0),
        ({"model_attempted": False}, 1),
        ({"model_fallback": True}, 1),
        ({"answer_source": "evidence_rule"}, 1),
        ({"raw_llm_used": False}, 1),
        ({"final_provenance": {"answer_source": "symbolic"}}, 1),
    ]:
        with pytest.raises(AssertionError):
            classify({**good, **changed}, calls)

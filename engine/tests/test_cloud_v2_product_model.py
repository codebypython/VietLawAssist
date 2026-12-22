"""Exercise the same checks that guard local browser delivery reports."""

from copy import deepcopy
import json
from pathlib import Path

import pytest


@pytest.fixture
def measure(monkeypatch):
    tests = (
        Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/frontend/tests"
    )
    monkeypatch.syspath_prepend(str(tests))
    import model_measurement

    return model_measurement


def sample(**overrides):
    meta = dict(
        turn_id=2,
        model_attempted=True,
        raw_llm_used=True,
        model_fallback=False,
        model_fallback_reason=None,
        outcome="answer",
        answer_source="llm",
        finish_reason="stop",
    )
    meta.update(overrides)
    meta["final_provenance"] = dict(
        session_id="example",
        user_turn_id=1,
        assistant_turn_id=2,
        **{
            k: meta[k]
            for k in (
                "model_attempted",
                "model_fallback",
                "model_fallback_reason",
                "answer_source",
            )
        },
    )
    return meta


def test_model_answer_accounting(measure):
    classify = measure.classify
    assert classify(sample(), 1) == "model"
    assert classify(sample(answer_source="llm_repaired"), 2) == "model"
    fallback = dict(answer_source="symbolic", model_fallback=True)
    assert (
        classify(sample(**fallback, model_fallback_reason="rejected"), 2) == "fallback"
    )
    assert (
        classify(
            sample(**fallback, raw_llm_used=False, model_fallback_reason="timeout"), 1
        )
        == "fallback"
    )
    assert (
        classify(sample(outcome="error", answer_source="unavailable"), 1)
        == "unanswered"
    )
    assert (
        classify(sample(outcome="fallback", answer_source="evidence_only"), 1)
        == "evidence_only"
    )
    assert (
        classify(
            sample(
                model_attempted=False,
                raw_llm_used=False,
                outcome="abstain",
                answer_source="retrieval_abstain",
            ),
            0,
        )
        == "unanswered"
    )
    for changed, calls in [
        ({}, 0),
        ({"model_attempted": False}, 1),
        ({"model_fallback": True}, 1),
        ({"answer_source": "evidence_rule"}, 1),
        ({"raw_llm_used": False}, 1),
        ({"finish_reason": "length"}, 1),
        ({"answer_source": "llm_repaired"}, 1),
    ]:
        with pytest.raises(AssertionError):
            classify(sample(**changed), calls)


def test_require_final_attribution(measure):
    for key in [
        "answer_source",
        "model_attempted",
        "model_fallback",
        "model_fallback_reason",
        "user_turn_id",
        "assistant_turn_id",
    ]:
        bad = sample()
        del bad["final_provenance"][key]
        with pytest.raises(AssertionError):
            measure.classify(bad, 1)
    for update in [
        {"answer_source": "symbolic"},
        {"assistant_turn_id": 5},
        {"user_turn_id": 2},
        {"model_attempted": 1},
    ]:
        bad = sample()
        bad["final_provenance"].update(update)
        with pytest.raises(AssertionError):
            measure.classify(bad, 1)
    for bad in [None, {}, {"answer_source": "llm"}]:
        with pytest.raises(AssertionError):
            measure.classify(dict(sample(), final_provenance=bad), 1)


def test_atomic_delivery_and_history(measure):
    meta = sample()
    text = "## Đầu bài\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n**Đủ phần cuối.**"

    def frame(kind, **fields):
        return (
            "data: "
            + json.dumps(dict(type=kind, **fields), ensure_ascii=False)
            + "\n\n"
        )

    start = frame("provenance", data={"session_id": "example", "answer_source": "llm"})
    body = frame("answer", content=text)
    info = frame("telemetry", data=meta)
    done = "data: [DONE]\n\n"
    payload = start + ": pending\n\n" + body + info + done
    assert measure.parse_stream(payload.replace("\n", "\r\n")) == (text, meta)
    for bad in [
        payload[: -len(done)],
        payload + done,
        payload + info,
        payload + body,
        start + body + body + info + done,
        start + body + info + info + done,
        start + info + done,
        start + body + done,
        payload.rstrip(),
        start + frame("answer", content="") + info + done,
        start + body + done + info,
        payload.replace("example", "other", 1),
    ]:
        with pytest.raises(AssertionError):
            measure.parse_stream(bad)
    empty = sample(answer_source="unavailable", outcome="error")
    assert measure.parse_stream(
        start + frame("answer", content="") + frame("telemetry", data=empty) + done
    ) == ("", empty)
    turn = dict(user_turn_id=1, state="complete", answer=text, telemetry=deepcopy(meta))
    history = dict(id=1, last_turn_id=2, session_id="example", turns=[turn])
    measure.check_saved(history, text, meta)
    for change in [
        {"answer": text[:-10]},
        {"user_turn_id": 3},
        {"state": "interrupted"},
        {"telemetry": sample(turn_id=4)},
        {"telemetry": sample(answer_source="symbolic")},
        {"telemetry": dict(sample(), final_provenance={})},
    ]:
        with pytest.raises(AssertionError):
            measure.check_saved(dict(history, turns=[{**turn, **change}]), text, meta)
    for change in [
        {"last_turn_id": 3},
        {"session_id": "other"},
        {"turns": []},
        {"turns": [turn, turn]},
    ]:
        with pytest.raises(AssertionError):
            measure.check_saved({**history, **change}, text, meta)


def test_delivery_windows_and_worker_origin(measure):
    times = {"visible": 30000, "complete": 90000}
    for kind in ["model", "fallback"]:
        row = measure.timing(kind, times)
        assert row["first_30s"] and row["complete_90s"] and row["complete_ms"] == 90000
        assert not measure.timing(kind, {**times, "complete": 90001})["complete_90s"]
        assert not measure.timing(kind, {**times, "visible": 30001})["first_30s"]
    for kind in ["evidence_only", "unanswered"]:
        assert not measure.timing(kind, times)["complete_90s"]
        assert not measure.timing(kind, times)["first_30s"]
    assert measure.timing("unanswered", {})["visible_ms"] is None
    for invalid in [
        {},
        {"visible": 1},
        {"visible": -1, "complete": 1},
        {"visible": 2, "complete": 1},
        {"visible": 1, "complete": float("inf")},
    ]:
        with pytest.raises(AssertionError):
            measure.timing("model", invalid)
    assert measure.worker_origin(True) == "simulated"
    assert measure.worker_origin(False) == measure.worker_origin() == "unverified"


def test_source_list_from_truncated_generation_is_not_a_success(measure):
    for state in ["truncated", "empty", "error"]:
        meta = sample(answer_source="evidence_only", outcome=state)
        assert measure.classify(meta, 1) == "unanswered"
    with pytest.raises(AssertionError):
        measure.classify(
            sample(
                answer_source="llm",
                outcome="answer",
                model_attempted=False,
                raw_llm_used=False,
            ),
            0,
        )


def test_cut_or_changed_render_is_rejected(measure):
    text = "### Ví dụ\n\n| Nguồn | Tiền |\n| --- | --- |\n| Điều 651 | 25 |\n\n**Kết luận hợp lệ.**"
    visible = "Ví dụ\nNguồn\tTiền\nĐiều 651 ⁽2⁾\t25\nKết luận hợp lệ."
    measure.check_text(text, visible)
    for invalid in [
        visible[:-6],
        visible.replace("25", "26"),
        visible.replace("651", "65"),
        visible + "\ufffd",
    ]:
        with pytest.raises(AssertionError):
            measure.check_text(text, invalid)

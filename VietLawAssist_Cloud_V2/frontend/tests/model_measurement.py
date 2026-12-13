"""Attribute browser measurements without storing model input or output."""

MODEL = {
    "llm": "Mô hình soạn lời giải",
    "llm_repaired": "Mô hình soạn và hiệu chỉnh lời giải",
}
RULES = {"symbolic", "evidence_rule"}
REASONS = {"unavailable", "timeout", "rejected", "empty", "incomplete"}


def classify(meta, calls):
    """Count a delivered model answer only with both upstream and final evidence."""
    final = meta.get("final_provenance") or {}
    for key in (
        "answer_source",
        "model_attempted",
        "model_fallback",
        "model_fallback_reason",
    ):
        if key in meta and key in final:
            assert meta[key] == final[key], key
    source = meta.get("answer_source")
    assert meta.get("model_attempted") is True and calls > 0, "Skipped model"
    if meta.get("model_fallback") is True:
        assert source in RULES and meta.get("model_fallback_reason") in REASONS
        assert meta.get("outcome") in {"answer", "fallback"}
        return "fallback"
    assert meta.get("model_fallback") is False
    if meta.get("outcome") != "answer":
        return "unanswered"
    assert source in MODEL and meta.get("raw_llm_used") is True
    assert not meta.get("model_fallback_reason")
    return "model"

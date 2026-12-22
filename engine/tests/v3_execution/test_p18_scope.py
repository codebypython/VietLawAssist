from pathlib import Path

import pytest

from research.v3.execution import p18_scope


def test_synthetic_queries_and_ids_are_unique():
    assert len(p18_scope.PROBES) >= 10
    assert len({q.id for q in p18_scope.PROBES}) == len(p18_scope.PROBES)
    assert len({q.query for q in p18_scope.PROBES}) == len(p18_scope.PROBES)


def test_full_retention_is_required_for_mixed_text():
    probe = p18_scope.Probe("TEST", "mixed", "Giải thích A. Viết bài hát.", "Giải thích A")
    assert p18_scope.observe(probe, {"kind": "off_topic", "legal_query": None})["observation"] == "mixed_refused"
    assert p18_scope.observe(probe, {"kind": "mixed", "legal_query": "Giải thích"})["observation"] == "mixed_segment_changed"
    assert p18_scope.observe(probe, {"kind": "mixed", "legal_query": "Giải thích A."})["observation"] == "mixed_segment_retained"


def test_theory_refusal_has_separate_outcome_from_negative_control():
    probe = p18_scope.Probe("TEST", "theory", "Câu hỏi tổng hợp tự soạn?")
    assert p18_scope.observe(probe, {"kind": "off_topic", "legal_query": None})["observation"] == "theory_refused"
    negative = p18_scope.Probe("NEG", "outside", "Hãy dự báo mưa.")
    assert p18_scope.observe(negative, {"kind": "off_topic", "legal_query": None})["observation"] == "outside_refused"


def test_rejects_altered_scope_source_before_execution(tmp_path: Path):
    (tmp_path / "scope.py").write_bytes(b"unexpected source")
    with pytest.raises(ValueError, match="source hash mismatch"):
        p18_scope.read_pinned_files(tmp_path, {"scope.py": "0" * 64})


def test_suspicious_path_rejected_before_reading(tmp_path):
    with pytest.raises(ValueError, match="unsafe source path"):
        p18_scope.read_pinned_files(tmp_path, {"../scope.py": "0" * 64})

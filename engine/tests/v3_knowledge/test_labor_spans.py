"""Regression checks for the official, quarantined Article 112 comparison."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge import labor_spans as spans

WORKSPACE = Path(__file__).resolve().parents[3]


def test_point_label_delta_requires_an_equal_body():
    official = spans._units("1. Introduction\nđ) Public holiday")
    duplicate = spans._units("1. Introduction\ne) Public holiday")
    other = spans._units("1. Introduction\ne) Some other holiday")
    assert spans._classify(duplicate[1], official[1]) == "DIFF_LABEL_ONLY"
    assert spans._classify(other[1], official[1]) == "DIFF_CONTENT"
    assert spans._classify(None, official[1]) == "MISSING_PARAGRAPH"
    assert spans._classify(official[1], official[1]) == "MATCH_NFC_WHITESPACE"


def test_offsets_count_unicode_codepoints_and_utf8_separately():
    body = "1. Dẫn\nđ) Ngày nghỉ\n2. Khác"
    for part, line in zip(spans._units(body), body.split("\n"), strict=True):
        where = part["extent"]
        assert body[where["start_cp"]:where["end_cp"]] == line
        assert body.encode()[where["start_utf8"]:where["end_utf8"]] == line.encode()
        assert part["normalized_sha256"] == sha256(line.encode()).hexdigest()
    point = spans._units(body)[1]
    assert point["label"] == "đ"
    assert point["payload_sha256"] == sha256("Ngày nghỉ".encode()).hexdigest()


def test_rejects_missing_and_misplaced_labels():
    with pytest.raises(ValueError):
        spans._units("1. Introduction\ntext without an explicit point label")
    with pytest.raises(ValueError):
        spans._units("a) A point at the start")


def test_reference_metadata_requires_the_independent_pin(tmp_path):
    file = tmp_path / "reference.json"
    file.write_bytes(b'{"tampered": true}')
    with pytest.raises(ValueError, match="pinned labor metadata changed"):
        spans._reference(tmp_path, "reference.json")


def test_authoritative_comparison_uses_all_nine_official_paragraphs(monkeypatch):
    setting = os.environ.get("VLA_K05_HOME")
    if not setting:
        pytest.skip("pinned owner-03 source snapshots are required")
    knowledge = Path(setting)

    def refuse_network(*args, **kwargs):
        raise AssertionError("verification attempted an HTTP request")

    monkeypatch.setattr(spans.special_laws, "download", refuse_network)
    report = spans.verify(knowledge, WORKSPACE)
    snapshot = knowledge / "evidence/sources-017/labor/audit.json"
    assert report == json.loads(snapshot.read_text(encoding="utf-8"))
    assert report["article_id"] == "F-STATUTES:BLLD2019:112"
    assert report["edition"] == "45/2019/QH14"
    assert report["status"] == "QUARANTINED"
    assert report["heading"]["comparison"] == "DIFF_CONTENT"
    assert report["body"]["comparison"] == "DIFF_CONTENT"
    assert report["body"]["label_corrected_prefix_matches"]
    assert not report["body"]["label_corrected_article_matches"]
    assert report["counts"] == {
        "official_paragraphs": 9, "inherited_paragraphs": 7, "exact_paragraphs": 6,
        "label_only_differences": 1, "content_differences": 0, "missing_paragraphs": 2,
    }
    rows = report["paragraphs"]
    assert [row["official"]["document_ordinal"] for row in rows] == list(range(661, 670))
    assert [row["official"]["clause"] for row in rows] == ["1"] * 7 + ["2", "3"]
    assert rows[5]["inherited"]["label"] == "e" and rows[5]["official"]["label"] == "đ"
    assert rows[5]["inherited"]["label_extent"]["start_cp"] == 297
    assert rows[5]["official"]["payload_sha256"] == rows[5]["inherited"]["payload_sha256"]
    assert rows[6]["inherited"]["label"] == rows[6]["official"]["label"] == "e"
    assert rows[6]["inherited"]["label_extent"]["start_cp"] == 384
    assert [row["comparison"] for row in rows[7:]] == ["MISSING_PARAGRAPH"] * 2
    assert all(row["inherited"] is None for row in rows[7:])
    assert not report["human_verified"] and not report["citation_allowed"] and not report["release_eligible"]
    encoded = json.dumps(report, ensure_ascii=False)
    assert all(key not in encoded for key in ('"raw"', '"text"', '"full_text"', '"excerpt"'))

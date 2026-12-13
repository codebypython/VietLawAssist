from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge import labor_structure as labor
from research.v3.knowledge import legal, official

SAMPLE = "1. Intro\n  a) A\nb) B\nc) C\nd) D\ne) E\ne) F"


def test_repair_proposal_keeps_coordinates_and_unchanged_literal():
    report = labor._proposal(SAMPLE, "0" * 64)
    source = report["observed"]
    assert [x["point"] for x in source] == ["a", "b", "c", "d", "e", "e"]
    first, second = source[-2:]
    assert first["ordinal"] == 6 and second["ordinal"] == 7
    assert first["label_extent"]["start_cp"] < second["label_extent"]["start_cp"]
    start = first["label_extent"]["start_cp"]
    end = first["label_extent"]["end_cp"]
    repair = report["diff"]
    assert repair["before"] == first
    assert repair["after"]["ordinal"] == first["ordinal"]
    assert repair["after"]["point"] == "\u0111"
    assert repair["after"]["body_sha256"] == first["body_sha256"]
    assert repair["after"]["label_extent"]["start_cp"] == start
    assert repair["after"]["label_extent"]["end_cp"] == end
    assert repair["after"]["label_extent"]["end_utf8"] == first["label_extent"]["end_utf8"] + 1
    assert report["untouched_duplicate"] == second
    assert report["article_before"]["raw_sha256"] == sha256(SAMPLE.encode()).hexdigest()
    assert report["article_after"]["codepoints"] == len(SAMPLE)
    assert report["article_after"]["bytes"] == len(SAMPLE.encode()) + 1
    assert not report["candidate_matches_official_body"]
    assert not report["applied"]
    assert not report["citation_allowed"]
    assert not report["release_eligible"]
    with pytest.raises(ValueError, match="duplicate structure label"):
        legal.parse_structure(SAMPLE)


@pytest.mark.parametrize(
    "raw",
    [
        SAMPLE.replace("e) E", "\u0111) E"),
        SAMPLE.replace("e) F", "d) F"),
        SAMPLE + "\n2. New clause",
        SAMPLE.replace("e) E", "e)E"),
        SAMPLE.replace("b) B", "a) B"),
    ],
)
def test_unexpected_structures_are_rejected(raw):
    with pytest.raises(ValueError, match="unexpected BLLD2019:112 structure"):
        labor._proposal(raw, "0" * 64)


def test_even_a_body_hash_match_does_not_admit_the_candidate():
    candidate = SAMPLE.replace("e) E", "\u0111) E")
    pin = official.evidence_hash(official.nfc_spaces(candidate))
    report = labor._proposal(SAMPLE, pin)
    assert report["candidate_matches_official_body"]
    assert not report["citation_allowed"]
    assert not report["release_eligible"]
    assert not report["applied"]


def test_changed_pin_fails_before_decoding(tmp_path):
    path = tmp_path / "audit.json"
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="pinned labor metadata changed"):
        labor._pinned_json(tmp_path, "audit.json", "0" * 64)


def test_live_snapshots_are_metadata_only_and_reproducible():
    home = os.environ.get("VLA_LABOR_AUDIT_HOME") or os.environ.get("VLA_K05_HOME")
    if not home:
        pytest.skip("local pinned owner-03 snapshots are required")
    workspace = Path(__file__).resolve().parents[3]
    result = labor.assemble(Path(home), workspace)
    assert result == labor.assemble(Path(home), workspace)
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, sort_keys=True)
    assert json.loads(encoded) == result
    assert result["article_id"] == "F-STATUTES:BLLD2019:112"
    assert result["inherited"]["P18"]["present"] is False
    assert result["inherited"]["F-STATUTES"]["structure_status"] == "AMBIGUOUS_STRUCTURE"
    assert result["inherited"]["F-STATUTES"]["gate"] == "PENDING_REVIEW"
    assert result["official"]["body_comparison"] == "DIFF_CONTENT"
    assert result["official"]["heading_comparison"] == "DIFF_CONTENT"
    assert len(result["official"]["paragraphs"]) == 9
    proposal = result["proposal"]
    assert proposal["diff"]["before"]["label_extent"]["start_cp"] == 297
    assert proposal["untouched_duplicate"]["label_extent"]["start_cp"] == 384
    assert proposal["article_before"]["canonical_sha256"] == result["official"]["seed_body_sha256"]
    assert proposal["article_after"]["canonical_sha256"] != result["official"]["official_body_sha256"]
    assert not proposal["applied"] and not result["citation_allowed"]
    assert result["status"] == "QUARANTINED"
    assert not result["human_verified"] and not result["release_eligible"]
    assert all(key not in encoded for key in ('"raw"', '"full_text"', '"excerpt"'))

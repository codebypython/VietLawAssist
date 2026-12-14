"""Verify official extents and tamper checks for Penal Code Article 14."""

from copy import deepcopy
import os
from pathlib import Path

import pytest

from research.v3.knowledge import official, penal_spans as spans, recovery


def test_disputed_clause_has_one_localized_replacement():
    current = "1. Quy định thử nghiệm có tài liệu mới tại Điều 901."
    seed = current.replace("tài liệu mới", "bản nháp")
    diff = spans.clause_difference(current, seed)
    assert diff["status"] == "DIFF_CONTENT"
    assert diff["changed_words"]["candidate_count"] == 2
    assert diff["changed_words"]["official_count"] == 3
    assert diff["changed_words"]["candidate_sha256"] == official.evidence_hash("bản nháp")
    assert diff["changed_words"]["official_sha256"] == official.evidence_hash("tài liệu mới")
    assert diff["numeric_tokens_equal"]
    assert spans.clause_difference(current, current.replace(" ", "\n", 1))["status"] == "MATCH_NFC_WHITESPACE"
    assert spans.clause_difference(current, None)["status"] == "MISSING_CANDIDATE_ARTICLE"
    assert spans.clause_difference(current, current.replace("901", "902"))["numeric_tokens_equal"] is False


@pytest.mark.parametrize("note", ["", "Ghi chú đã bị cắt.", "Sửa khoản 4 Điều 1, ngày 01/01/2018."])
def test_scope_rejects_partial_notes(note):
    with pytest.raises(ValueError):
        spans.parse_note(note)


@pytest.fixture(scope="module")
def snapshot():
    workspace = Path(__file__).resolve().parents[3]
    home = Path(os.environ.get("VLA_K05_HOME", Path.home() / ".codex/vietlaw-v3/03-knowledge"))
    return home, workspace, spans.verify(home, workspace)


def test_actual_source_receipt(snapshot):
    home, _, result = snapshot
    assert result == recovery.load_json(home / "evidence/sources-017/penal/audit.json")
    assert result["locator"]["heading"] == {"pdf_page": 6, "xml_text_element": 32}
    assert result["locator"]["next_heading"] == {"pdf_page": 7, "xml_text_element": 4}
    assert [row["official"]["pdf_xml_text_elements"] for row in result["rows"]] == [[35, 38], [39, 41], [42, 43]]
    assert [row["comparisons"]["F-STATUTES"]["status"] for row in result["rows"]] == [
        "DIFF_CONTENT", "MATCH_NFC_WHITESPACE", "MATCH_NFC_WHITESPACE",
    ]
    assert all(row["comparisons"]["P18"]["status"] == "MISSING_CANDIDATE_ARTICLE" for row in result["rows"])
    note = result["note"]
    assert note["marker"] == 7 and note["label_xml_element"] == 49
    assert note["text_xml_elements"] == [50, 52]
    assert note["scope"] == "ENTIRE_ARTICLE" and note["amendment_clause"] == 4
    assert result["status"] == "PENDING_REVIEW"
    assert not any(result[key] for key in ("citation_allowed", "human_verified", "train", "release_eligible"))
    assert not any(k in str(result) for k in ("normalized_body':", "clause_text", "note_text"))


def test_reject_detached_span_or_fabricated_match(snapshot):
    home, _, result = snapshot
    capture, previous, candidates = spans.inputs(home)
    for kind in ("offset", "note", "candidate"):
        altered = deepcopy(capture)
        if kind == "offset":
            altered["clauses"][1]["start_cp"] += 1
        elif kind == "note":
            altered["note"]["amendment_clause"] = 9
        else:
            altered["comparisons"][0]["F-STATUTES"]["candidate"]["normalized_sha256"] = "0" * 64
        with pytest.raises(ValueError):
            spans.reconcile(altered, previous, candidates)
    assert spans.reconcile(capture, previous, candidates) == result

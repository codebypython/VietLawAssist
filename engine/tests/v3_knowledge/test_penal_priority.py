"""Offline tests for priority-law source and span evidence."""

import json

import pytest

from research.v3.knowledge import official, penal_priority as p


def test_article_provider_uses_only_a_complete_official_digest():
    body = "1. Alpha.\n2. Beta."
    source, evidence = p._digest_witness(
        {"F-STATUTES": "1. Alpha.", "P18": body},
        official.evidence_hash(official.nfc_spaces(body)),
    )
    assert source == "P18"
    assert evidence == body
    assert p._digest_witness({"F-STATUTES": "1. Alpha."}, "f" * 64) == (None, None)


def test_structural_extents_and_omission_have_no_text_payload():
    complete = "1. Alpha.\n\n2. Omitted payload."
    candidate = "1. Alpha."
    source = p._units(complete)
    spans = p._units(candidate)
    assert source["2"]["start_cp"] == complete.index("2.")
    assert source["2"]["normalized_sha256"] == official.evidence_hash("2. Omitted payload.")
    row = p._compare_span(source["2"], spans.get("2"))
    assert row == "MISSING_CANDIDATE_SPAN"
    assert p._compare_span(source["1"], spans["1"]) == "MATCH_NFC_WHITESPACE"
    assert "Omitted payload" not in json.dumps(source)


@pytest.mark.parametrize("body", ["1. Alpha.\n1. Duplicate.", "1. Alpha.\n3. Gap."])
def test_ambiguous_structure_retains_only_the_whole_article(body):
    assert list(p._units(body)) == [None]


def test_pinned_subspan_must_bind_article_locator_and_admission_span():
    comparison = {
        "source_id": "F-STATUTES",
        "start_cp": 0, "end_cp": 9, "raw_sha256": "b" * 64,
        "normalized_sha256": "b" * 64, "comparison": "DIFF_CONTENT",
    }
    article = {"official_normalized_body_sha256": "a" * 64, "location": {
        "pdf_page": 5, "xml_text_element": 42, "last_body_pdf_page": 6},
        "amendment_markers": [], "extraction_flags": []}
    row = {"target": "BLHS2015:10:1", "kind": "clause",
           "source_locator": {"pdf_page": 5, "xml_text_element": 42, "pages": [5, 6],
                              "markers": [], "flags": []},
           "official": {"blocks": [2, 3], "start_cp": 4, "end_cp": 12,
                        "sha256": "c" * 64, "article_sha256": "a" * 64},
           "comparisons": [comparison],
           "citation_allowed": False, "review": "PENDING_REVIEW"}
    candidate = {name: comparison[name] for name in
                 ("start_cp", "end_cp", "raw_sha256", "normalized_sha256")}
    assert p._receipt_span(row, article, candidate)["normalized_sha256"] == "c" * 64
    with pytest.raises(ValueError, match="locator"):
        p._receipt_span(row, article | {"location": article["location"] | {"pdf_page": 3}}, candidate)
    with pytest.raises(ValueError, match="candidate"):
        p._receipt_span(row, article, candidate | {"end_cp": 10})
    with pytest.raises(ValueError, match="article"):
        p._receipt_span(row, article | {"official_normalized_body_sha256": "d" * 64}, candidate)



def test_omitted_clause_keeps_witness_and_seed_labels_separate():
    complete = "1. Same.\n2. Omitted local-only wording."
    candidate = "1. Same."
    metadata = {
        "official_normalized_body_sha256": official.evidence_hash(official.nfc_spaces(complete)),
        "body_comparison": official.compare(complete, candidate),
        "location": {"pdf_page": 5, "xml_text_element": 20, "last_body_pdf_page": 5},
        "amendment_markers": [{"page": 5, "marker": 5}],
        "extraction_flags": [],
    }
    article, first, omitted = p._row_sources(
        "9", {"F-STATUTES": candidate, "P18": complete}, metadata, None, {},
        [("BLHS2015:9", None), ("BLHS2015:9:1", "1"), ("BLHS2015:9:2", "2")],
    )
    assert article["comparisons"]["F-STATUTES"]["status"] == "DIFF_TRAILING_CLAUSE_OMITTED"
    assert first["comparisons"]["F-STATUTES"]["status"] == "MATCH_NFC_WHITESPACE"
    assert omitted["comparisons"]["F-STATUTES"]["status"] == "MISSING_CANDIDATE_SPAN"
    assert omitted["official_span"]["witness_source"] == "P18"
    assert omitted["official_span"]["start_cp"] == 9
    assert omitted["comparisons"]["P18"]["status"] == "MATCH_NFC_WHITESPACE"
    assert "Omitted local-only wording" not in json.dumps(omitted)
    assert not omitted["citation_allowed"]

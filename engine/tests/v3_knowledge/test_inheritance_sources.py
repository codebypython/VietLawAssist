from pathlib import Path
import json

import pytest

from research.v3.knowledge.inheritance_sources import build_audit, opening_date


OWNER = Path.home() / ".codex/vietlaw-v3/03-knowledge"


def test_k02_audit_maps_each_draft_to_official_metadata_and_rubric():
    audit = build_audit(OWNER)
    assert audit["status"] == "PENDING_REVIEW"
    assert audit["no_release"]
    assert [row["id"] for row in audit["cases"]] == [
        f"ORACLE-K02-{i:03d}" for i in range(1, 6)
    ]
    assert [(stage["stage"], stage["points"]) for stage in audit["rubric"]] == [
        ("net", 2), ("statutory", 2), ("mandatory", 2),
        ("testament", 2), ("reconciliation", 2),
    ]
    for row in audit["cases"]:
        references = {basis["ref"]: basis for basis in row["legal_bases"]}
        assert row["temporal_check"]["status"] == "WITHIN_PINNED_2025_SCOPE"
        assert {f"BLDS2015:{article}" for article in row["draft_required_articles"]} <= references.keys()
        for basis in row["legal_bases"]:
            article = audit["articles"][basis["ref"]]
            assert article["version"] and basis["review_question"]
            assert article["evidence_status"] in {"OFFICIAL_ARTICLE_PIN", "ARTICLE_PIN_MISSING"}
            assert bool(article.get("official_normalized_sha256")) == (
                article["evidence_status"] == "OFFICIAL_ARTICLE_PIN"
            )
    assert {"BLDS2015:644", "BLDS2015:659"} <= {
        basis["ref"] for basis in audit["cases"][0]["legal_bases"]
    }
    assert {"BLDS2015:652", "HNGD2014:66"} <= {
        basis["ref"] for basis in audit["cases"][1]["legal_bases"]
    }
    assert "BLDS2015:620" in {basis["ref"] for basis in audit["cases"][2]["legal_bases"]}
    assert "BLDS2015:209" in {basis["ref"] for basis in audit["cases"][4]["legal_bases"]}


def test_review_map_does_not_include_case_text_proposed_answers_or_signoff():
    audit = build_audit(OWNER)
    raw = json.dumps(audit, ensure_ascii=False)
    for excluded in ('"prompt"', '"estate"', '"final"', '"submission"', '"candidate-key"',
                     '"protected_by_644"', 'human_verified', '"lawful_branches"',
                     '"legacy_before_adjustment"', '"scenarios"'):
        assert excluded not in raw
    assert [bool(row["unresolved_facts"]) for row in audit["cases"]] == [
        False, False, False, True, True,
    ]
    assert all(row["review_assumptions"] for row in audit["cases"])


@pytest.mark.parametrize("value", ["2016-12-31", "2026-01-01", "20250519", "2025-02-29"])
def test_opening_date_does_not_extend_the_source_scope(value):
    with pytest.raises(ValueError):
        opening_date(value)


def test_family_source_distinguishes_edition_from_article_pin():
    audit = build_audit(OWNER)
    assert audit["editions"]["HNGD2014"]["number"] == "52/2014/QH13"
    assert audit["articles"]["HNGD2014:33"]["evidence_status"] == "OFFICIAL_ARTICLE_PIN"
    assert audit["articles"]["HNGD2014:66"]["evidence_status"] == "ARTICLE_PIN_MISSING"
    for case in audit["cases"][1:3]:
        assert "HNGD2014:66" in case["source_gaps"]
        assert case["temporal_check"]["family_edition_check"] == "PENDING_ARTICLE_CHECK"


def test_changed_draft_bytes_fail_before_parsing(tmp_path):
    draft = tmp_path / "drafts/oracle/exercises.json"
    draft.parent.mkdir(parents=True)
    draft.write_text("not JSON", encoding="utf-8")
    with pytest.raises(ValueError, match="Changed K02 audit input"):
        build_audit(tmp_path)

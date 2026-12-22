"""K07 evidence 018 must preserve exact targets and every release gate."""

import json
import os
from pathlib import Path

import pytest

from research.v3.knowledge import academic_impact as impact


@pytest.fixture(scope="module")
def audit():
    value = os.environ.get("VLA_K05_HOME")
    if not value:
        pytest.skip("K07 evidence requires VLA_K05_HOME")
    home = Path(value)
    workspace = Path(__file__).resolve().parents[3]
    result = impact.verify(home, workspace)
    assert json.loads(json.dumps(result)) == result
    return result


def test_every_admission_edge_and_version_binding_is_rechecked(audit):
    assert audit["counts"]["links"] == 96
    assert audit["counts"]["targets"] == 93
    assert audit["counts"]["checked_local_bindings"] == 182
    assert audit["counts"]["official_witness_links"] == 96
    assert audit["counts"]["findings"] == {
        "INCOMPLETE_CANDIDATE": 1, "MATERIAL_TEXT_REVIEW": 5,
        "OFFICIAL_TEXT_ALIGNED": 80, "ORTHOGRAPHIC_REVIEW": 10,
    }
    edges = {(row["origin"], row["target"]) for row in audit["links"]}
    assert len(edges) == 96
    assert edges == {(origin, target) for target, origins in audit["by_legal_target"].items()
                     for origin in origins}
    assert edges == {(origin, target) for origin, targets in audit["by_academic_origin"].items()
                     for target in targets}
    assert all(candidate["extent_verified"] for row in audit["links"] for candidate in
               row["candidates"])
    assert all(target in audit["target_witnesses"] for _, target in edges)


def test_later_evidence_only_upgrades_the_exact_unit(audit):
    priorities = audit["priority_targets"]
    assert priorities["BLHS2015:9"]["comparisons"]["F-STATUTES"] == "DIFF_TRAILING_CLAUSE_OMITTED"
    assert priorities["BLHS2015:9:2"]["comparisons"]["F-STATUTES"] == "MISSING_CANDIDATE_SPAN"
    assert priorities["BLHS2015:10:2"]["comparisons"]["F-STATUTES"] == "DIFF_CONTENT"
    assert priorities["BLHS2015:11:2"]["comparisons"]["F-STATUTES"] == "DIFF_CONTENT"
    assert priorities["BLHS2015:14"]["comparisons"]["F-STATUTES"] == "DIFF_CONTENT"
    assert priorities["BLHS2015:14:1"]["comparisons"]["F-STATUTES"] == "DIFF_CONTENT"
    for clause in ("2", "3"):
        row = priorities[f"BLHS2015:14:{clause}"]
        assert row["evidence"] == impact.SOURCES
        assert row["comparisons"]["F-STATUTES"] == "MATCH_NFC_WHITESPACE"
        assert row["official"]["start_cp"] < row["official"]["end_cp"]
    assert priorities["BLDS2015:22"]["classification"] == "ORTHOGRAPHIC_REVIEW"


def test_notes_and_transitions_remain_draft(audit):
    notes = audit["notes"]
    assert len(notes) == 8
    assert notes["AC-05"]["direct_priority_targets"] == ["BLHS2015:9"]
    assert notes["AC-06"]["indirect_priority_targets"] == ["BLDS2015:22", "BLDS2015:23",
                                                           "BLDS2015:24"]
    assert notes["AC-06"]["direct_priority_targets"] == []
    assert all(row["classification"] == "OFFICIAL_TEXT_ALIGNED"
               for row in notes["AC-06"]["revised_targets"])
    targets = audit["target_witnesses"]
    for target in ("BLDS2015:21:2", "BLDS2015:21:4"):
        row = targets[target]
        assert row["receipt_basis"] == "DERIVED_FROM_MATCHING_NORMALIZED_ARTICLE"
        assert row["official"]["article_sha256"] == targets["BLDS2015:21"]["official"]["sha256"]
        assert row["official"]["sha256"] != row["official"]["article_sha256"]
    assert audit["time_limits"]["order_date"] == "2024-12-02"
    assert audit["time_limits"]["adopted"] == "2024-11-30"
    assert audit["counts"]["admitted"] == 0
    assert not any(audit["gates"].values())


def test_derived_clause_requires_exact_parent_digest():
    parent = {"official": {"sha256": "a" * 64}}
    clause = {"normalized_article_sha256": "b" * 64, "normalized_sha256": "c" * 64,
              "normalized_unit_offsets": [4, 11], "path": ["article", "21", "clause", "2"]}
    assert impact.derive_subspan(parent, {"F-STATUTES": clause}) is None

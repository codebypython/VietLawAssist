"""Metadata-only coverage regressions for the existing K07 learning inventory."""
import json
import os
from pathlib import Path

from research.v3.knowledge.academic_coverage import exact_pairs, verify


def test_exact_metadata_match_preserves_accents_and_rejects_ambiguity():
    proposals = exact_pairs(
        {
            "s1": [("  PHÁP   LUẬT ", "/title"), ("cơ cấu", "/alias/0")],
            "s2": [("quan hệ", "/title")],
            "s3": [("quan hệ", "/title"), ("thức", "/alias/0")],
        },
        {
            "t1": [("pha\u0301p luật", "/title")],
            "t2": [("cơ cấu", "/title")],
            "t3": [("cơ cấu", "/title")],
            "t4": [("quan hệ", "/title")],
            "t5": [("thuc", "/title")],
        },
    )
    assert proposals == [("s1", "t1", "/title", "/title")]


def test_existing_coverage_and_links_are_reproducible():
    home = Path(os.environ["VLA_K05_HOME"])
    workspace = Path(__file__).resolve().parents[3]
    report = verify(home, workspace)
    assert json.loads(json.dumps(report)) == report
    assert report == verify(home, workspace)
    for kind, expected in {"section": 185, "concept": 57, "family": 26, "curriculum": 71}.items():
        data = report["coverage"][kind]
        assert data["total"] == expected
        assert data["existing_linked"] + len(data["existing_gaps"]) == expected
        assert data["linked_with_candidates"] + len(data["gaps"]) == expected
        assert set(data["gaps"]) <= set(data["existing_gaps"])
    assert report["coverage"]["curriculum"]["existing_linked"] < 71
    assert any(link["status"] == "PENDING_REVIEW" and link["basis"] == "EXACT_LABEL"
               for link in report["links"])
    for link in report["links"]:
        for key in ("from_id", "to_id"):
            node = report["nodes"][link[key]]
            assert node["locator"].startswith("/")
            assert len(node["row_sha256"]) == 64
            assert "title" not in node
    registered = [link for link in report["links"]
                  if link["basis"] == "REGISTERED_TEACHING_REFERENCE"]
    assert len(registered) == 22
    assert all("/refs/" in link["from_locator"] and link["to_locator"].endswith("/unit_code")
               and link["source_registry_locator"].startswith("/sources/") for link in registered)
    assert not report["sections_by_chapter"]["5"]["linked_with_candidates"]
    assert not report["sections_by_chapter"]["6"]["linked_with_candidates"]
    assert report["status"] == "PENDING_REVIEW"
    assert report["citation_allowed"] is report["release_eligible"] is False

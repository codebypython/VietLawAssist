from pathlib import Path

import pytest

from research.v3.knowledge import academic_routes
from research.v3.knowledge.recovery import digest

BASE = Path.home() / ".codex/vietlaw-v3"
OWNER = BASE / "03-knowledge"


@pytest.fixture(scope="module")
def routes():
    return academic_routes.build_routes(OWNER)


def note(routes, note_id):
    return next(value for value in routes["academic_to_k06"] if value["id"] == note_id)


def candidate(routes, note_id, target):
    return next(r for r in note(routes, note_id)["candidates"] if r["target"] == target)


def test_pins_provenance_and_draft_gate(routes):
    assert routes["status"] == "PENDING_HUMAN_REVIEW"
    assert routes["human_verified"] is routes["release_eligible"] is False
    assert routes["citation_allowed"] is routes["training_allowed"] is False
    assert routes["counts"]["notes"] == 8
    assert routes["verified_k06_batch_files"] == 112
    assert {entry["id"] for entry in routes["academic_to_k06"]} == {
        f"AC-{number:02}" for number in range(1, 9)
    }
    for path, expected in routes["source_pins"].items():
        assert digest(OWNER / path) == expected
    assert note(routes, "AC-01")["academic_index"][0] == "F-STUDY-CONCEPTS:concept:legalRule"
    assert candidate(routes, "AC-02", "BLDS2015:494")["origins"] == ["ORIGINAL_REGISTERED", "REVISED_NOTE"]
    assert candidate(routes, "AC-02", "BLDS2015:495")["origins"] == ["REVIEW_PROPOSED", "REVISED_NOTE"]
    assert "ORIGINAL_REGISTERED" not in candidate(routes, "AC-06", "BLDS2015:21:2")["origins"]
    for entry in routes["academic_to_k06"]:
        assert entry["training_permission"] == "UNKNOWN"
        assert all(check["citation_allowed"] is False for check in entry["candidates"])


def test_different_review_locations_stay_distinct(routes):
    exact = candidate(routes, "AC-02", "BLDS2015:494")
    assert exact["resolution"] == "EXACT_QUEUE_ITEM"
    assert exact["queue"]["batch_id"] == "K06-3-028"
    assert set(exact["queue"]["slots"]) == {"A", "B"}
    assert len(exact["review_pointer_id"]) == 64
    subspan = candidate(routes, "AC-03", "BLHS2015:10:1")
    assert subspan["resolution"] == "ARTICLE_QUEUE_ITEM_ONLY"
    assert subspan["queue"]["target"] == "BLHS2015:10"
    assert subspan["queue"]["batch_id"] == "K06-2-001"
    assert subspan["queue"]["pending"] == ["DIFF_CONTENT"]
    assert "DIFF_CONTENT" in subspan["review_pointer_comparisons"].values()
    assert candidate(routes, "AC-06", "BLDS2015:21:4")["queue"]["batch_id"] == "K06-3-008"
    assert candidate(routes, "AC-07", "HP2013:16:2")["queue"]["target"] == "HP2013:16"
    assert candidate(routes, "AC-05", "BLHS2015:9")["queue"]["pending"] == [
        "DIFF_TRAILING_CLAUSE_OMITTED"
    ]
    assert candidate(routes, "AC-05", "BLHS2015:252")["queue"]["pending"] == ["DATE_REVIEW"]
    outside = candidate(routes, "AC-05", "LUAT592024:179")
    assert outside["resolution"] == "UNRESOLVED_NO_QUEUE_ITEM"
    assert outside["queue"] is None
    assert outside["instrument"] == "59/2024/QH15"
    assert candidate(routes, "AC-01", "VBQPPL2025:2")["queue"] is None


def test_reverse_is_exact_and_excludes_unresolved(routes):
    forward_edges = {
        (route["queue"]["batch_id"], route["queue"]["target"], entry["id"], route["target"])
        for entry in routes["academic_to_k06"] for route in entry["candidates"] if route["queue"]
    }
    reverse_rows = [
        (batch_id, item["queue"]["target"], note["note_id"], note["target"])
        for batch_id, items in routes["k06_to_academic"].items()
        for item in items for note in item["references"]
    ]
    assert len(reverse_rows) == len(set(reverse_rows)) == len(forward_edges)
    assert set(reverse_rows) == forward_edges
    assert routes["counts"]["routed"] == len(forward_edges)
    assert routes["counts"]["unresolved"] > 0
    assert ("K06-3-028", "BLDS2015:494", "AC-08", "BLDS2015:494") in reverse_rows
    assert ("K06-3-028", "BLDS2015:494", "AC-02", "BLDS2015:494") in reverse_rows


def test_pinned_bytes_cannot_be_replaced(tmp_path):
    rel = "drafts/academic/notes.json"
    local = tmp_path / rel
    local.parent.mkdir(parents=True)
    local.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="digest"):
        academic_routes.read_pinned(tmp_path, rel, academic_routes.PINS[rel])


def test_output_is_deterministic(routes):
    assert academic_routes.build_routes(OWNER) == routes

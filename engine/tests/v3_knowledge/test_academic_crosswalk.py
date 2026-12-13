from collections import Counter
from pathlib import Path

import pytest

from research.v3.knowledge.academic_crosswalk import (
    audit_snapshot,
    canonical_target,
    date_relation,
    invert,
    summarize,
)


@pytest.mark.parametrize("raw", ["10", "BLDS2015:010", "BLDS2015:10:0", "BLDS2015:10::a",
                                 "blds2015:10", "BLDS2015:10:1: a", "BLDS2015:10:1/*"])
def test_locator_requires_exact_components(raw):
    with pytest.raises(ValueError):
        canonical_target(raw)


def test_valid_locator_keeps_scope():
    assert canonical_target("BLDS2015:10") == ("BLDS2015", "10", None, None)
    assert canonical_target("BLDS2015:10:2:a") == ("BLDS2015", "10", "2", "a")


def test_date_match_uses_bounds_without_promoting():
    candidate = {"observed_date": "2017-01-01", "candidate_end_exclusive": "2018-01-01"}
    assert date_relation(candidate, None, None) == "DATE_UNSPECIFIED"
    assert date_relation(candidate, "2016-12-31", "2017-01-01") == "OUTSIDE_OBSERVED_RANGE"
    assert date_relation(candidate, "2017-01-01", "2018-01-01") == "WITHIN_OBSERVED_RANGE"
    assert date_relation(candidate, "2017-12-31", "2018-01-02") == "PARTIAL_OBSERVED_RANGE"
    assert date_relation(candidate, "2018-01-01", None) == "OUTSIDE_OBSERVED_RANGE"
    assert date_relation(candidate, "20170101", "2018-01-01") == "INVALID_DATE"
    assert date_relation(candidate, "2018-01-01", "2018-01-01") == "INVALID_DATE"


def test_reverse_preserves_exact_subspan():
    rows = [{"pointer_id": "e1", "academic_node_id": "a1", "target": "BLDS2015:10:1",
             "candidates": [{"article_id": "a", "span_ordinals": [1]},
                            {"article_id": "b", "span_ordinals": [1]}]},
            {"pointer_id": "e2", "academic_node_id": "a2", "target": "BLDS2015:10:2",
             "candidates": [{"article_id": "a", "span_ordinals": [2]},
                            {"article_id": "missing", "span_ordinals": []}]}]
    reverse = invert(rows)
    assert list(reverse) == ["a", "b"]
    assert [(r["pointer_id"], r["span_ordinals"]) for r in reverse["a"]] == [
        ("e1", [1]), ("e2", [2])]


def test_pinned_crosswalk_has_end_to_end_coverage():
    base = Path.home() / ".codex/vietlaw-v3"
    audit = audit_snapshot(base)
    assert audit["direction"] == "both"
    assert len(audit["forward"]) == 85
    assert len({r["pointer_id"] for r in audit["forward"]}) == 85
    assert summarize(audit["forward"], audit["reverse"]) == audit["counts"]
    for row in audit["forward"]:
        assert row["status"] == "PENDING_REVIEW"
        assert not row["citation_allowed"]
        assert "MISSING_EFFECTIVE_DATE" in row["gaps"]
        assert "MISSING_EXPLICIT_VERSION" in row["gaps"]
        assert "REVIEW_AND_RIGHTS_REQUIRED" in row["gaps"]
        assert row["locator"]["code"] == row["target"].split(":")[0]
        for candidate in row["candidates"]:
            if candidate["span_ordinals"]:
                links = audit["reverse"][candidate["article_id"]]
                matching = [item for item in links if item["pointer_id"] == row["pointer_id"]]
                assert len(matching) == 1
                assert matching[0]["span_ordinals"] == candidate["span_ordinals"]
    assert Counter(record["locator"]["code"] for record in audit["forward"]).keys() == {
        "BLDS2015", "BLHS2015", "HP2013"}

"""Chapters on labor and family law. Topic mappings are never approvable rows."""
from pathlib import Path

import pytest


def test_all_sections_covered_by_review_or_explicit_gap():
    from research.v3.knowledge.section_targets import verify
    report=verify(Path.home()/".codex/vietlaw-v3/03-knowledge",Path.cwd())
    assert len(report["items"])==55
    indexed={row["id"]:row for row in report["items"]}
    assert len(indexed)==55
    assert all(not row["citation_allowed"] and not row["release_eligible"] for row in indexed.values())
    assert all(item["state"]=="MISSING_VERSION" for item in indexed["5.2.2"]["targets"])
    assert all(item["law"]=="BLLD2019" for item in indexed["5.2.2"]["targets"])
    assert indexed["5.3.3"]["targets"][-1]["state"]=="QUARANTINED"
    assert {x["number"] for x in indexed["6.2.2"]["targets"]}=={5,8}
    consent=indexed["6.5.3.1"]
    assert [target["number"] for target in consent["targets"]]==[55]
    assert consent["targets"][0]["bindings"][0]["source"]=="F-STATUTES"
    assert report["counts"]["sections"]==report["counts"]["explicit_gaps"]+report["counts"]["with_candidates"]
    assert report["counts"]["approved"]==0 and not report["release_eligible"]
    assert "study" not in report["items"][0] and "example" not in report["items"][0]


def test_reject_missing_duplicate_and_unsupported_sections():
    from research.v3.knowledge.section_targets import validate_table, TABLE
    ids=set(TABLE)
    for invalid in [{**TABLE,"5.2":(13,13)}, {**TABLE,"6.2":(-1,)},
                    {**TABLE,"5.4":(False,)}, {**TABLE,"5.2.1.5":(13,)},
                    {k:v for k,v in TABLE.items() if k!="6.2.2"}]:
        with pytest.raises(ValueError):
            validate_table(invalid,ids)

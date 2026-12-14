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


def test_draft_snapshot_requires_a_verified_complete_predecessor(tmp_path):
    from research.v3.knowledge.academic_crosswalk import snapshot_outputs
    from research.v3.knowledge.recovery import publish, digest, PLAN
    parent=tmp_path/"coordination/03/K07/003/receipt.json"
    needed=("academic.sqlite","MANIFEST.json")
    files=[dict(path=name,sha256="e"*64,bytes=1) for name in needed]
    identity=dict(id="K07",owner="03",state="BLOCKED",plan_manifest_sha256=PLAN)
    draft=dict(identity,attempt="003",inputs=[],outputs=files)
    publish(parent,draft)
    pin=dict(path=parent.relative_to(tmp_path).as_posix(),sha256=digest(parent),bytes=parent.stat().st_size)
    overlay=dict(identity,attempt="004",inputs=[pin],outputs=[])
    assert snapshot_outputs(tmp_path,overlay,"K07","004",needed)=={r["path"]:r for r in files}
    for bad in (dict(overlay,inputs=[]),dict(overlay,inputs=[pin,pin]),
                dict(overlay,outputs=files[:1]),dict(overlay,outputs=files+files),
                dict(overlay,attempt="003"),dict(overlay,id="K06"),
                dict(overlay,inputs=[dict(pin,sha256="f"*64)])):
        with pytest.raises(ValueError):
            snapshot_outputs(tmp_path,bad,"K07","004",needed)
    publish(parent,dict(draft,owner="04"),mutable=True)
    with pytest.raises(ValueError):
        snapshot_outputs(tmp_path,overlay,"K07","004",needed)


def test_civil_receipt_link_through_frozen_checkpoint(tmp_path):
    from research.v3.knowledge.academic_crosswalk import snapshot_outputs
    from research.v3.knowledge.recovery import load_json
    base=Path.home()/".codex/vietlaw-v3"
    rel="coordination/03/K06/008/receipt.json"
    receipt=load_json(base/rel)
    snapshot="03-knowledge/legal-snapshot/legal.sqlite"
    manifest="03-knowledge/legal-snapshot/MANIFEST.json"
    expected=(snapshot,manifest)
    assert set(snapshot_outputs(base,receipt,"K06","008",expected))==set(expected)
    for bad in (dict(receipt,inputs=[]),dict(receipt,inputs=receipt["inputs"]*2),
                dict(receipt,outputs=[{"path":manifest}]),
                dict(receipt,inputs=[dict(receipt["inputs"][-1],sha256="f"*64)])):
        with pytest.raises(ValueError):
            snapshot_outputs(base,bad,"K06","008",expected)
    checkpoint=receipt["inputs"][-1]["path"]
    for link in (rel,checkpoint):
        (tmp_path/link).parent.mkdir(parents=True,exist_ok=True)
        (tmp_path/link).write_bytes((base/link).read_bytes())
    (tmp_path/checkpoint).write_bytes((tmp_path/checkpoint).read_bytes()+b" ")
    with pytest.raises(ValueError):
        snapshot_outputs(tmp_path,receipt,"K06","008",expected)

"""No publication decisions from review queues or document fingerprints."""
from pathlib import Path
import os
import pytest
from research.v3.knowledge import review_links as links


@pytest.mark.parametrize("day,edition", [
    (None, None), ("2025-03-31", None), ("2025-04-01", "64/2025/QH15"),
    ("2025-04-02", "64/2025/QH15"), ("2025-06-30", "64/2025/QH15"),
    ("2025-07-01", "64/2025/QH15 + 87/2025/QH15"),
    ("2025-07-02", "64/2025/QH15 + 87/2025/QH15"),
    ("2026-12-14", "64/2025/QH15 + 87/2025/QH15"),
    ("2027-02-28", "64/2025/QH15 + 87/2025/QH15"),
    ("2027-03-01", "32/2026/QH16"), ("2027-03-02", "32/2026/QH16"),
])
def test_candidate_edition(day, edition):
    route = links.review_version(day)
    assert route["candidate"] == edition and not route["citation_allowed"]
    if day and day >= "2027-03-01":
        assert route["check_transition"] == "32/2026/QH16 Điều 83"


@pytest.mark.parametrize("invalid", ["2025", "01/03/2027", "2027-02-29", "", "20270301"])
def test_unknown_day(invalid):
    with pytest.raises(ValueError):
        links.review_version(invalid)


def test_frozen_source_anchors():
    owner = Path(os.environ["VLA_K05_HOME"])
    inputs, anchors = links.locked(owner)
    assert len(anchors["locations"]) == 28
    assert anchors["locations"]["LUAT592024:179"]["location"]["pages"] == [10, 11, 12]
    assert anchors["locations"]["BLHS2015:12:2"]["span"]["detached_label"]
    assert sum(r.get("prior_span_match", False) for r in anchors["locations"].values()) == 10
    assert len(inputs["routes"]["academic_to_k06"]) == 8


@pytest.mark.parametrize("data", [
    dict(slot="B"), dict(confirmed=True), dict(human_verified=True),
    dict(reviewer="AI"), dict(signature="OK"), dict(rights="cleared"),
    dict(target="VBQPPL2025:72"), dict(citation_allowed=True),
])
def test_form_tamper(data):
    row = links.blank("A", "BLDS2015:21:2", "e"*64)
    links.verify_blank(row, "A", "BLDS2015:21:2", "e"*64)
    with pytest.raises(ValueError):
        links.verify_blank(row | data, "A", "BLDS2015:21:2", "e"*64)


def test_review_links_complete():
    owner = Path(os.environ["VLA_K05_HOME"])
    assert links.verify_packet(owner) == 34
    data = links.pack(owner)
    idx = data["index.json"]
    assert len(idx["legal_to_academic"]) == 83
    assert sum(len(v) for v in idx["academic_to_legal"].values()) == 82
    assert idx["signatures"] == 0 and not idx["release_eligible"]
    for name, refs in idx["academic_to_legal"].items():
        for ref in refs:
            assert name in idx["legal_to_academic"][ref["target"]]
            for related in ref["related"]:
                assert name in idx["legal_to_academic"][related]
    assert idx["items"]["LUAT592024:179"]["linked_checks"] == [
        "LUAT852025:3:9","LUAT852025:3:10","LUAT852025:6"]
    assert idx["items"]["LUAT852025:3:9"]["anchors"]["location"]["pages"] == [19]
    assert idx["items"]["VBQPPL2026:2"]["anchors"]["location"]["sha256"] == links.DEFINITION
    assert data["A.json"]["records"] != data["B.json"]["records"]
    for side in ("A", "B"):
        for form in data[side+".json"]["records"]:
            assert form["response"]["slot"] == side
            assert not form["response"]["signature"]
            assert not any(form["response"][k] for k in links.FLAGS)


def test_review_summary_and_temporal_correction():
    from research.v3.knowledge.audit_report import progress_007
    html = progress_007(Path(os.environ["VLA_K05_HOME"]))
    for term in ("review-007/REVIEW.html","10–12","01/03/2027","68 lượt","85/2025/QH15"):
        assert term in html

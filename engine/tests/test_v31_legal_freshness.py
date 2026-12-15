"""Expiry belongs to each provision. Last reviewed is informative only."""
from datetime import date, timedelta

import pytest

from engine.tests.test_v31_integrated_parts import candidate, dev
from engine.tests.test_v3_chat import body
from research.v3.unified.judge_sources import Source

CHECKED = date(2026, 12, 14)
LOOKUP = "/api/v1/corpus/lookup"


def test_grader_checks_the_effective_interval_not_the_last_review():
    active = Source("A", "legal", "test", CHECKED, date(2027, 3, 1), True, CHECKED)
    assert active.is_applicable(CHECKED - timedelta(days=1)) is False
    assert active.is_applicable(date(2027, 2, 28)) is True
    assert active.is_applicable(date(2027, 3, 1)) is False
    unknown = Source("B", "legal", "test", CHECKED, None, False, CHECKED)
    assert unknown.is_applicable(date(2027, 7, 1)) is None


@pytest.mark.parametrize("days", [0, 1, 30, 365])
def test_legal_edition_day_and_review_day_are_independent(candidate, monkeypatch, days):
    target = CHECKED + timedelta(days=days)
    for module in ("backend.app", "rag.unified"):
        monkeypatch.setattr(f"VietLawAssist_Cloud_V2.{module}.vietnam_today", lambda: target)
    params = {"law_code": "BLDS2015", "article_number": 644}
    for more in ({}, {"clause_number": "1"}, {"clause_number": "1", "point": "a"}):
        implicit = candidate.get(LOOKUP, params=params | more)
        explicit = candidate.get(LOOKUP, params=params | more | {"as_of": target.isoformat()})
        assert implicit.status_code == explicit.status_code == 200
        actual = implicit.json()
        assert actual == explicit.json()
        assert actual["as_of"] == target.isoformat() and actual["legal_checked_through"] == CHECKED.isoformat()
        assert "14/12/2026" in actual["legal_update_notice"]
        assert actual["as_of_status"] == "active_in_snapshot"
        assert "Con chưa thành niên" in actual["content"]
    rag = candidate.app.state.unified_rag
    assert rag.resolve_as_of("Tra cứu Điều 644 BLDS 2015.") == target
    assert rag.resolve_as_of("Hành vi xảy ra ngày 12/01/2020.") == date(2020, 1, 12)
    assert rag.resolve_as_of("Còn trường hợp này?", inherited=CHECKED) == CHECKED
    query = body("Người thừa kế không phụ thuộc vào nội dung di chúc theo Điều 644 BLDS 2015 gồm những ai?",
                 as_of=target.isoformat())
    record = candidate.post("/api/v1/chat", json=query)
    assert record.status_code == 200, record.text
    p = record.json()["provenance"]
    assert p["as_of"] == target.isoformat()
    assert p["legal_checked_through"] == CHECKED.isoformat() and "14/12/2026" in p["legal_update_notice"]
    assert "BLDS2015_D644" in {r["doc_id"] for r in p["statutory_hits"]}
    assert p["answer_source"] != "retrieval_abstain"
    assert candidate.post("/api/v1/chat", json=query).json() == record.json()


def test_known_end_and_start_are_enforced_for_exact_links(candidate):
    params = {"law_code": "BLDS2015", "article_number": 644}
    assert candidate.get(LOOKUP, params=params | {"as_of": "2016-12-31"}).status_code == 404
    assert candidate.get(LOOKUP, params=params | {"as_of": "2017-01-01"}).status_code == 200
    params = {"law_code": "BLLD2019", "article_number": 98}
    assert candidate.get(LOOKUP, params=params | {"as_of": "2027-02-28"}).status_code == 200
    assert candidate.get(LOOKUP, params=params | {"as_of": "2027-03-01"}).status_code == 404


@pytest.mark.parametrize("days", [1, 30, 365])
def test_compound_exam_retains_the_original_day_and_citable_sources(candidate, days):
    target = (CHECKED + timedelta(days=days)).isoformat()
    request = body(dev("relation-rent-agency"), as_of=target)
    record = candidate.post("/api/v1/chat", json=request)
    assert record.status_code == 200, record.text
    p = record.json()["provenance"]
    assert p["legal_checked_through"] == CHECKED.isoformat()
    assert "14/12/2026" in p["legal_update_notice"]
    assert len(p["exam"]["parts"]) == 3
    assert all(r["as_of"] == target and r["source_ids"] for r in p["exam"]["parts"])
    assert p["statutory_hits"] and all(r["as_of"] == target for r in p["statutory_hits"])
    assert all(r["model_attempted"] for r in record.json()["telemetry"]["exam_components"])


def test_published_successor_ends_predecessor_without_mapping_article_numbers(candidate):
    from contextlib import closing
    import sqlite3
    import os
    from pathlib import Path
    from research.v3.unified.judge_sources import versioned_sources

    params = {"law_code": "VBQPPL2025", "article_number": 57}
    start, end = "2027-02-28", "2027-03-01"
    old = candidate.get(LOOKUP, params=params | {"as_of": "2025-06-30"}).json()
    amended = candidate.get(LOOKUP, params=params | {"as_of": start}).json()
    assert old["content"] != amended["content"]
    assert amended["as_of_status"] == "active_in_snapshot"
    assert candidate.get(LOOKUP, params=params | {"as_of": end}).status_code == 404
    legal = candidate.app.state.unified_rag.legal
    boundary = date.fromisoformat(end)
    for n in (4, 53, 54, 55, 57):
        key = f"VBQPPL2025_D{n}"
        assert legal.get_article(key, date.fromisoformat(start))
        assert legal.get_article(key, boundary) is None
        assert legal.lookup(key, boundary) is None
    assert legal.list_articles(boundary, law_code="VBQPPL2025")[0] == 0
    assert not any(r["master_id"].startswith("VBQPPL2025_")
                   for r in legal.search("hiệu lực", boundary, limit=50))
    path = Path(os.environ["VLA_STAGE_PACKAGE"]) / "webroot/civil.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        clauses = [item for item in versioned_sources(db) if item.source_id.startswith("VBQPPL2025_D57")]
    assert clauses and all(item.is_applicable(boundary) is False for item in clauses)
    assert any(item.is_applicable(date.fromisoformat(start)) for item in clauses)

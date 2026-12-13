"""K06 source reconciliation and fail-closed temporal selection."""
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
import os
import sqlite3

import pytest

from research.v3.knowledge.legal import (
    ArticleVersion, align_unit, approved_decision, compare, coverage, create_snapshot,
    find_topics, inclusive_to_exclusive, parse_structure, verify_span,
)


def ver(id, law, start, end=None, review="official_verified", transition=None, scope="civil",
        number="14a", clause="1", point=None, rights="ALLOWED", locator="p1"):
    return ArticleVersion(id, law, number, clause, point, start, end, review,
                          rights, locator, scope, transition)


def test_temporal_end_is_exclusive_and_missing_date_abstains():
    end = inclusive_to_exclusive("2020-12-31")
    assert end == date(2021, 1, 1)
    old = ver("old", "A", "2018-01-01", end.isoformat())
    new = ver("new", "A", "2021-01-01")
    def at(versions, day):
        return approved_decision(versions, law_code="A", article_number="14a",
                                 scope="civil", day=day, clause="1")
    assert at([old, new], "2017-12-31").reason == "NO_EFFECTIVE_VERSION"
    assert at([old, new], "2020-12-31").version == old
    assert at([old, new], "2021-01-01").version == new
    assert at([old, new], "2021-01-02").version == new
    assert at([old, new], None).reason == "AS_OF_REQUIRED"
    assert at([old, new], "2021-2-01").reason == "AS_OF_INVALID"
    for bad in ("2021-01-32", "2021-1-01", "9999-12-31"):
        with pytest.raises(ValueError):
            inclusive_to_exclusive(bad)


def test_clauses_change_independently_and_other_law_or_whole_article_is_not_a_match():
    options = [ver("other", "B", "2020-01-01", scope="civil"),
               ver("wrong_scope", "A", "2020-01-01", scope="labor"),
               ver("article", "A", "2020-01-01", clause=None),
               ver("oldclause2", "A", "2020-01-01", "2021-01-01", clause="2"),
               ver("newclause2", "A", "2021-01-01", clause="2")]
    kw = dict(law_code="A", article_number="14a", scope="civil", day="2021-01-02")
    assert approved_decision(options, clause="1", **kw).reason == "NO_EFFECTIVE_VERSION"
    assert approved_decision(options, clause="2", **kw).version.id == "newclause2"
    assert approved_decision(options, clause="2", point="a", **kw).version is None
    assert approved_decision(options, **kw).version.id == "article"


def test_ambiguous_pending_rights_source_and_transition_abstain():
    def at(choices, facts=None):
        return approved_decision(choices, law_code="A", article_number="14a", scope="civil",
                                 clause="1", day="2021-01-01", facts=facts)
    a = ver("a", "A", "2020-01-01")
    clone = ver("b", "A", "2020-01-01")
    assert at([a, clone]).reason == "OVERLAPPING_VERSIONS"
    assert at([ver("pending", "A", "2020-01-01", review="inherited_verified_official")]).reason == "REVIEW_REQUIRED"
    assert at([ver("pending", "A", "2020-01-01", rights="UNKNOWN")]).reason == "RIGHTS_REQUIRED"
    assert at([ver("pending", "A", "2020-01-01", locator="")]).reason == "LOCATOR_REQUIRED"
    assert at([ver("pending", "A", "2022-01-01", "2020-01-01")]).reason == "INTERVAL_INVALID"
    guarded = ver("transition", "A", "2020-01-01", transition="forming_before_cutoff")
    assert at([guarded]).reason == "TRANSITION_FACTS_REQUIRED"
    assert at([guarded], {"forming_before_cutoff": False}).version is None
    assert at([guarded], {"forming_before_cutoff": "true"}).version is None
    assert at([guarded], {"forming_before_cutoff": True}).version == guarded
    # An unreviewed competing rule also makes selection unsafe.
    assert at([a, ver("pending", "A", "2020-01-01", review="imported")]).version is None


def test_clause_point_spans_keep_order_accents_and_exact_bytes():
    raw = "Phần dẫn.\r\n1. Đa\u0301p ứng điều kiện:\r\n   a) Mức một\r\n   b) Mức hai\r\n2a. Ngoại lệ."
    spans = parse_structure(raw)
    assert [(s.kind, s.clause, s.point) for s in spans] == [
        ("article", None, None), ("lead", None, None), ("clause", "1", None),
        ("point", "1", "a"), ("point", "1", "b"), ("clause", "2a", None)]
    assert all(verify_span(raw, span) for span in spans)
    assert not verify_span(raw.replace("Mức một", "Mức ba!"), spans[3])
    assert parse_structure("   a) Mức một.\n   b) Mức hai.")[1].clause is None
    assert parse_structure("Khoản 1 áp dụng điều này.")[0].end == len("Khoản 1 áp dụng điều này.")
    with pytest.raises(ValueError):
        parse_structure("1. Dòng một.\n1. Lặp số.")


def test_two_real_pinned_inputs_and_metadata_only_draft(tmp_path):
    base = Path(os.environ.get("VLA_K06_BASE", Path.home() / ".codex/vietlaw-v3"))
    p18, seed, findings = compare(base)
    assert len(p18.articles) == 714
    assert len(p18.units) == 2280
    assert sum(r["alignment"] in {"UNNUMBERED_ARTICLE_EQUIVALENT", "ARTICLE_LEAD_EQUIVALENT"} for r in p18.units) == 259
    assert not any(r["alignment"].endswith(("MISMATCH", "DIFF")) for r in p18.units)
    assert len(seed.articles) == 882
    assert len(seed.documents) == 17
    assert sum(row["key_status"] == "SHARED" for row in findings) == 714
    assert sum(row["key_status"] == "F_ONLY" for row in findings) == 168
    issue = next(row for row in findings if row["law_code"] == "BLHS2015" and row["article_number"] == "9")
    assert issue["comparison"] == "F_MISSING_CLAUSE"
    assert issue["gate"] == "PENDING_REVIEW"
    assert issue["p18_clause_labels"] == ["1", "2"]
    assert issue["seed_clause_labels"] == ["1"]
    units = [item for item in p18.units if item["article_id"] == "P18:BLHS2015:9"]
    assert len(units) == 6
    assert [item["point_hint"] for item in units] == [None, "a", "b", "c", "d", None]
    assert Counter(item["alignment"] for item in units) == {
        "BODY_EQUIVALENT": 2, "CONTEXT_AND_POINT_EQUIVALENT": 4}
    out = tmp_path / "legal.sqlite"
    result = create_snapshot(out, p18, seed, findings)
    assert result["checks"]["foreign_key_violations"] == 0
    assert result["counts"]["comparison_rows"] == 882
    assert result["counts"]["p18_source_units"] == 2280
    assert result["counts"]["officially_verified"] == 0
    with closing(sqlite3.connect(out.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        hit = find_topics(db, "Bộ luật Dân sự")
        assert hit and any(row["law_code"] == "BLDS2015" for row in hit)
        assert all(row["gate"] == "PENDING_REVIEW" for row in hit)
        assert not find_topics(db, " OR * [] ")
        assert not any(row[1] in {"content", "raw_text", "content_norm"}
                       for row in db.execute("pragma table_info(article_version)"))
        assert len(coverage(db)["modes"]) == 8
    with pytest.raises(FileExistsError):
        create_snapshot(out, p18, seed, findings)


def test_generated_p18_point_has_two_exact_source_ranges():
    raw = "1. Điều kiện chung:\r\n  a) Nội dung một\r\n  b) Nội dung hai."
    spans = parse_structure(raw)
    row = "[A - Điều 9 - Khoản 1 - Điểm b] Điều kiện chung: Nội dung hai."
    state, proof = align_unit(raw, spans, row, "A", "9", "1", "b")
    assert state == "CONTEXT_AND_POINT_EQUIVALENT"
    assert [raw[p["start"]:p["end"]] for p in proof] == ["Điều kiện chung:", "Nội dung hai."]
    assert align_unit(raw, spans, row, "B", "9", "1", "b") == ("HEADER_MISMATCH", [])
    assert align_unit(raw, spans, row.replace("hai.", "ba."), "A", "9", "1", "b")[0] == "LABEL_MATCH_BODY_DIFF"


def test_builder_zero_is_unnumbered_article_with_no_clause_inference():
    raw = "Điều kiện rõ ràng.\nPhần tiếp theo."
    spans = parse_structure(raw)
    row = "[A - Điều 88a. Tên điều] Điều kiện rõ ràng. Phần tiếp theo."
    state, proof = align_unit(raw, spans, row, "A", "88a", "0", None)
    assert state == "UNNUMBERED_ARTICLE_EQUIVALENT"
    assert len(proof) == 1 and proof[0]["kind"] == "article"
    assert raw[proof[0]["start"]:proof[0]["end"]] == raw
    assert align_unit(raw, spans, row, "A", "88", "0", None) == ("HEADER_MISMATCH", [])

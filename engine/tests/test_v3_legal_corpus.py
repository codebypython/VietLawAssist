from datetime import date
from hashlib import sha256
from pathlib import Path
import os
import sqlite3
from contextlib import closing
import json

import pytest

from research.v3.unified.legal_corpus import (
    AUDIT_NAME, CHECKED_THROUGH, PRODUCTION_DB, EVIDENCE_PINS, SNAPSHOT,
    Edition, LegalCorpus, Verification, _checked_editions, _hash, _pinned_bytes, _reconcile_extension, build,
)
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def artifact():
    home = os.environ.get("VLA_V3_DATA_HOME")
    if not home:
        pytest.skip("Set VLA_V3_DATA_HOME for end-to-end testing of the real source snapshots")
    base = Path(home)
    knowledge = base / "03-knowledge"
    p18 = base / "v18-inputs/civil.db"
    legal = base / "unified/legal"
    return knowledge, p18, legal


@pytest.fixture(scope="module")
def corpus(artifact):
    _, _, path = artifact
    return LegalCorpus(path / PRODUCTION_DB)


def test_rejects_content_drift_or_wrong_url_in_pinned_editions():
    content = "1. Phần thứ nhất.\na) Trường hợp thứ nhất."
    valid_url = "https://vbpl.vn/van-ban/chi-tiet/"
    start = date(2017, 1, 1)
    proof = Verification("MATCH_NFC_WHITESPACE", valid_url, "pinned", {}, _hash(" ".join(content.split())))
    first = Edition("example", start, date(2018, 1, 1), content, proof)
    second = Edition("example", date(2018, 1, 1), None, content, proof)
    assert len(list(_checked_editions("BLDS2015_D10", [second, first]))) == 2

    late_first = Edition("example", start, date(2018, 1, 2), content, proof)
    with pytest.raises(ValueError, match="Overlapping"):
        list(_checked_editions("BLDS2015_D10", [late_first, second]))
    with pytest.raises(ValueError, match="integrity"):
        list(_checked_editions("BLDS2015_D10", [Edition("example", start, None, "wrong body", proof)]))
    fake_proof = Verification(proof.method, "https://vbpl.vn.example.test", proof.reference, {}, proof.text_sha256)
    with pytest.raises(ValueError, match="integrity"):
        list(_checked_editions("BLDS2015_D10", [Edition("example", start, None, content, fake_proof)]))


def test_changed_evidence_cannot_be_silently_used(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    evidence.write_bytes(b"different snapshot")
    with pytest.raises(ValueError, match="Input SHA256 changed"):
        _pinned_bytes(evidence, EVIDENCE_PINS[SNAPSHOT])


def test_seed_comparison_units_and_reproducibility(artifact, tmp_path):
    knowledge, p18, legal = artifact
    workspace = Path(__file__).resolve().parents[2]
    built = build(workspace, knowledge, p18, tmp_path / "next")
    before = json.loads((legal / AUDIT_NAME).read_text(encoding="utf-8"))
    assert built == before
    assert built["sqlite_sha256"] == sha256((legal / PRODUCTION_DB).read_bytes()).hexdigest()
    assert (built["p18_articles"], built["candidate_articles"], built["added_articles"]) == (714, 882, 168)
    assert built["p18_subunits"] == 2280
    assert sum(built["p18_subunit_reconciliation"].values()) == 2280
    assert sum(built["article_status"].values()) == 882
    contested = [row for row in built["articles"] if row["date_disagreement"]]
    assert len(contested) == 9
    assert all(row["disposition"] == "DATED_TEXT_MATCH" for row in contested)
    with pytest.raises(FileExistsError):
        build(workspace, knowledge, p18, tmp_path / "next")
    uri = (tmp_path / "next" / PRODUCTION_DB).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT COUNT(*) FROM legal_transition").fetchone()[0] == 3


def test_exact_point_lookup_requires_matching_article_and_date(corpus):
    assert corpus.lookup("BLDS2015_D644", date(2016, 12, 31)) is None
    official = corpus.lookup("BLDS2015_D644", date(2017, 1, 1), clause="1", point="a")
    assert official and official["unit_content"] == "a) Con chưa thành niên, cha, mẹ, vợ, chồng;"
    assert official["unit_sha256"] == _hash(official["unit_content"])
    assert official["instrument"] == "91/2015/QH13"
    assert official["source_url"].startswith("https://vbpl.vn/")
    assert corpus.lookup("BLHS2015_D644", CHECKED_THROUGH) is None
    assert corpus.lookup("BLDS2015_D644", CHECKED_THROUGH, clause="1", point="z") is None
    carried_forward = corpus.lookup("BLDS2015_D644", date(2027, 1, 1), clause="1", point="a")
    assert carried_forward == official


def test_article9_recovers_official_second_clause(corpus):
    repaired = corpus.lookup("BLHS2015_D9", CHECKED_THROUGH, clause="2")
    assert repaired and "pháp nhân thương mại" in repaired["unit_content"]
    assert repaired["normalization_sha256"] == "3c5aa07ba65771bed07ce77479f9d5730bf7654e4f6a518e53d1e7c96379223d"
    assert corpus.lookup("BLHS2015_D250", date(2025, 6, 30)) is None
    assert corpus.lookup("BLHS2015_D250", date(2025, 7, 1))["instrument"].endswith("86/2025/QH15")
    assert corpus.lookup("BLHS2015_D91", CHECKED_THROUGH) is None


def test_publication_boundary_and_no_fabricated_exact_hits(corpus, artifact):
    independent = corpus.lookup("VBQPPL2025_D54", date(2025, 6, 30), clause="2", point="b")
    assert independent and independent["valid_until_exclusive"] == "2025-07-01"
    current = corpus.lookup("VBQPPL2025_D54", date(2025, 7, 1), clause="2", point="d")
    assert current and current["edition_id"] != independent["edition_id"]
    assert "điểm a, b và c khoản này" in current["unit_content"]
    assert current["source_url"].endswith("87-2025-qh15.pdf")
    assert current["valid_until_exclusive"] is None
    with CorpusStore(artifact[-1] / PRODUCTION_DB) as compatibility:
        article = compatibility.get_doc_by_id("BLDS2015_D644")
        resolved = corpus.resolve(article, CHECKED_THROUGH)
        assert resolved and resolved.verification_status == "verified_official"
        candidate = compatibility.get_doc_by_id("TCTAND2024_D4")
        assert candidate and corpus.resolve(candidate, CHECKED_THROUGH) is None
    assert corpus.search('" OR ( )', CHECKED_THROUGH) == []
    matches = corpus.search("người thừa kế", CHECKED_THROUGH)
    assert len(matches) == 5
    assert all(isinstance(row["edition_id"], str) and row["source_url"] for row in matches)



def test_labor_quantity_and_point_repaired_from_official_gazette(corpus):
    wage = corpus.lookup("BLLD2019_D98", CHECKED_THROUGH, clause="3")
    assert wage and "20%" in wage["unit_content"] and "khoản 1 và khoản 2" in wage["unit_content"]
    assert wage["source_url"].startswith("https://congbaocdn.chinhphu.vn/")
    holiday = corpus.lookup("BLLD2019_D112", CHECKED_THROUGH, clause="1", point="đ")
    assert holiday and "02 ngày" in holiday["unit_content"]
    assert "Giỗ Tổ Hùng Vương" in corpus.lookup("BLLD2019_D112", CHECKED_THROUGH, clause="1", point="e")["unit_content"]
    assert corpus.lookup("BLLD2019_D112", date(2020, 12, 31)) is None


def test_edition_overlay_preserves_prior_original_and_detects_conflicts():
    earlier = date(2017, 1, 1)
    published = date(2020, 1, 1)
    content = "1. Nội dung kiểm tra."
    proof = Verification("MATCH_NFC_WHITESPACE", "https://vbpl.vn/", "first", {}, _hash(content))
    original = Edition("original", earlier, None, content, proof)
    checked = Edition("new", published, None, content, proof)
    merged = _reconcile_extension([original], (checked,))
    assert [(row.start, row.through_exclusive, row.instrument) for row in merged] == [
        (earlier, published, "original"), (published, None, "new"),
    ]
    conflicting = Verification("MATCH_NFC_WHITESPACE", "https://vbpl.vn/", "second", {}, _hash("Nội dung khác."))
    with pytest.raises(ValueError, match="conflicts"):
        _reconcile_extension([original], (Edition("new", published, None, "Nội dung khác.", conflicting),))


def test_get_article_uses_dated_text_without_compatibility_candidate(corpus):
    original = corpus.get_article("VBQPPL2025_D54", date(2025, 6, 30))
    current = corpus.get_article("VBQPPL2025_D54", date(2025, 7, 1))
    assert original and current
    assert original.content != current.content
    assert original.law_code == current.law_code == "VBQPPL2025"
    assert original.effective_date == "2025-04-01" and current.effective_date == "2025-07-01"
    assert corpus.get_article("VBQPPL2025_D54", date(2025, 3, 31)) is None
    assert corpus.get_article("BLHS2015_D91", CHECKED_THROUGH) is None


def test_compatibility_course_chunks_remain_searchable(artifact):
    path = artifact[-1].with_name("legal-course") / PRODUCTION_DB
    if not path.is_file():
        pytest.skip("Build the course-compatible corpus with --include-course")
    uri = path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assert db.execute("SELECT COUNT(*) FROM textbook_chunks").fetchone() == (71,)
        assert db.execute("SELECT COUNT(*) FROM legal_article_audit").fetchone() == (882,)


def test_combined_extension_rebuild_and_dated_criminal_editions(artifact, tmp_path):
    knowledge, p18, prior = artifact
    home = prior.parent
    combined = home / os.environ.get("VLA_V3_LEGAL_RELEASE", "legal-next-3")
    if not combined.is_dir():
        pytest.skip("Build the combined release with the criminal and social sources")
    workspace = Path(__file__).resolve().parents[2]
    result = build(
        workspace, knowledge, p18, tmp_path / "combined", include_course=True,
        criminal_sources=home / "legal-criminal",
        social_evidence=home / "legal-social" / os.environ.get("VLA_V3_SOCIAL_EVIDENCE", "verified-v3.json"),
    )
    assert result == json.loads((combined / AUDIT_NAME).read_text(encoding="utf-8"))
    assert result["sqlite_sha256"] == sha256((combined / PRODUCTION_DB).read_bytes()).hexdigest()
    assert result["course_chunks"] == 71
    editions = LegalCorpus(combined / PRODUCTION_DB, expected_sha256=result["sqlite_sha256"])
    before = editions.lookup("BLHS2015_D134", date(2025, 12, 31), clause="1", point="g")
    after = editions.lookup("BLHS2015_D134", date(2026, 1, 1), clause="1", point="g")
    assert before and "tư pháp" in before["unit_content"]
    assert after and "tư pháp" not in after["unit_content"]
    assert editions.lookup("BLHS2015_D169", CHECKED_THROUGH, clause="2") is not None
    assert editions.lookup("BLHS2015_D174", CHECKED_THROUGH, clause="2", point="g") is None
    assert editions.lookup("BLHS2015_D174", CHECKED_THROUGH, clause="2", point="g", allow_repealed=True)
    assert editions.get_article("BLLD2019_D122", CHECKED_THROUGH)
    constitution = editions.lookup("HP2013_D2", CHECKED_THROUGH, clause="3")
    assert constitution and "Quyền lực nhà nước" in constitution["unit_content"]
    labor = editions.lookup("BLLD2019_D127", CHECKED_THROUGH, clause="2")
    assert labor and "Phạt tiền, cắt lương" in labor["unit_content"]

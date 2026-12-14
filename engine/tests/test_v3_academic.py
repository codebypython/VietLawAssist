from pathlib import Path
import sqlite3
import unicodedata

import pytest

from research.v3.unified.academic import (
    AcademicIndex,
    BOOK,
    DDL,
    STUDY,
    _document,
    _text,
    build,
    scan_text,
    sha256,
)


@pytest.fixture
def index(tmp_path):
    path = tmp_path / "academic.sqlite"
    db = sqlite3.connect(path)
    with db:
        db.executescript(DDL)
        for source in (BOOK, STUDY):
            db.execute("INSERT INTO source VALUES (?,?,?,?,?)", (source, "Học liệu thử", "2023", "b" * 64, "a" * 64))
        db.execute("INSERT INTO chapter VALUES (?,?,?,?,?)", (2, "Lý luận pháp luật", 55, 56, "Ôn tập"))
        db.executemany("INSERT INTO page VALUES (?,?,?,?,?,?,?)", [
            (55, 54, "visual_match", "body", 640, 980, "b" * 64),
            (56, 55, "visual_match", "body", 640, 980, "c" * 64),
        ])
        db.execute("INSERT INTO section VALUES (?,?,?,?,?,?,?)",
                   ("2.3", 2, "Quy phạm pháp luật", None, "2.3", 55, 56))
        _document(db, f"{STUDY}:section:2.3", STUDY, "2.3", "Quy phạm pháp luật",
                  "Phân tích giả định, quy định, chế tài.", review="authored")
        _document(db, f"{BOOK}:gt01", BOOK, "2.3", "Điều khoản",
                  "Theo lý luận, người vi phạm có thể chịu chế tài.", review="pending", confidence=95)
        _document(db, f"{BOOK}:gt02", BOOK, "2.3", "Chế tài", "Đoạn lỗi chế tài.",
                  review="pending", confidence=50, eligible=False, flags=["low_mean_ocr_confidence"])
        db.executemany("INSERT INTO span VALUES (?,?,?,?,?,?,?,?,?)", [
            (f"{BOOK}:gt01", 0, 55, 12, 15, 5, 60, 500, 120),
            (f"{BOOK}:gt01", 1, 56, 1, 2, 5, 20, 500, 90),
        ])
    db.close()
    return AcademicIndex(path, expected_sha256=sha256(path))


def test_search_distinguishes_academic_sources(index):
    hits = index.search("Chế tài là gì?")
    assert {item["source_id"] for item in hits} == {BOOK, STUDY}
    assert all(item["citation_role"] == "academic" and not item["is_current_law"] for item in hits)
    assert index.search("quy pham phap luat")[0]["doc_id"] == f"{STUDY}:section:2.3"
    assert all(item["source_id"] == STUDY for item in index.search("chế tài", include_pending_ocr=False))
    assert index.search("dieu")[0]["doc_id"] == f"{BOOK}:gt01"
    assert index.search("điều")[0]["doc_id"] == f"{BOOK}:gt01"
    assert index.search("???") == []


def test_dual_pages_and_inherited_review_status(index):
    hit = index.get(f"{BOOK}:gt01", location_only=True)
    assert [(s["pdf"], s["printed"]) for s in hit["spans"]] == [(55, 54), (56, 55)]
    assert hit["page_verified"] and not hit["text_image_checked"]
    assert hit["review_status"] == "pending"
    assert "content" not in hit
    assert index.get("unknown") is None
    blocked = index.get(f"{BOOK}:gt02")
    assert blocked["flags"] == ["low_mean_ocr_confidence"]
    assert "content" not in blocked


def test_unicode_and_pattern_checks():
    assert _text(unicodedata.normalize("NFD", "quy định")) == "quy định"
    assert scan_text("Quy tắc chung và Điều 7") == []
    assert scan_text("Bản lỗi \ufffd") == ["invalid_or_corrupted_text"]
    assert scan_text("a@example.invalid") == ["possible_email"]
    assert scan_text("012345678901") == ["possible_personal_id"]
    assert scan_text("+84 901 234 567") == ["possible_telephone"]


def test_input_and_runtime_pins(index, tmp_path: Path):
    with pytest.raises(ValueError, match="index digest mismatch"):
        AcademicIndex(index.path, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="limit"):
        index.search("luật", limit=0)
    with pytest.raises(ValueError, match="authored study source digest"):
        build(index.path, index.path, tmp_path / "unchanged")
    assert not (tmp_path / "unchanged").exists()



def test_query_coverage_beats_single_token_bm25():
    from research.v3.unified.academic import _query_words, _rank

    words, terms = _query_words("Giả định và chế tài")
    records = [
        {"doc_id": "single", "title": "Giả định", "content": "Giả định", "score": -18},
        {"doc_id": "coverage", "title": "Quy phạm", "content": "Giả định, quy định và chế tài", "score": -2},
    ]
    assert _rank(records, words, terms)[0]["doc_id"] == "coverage"

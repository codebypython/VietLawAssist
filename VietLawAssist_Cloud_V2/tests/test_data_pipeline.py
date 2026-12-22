"""Tests for Data Pipeline: dual-DB separation, ?mode=ro, WAL, NFC, determinism, and coverage."""

from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import (
    DEFAULT_SCHEMA_PATH,
    DEFAULT_SOURCE_DB,
    DEFAULT_SUPPLEMENTAL_PATH,
    build_sessions_db,
    build_vietlaw_db,
)
from VietLawAssist_Cloud_V2.symbolic.criminal_age_v2 import ART_12_CLAUSE_2_CATALOG
from VietLawAssist_Cloud_V2.tests.corpus_release import LAW180_CORPUS_SHA, assert_law180_snapshot
from VietLawAssist_Cloud_V2.tests.law180_inputs import law180_sources


def test_vietlaw_db_readonly_enforced(built_dbs: dict[str, Path]) -> None:
    db_path = built_dbs["vietlaw_db"]
    assert not db_path.with_name(db_path.name + "-wal").exists()
    assert not db_path.with_name(db_path.name + "-shm").exists()

    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            con.execute("INSERT INTO corpus_metadata (key, value) VALUES ('x', 'y')")
    finally:
        con.close()


def test_sessions_db_wal_and_foreign_keys(tmp_path: Path) -> None:
    sessions_db = tmp_path / "sessions.db"
    info = build_sessions_db(sessions_db, schema_path=DEFAULT_SCHEMA_PATH)
    assert info["journal_mode"] == "wal"
    assert info["foreign_keys"] == 1

    con = sqlite3.connect(str(sessions_db))
    con.execute("PRAGMA foreign_keys = ON;")
    try:
        con.execute(
            "INSERT INTO sessions (session_id, created_at, updated_at) VALUES ('s1', '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z')"
        )
        con.execute(
            "INSERT INTO turns (session_id, turn_index, role, content, created_at) "
            "VALUES ('s1', 1, 'user', 'Xin chào', '2026-11-24T00:00:01Z')"
        )
        turn_id = con.execute("SELECT id FROM turns WHERE session_id = 's1'").fetchone()[0]
        con.execute(
            "INSERT INTO feedback_flywheel (session_id, turn_id, query, mode, rating, created_at) "
            "VALUES ('s1', ?, 'Xin chào', 'FREE_CHAT', 1, '2026-11-24T00:00:02Z')",
            (turn_id,),
        )
        con.commit()

        # Deleting session must CASCADE turns and SET NULL on feedback_flywheel
        con.execute("DELETE FROM sessions WHERE session_id = 's1'")
        con.commit()

        assert con.execute("SELECT COUNT(*) FROM turns WHERE session_id = 's1'").fetchone()[0] == 0
        fb = con.execute("SELECT session_id, turn_id FROM feedback_flywheel").fetchone()
        assert fb == (None, None)
    finally:
        con.close()


def test_corpus_sha256_deterministic(tmp_path: Path) -> None:
    db1 = tmp_path / "v1.db"
    db2 = tmp_path / "v2.db"
    sources = law180_sources()
    r1 = build_vietlaw_db(
        db1,
        source_db_path=DEFAULT_SOURCE_DB,
        supplemental_path=DEFAULT_SUPPLEMENTAL_PATH,
        schema_path=DEFAULT_SCHEMA_PATH,
        **sources,
    )
    r2 = build_vietlaw_db(
        db2,
        source_db_path=DEFAULT_SOURCE_DB,
        supplemental_path=DEFAULT_SUPPLEMENTAL_PATH,
        schema_path=DEFAULT_SCHEMA_PATH,
        **sources,
    )
    assert r1["corpus_sha256"] == r2["corpus_sha256"] == LAW180_CORPUS_SHA
    assert r1["article_count"] == r2["article_count"] == 264
    assert r1["clause_count"] == r2["clause_count"] == 1162
    assert r1["textbook_chunk_count"] == r2["textbook_chunk_count"] == 71
    assert_law180_snapshot(db1, allow_verified_d12=True)
    assert_law180_snapshot(db2, allow_verified_d12=True)


@pytest.mark.parametrize(("sql", "reason"), [
    ("UPDATE articles SET verification_status = 'curated_unverified' WHERE id = 'BLDS2015_D630'",
     "Historical P6-05 rows changed: articles"),
    ("UPDATE article_clauses SET content = 'Nội dung bị sửa' WHERE clause_id = 'BLDS2015_D630_K5'",
     "Historical P6-05 rows changed: article_clauses"),
    ("UPDATE article_clauses SET content = 'Nội dung bị sửa' WHERE clause_id = 'BLHS2015_D180_K2'",
     "LAW-180 logical corpus SHA changed"),
])
def test_law180_snapshot_rejects_same_count_mutations(tmp_path, law180_db, sql, reason):
    broken = tmp_path / "corpus.db"
    broken.write_bytes(law180_db.read_bytes())
    con = sqlite3.connect(broken)
    try:
        assert con.execute(sql).rowcount == 1
        con.commit()
    finally:
        con.close()
    with pytest.raises(AssertionError, match=reason):
        assert_law180_snapshot(broken, allow_verified_d12=True)


def test_all_corpus_text_nfc_normalized(built_dbs: dict[str, Path]) -> None:
    con = sqlite3.connect(f"file:{built_dbs['vietlaw_db'].as_posix()}?mode=ro", uri=True)
    try:
        for title, content in con.execute("SELECT title, content FROM articles").fetchall():
            assert title == unicodedata.normalize("NFC", title)
            assert content == unicodedata.normalize("NFC", content)
        for ch_t, sec_t, content in con.execute(
            "SELECT chapter_title, section_title, content FROM textbook_chunks"
        ).fetchall():
            assert ch_t == unicodedata.normalize("NFC", ch_t)
            assert sec_t == unicodedata.normalize("NFC", sec_t)
            assert content == unicodedata.normalize("NFC", content)
    finally:
        con.close()


def test_curriculum_statutory_completeness(built_dbs: dict[str, Path]) -> None:
    con = sqlite3.connect(f"file:{built_dbs['vietlaw_db'].as_posix()}?mode=ro", uri=True)
    try:
        # All 28 crimes of Art. 12(2) BLHS 2015 must exist
        for art_num in ART_12_CLAUSE_2_CATALOG:
            row = con.execute(
                "SELECT id FROM articles WHERE law_code='BLHS2015' AND article_number=?",
                (art_num,),
            ).fetchone()
            assert row is not None, f"Missing BLHS2015 Điều {art_num}"

        # BLTTHS Art. 417 + BLDS inheritance core + HP2013 113/114
        required = [
            ("BLTTHS2015", 417),
            ("HP2013", 65),
            ("HP2013", 113),
            ("HP2013", 114),
            ("BLDS2015", 463),
            ("BLDS2015", 609),
            ("BLDS2015", 612),
            ("BLDS2015", 615),
            ("BLDS2015", 620),
            ("BLDS2015", 621),
            ("BLDS2015", 644),
            ("BLDS2015", 651),
            ("BLDS2015", 652),
            ("BLDS2015", 659),
            ("BLDS2015", 660),
        ]
        for lc, num in required:
            row = con.execute(
                "SELECT id FROM articles WHERE law_code=? AND article_number=?",
                (lc, num),
            ).fetchone()
            assert row is not None, f"Missing {lc} Điều {num}"

        # LDD2013 must be marked inactive
        ldd = con.execute("SELECT is_active FROM articles WHERE law_code='LDD2013'").fetchone()
        assert ldd is not None and ldd[0] == 0

        # All 9 textbook chapters covered
        chapters = {
            r[0]
            for r in con.execute(
                "SELECT DISTINCT chapter_number FROM textbook_chunks WHERE chapter_number > 0"
            ).fetchall()
        }
        assert set(range(1, 10)).issubset(chapters)
    finally:
        con.close()

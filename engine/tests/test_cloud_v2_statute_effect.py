"""Verify the effective VBQPPL provisions in the Cloud V2 corpus."""
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from VietLawAssist_Cloud_V2.data.build_databases import build_vietlaw_db

SEED = Path(__file__).resolve().parents[2] / "VietLawAssist_Cloud_V2/data/canonical_2026"
UNIT_CODE = "TB_CH02_2.3.4_2.3.5"


def test_seed_records_effective_dates_without_indexing_other_versions():
    seed = json.loads((SEED / "canonical_statutes_2026.json").read_bytes())
    laws = {law["code"]: law for law in seed["documents"]}
    assert laws["VBQPPL2015"]["effective_to"] == "2025-03-31"
    assert laws["VBQPPL2015"]["status"] == "SUPERSEDED"
    assert "VBQPPL2026" not in laws

    law = laws["VBQPPL2025"]
    assert law["effective_from"] == "2025-04-01"
    assert law["effective_to"] == "2027-02-28"
    assert law["status"] == "ACTIVE"
    articles = {a["article_number"]: a for a in law["articles"]}
    assert len(articles) == len(law["articles"])
    assert {4, 53, 54, 55, 57, 58, 71, 72} <= articles.keys()
    for number in (54, 55, 57):
        assert articles[number]["effective_from"] == "2025-07-01"
        assert "87-2025-qh15.pdf" in articles[number]["verification_source"]


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    path = tmp_path_factory.mktemp("statute_effect") / "vietlaw_v2.db"
    built = build_vietlaw_db(path)
    manifest = json.loads((SEED / "seed_manifest.json").read_bytes())
    assert built["corpus_sha256"] == manifest["corpus_logical_sha256"]
    assert built["article_count"] == manifest["article_count"]
    assert built["document_count"] == manifest["document_count"]
    assert built["textbook_chunk_count"] == manifest["curriculum_unit_count"]
    for name in ("statutes", "curriculum"):
        raw = (SEED / f"canonical_{name}_2026.json").read_bytes()
        assert hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == manifest[f"{name}_sha256"]
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        yield db


def test_active_article_55_and_its_two_prohibitions_are_in_fts(corpus):
    rows = corpus.execute(
        """
        SELECT a.id, a.verification_status
        FROM articles_fts JOIN articles a ON a.rowid = articles_fts.rowid
        WHERE articles_fts MATCH ? AND a.is_active = 1
        """,
        ('"hiệu lực trở về trước" AND "trách nhiệm pháp lý nặng hơn"',),
    ).fetchall()
    assert ("VBQPPL2025_D55", "verified_official") in rows
    clauses = dict(corpus.execute(
        "SELECT clause_id, content FROM article_clauses WHERE article_id = ?",
        ("VBQPPL2025_D55",),
    ))
    assert "Hội đồng nhân dân, Ủy ban nhân dân cấp tỉnh" in clauses["VBQPPL2025_D55_K1"]
    assert "vào thời điểm thực hiện hành vi đó" in clauses["VBQPPL2025_D55_K2_Pa"]
    assert "Quy định trách nhiệm pháp lý nặng hơn" in clauses["VBQPPL2025_D55_K2_Pb"]
    assert "Chủ tịch Ủy ban nhân dân cấp tỉnh" in clauses["VBQPPL2025_D55_K3"]
    assert "Hội đồng nhân dân cấp xã, Ủy ban nhân dân cấp xã" in clauses["VBQPPL2025_D55_K3"]
    historical = corpus.execute(
        "SELECT article_number, is_active FROM articles WHERE law_code = ? AND article_number IN (152, 156)",
        ("VBQPPL2015",),
    ).fetchall()
    assert set(historical) == {(152, 0), (156, 0)}


def test_application_rule_and_curriculum_track_the_current_law(corpus):
    numbered = corpus.execute(
        "SELECT DISTINCT clause_number FROM article_clauses WHERE article_id = ? ORDER BY clause_number",
        ("VBQPPL2025_D58",),
    ).fetchall()
    assert numbered == [(1,), (2,), (3,), (4,), (5,), (6,)]

    chunk, = corpus.execute(
        """
        SELECT t.content FROM textbook_fts JOIN textbook_chunks t ON t.rowid = textbook_fts.rowid
        WHERE textbook_fts MATCH ? AND t.chunk_id = ?
        """,
        ('"hiệu lực trở về trước"', UNIT_CODE),
    ).fetchone()
    for marker in (
        "45 ngày", "10 ngày", "khoản 2 Điều 58", "khoản 3 Điều 7",
        "01/04/2025", "30/06/2025", "01/07/2025", "28/02/2027", "01/03/2027",
        "Điều 65", "Điều 83", "32/2026/QH16",
    ):
        assert marker in chunk
    assert "Điều 79" not in chunk
    assert "Chỉ áp dụng trong trường hợp nhân đạo" not in chunk

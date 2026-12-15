from contextlib import closing
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

import pytest

from research.v3.knowledge import estate_edition as supplement
from research.v3.unified.legal_corpus import LegalCorpus
from VietLawAssist_Cloud_V2.backend.exam_estate import solve_estate_exam
from VietLawAssist_Cloud_V2.rag.fts_search import CorpusStore


@pytest.fixture(scope="module")
def local_inputs(tmp_path_factory):
    home = os.getenv("VLA_ESTATE_HOME")
    if not home:
        pytest.skip("set VLA_ESTATE_HOME to the verified VietLaw V3 handoff directory")
    work = Path(home)
    base = work / "unified/ops-007/integration-037/quality-clean/webroot/civil.db"
    sources = work / "unified/legal-family"
    dest = tmp_path_factory.mktemp("estate")
    return base, sources, dest


def test_reject_wrong_base_without_creating_candidate(tmp_path):
    base = tmp_path / "wrong.db"
    base.write_bytes(b"not the approved base")
    dest = tmp_path / "candidate"
    with pytest.raises(ValueError, match="base SHA-256"):
        supplement.build(base, tmp_path, dest)
    assert not dest.exists()
    assert base.read_bytes() == b"not the approved base"


def test_exact_clause_date_and_source_bound_to_candidate(local_inputs):
    base, sources, work = local_inputs
    receipt = supplement.build(base, sources, work / "candidate")
    corpus_path = work / "candidate" / "vietlaw_legal.db"
    assert receipt["candidate_sha256"] == sha256(corpus_path.read_bytes()).hexdigest()
    from research.v3.unified.stage_bundle import _legal_source
    pin = _legal_source(corpus_path, corpus_path.with_name("audit.json"), "sqlite_sha256")
    assert pin["sha256"] == receipt["candidate_sha256"]
    assert sha256(base.read_bytes()).hexdigest() == supplement.BASE_SHA256
    assert receipt["checked_through"] == "2026-12-14"
    legal = LegalCorpus(corpus_path, expected_sha256=receipt["candidate_sha256"])
    store = CorpusStore(str(corpus_path))
    try:
        assert store.exact_article_lookup("HNGD2014", 66, clause_number=2)[0].doc_id == supplement.ARTICLE_ID
    finally:
        store.close()
    assert legal.get_article(supplement.ARTICLE_ID, date(2014, 12, 31)) is None
    clause = legal.lookup(supplement.ARTICLE_ID, date(2015, 1, 1), clause="2")
    assert clause["valid_from"] == "2015-01-01"
    assert clause["source_url"] == supplement.ARTICLE_URL
    assert "tài sản chung của vợ chồng được chia đôi, trừ trường hợp" in clause["unit_content"]
    assert "thỏa thuận về chế độ tài sản" in clause["unit_content"]
    assert legal.lookup(supplement.ARTICLE_ID, date(2025, 3, 1), clause="5") is None
    for day in (date(2026, 12, 15), date(2027, 1, 13), date(2027, 12, 14)):
        assert legal.get_article(supplement.ARTICLE_ID, day).doc_id == supplement.ARTICLE_ID
        applied = legal.lookup(supplement.ARTICLE_ID, day, clause="2")
        assert applied["unit_content"] == clause["unit_content"]
        assert applied["source_url"] == supplement.ARTICLE_URL
        assert legal.lookup(supplement.ARTICLE_ID, day, clause="5") is None
    assert any(row["master_id"] == supplement.ARTICLE_ID for row in legal.search(
        "tài sản chung của vợ chồng được chia đôi", date(2025, 3, 1), limit=20,
    ))
    with closing(sqlite3.connect(corpus_path)) as db:
        assert db.execute("SELECT count(*) FROM articles").fetchone() == (884,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_build_is_reproducible_and_never_overwrites(local_inputs):
    base, sources, work = local_inputs
    first = supplement.build(base, sources, work / "first")
    second = supplement.build(base, sources, work / "second")
    assert first == second
    assert (work / "first/audit.json").read_bytes() == (work / "second/audit.json").read_bytes()
    with pytest.raises(FileExistsError):
        supplement.build(base, sources, work / "first")


def test_side_chat_solver_sources_lookup_at_opening_date(local_inputs):
    base, sources, work = local_inputs
    path = work / "demo"
    receipt = supplement.build(base, sources, path)
    cases = Path(__file__).resolve().parents[2] / "research/v3/unified/exam_dev_data/cases.jsonl"
    demo = next(row for row in map(json.loads, cases.read_text(encoding="utf-8").splitlines())
                if row["id"] == "v31-dev-estate-will-and-intestacy")
    result = solve_estate_exam(demo["question"])
    assert result["status"] == "solved"
    legal = LegalCorpus(path / "vietlaw_legal.db", expected_sha256=receipt["candidate_sha256"])
    old = LegalCorpus(base)
    needed = {source.replace(":", "_D", 1) for source in result["required_sources"]}
    event = date(2025, 3, 1)
    assert {name for name in needed if not old.get_article(name, event)} == {supplement.ARTICLE_ID}
    for name in needed:
        hit = legal.get_article(name, event)
        assert hit is not None and hit.verification_status == "verified_official", name

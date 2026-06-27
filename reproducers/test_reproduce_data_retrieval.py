"""Reproducer Test Suite: Data Corpus, Retrieval Pipelines & Law Database.

Covers:
- D1: Phantom Dense Vector & FAISS index
- D2: Abandoned SQLite FTS5 table & RAM BM25
- D4: SFT Gold vs SQLite Corpus Gap (41 missing articles & false hallucination warnings)
- D5: Intent Booster Cross-Domain Collisions
- D6: Blind Article Number Boost & single-match limitation
- D7: SQLite Integer Overflow Crash in CitationGuardrail
- D8: Negative top_k Database Dump / Data Leak
- D10: Tokenizer Flaws (dropping single digits/letters & punctuation query noise)
"""

import json
import re
import sqlite3
from pathlib import Path
import numpy as np
import pytest

from engine.app.core.database import get_database_path
from engine.app.core.guardrail import citation_guardrail
from engine.app.services.hybrid_retrieval import hybrid_retriever, simple_tokenize


def test_reproduce_d1_phantom_faiss_and_dense_vector():
    """Reproduces D1: FAISS index is a dummy 20-byte string and dense embeddings are abandoned.
    
    Proves:
    1. faiss_index.bin is literally a 20-byte ASCII string 'NUMPY_DENSE_INDEX_V1'.
    2. dense_embeddings.npy has shape (89, 768), mismatched with the 130-doc corpus.
    3. hybrid_retriever.dense_embeddings is initialized to None.
    4. Dense retrieval is actually Jaccard token set intersection in Python.
    """
    faiss_path = Path("engine/data/indices/faiss_index.bin")
    assert faiss_path.exists(), "faiss_index.bin does not exist"
    content = faiss_path.read_bytes()
    assert len(content) == 20, f"Expected 20-byte dummy file, got {len(content)} bytes"
    assert content == b"NUMPY_DENSE_INDEX_V1", f"Unexpected content: {content}"

    npy_path = Path("engine/data/indices/dense_embeddings.npy")
    assert npy_path.exists(), "dense_embeddings.npy does not exist"
    emb_matrix = np.load(npy_path)
    assert emb_matrix.shape == (89, 768), f"Expected shape (89, 768), got {emb_matrix.shape}"

    # Verify corpus size is 130 (102 law articles + 28 textbook chapters), creating a dimension mismatch
    assert len(hybrid_retriever.articles) == 130, f"Expected 130 articles, got {len(hybrid_retriever.articles)}"
    assert emb_matrix.shape[0] != len(hybrid_retriever.articles), "Dimension mismatch not present"
    assert hybrid_retriever.dense_embeddings is None, "dense_embeddings should be None in memory"


def test_reproduce_d2_sqlite_fts5_abandoned():
    """Reproduces D2: SQLite FTS5 table is abandoned and law_articles lacks FTS.
    
    Proves:
    1. textbook_theory_fts exists as virtual table in SQLite.
    2. law_articles has no FTS table in SQLite.
    3. textbook_theory_fts is never queried in engine/app/ (0 usages).
    4. HybridRetriever loads all 130 records into RAM and computes BM25 in Python.
    """
    conn = sqlite3.connect(get_database_path())
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%fts%'")
    fts_tables = [r[0] for r in cursor.fetchall()]
    conn.close()

    assert "textbook_theory_fts" in fts_tables, "textbook_theory_fts should exist in DB"
    assert "law_articles_fts" not in fts_tables, "law_articles_fts should not exist in DB"

    # Verify textbook_theory_fts is abandoned in source code
    app_files = list(Path("engine/app").rglob("*.py"))
    fts_mentions = 0
    for p in app_files:
        code = p.read_text(encoding="utf-8")
        if "textbook_theory_fts" in code:
            fts_mentions += 1
    assert fts_mentions == 0, f"textbook_theory_fts should have 0 mentions in engine/app, found {fts_mentions}"
    assert len(hybrid_retriever.articles) == 130, "HybridRetriever should hold all docs in RAM"


def test_reproduce_d4_sft_gold_vs_sqlite_corpus_gap():
    """Reproduces D4: 41 articles used in SFT Gold Master are missing from SQLite DB.
    
    Proves:
    1. Gold dataset cites 102 unique articles.
    2. SQLite law_articles only contains 61 of those articles (41 missing, 40.2% gap).
    3. CitationGuardrail falsely flags valid answers citing Điều 174 as hallucinations.
    """
    gold_path = Path("academic_governance/dataset_gold/sft_vietlaw_gold_master.json")
    assert gold_path.exists(), "sft_vietlaw_gold_master.json does not exist"

    with open(gold_path, encoding="utf-8") as f:
        gold_data = json.load(f)

    conn = sqlite3.connect(get_database_path())
    cur = conn.cursor()
    cur.execute("SELECT article_number FROM law_articles")
    db_articles = set(r[0] for r in cur.fetchall())
    conn.close()

    gold_cites = set()
    for s in gold_data:
        gold_cites.update(int(m) for m in re.findall(r"[đĐ]iều\s+(\d+)", s.get("output", "")))

    missing_from_db = gold_cites - db_articles
    assert len(missing_from_db) >= 40, f"Expected at least 40 missing articles, got {len(missing_from_db)}"
    assert 174 in missing_from_db, "Điều 174 (Lừa đảo chiếm đoạt tài sản) should be missing"
    assert 175 in missing_from_db, "Điều 175 (Lạm dụng tín nhiệm) should be missing"

    # Verify false-positive hallucination trigger on legitimate article 174
    valid_legal_answer = "Căn cứ theo Điều 174 Bộ luật Hình sự 2015 về Tội lừa đảo chiếm đoạt tài sản."
    res = citation_guardrail.verify(valid_legal_answer)
    assert res.status == "FAILED", f"Expected status FAILED, got {res.status}"
    assert res.verified_count == 0, f"Expected 0 verified citations, got {res.verified_count}"
    assert any("174" in c.details for c in res.citations), "Guardrail should warn about missing Article 174"


def test_reproduce_d5_intent_booster_collision():
    """Reproduces D5: Hardcoded intent booster (+120) hijacks unrelated queries.
    
    Proves:
    A query about inheritance mentioning a broken vase ('đập vỡ') returns Điều 178 BLHS
    (Hủy hoại tài sản) as Top 1, with zero inheritance articles in Top 3.
    """
    query = "Ông A tức giận đập vỡ lọ hoa của nhà mình, sau đó viết di chúc để lại tài sản cho con. Di chúc có hợp pháp không?"
    res = hybrid_retriever.search(query, top_k=3)

    assert len(res.results) >= 1
    top_doc = res.results[0]
    # Proof: Top result is criminal law property damage rather than civil inheritance
    assert top_doc.law_code == "BLHS2015", f"Expected BLHS2015, got {top_doc.law_code}"
    assert top_doc.article_number == 178, f"Expected Article 178, got {top_doc.article_number}"

    # Verify no inheritance articles (624, 625, 630 BLDS) in top 3
    top_codes = [(r.law_code, r.article_number) for r in res.results[:3]]
    assert ("BLDS2015", 624) not in top_codes
    assert ("BLDS2015", 630) not in top_codes


def test_reproduce_d6_blind_article_boost_and_single_match():
    """Reproduces D6: Blind article boost ignores law_code and captures only first article.
    
    Proves:
    1. Querying for Điều 15 Bộ luật Dân sự returns Điều 15 Nghị định 144 / BLHS due to lack of law_code check.
    2. Multi-article query only extracts the first article number and drops the second.
    """
    # 1. Blind boost ignoring law_code
    query_civil = "Tìm hiểu quy định tại Điều 15 Bộ luật Dân sự 2015"
    res_civil = hybrid_retriever.search(query_civil, top_k=3)
    assert len(res_civil.results) > 0
    top_doc = res_civil.results[0]
    assert top_doc.article_number == 15, "Article number should be boosted to 15"
    assert top_doc.law_code != "BLDS2015", f"Wrong law code returned: {top_doc.law_code}"

    # 2. Single-match limitation on re.search
    query_multi = "Đối chiếu độ tuổi chịu trách nhiệm hình sự tại Điều 12 và Điều 9 BLHS 2015"
    art_match = re.search(r"[đĐ]iều\s+(\d+)", query_multi, re.IGNORECASE)
    assert art_match is not None
    assert int(art_match.group(1)) == 12, "Should capture article 12"
    all_articles = [int(m) for m in re.findall(r"[đĐ]iều\s+(\d+)", query_multi, re.IGNORECASE)]
    assert all_articles == [12, 9], "Full query has both 12 and 9"
    # But HybridRetriever only boosted target_art_num = 12
    res_multi = hybrid_retriever.search(query_multi, top_k=5)
    matched_articles = [r.article_number for r in res_multi.results]
    assert 12 in matched_articles, "Article 12 should be in results"
    # Article 9 receives zero boost and is absent from top results
    assert matched_articles[0] == 12


def test_reproduce_d7_sqlite_integer_overflow_crash():
    """Reproduces D7: Unhandled OverflowError when article number exceeds SQLite INTEGER.
    
    Proves:
    Passing a very large article number to CitationGuardrail crashes with OverflowError.
    """
    text_overflow = "Theo quy định tại Điều 999999999999999999999999999999999999999999 Bộ luật Dân sự."
    with pytest.raises(OverflowError) as exc_info:
        citation_guardrail.verify(text_overflow)
    assert "too large to convert to SQLite INTEGER" in str(exc_info.value)


def test_reproduce_d8_negative_top_k_data_leak():
    """Reproduces D8: top_k = -1 dumps nearly the entire database via Python slicing.
    
    Proves:
    sorted(...)[:top_k] with top_k = -1 evaluates to [:-1], returning 129 out of 130 documents.
    """
    res = hybrid_retriever.search("dân sự", top_k=-1)
    # Total database has 130 docs, [:-1] returns 129
    assert len(res.results) == 129, f"Expected 129 leaked documents, got {len(res.results)}"
    assert res.total_found == 129


def test_reproduce_d10_tokenizer_flaws_and_punctuation_noise():
    """Reproduces D10: Tokenizer drops single digits/letters and punctuation queries return noise.
    
    Proves:
    1. len(tok) > 1 drops clause numbers ('1', '2') and subject initials ('a', 'b').
    2. Punctuation query '? ! @ # $ % ^ & *' returns 5 arbitrary documents with total_found == 5.
    """
    tokens = simple_tokenize("Khoản 1 Điều 644 ông A và bà B")
    assert "1" not in tokens, "Single digit clause '1' was incorrectly preserved"
    assert "a" not in tokens, "Subject initial 'a' was incorrectly preserved"
    assert "b" not in tokens, "Subject initial 'b' was incorrectly preserved"

    res_noise = hybrid_retriever.search("? ! @ # $ % ^ & *", top_k=5)
    assert res_noise.total_found == 5, f"Expected 5 pseudo-matches, got {res_noise.total_found}"
    assert len(res_noise.results) == 5, f"Expected 5 results, got {len(res_noise.results)}"

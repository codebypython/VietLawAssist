"""
VietLawAssist Unified — Tests for Hybrid Retrieval (test_hybrid_retrieval.py)
=============================================================================
Covers: Tokenization, BM25 Okapi IDF & scoring, Dense vector similarity,
Reciprocal Rank Fusion (RRF k=60), and HybridRetriever search capabilities.
"""

import pytest
from engine.app.services.hybrid_retrieval import (
    simple_tokenize,
    BM25Okapi,
    hybrid_retriever,
    SearchResponse
)


def test_tokenize_vietnamese():
    """Kiểm tra hàm tách từ đơn giản tiếng Việt."""
    text = "Điều 644 Bộ luật Dân sự 2015!"
    tokens = simple_tokenize(text)
    assert "điều" in tokens
    assert "644" in tokens
    assert "bộ" in tokens
    assert "luật" in tokens


def test_bm25_okapi_scoring():
    """Kiểm tra thuật toán BM25Okapi tính điểm chính xác."""
    corpus = [
        ["thừa", "kế", "theo", "pháp", "luật"],
        ["tội", "phạm", "hình", "sự", "nguy", "hiểm"],
        ["thừa", "kế", "di", "chúc", "hợp", "pháp"],
    ]
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(["thừa", "kế"])
    assert len(scores) == 3
    assert scores[0] > scores[1]  # Doc 0 có "thừa kế", Doc 1 không có
    assert scores[2] > scores[1]


def test_bm25_non_existent_token():
    """Kiểm tra từ khóa không có trong từ điển trả về điểm 0."""
    corpus = [["hợp", "đồng", "mua", "bán"]]
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(["từ_khóa_lạ"])
    assert scores[0] == 0.0


def test_hybrid_retriever_corpus_loaded():
    """Kiểm tra Retriever đã nạp đủ các điều luật từ SQLite."""
    assert len(hybrid_retriever.articles) >= 80


def test_hybrid_search_statutory_boost():
    """Kiểm tra tìm kiếm có từ khóa điều luật được ưu tiên thứ hạng cao."""
    res = hybrid_retriever.search("Điều 644 thừa kế", top_k=3)
    assert res.total_found > 0
    top_doc = res.results[0]
    assert top_doc.article_number == 644


def test_hybrid_search_response_structure():
    """Kiểm tra cấu trúc SearchResponse chuẩn pydantic."""
    res = hybrid_retriever.search("bộ luật hình sự", top_k=2)
    assert isinstance(res, SearchResponse)
    assert res.latency_ms >= 0.0
    assert len(res.results) <= 2
    if res.results:
        item = res.results[0]
        assert hasattr(item, "bm25_score")
        assert hasattr(item, "dense_score")
        assert hasattr(item, "rrf_score")
        assert hasattr(item, "rank")


def test_hybrid_search_empty_query():
    """Kiểm tra câu truy vấn rỗng trả về danh sách trống an toàn."""
    res = hybrid_retriever.search("", top_k=5)
    assert res.total_found == 0
    assert len(res.results) == 0


def test_rrf_rank_monotonicity():
    """Kiểm tra thứ hạng RRF giảm dần từ Rank 1 đến Rank N."""
    res = hybrid_retriever.search("quy phạm pháp luật", top_k=5)
    if len(res.results) >= 2:
        for i in range(len(res.results) - 1):
            assert res.results[i].rrf_score >= res.results[i + 1].rrf_score


def test_dense_embeddings_availability():
    """Kiểm tra tính sẵn sàng của ma trận dense embeddings 768-d thực tế (Khắc phục A10)."""
    assert hybrid_retriever.dense_embeddings is not None, "Dense embeddings must be loaded!"
    assert hybrid_retriever.dense_embeddings.shape[0] == len(hybrid_retriever.articles)
    assert hybrid_retriever.dense_embeddings.shape[1] == 768


def test_search_top_k_limit():
    """Kiểm tra tham số top_k giới hạn số lượng tài liệu chuẩn xác."""
    res_1 = hybrid_retriever.search("dân sự", top_k=1)
    res_4 = hybrid_retriever.search("dân sự", top_k=4)
    assert len(res_1.results) <= 1
    assert len(res_4.results) <= 4


def test_sqlite_fts5_native_execution_and_disclosure():
    """Kiểm tra SQLite FTS5 bm25() được ưu tiên thực thi và công bố minh bạch Feature Hashing (D1, D2)."""
    res = hybrid_retriever.search("thừa kế theo pháp luật", top_k=3)
    assert res.sparse_engine == "sqlite_fts5"
    assert res.dense_engine == "feature_hashing_768d"
    assert "Feature Hashing" in res.academic_disclosure
    assert "SQLite FTS5" in res.academic_disclosure
    assert res.total_found > 0


def test_sqlite_fts5_phrase_sanitization():
    """Kiểm tra hàm chuẩn hóa truy vấn FTS5 bọc ngoặc kép và chống lỗi cú pháp."""
    q_raw = 'Điều 644 "thừa kế" * ? ) ('
    fts_clean = hybrid_retriever.sanitize_fts5_query(q_raw)
    assert '"điều 644 thừa kế"' in fts_clean
    assert '"644"' in fts_clean
    assert '*' not in fts_clean
    assert '?' not in fts_clean


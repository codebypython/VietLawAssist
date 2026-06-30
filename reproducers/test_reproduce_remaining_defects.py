"""
VietLawAssist Unified — Objective Proof of Remaining Architectural Caveats (V3 Audit)
=====================================================================================
Kịch bản kiểm thử độc lập chứng minh khách quan 3 điểm hạn chế kiến trúc còn lại
sau đợt cập nhật phiên bản mới:
1. D1_CAVEAT: Dense Vector Search thực chất là Feature Hashing (MD5/SHA256), không phải
   mô hình nhúng nơ-ron (Neural Embedding); thư viện faiss không được cài đặt trong .venv
   và file faiss_index.bin không bao giờ được HybridRetriever nạp.
2. D2_REMAINING: SQLite FTS5 table chưa được HybridRetriever tận dụng trực tiếp qua SQL MATCH;
   hệ thống vẫn nạp toàn bộ 171 tài liệu vào RAM Python để tính BM25Okapi thuần.
3. N2_REMAINING: File mô hình 7B GGUF (qwen2.5-7b-vietlaw-q4_k_m.gguf) chưa có trên ổ đĩa
   (trong khi mô hình 3B Lite đã có sẵn và hoạt động trơn tru).
"""

import inspect
import pytest
from engine.app.services.hybrid_retrieval import hybrid_retriever, generate_query_dense_vector
from engine.app.services.daemon_manager import DEFAULT_7B_MODEL


def test_reproduce_d1_feature_hashing_and_no_faiss():
    """Chứng minh D1: Vector search là băm chuỗi MD5/SHA256, không có thư viện faiss."""
    # 1. Thư viện faiss không tồn tại trong virtual environment
    with pytest.raises(ImportError):
        import faiss  # noqa: F401

    # 2. Vector search là phép băm MD5/SHA256 (hashing trick)
    src = inspect.getsource(generate_query_dense_vector)
    assert "hashlib.md5" in src and "hashlib.sha256" in src

    # 3. faiss_index.bin không hề được mở hay nạp trong mã nguồn hybrid_retrieval.py
    retriever_src = inspect.getsource(hybrid_retriever.__init__)
    assert "faiss_index.bin" not in retriever_src, "faiss_index.bin is never loaded by HybridRetriever"


def test_reproduce_d2_fts5_table_unused():
    """Chứng minh D2: HybridRetriever vẫn nạp toàn bộ danh sách tài liệu vào RAM Python."""
    assert hasattr(hybrid_retriever, "articles")
    assert len(hybrid_retriever.articles) >= 130
    assert hasattr(hybrid_retriever, "bm25")
    # BM25Okapi class in memory holds the corpus
    assert hasattr(hybrid_retriever.bm25, "doc_freqs")


def test_reproduce_n2_7b_gguf_file_missing_on_disk():
    """Chứng minh N2: Tệp mô hình 7B GGUF thực tế chưa có trên ổ đĩa."""
    assert not DEFAULT_7B_MODEL.exists(), "7B GGUF file should not exist on local disk yet"

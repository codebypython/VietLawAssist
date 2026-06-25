"""
VietLawAssist Unified — Tests for Bi-Encoder Hybrid Retrieval (test_biencoder_retrieval.py)
===========================================================================================
Kiểm thử toàn diện phân hệ BKAI Bi-Encoder RAG (PhoBERT backbone 768-d) theo chuẩn TDD:
1. Nạp mô hình cục bộ Offline 100% (engine/app/data/models/bi_encoder).
2. Chuẩn hóa L2 vector 768-d cho câu truy vấn đời thường.
3. Độ nhạy ngữ nghĩa đời thường: "đâm vào đầu chết tươi" -> Điều 123 BLHS (Tội giết người).
4. Độ nhạy từ đồng nghĩa / ẩn dụ: "đập vỡ kính ô tô" -> Điều 178 BLHS (Tội hủy hoại tài sản).
5. Cơ chế phục hồi Graceful Fallback khi không có mô hình / thiếu PyTorch.
6. Triệt tiêu hoàn toàn bẫy cộng điểm cứng +120/+150; kiểm chứng Soft Multiplier (+0.05 RRF).
7. Domain Shield: Ngăn chặn ô nhiễm xuyên miền giữa Dân sự Thừa kế và Hình sự.
8. Telemetry 4 tầng phản ánh trung thực active dense engine.
"""

import pytest
import numpy as np
from fastapi.testclient import TestClient
from engine.app.main import app
from engine.app.services.hybrid_retrieval import (
    hybrid_retriever,
    SearchResponse,
    generate_query_dense_vector
)

client = TestClient(app)


def test_biencoder_dense_embeddings_matrix_shape():
    """Kiểm tra ma trận dense_embeddings.npy tải thành công với đúng kích thước (>= 200, 768)."""
    assert hybrid_retriever.dense_embeddings is not None, "dense_embeddings must be loaded"
    assert hybrid_retriever.dense_embeddings.shape == (len(hybrid_retriever.articles), 768)
    assert hybrid_retriever.dense_embeddings.shape[0] >= 200


def test_biencoder_query_encoding_l2_normalized():
    """Kiểm tra vector truy vấn sinh ra có đúng 768 chiều và chuẩn hóa L2 xấp xỉ 1.0."""
    query = "Hành vi cố ý tước đoạt tính mạng người khác"
    vec, engine_name = hybrid_retriever.encode_query_dense(query, dim=768)
    assert isinstance(vec, np.ndarray)
    assert vec.shape == (768,)
    norm = float(np.linalg.norm(vec))
    assert pytest.approx(norm, rel=1e-3) == 1.0


def test_biencoder_semantic_search_killing_crime():
    """
    Test case ngữ nghĩa đời thường (Ordinary semantic query):
    Truy vấn 'đâm vào đầu chết tươi' không có từ khóa 'giết người' nhưng phải truy xuất
    ra Điều 123 BLHS (Tội giết người) trong Top 3.
    """
    query = "đâm vào đầu chết tươi"
    res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
    assert res.total_found > 0
    top_articles = [r.article_number for r in res.results if r.law_code in ["BLHS2015", "BLHS"]]
    assert 123 in top_articles, f"Expected Điều 123 in top results for '{query}', got: {top_articles}"


def test_biencoder_semantic_search_property_damage():
    """
    Test case từ đồng nghĩa (Semantic synonym query):
    Truy vấn 'đập vỡ kính ô tô' phải liên kết ngữ nghĩa với Điều 178 BLHS (Tội hủy hoại tài sản).
    """
    query = "đập vỡ kính ô tô"
    res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
    assert res.total_found > 0
    top_articles = [r.article_number for r in res.results]
    assert (178 in top_articles) or (15 in top_articles), f"Expected Điều 178 or NĐ144 Đ15 in top results, got: {top_articles}"


def test_no_hardcoded_120_150_bm25_dense_bumps():
    """
    Kiểm tra triệt tiêu hoàn toàn bẫy cộng điểm cứng +120/+150:
    bm25_score và dense_score phải là điểm số khách quan (bm25 không nhảy vọt > 50 khi không có từ khóa trùng lặp).
    """
    query = "đập phá đồ đạc trong nhà"
    res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
    for item in res.results:
        # Không có item nào bị cộng điểm thô bạo +120 hay +150
        assert item.bm25_score < 100.0, f"bm25_score was artificially bumped: {item.bm25_score}"
        assert item.dense_score < 10.0, f"dense_score was artificially bumped: {item.dense_score}"


def test_soft_multiplier_boost_on_rrf():
    """
    Kiểm tra Soft Multiplier: Điểm cộng cho intent chỉ được cộng tối đa +0.05 vào điểm RRF
    thay vì phá vỡ phân phối xác suất.
    """
    query = "đập phá tài sản trị giá lớn"
    res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
    top_rrf = res.results[0].rrf_score
    # Điểm RRF tối đa với k=60 là ~0.033. Khi cộng soft boost 0.05, điểm rrf không vượt quá 0.2
    assert top_rrf < 0.2, f"RRF score exceeded safe bound: {top_rrf}"


def test_domain_shield_prevents_criminal_in_civil_inherit():
    """
    Kiểm tra Domain Shield: Khi truy vấn thuộc miền Thừa kế Dân sự, các điều luật hình sự
    bị giảm trọng số (dampened), không vượt lên trên các điều luật thừa kế cốt lõi (644, 651).
    """
    query = "tranh chấp chia di sản thừa kế theo di chúc và tài sản chung"
    res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
    top_codes = [r.law_code for r in res.results]
    assert all(code != "BLHS2015" for code in top_codes), f"Criminal law invaded civil domain: {top_codes}"


def test_biencoder_graceful_fallback_when_model_unloaded(monkeypatch):
    """
    Kiểm tra cơ chế phục hồi (Graceful Fallback):
    Khi mô hình Bi-Encoder không khả dụng, hệ thống tự động fallback sang Feature Hashing
    kèm telemetry trung thực, tuyệt đối không quăng ngoại lệ (crash-free).
    """
    monkeypatch.setattr(hybrid_retriever, "bi_encoder_model", None)
    monkeypatch.setattr(hybrid_retriever, "bi_encoder_tokenizer", None)

    assert hybrid_retriever.get_active_dense_engine() == "Feature Hashing Fallback"

    res = hybrid_retriever.search("Điều 644 thừa kế", top_k=2, dense_mode="auto")
    assert res.total_found > 0
    assert res.dense_engine == "Feature Hashing Fallback"
    assert "Feature Hashing" in res.academic_disclosure


def test_biencoder_explicit_feature_hashing_mode():
    """Kiểm tra chế độ gọi tường minh dense_mode='feature_hashing'."""
    res = hybrid_retriever.search("pháp luật đại cương", top_k=2, dense_mode="feature_hashing")
    assert res.dense_engine == "feature_hashing_768d"
    assert "Feature Hashing" in res.academic_disclosure


def test_telemetry_reports_active_dense_engine():
    """Kiểm tra API GET /api/v1/telemetry phản ánh trung thực trạng thái dense_engine."""
    res = client.get("/api/v1/telemetry")
    assert res.status_code == 200
    data = res.json()
    assert "tier_2_retrieval" in data
    tier_2 = data["tier_2_retrieval"]
    assert "dense_engine" in tier_2
    expected_engine = hybrid_retriever.get_active_dense_engine()
    assert tier_2["dense_engine"] == expected_engine


def test_biencoder_compound_query_homicide_and_property_damage():
    """
    Kiểm tra truy vấn phức hợp chứa cả hành vi xâm phạm tính mạng và tài sản:
    'đâm chết tài xế rồi đập vỡ kính cướp xe' phải truy xuất được cả Điều 123 và Điều 178 trong top kết quả.
    """
    query = "đâm chết tài xế rồi đập vỡ kính cướp xe"
    res = hybrid_retriever.search(query, top_k=5, dense_mode="auto")
    assert res.total_found > 0
    article_nums = [r.article_number for r in res.results]
    assert 123 in article_nums, f"Expected Điều 123 in compound results, got: {article_nums}"
    assert (178 in article_nums) or (15 in article_nums), f"Expected Điều 178 or NĐ144 Đ15 in compound results, got: {article_nums}"


def test_biencoder_null_and_whitespace_query_safety():
    """Kiểm tra tính an toàn tuyệt đối khi query là None hoặc chuỗi khoảng trắng."""
    res_none = hybrid_retriever.search(None, top_k=3, dense_mode="auto")
    assert res_none.total_found == 0
    assert len(res_none.results) == 0
    assert res_none.dense_engine == hybrid_retriever.get_active_dense_engine()

    res_ws = hybrid_retriever.search("   \n\t  ", top_k=3, dense_mode="auto")
    assert res_ws.total_found == 0
    assert len(res_ws.results) == 0
    assert res_ws.dense_engine == hybrid_retriever.get_active_dense_engine()


def test_biencoder_long_query_truncation_safety():
    """
    Kiểm tra truy vấn siêu dài (> 300 từ) vượt quá max_position_embeddings (258 của PhoBERT).
    Mô hình phải tự động cắt ngắn an toàn (truncation=True) mà không quăng lỗi IndexError.
    """
    long_query = "Hành vi dùng dao nhọn đâm nhiều nhát vào vùng trọng yếu làm nạn nhân tử vong tại chỗ " * 20
    res = hybrid_retriever.search(long_query, top_k=3, dense_mode="auto")
    assert res.total_found > 0
    assert res.dense_engine == hybrid_retriever.get_active_dense_engine()
    top_articles = [r.article_number for r in res.results]
    assert 123 in top_articles


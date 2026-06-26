"""
VietLawAssist Unified — Tests for Student Usage Quota & System Polish (test_quota_and_usage_controls.py)
========================================================================================================
Kiểm thử toàn diện phân hệ điều tiết hạn mức sinh viên và đo kiểm Telemetry:
1. Cơ chế Rate Limit theo phút (chống spam/DDoS khi thi cử).
2. Cơ chế Hạn mức Sinh viên theo ngày (Daily Quota).
3. Tiêu chuẩn HTTP Headers RFC 6585 (X-RateLimit-Limit, X-RateLimit-Remaining, Retry-After).
4. Phân lập hoàn toàn giữa các sinh viên / phiên hội thoại khác nhau.
5. Endpoint /api/v1/chat và /api/v1/search kích hoạt HTTP 429 khi vượt ngưỡng.
6. Endpoint /api/v1/telemetry tích hợp Tier 5 (Textbook Knowledge Hub) và Tier 6 (Usage & Quota).
"""

import pytest
from fastapi.testclient import TestClient
from engine.app.main import app
from engine.app.core.quota_manager import QuotaManager, quota_manager
from engine.app.services.model_registry import model_registry

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_global_quota():
    """Tự động reset hạn mức trước và sau mỗi test case."""
    quota_manager.reset()
    yield
    quota_manager.reset()


def test_quota_minute_rate_limit_throttle():
    """Kiểm tra điều tiết tần suất theo phút khi vượt quá RPM."""
    qm = QuotaManager(default_rpm=3, default_rpd=10)

    # 3 request đầu tiên được chấp nhận
    for _ in range(3):
        allowed, info = qm.check_and_consume("student_test_1")
        assert allowed is True
        assert info["remaining_minute"] >= 0

    # Request thứ 4 bị từ chối với lý do MINUTE_RATE_LIMIT_EXCEEDED
    allowed, info = qm.check_and_consume("student_test_1")
    assert allowed is False
    assert info["reason"] == "MINUTE_RATE_LIMIT_EXCEEDED"
    assert info["remaining_minute"] == 0
    assert info["retry_after"] > 0


def test_quota_daily_limit_throttle():
    """Kiểm tra hạn mức tối đa theo ngày khi vượt quá RPD."""
    qm = QuotaManager(default_rpm=10, default_rpd=4)

    # 4 request đầu tiên thành công
    for _ in range(4):
        allowed, info = qm.check_and_consume("student_test_2")
        assert allowed is True

    # Request thứ 5 chạm trần ngày
    allowed, info = qm.check_and_consume("student_test_2")
    assert allowed is False
    assert info["reason"] == "DAILY_QUOTA_EXCEEDED"
    assert info["remaining_day"] == 0


def test_quota_independent_clients():
    """Khi sinh viên A bị quá tải thì sinh viên B vẫn truy cập bình thường."""
    qm = QuotaManager(default_rpm=2, default_rpd=10)

    # Làm cạn quota của client A
    qm.check_and_consume("student_A")
    qm.check_and_consume("student_A")
    allowed_a, _ = qm.check_and_consume("student_A")
    assert allowed_a is False

    # Client B hoàn toàn độc lập và được phép truy cập
    allowed_b, info_b = qm.check_and_consume("student_B")
    assert allowed_b is True
    assert info_b["remaining_minute"] == 1


def test_chat_endpoint_rate_limit_headers(monkeypatch):
    """Kiểm tra POST /api/v1/chat trả về headers điều tiết hạn mức."""
    async def mock_unhealthy():
        return False
    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    payload = {
        "query": "Thế nào là phòng vệ chính đáng?",
        "session_id": "test_session_headers",
        "stream": False,
    }
    res = client.post("/api/v1/chat", json=payload)
    assert res.status_code == 200
    assert "x-ratelimit-limit" in res.headers
    assert "x-ratelimit-remaining" in res.headers


def test_chat_endpoint_throttled_429(monkeypatch):
    """Kiểm tra POST /api/v1/chat trả về HTTP 429 khi vượt quá hạn mức."""
    async def mock_unhealthy():
        return False
    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    # Thiết lập hạn mức cực thấp: 2 requests/phút
    monkeypatch.setattr(quota_manager, "rpm_limit", 2)

    payload = {
        "query": "Hành vi trái pháp luật là gì?",
        "session_id": "session_throttled_429",
        "stream": False,
    }
    # Request 1 & 2 pass
    res1 = client.post("/api/v1/chat", json=payload)
    assert res1.status_code == 200

    res2 = client.post("/api/v1/chat", json=payload)
    assert res2.status_code == 200

    # Request 3 must return HTTP 429
    res3 = client.post("/api/v1/chat", json=payload)
    assert res3.status_code == 429
    assert "Retry-After" in res3.headers or "retry-after" in res3.headers
    data = res3.json()
    assert "quá nhiều yêu cầu" in data["detail"].lower()


def test_search_endpoint_rate_limit_headers():
    """Kiểm tra POST & GET /api/v1/search trả về headers RateLimit."""
    res_post = client.post("/api/v1/search", json={"query": "Điều 12 BLHS", "top_k": 2})
    assert res_post.status_code == 200
    assert "x-ratelimit-limit" in res_post.headers
    assert "x-ratelimit-remaining" in res_post.headers

    res_get = client.get("/api/v1/search?q=Điều%20644&top_k=2")
    assert res_get.status_code == 200
    assert "x-ratelimit-limit" in res_get.headers
    assert "x-ratelimit-remaining" in res_get.headers


def test_telemetry_reflects_textbook_and_quota():
    """Kiểm tra /api/v1/telemetry tích hợp đủ Tier 5 (Textbook Hub) và Tier 6 (Quota Tracker)."""
    res = client.get("/api/v1/telemetry")
    assert res.status_code == 200
    data = res.json()

    # Tier 5: Textbook Knowledge Hub
    assert "tier_5_textbook_knowledge" in data
    tier_5 = data["tier_5_textbook_knowledge"]
    assert tier_5["status"] == "ACTIVE"
    assert tier_5["covered_chapters"] == 9
    assert len(tier_5["chapter_list"]) == 9
    assert tier_5["sample_match_count"] > 0

    # Tier 6: Quota and Usage
    assert "tier_6_usage_and_quota" in data
    tier_6 = data["tier_6_usage_and_quota"]
    assert "rpm_limit" in tier_6
    assert "total_requests_processed" in tier_6
    assert "active_sessions_count" in tier_6


def test_chat_multiturn_anaphora_contextualization(monkeypatch):
    """
    Kiểm tra POST /api/v1/chat tự động bóc tách hồi chỉ (anaphora)
    từ danh sách messages của lượt hỏi trước.
    """
    async def mock_unhealthy():
        return False
    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    payload = {
        "query": "Vậy hình phạt đối với tội này như thế nào?",
        "session_id": "test_anaphora_session",
        "stream": False,
        "messages": [
            {"role": "user", "content": "Tội cướp giật tài sản theo Điều 171 Bộ luật Hình sự"},
            {"role": "assistant", "content": "Tội cướp giật tài sản là hành vi..."}
        ]
    }
    res = client.post("/api/v1/chat", json=payload)
    assert res.status_code == 200
    data = res.json()
    # Query hiệu lực được chuyển giao cho model phải chứa ngữ cảnh Điều 171
    assert "Điều 171" in data["query"]


def test_statutory_fallback_multi_question_decomposition():
    """
    Kiểm tra Động cơ cứu sinh Statutory Fallback tự động phát hiện đề thi đa câu hỏi,
    phân rã từng câu và giải quyết độc lập theo đúng Barem chuyên biệt.
    """
    multi_exam = (
        "1. Nhận định sau đúng hay sai: Mọi hành vi vi phạm pháp luật đều là hành vi trái pháp luật.\n"
        "2. Nguyễn Văn A sinh ngày 10/02/2008, ngày 15/03/2024 thực hiện hành vi giết người theo Điều 123 BLHS. "
        "Hỏi A có phải chịu trách nhiệm hình sự không?"
    )
    think, answer, meta = model_registry.generate_statutory_rag_fallback(multi_exam)
    assert meta.get("multi_query") is True
    assert meta.get("sub_questions_count") == 2
    assert "CÂU HỎI 1" in answer
    assert "CÂU HỎI 2" in answer
    # Câu 1 được giải bằng True/False solver
    assert "ĐÚNG." in answer or "SAI." in answer
    # Câu 2 được giải bằng Criminal Age solver
    assert "Điều 12" in answer or "tuổi" in answer


def test_quota_manager_stale_client_cleanup():
    """Kiểm tra cơ chế dọn dẹp các bản ghi client đã hết hạn, chống rò rỉ bộ nhớ."""
    import time
    qm = QuotaManager(default_rpm=10, default_rpd=50)
    client_stale = "student_stale_cleanup"

    # Ghi nhận request hợp lệ
    allowed, _ = qm.check_and_consume(client_stale)
    assert allowed is True
    assert client_stale in qm._minute_requests
    assert client_stale in qm._day_requests

    # Giả lập thời gian trôi qua 2 ngày (172800s tính từ hiện tại)
    future_time = time.time() + 172800.0
    qm._cleanup_old_records(client_stale, future_time)

    # Key của client đã hết hạn phải được loại bỏ khỏi bộ nhớ
    assert client_stale not in qm._minute_requests
    assert client_stale not in qm._day_requests

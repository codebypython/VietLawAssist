"""
VietLawAssist Unified — Tests for Model Registry & FastAPI Endpoints (test_model_registry_and_api.py)
======================================================================================================
Covers: /health, /api/v1/search, /api/v1/chat (SSE streaming & JSON), /api/v1/telemetry,
Archetype auto-detection, and Fallback Expert Engine.
"""

import pytest
from fastapi.testclient import TestClient
from engine.app.main import app
from engine.app.services.model_registry import model_registry

client = TestClient(app)


def test_api_health_endpoint():
    """Kiểm tra endpoint /health trả về status 200 và metadata."""
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert "VietLawAssist" in data["service"]


def test_api_search_post_endpoint():
    """Kiểm tra POST /api/v1/search trả về danh sách điều luật hợp lệ."""
    res = client.post("/api/v1/search", json={"query": "Điều 644 thừa kế", "top_k": 3})
    assert res.status_code == 200
    data = res.json()
    assert "results" in data
    assert data["total_found"] > 0
    assert len(data["results"]) <= 3


def test_api_search_get_endpoint():
    """Kiểm tra GET /api/v1/search với query params."""
    res = client.get("/api/v1/search?q=Điều%2012%20BLHS&top_k=2")
    assert res.status_code == 200
    data = res.json()
    assert "results" in data


def test_api_chat_json_response(monkeypatch):
    """Kiểm tra POST /api/v1/chat chế độ stream=false trả về đầy đủ JSON."""
    async def mock_unhealthy():
        return False
    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    payload = {
        "query": "Ông An và bà Bình có tài sản chung 1.8 tỷ. Ông An chết lập di chúc cho con C.",
        "stream": False
    }
    res = client.post("/api/v1/chat", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert "think" in data
    assert "answer" in data
    assert "telemetry" in data
    assert len(data["think"]) > 0
    assert len(data["answer"]) > 0


def test_api_chat_sse_streaming(monkeypatch):
    """Kiểm tra POST /api/v1/chat chế độ stream=true trả về text/event-stream (chống delay CPU trong unit test)."""
    async def mock_unhealthy():
        return False

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)

    payload = {
        "query": "Phân tích cấu thành vi phạm pháp luật của anh Nam 20 tuổi.",
        "stream": True
    }
    res = client.post("/api/v1/chat", json=payload)
    assert res.status_code == 200
    assert "text/event-stream" in res.headers["content-type"]
    content = res.text
    assert "data: " in content
    assert "[DONE]" in content


def test_api_telemetry_4_tiers():
    """Kiểm tra GET /api/v1/telemetry xuất đầy đủ 4 tầng giám sát."""
    res = client.get("/api/v1/telemetry")
    assert res.status_code == 200
    data = res.json()
    assert "tier_1_database" in data
    assert "tier_2_retrieval" in data
    assert "tier_3_two_pass_reasoning" in data
    assert "tier_4_citation_guardrail" in data
    assert data["tier_1_database"]["journal_mode"] == "WAL"
    assert data["tier_4_citation_guardrail"]["precision_rate"] >= 0.8


def test_model_registry_archetype_detection():
    """Kiểm tra hàm tự động nhận diện dạng bài thi."""
    assert model_registry.detect_archetype("Bài toán chia thừa kế di sản") == "INHERIT_MATH"
    assert model_registry.detect_archetype("Nhận định sau đây là đúng hay sai:") == "TRUE_FALSE"
    assert model_registry.detect_archetype("Phân tích cấu thành vi phạm pháp luật và lỗi") == "SITUATION_VPPL"
    assert model_registry.detect_archetype("Khái niệm quy phạm pháp luật") == "THEORY_CONCEPT"


def test_model_registry_fallback_generation():
    """Kiểm tra Động cơ Fallback Chuyên gia sinh đầy đủ think và answer."""
    query = "Nhận định sau là Đúng hay Sai: Pháp luật chỉ mang tính giai cấp."
    think, ans, meta = model_registry.generate_expert_fallback(query)
    assert len(think) > 0
    assert len(ans) > 0
    assert "SAI." in ans or "ĐÚNG." in ans


def test_model_registry_chat_guardrail_integration(monkeypatch):
    """Kiểm tra kết quả sinh ra từ model_registry được Citation Guardrail kiểm định."""
    import asyncio

    async def mock_unhealthy():
        return False

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_unhealthy)
    query = "Hành vi vi phạm Điều 134 Bộ luật Hình sự."
    res = asyncio.run(model_registry.generate_response(query))
    assert "telemetry" in res
    assert "guardrail" in res["telemetry"]
    assert res["telemetry"]["guardrail"]["status"] in ["PASSED", "WARNING"]


@pytest.mark.asyncio
async def test_model_registry_sse_correction_emission(monkeypatch):
    """Kiểm tra stream_chat phát sự kiện correction khi corrected_ans khác accumulated_answer."""
    import json
    import httpx

    # Mock is_server_healthy to return True
    async def mock_healthy():
        return True

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_healthy)

    class MockStreamResponse:
        status_code = 200

        async def aiter_lines(self):
            chunks = [
                'data: {"choices":[{"delta":{"content":"Raw "}}]}',
                'data: {"choices":[{"delta":{"content":"LLM answer without math"}}]}',
                'data: [DONE]'
            ]
            for c in chunks:
                yield c

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def stream(self, *args, **kwargs):
            return MockStreamResponse()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

    query = "Ông An và bà Bình có tài sản chung 1.2 tỷ đồng. Ông An chết lập di chúc cho con C."
    events = []
    async for event in model_registry.stream_chat(query, session_id="test_sse_corr"):
        events.append(event)

    correction_events = [e for e in events if '"type": "correction"' in e]
    assert len(correction_events) == 1
    data_str = correction_events[0].replace("data: ", "").strip()
    data = json.loads(data_str)
    assert data["type"] == "correction"
    assert "Bước 1: Xác định di sản thừa kế" in data["answer"]

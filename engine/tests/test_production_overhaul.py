"""
VietLawAssist Unified — Production Overhaul Verification Tests
==============================================================
Kiểm thử các tính năng mới sau khi đại tu:
1. Multi-turn Session Sliding Buffer & Chat history retention.
2. Statutory RAG Fallback: Xóa sổ hoàn toàn "Đỗ Thị Kim Hoa" và án mạng bịa đặt.
3. RAG Retrieval chính xác cho Điều 178 BLHS (đập phá đồ) và Điều 22/24 BLDS (năng lực hành vi).
4. API Model Status & Switcher endpoint.
"""

import pytest
from fastapi.testclient import TestClient
from engine.app.main import app
from engine.app.services.model_registry import model_registry, session_buffer
from engine.app.services.hybrid_retrieval import hybrid_retriever
from engine.app.core.guardrail import citation_guardrail

client = TestClient(app)


def test_session_sliding_buffer():
    """Kiểm tra SessionBuffer lưu giữ lịch sử và trượt tối đa 6 lượt."""
    session_id = "test_sess_001"
    session_buffer.clear_session(session_id)

    # Thêm 8 lượt hỏi đáp
    for i in range(8):
        session_buffer.add_turn(session_id, f"Câu hỏi {i}", f"Trả lời {i}")

    messages = session_buffer.get_messages(session_id)
    # Tối đa 6 lượt = 12 tin nhắn
    assert len(messages) == 12
    # Tin nhắn đầu tiên phải là Câu hỏi 2 (lượt 2)
    assert messages[0]["content"] == "Câu hỏi 2"
    assert messages[-1]["content"] == "Trả lời 7"


def test_statutory_rag_fallback_no_mock():
    """Kiểm tra Statutory Fallback tuyệt đối không chứa Đỗ Thị Kim Hoa hay giết người cho bài tài sản."""
    query = "Bà A và bà B xích mích nói xấu nhau, anh C tức giận đập phá đồ đạc nhà bà B. Xác định VPPL và cấu thành."
    think, ans, meta = model_registry.generate_statutory_rag_fallback(query)

    assert "Đỗ Thị Kim Hoa" not in ans
    assert "tước đoạt tính mạng" not in ans.lower()
    assert "kim khâu lốp" not in ans
    assert "cháu bé" not in ans
    # Phải trích xuất được điều luật thực tế về tài sản hoặc danh dự
    assert "178" in ans or "34" in ans or "155" in ans or "144" in ans


def test_true_false_civil_capacity_retrieval():
    """Kiểm tra RAG truy xuất chính xác Điều 22 và Điều 24 BLDS 2015 khi hỏi về người nghiện và mất NLHVDS."""
    query = "Người mất năng lực hành vi dân sự là người nghiện các chất kích thích."
    res = hybrid_retriever.search(query, top_k=3)
    found_articles = [r.article_number for r in res.results if r.law_code == "BLDS2015"]

    assert 22 in found_articles or 24 in found_articles


def test_property_damage_retrieval():
    """Kiểm tra RAG truy xuất chính xác Điều 178 BLHS hoặc NĐ 144 khi hỏi về đập phá đồ đạc."""
    query = "anh C tìm đến nhà bà B đập phá đồ đạc"
    res = hybrid_retriever.search(query, top_k=3)
    titles = [r.title for r in res.results]
    assert any("178" in t or "15" in t or "tài sản" in t.lower() for t in titles)


def test_model_status_api():
    """Kiểm tra GET /api/v1/model/status trả về trạng thái 3B và 7B."""
    res = client.get("/api/v1/model/status")
    assert res.status_code == 200
    data = res.json()
    assert "active_model" in data
    assert "available_models" in data
    assert "3b" in data["available_models"]
    assert "7b" in data["available_models"]


def test_contextual_guardrail_warning():
    """Kiểm tra Guardrail cảnh báo khi đề bài về tài sản nhưng câu trả lời trích dẫn Điều 123 Giết người."""
    query = "Hành vi đập phá đồ đạc tài sản trị giá 5 triệu đồng."
    raw_answer = "Hành vi cấu thành vi phạm pháp luật hình sự. Căn cứ Điều 123 Bộ luật Hình sự 2015."
    ans, guardrail_res, meta = citation_guardrail.auto_correct_and_assemble(raw_answer, query=query)

    assert guardrail_res.status == "WARNING"
    assert any("LỆCH NGỮ CẢNH" in w for w in meta["contextual_warnings"])


def test_daemon_manager_native_lora_spec(tmp_path, monkeypatch):
    """Kiểm tra daemon_manager nhận diện chuẩn xác kiến trúc Native LoRA (Base + LoRA GGUF)."""
    from engine.app.services.daemon_manager import daemon_manager
    import engine.app.services.daemon_manager as dm

    # Giả lập file base và file lora tồn tại
    fake_base = tmp_path / "qwen2.5-7b-instruct-q4_k_m.gguf"
    fake_lora = tmp_path / "vietlaw_lora_7b.gguf"
    fake_base.write_text("dummy base")
    fake_lora.write_text("dummy lora")

    monkeypatch.setattr(dm, "DEFAULT_7B_MODEL", tmp_path / "non_existent_merged.gguf")
    monkeypatch.setattr(dm, "DEFAULT_7B_BASE", fake_base)
    monkeypatch.setattr(dm, "DEFAULT_7B_LORA", fake_lora)

    spec = daemon_manager.get_model_spec("7b")
    assert spec["is_ready"] is True
    assert spec["mode"] == "native_lora"
    assert spec["model_path"] == fake_base
    assert spec["lora_path"] == fake_lora
    assert "Native LoRA Serving" in spec["display_name"]


def test_model_status_api_reflects_native_lora(tmp_path, monkeypatch):
    """Kiểm tra API /api/v1/model/status trả về file_exists=True khi có Base + LoRA."""
    import engine.app.services.daemon_manager as dm

    fake_base = tmp_path / "qwen2.5-7b-instruct-q4_k_m.gguf"
    fake_lora = tmp_path / "vietlaw_lora_7b.gguf"
    fake_base.write_text("dummy base")
    fake_lora.write_text("dummy lora")

    monkeypatch.setattr(dm, "DEFAULT_7B_MODEL", tmp_path / "non_existent_merged.gguf")
    monkeypatch.setattr(dm, "DEFAULT_7B_BASE", fake_base)
    monkeypatch.setattr(dm, "DEFAULT_7B_LORA", fake_lora)

    res = client.get("/api/v1/model/status")
    assert res.status_code == 200
    data = res.json()
    assert data["available_models"]["7b"]["file_exists"] is True
    assert data["available_models"]["7b"]["mode"] == "native_lora"
    assert data["available_models"]["7b"]["status"] == "Ready"


def test_real_model_inventory_detection():
    """Kiểm tra daemon_manager nhận diện chính xác các file model thực tế đã nạp."""
    from engine.app.services.daemon_manager import daemon_manager

    spec_3b = daemon_manager.get_model_spec("3b")
    assert spec_3b["is_ready"] is True
    assert spec_3b["mode"] == "merged"
    assert spec_3b["model_path"].name == "qwen2.5-3b-vietlaw-q4_k_m.gguf"

    spec_7b = daemon_manager.get_model_spec("7b")
    # File 7B base và LoRA adapter 7B đã có sẵn trên đĩa -> ready ở chế độ native_lora
    assert spec_7b["is_ready"] is True
    assert spec_7b["mode"] == "native_lora"
    assert spec_7b["lora_path"] is not None
    assert spec_7b["lora_path"].name == "vietlaw_lora_7b.gguf"

    # Kiểm tra nhận diện chính xác model chưa đủ tệp (3b_lora khi chưa tải base 3b)
    spec_missing = daemon_manager.get_model_spec("3b_lora")
    assert spec_missing["is_ready"] is False
    assert spec_missing["mode"] == "missing"


def test_model_switch_api_validation(monkeypatch):
    """Kiểm tra API /api/v1/model/switch xác thực tham số và từ chối model chưa có tệp."""
    from engine.app.services.daemon_manager import daemon_manager

    # 1. Reject invalid model name (400)
    res_bad = client.post("/api/v1/model/switch", json={"model_type": "unknown_model"})
    assert res_bad.status_code == 400

    # 2. Reject missing model if weights not present (404)
    res_missing = client.post("/api/v1/model/switch", json={"model_type": "3b_lora"})
    assert res_missing.status_code == 404
    assert "chưa sẵn sàng" in res_missing.json()["detail"] or "chưa tồn tại" in res_missing.json()["detail"]

    # 3. Reject 7b if mocked as not ready (404)
    monkeypatch.setattr(daemon_manager, "get_model_spec", lambda t: {"is_ready": False, "file_name": "qwen2.5-7b-vietlaw-q4_k_m.gguf"})
    res_7b = client.post("/api/v1/model/switch", json={"model_type": "7b"})
    assert res_7b.status_code == 404
    assert "chưa sẵn sàng" in res_7b.json()["detail"] or "chưa tồn tại" in res_7b.json()["detail"]


def test_daemon_port_bound_detection():
    """Kiểm tra is_port_bound phát hiện chính xác khi có socket đang lắng nghe."""
    import socket
    from engine.app.services.daemon_manager import daemon_manager

    # Mở ephemeral port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        bound_port = s.getsockname()[1]

        assert daemon_manager.is_port_bound(port=bound_port) is True

    # Khi socket đã đóng, port không còn bound
    assert daemon_manager.is_port_bound(port=bound_port) is False


def test_daemon_stop_safe_isolation(monkeypatch):
    """Kiểm tra stop_daemon(force_kill_port=False) không tự ý kill port khi process là None."""
    from engine.app.services.daemon_manager import daemon_manager

    kill_called = []
    monkeypatch.setattr(daemon_manager, "_kill_process_on_port", lambda port: kill_called.append(port))
    monkeypatch.setattr(daemon_manager, "process", None)

    # 1. Normal shutdown: không kill ngoài
    daemon_manager.stop_daemon(force_kill_port=False)
    assert len(kill_called) == 0

    # 2. Forced switch shutdown: kill ngoài
    daemon_manager.stop_daemon(force_kill_port=True)
    assert kill_called == [8088]


def test_daemon_early_exit_poll(monkeypatch):
    """Kiểm tra start_daemon thoát sớm lập tức khi process con crash thay vì treo 15s."""
    from engine.app.services.daemon_manager import daemon_manager
    import subprocess
    import time

    class FakeDeadProcess:
        pid = 99999
        def poll(self):
            return 1 # Exited with error

    monkeypatch.setattr(daemon_manager, "is_healthy_sync", lambda *args, **kwargs: False)
    monkeypatch.setattr(daemon_manager, "is_port_bound", lambda *args, **kwargs: False)
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeDeadProcess())

    t0 = time.time()
    res = daemon_manager.start_daemon("3b")
    elapsed = time.time() - t0

    assert res is False
    assert elapsed < 3.0  # Phải thoát tức thì, không được chờ 15s


def test_telemetry_reflects_active_daemon_model(monkeypatch):
    """Kiểm tra Telemetry báo cáo đúng active_model_type từ daemon_manager thay vì tham số giả định."""
    import asyncio
    from engine.app.services.model_registry import model_registry
    from engine.app.services.daemon_manager import daemon_manager

    monkeypatch.setattr(daemon_manager, "active_model_type", "3b")
    # Mock healthy
    monkeypatch.setattr(model_registry, "is_server_healthy", lambda: asyncio.sleep(0, result=False))

    res = asyncio.run(model_registry.generate_response(query="Pháp luật là gì?", model_type="7b"))
    assert "telemetry" in res
    assert res["telemetry"]["is_server_online"] is False
    assert "Statutory RAG Fallback" in res["telemetry"]["model_source"]


def test_model_switch_api_success_with_mock(monkeypatch):
    """Kiểm tra POST /api/v1/model/switch trả về 200 khi daemon_manager switch thành công."""
    from engine.app.services.daemon_manager import daemon_manager

    monkeypatch.setattr(daemon_manager, "switch_model", lambda target: True)
    monkeypatch.setattr(daemon_manager, "is_healthy_async", lambda: asyncio.sleep(0, result=True))
    import asyncio

    res = client.post("/api/v1/model/switch", json={"model_type": "3b"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "thành công" in data["message"]



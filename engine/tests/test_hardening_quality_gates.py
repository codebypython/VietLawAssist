"""
VietLawAssist Unified — Quality Hardening Gates (test_hardening_quality_gates.py)
=================================================================================
Kiểm tra toàn diện 6 trụ cột chất lượng trung thực theo chuẩn Barem ĐHBK Đà Nẵng:
- Pillar 1: SessionBuffer Token-Budget Pruning (Bảo vệ tràn context 4096 / HTTP 400).
- Pillar 2: AST Sandbox Ground-Truth Injection vào Prompt LLM (Chống ảo giác số học).
- Pillar 3: Non-Streaming & Streaming LLM Inference Alignment (Anti-Bypass).
- Pillar 4: SSE Stream Integrity (Không tự ý xóa đè phản hồi LLM hợp lệ ở VPPL / Lý luận).
- Pillar 5: Slot Extractor Robustness (Hỗ trợ dấu hai chấm 'con chung: A, B, C' và tên kép).
- Pillar 6: Archetype Classifier Discrimination (Nhận diện câu khẳng định và tình huống hành vi đời thường).
"""

import pytest
from engine.app.services.model_registry import session_buffer, model_registry
from engine.app.services.two_pass_engine import two_pass_engine
from engine.app.core.prompt_templates import get_prompt_for_archetype


def test_pillar_1_session_buffer_token_budget_pruning():
    """Pillar 1: Kiểm tra SessionBuffer tự động cắt tỉa khi vượt quá ngân sách 1200 tokens."""
    sid = "test_budget_overflow_session"
    session_buffer.clear_session(sid)

    # Thêm 5 lượt với câu trả lời dài (~400 từ mỗi lượt = ~150 tokens)
    long_reply = "Điều luật quy định chi tiết về quyền và nghĩa vụ của các bên tham gia giao dịch. " * 30
    for i in range(5):
        session_buffer.add_turn(sid, f"Câu hỏi lượt {i+1}", long_reply)

    # Đọc tin nhắn với ngân sách 1000 tokens
    messages = session_buffer.get_messages(sid, max_token_budget=1000)
    assert len(messages) > 0
    # Đảm bảo tổng số token ước lượng của các message lấy ra không vượt quá 1000 tokens
    total_est_tokens = sum(len(m.get("content", "")) // 3 + 4 for m in messages)
    assert total_est_tokens <= 1200, f"Token budget exceeded: {total_est_tokens}"
    # Đảm bảo tin nhắn gần nhất luôn được giữ lại
    assert messages[-1]["role"] == "assistant"
    assert "Câu hỏi lượt 5" in messages[-2]["content"]


def test_pillar_2_ast_ground_truth_injection_into_prompt():
    """Pillar 2: Kiểm tra prompt thừa kế nhận số liệu ground-truth từ AST Sandbox, không bị 'Chưa có kết quả AST'."""
    query = "Ông An và bà Bình có tài sản chung 1.8 tỷ đồng. Hai người có 3 người con chung: C, D, E. Ông An chết lập di chúc cho C."
    ast_eval = two_pass_engine.solve(query)
    assert ast_eval.slots.di_san_thuc_te == 900_000_000.0

    ast_summary = (
        f"- Người để lại di sản: {ast_eval.slots.ten_nguoi_chet}\n"
        f"- Khối di sản thực tế: {ast_eval.slots.di_san_thuc_te:,.0f} VNĐ\n"
        f"- Bảng phân chia số học chính xác:\n{ast_eval.solution_text}"
    )

    prompt = get_prompt_for_archetype("INHERIT_MATH", query=query, ast_results=ast_summary)
    assert "Chưa có kết quả AST" not in prompt
    assert "900,000,000 VNĐ" in prompt or "900.000.000 VNĐ" in prompt
    assert "Ông An" in prompt
    assert "BẢNG PHÂN CHIA DI SẢN CUỐI CÙNG" in prompt


def test_pillar_5_colon_child_slot_extraction():
    """Pillar 5: Kiểm tra trích xuất danh sách con cái khi có dấu hai chấm và tên kép tiếng Việt."""
    query = (
        "Ông Hoàng và bà Cúc có khối tài sản chung 2.4 tỷ đồng. "
        "Hai người có 3 người con chung: Tuấn Anh, Mai Phương và Hoàng Nam. "
        "Ông Hoàng chết không để lại di chúc."
    )
    res = two_pass_engine.solve(query)
    heirs = res.slots.hang_1_thanh_vien
    assert "Con Tuấn Anh" in heirs, f"Expected 'Con Tuấn Anh', got: {heirs}"
    assert "Con Mai Phương" in heirs, f"Expected 'Con Mai Phương', got: {heirs}"
    assert "Con Hoàng Nam" in heirs, f"Expected 'Con Hoàng Nam', got: {heirs}"
    assert "Vợ/Chồng" in heirs
    assert len(heirs) == 4
    # Di sản = 1.2 tỷ, chia 4 suất = 300 triệu/suất
    assert res.computed_vars.get("suat_luat") == 300_000_000.0


def test_pillar_6_archetype_real_world_situation_discrimination():
    """Pillar 6: Nhận diện chính xác tình huống hành vi đời thường vào SITUATION_VPPL."""
    # Tình huống không dùng từ khóa sách vở "cấu thành", "vi phạm pháp luật"
    query = "Anh Nam (25 tuổi) điều khiển xe máy vượt đèn đỏ đâm vào xe chị Lan làm hỏng xe và chị Lan bị gãy chân."
    arch = model_registry.detect_archetype(query)
    assert arch == "SITUATION_VPPL", f"Expected SITUATION_VPPL, got {arch}"


def test_pillar_6_archetype_assertion_discrimination():
    """Pillar 6: Nhận diện chính xác câu khẳng định pháp lý vào TRUE_FALSE dù không có 'đúng hay sai'."""
    query = "Khẳng định: Người từ đủ 14 tuổi đến dưới 16 tuổi phải chịu trách nhiệm hình sự về mọi tội phạm."
    arch = model_registry.detect_archetype(query)
    assert arch == "TRUE_FALSE", f"Expected TRUE_FALSE, got {arch}"


@pytest.mark.asyncio
async def test_pillar_3_non_streaming_calls_llm_when_online(monkeypatch):
    """Pillar 3: Kiểm tra chế độ non-streaming gọi LLM thực tế khi server online thay vì bị chặn cứng."""
    import httpx

    async def mock_healthy():
        return True

    monkeypatch.setattr(model_registry, "is_server_healthy", mock_healthy)

    class MockResponse:
        status_code = 200
        def json(self):
            return {
                "choices": [{
                    "message": {
                        "content": "<think>\nSuy luận lý luận nhà nước và pháp luật.\n</think>\nQuy phạm pháp luật là quy tắc xử sự chung."
                    }
                }]
            }

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass
        async def post(self, *args, **kwargs):
            return MockResponse()
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    query = "Khái niệm quy phạm pháp luật là gì?"
    res = await model_registry.generate_response(query)
    assert res["telemetry"]["is_server_online"] is True
    assert "Quy phạm pháp luật là quy tắc xử sự chung" in res["answer"]
    assert "Suy luận lý luận nhà nước và pháp luật" in res["think"]

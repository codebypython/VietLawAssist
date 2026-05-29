"""
VietLawAssist Unified — Chat API Endpoint (/api/v1/chat)
=========================================================
Hỗ trợ:
- Server-Sent Events (SSE) streaming phân luồng Accordion <think>
- Non-streaming JSON response
- Tích hợp Two-Pass Symbolic Engine & Citation Guardrail
"""

from typing import Optional
from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field
from engine.app.services.model_registry import model_registry, session_buffer
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.core.quota_manager import enforce_student_quota

router = APIRouter()


class ChatRequest(BaseModel):
    query: str = Field(..., description="Câu hỏi hoặc bài tập tình huống môn Pháp luật Đại cương")
    session_id: Optional[str] = Field("default_session", description="Mã phiên hội thoại đa lượt")
    stream: bool = Field(True, description="Bật/tắt chế độ SSE Streaming")
    messages: Optional[list[dict]] = Field(None, description="Danh sách messages lịch sử nếu client tự quản lý")
    model_type: Optional[str] = Field(None, description="Lựa chọn mô hình: '3b' (Lite), '7b' (Pro) hoặc để trống dùng mô hình đang hoạt động")
    archetype_mode: Optional[str] = Field(
        "AUTO",
        description="Chế độ định tuyến dạng bài: AUTO, TRUE_FALSE, INHERIT_MATH, SITUATION_VPPL, CRIMINAL_AGE, THEORY_GENERAL, THEORY_STRUCTURE",
    )


class ChatResponse(BaseModel):
    query: str
    think: str
    answer: str
    full_output: str
    telemetry: dict


@router.post("/chat")
async def chat_endpoint(request: ChatRequest, raw_request: Request, response: Response):
    """
    Endpoint tương tác chính của Trợ lý AI VietLawAssist:
    - Thẩm định hạn mức sử dụng của sinh viên (Student Usage Quota).
    - Tiền xử lý truy vấn: Sửa lỗi OCR dính chữ 'đ', chuẩn hóa viết tắt.
    - Hỗ trợ quản lý phiên hội thoại đa lượt theo session_id.
    - Hỗ trợ chuyển đổi linh hoạt mô hình 3B / 7B.
    - stream=true: Trả về luồng Server-Sent Events (SSE) phân tách khối <think> và <answer>.
    - stream=false: Trả về JSON hoàn chỉnh kèm Telemetry 4 tầng.
    """
    quota_info = enforce_student_quota(raw_request, session_id=request.session_id)
    clean_query = query_preprocessor.rewrite_legal_query(request.query)

    # Kế thừa ngữ cảnh hội thoại từ lượt hỏi liền trước nếu có đại từ chỉ định / hỏi nối tiếp (anaphora)
    prev_user_query = None
    history_candidates = list(request.messages or [])
    if not history_candidates and request.session_id:
        history_candidates = session_buffer.get_messages(request.session_id, max_token_budget=600)
    for m in reversed(history_candidates):
        if isinstance(m, dict) and m.get("role") == "user" and m.get("content"):
            cand_text = str(m.get("content")).strip()
            if cand_text and cand_text != (request.query or "").strip() and cand_text != clean_query.strip():
                prev_user_query = cand_text
                break

    prev_state = session_buffer.get_turn_state(request.session_id) if request.session_id else None
    if not prev_user_query and isinstance(prev_state, dict) and prev_state.get("user_query"):
        prev_user_query = str(prev_state["user_query"]).strip()

    ctx_res = None
    if prev_user_query or prev_state:
        ctx_res = query_preprocessor.contextualize_query_with_history(
            clean_query,
            prev_user_query,
            prev_structured_state=prev_state,
        )
        effective_query = ctx_res["effective_query"]
    else:
        effective_query = clean_query

    rate_headers = {
        "X-RateLimit-Limit": str(quota_info.get("limit_minute", 30)),
        "X-RateLimit-Remaining": str(quota_info.get("remaining_minute", 30)),
        "X-RateLimit-Reset": str(quota_info.get("reset_minute", 0)),
    }

    if request.stream:
        generator = model_registry.stream_response(
            query=effective_query,
            session_id=request.session_id,
            messages=request.messages,
            model_type=request.model_type,
            raw_query=request.query,
            anaphora_meta=ctx_res,
            archetype_mode=request.archetype_mode,
        )
        sse_headers = {
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Expose-Headers": "X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset, Retry-After",
            **rate_headers,
        }
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers=sse_headers
        )
    else:
        res = await model_registry.generate_response(
            query=effective_query,
            session_id=request.session_id,
            messages=request.messages,
            model_type=request.model_type,
            raw_query=request.query,
            anaphora_meta=ctx_res,
            archetype_mode=request.archetype_mode,
        )
        for h_name, h_val in rate_headers.items():
            response.headers[h_name] = h_val

        return ChatResponse(
            query=effective_query,
            think=res["think"],
            answer=res["answer"],
            full_output=res["full_output"],
            telemetry=res["telemetry"]
        )


@router.delete("/chat/session/{session_id}")
async def clear_chat_session(session_id: str):
    """Xóa bộ nhớ ngữ cảnh hội thoại của một phiên cụ thể trên máy chủ."""
    session_buffer.clear_session(session_id)
    return {
        "cleared": True,
        "session_id": session_id,
    }

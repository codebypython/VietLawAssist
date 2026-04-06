"""
VietLawAssist Unified — Model Registry & Statutory RAG Fallback
===============================================================
Features & Hardening:
- A5: SessionBuffer with OrderedDict LRU eviction (max 500 sessions) and 3600s TTL.
- A6: Sliding Character Buffer for `<think>` and `</think>` parsing across token boundaries.
- A7: Chinese Hallucination Detection with UI reset event and clean statutory fallback.
- E9: Full integration with CriminalAgeSolver for CRIMINAL_AGE archetype.
- E1: Full integration with TwoPassEngine for INHERIT_MATH archetype.
"""

import os
import re
import json
import time
import asyncio
import httpx
import logging
from collections import OrderedDict
from typing import Optional, AsyncGenerator
from engine.app.services.daemon_manager import daemon_manager
from engine.app.services.hybrid_retrieval import hybrid_retriever
from engine.app.core.guardrail import citation_guardrail
from engine.app.services.two_pass_engine import two_pass_engine, InheritanceSlots
from engine.app.services.solvers.criminal_age_solver import criminal_age_solver
from engine.app.core.prompt_templates import (
    get_prompt_for_archetype,
    SYSTEM_MASTER_PROMPT,
    KAGGLE_TRAINING_SYSTEM_PROMPT,
    build_chatml_messages,
)
from engine.app.core.query_preprocessor import query_preprocessor
from engine.app.core.telemetry_sink import emit_telemetry_event, is_model_trace_suppressed
from engine.app.services.textbook_service import textbook_service

logger = logging.getLogger("VietLawAssist.ModelRegistry")

DEFAULT_GGUF_URL = os.getenv("VIETLAW_GGUF_URL", "http://127.0.0.1:8088")


def _get_default_timeout() -> float:
    raw = os.getenv("VIETLAW_LLM_TIMEOUT", "180.0")
    try:
        return max(10.0, float(raw))
    except ValueError:
        return 180.0


def _get_default_max_tokens() -> int:
    raw = os.getenv("VIETLAW_MAX_TOKENS", "2048")
    try:
        return max(128, int(raw))
    except ValueError:
        return 2048


DEFAULT_LLM_TIMEOUT = _get_default_timeout()
DEFAULT_MAX_TOKENS = _get_default_max_tokens()

SYSTEM_PROMPT_TEMPLATE = """Bạn là Trợ lý AI Pháp luật Đại cương (VietLawAssist Unified) được phát triển bởi Khoa Công nghệ Thông tin — Trường ĐH Bách Khoa (ĐH Đà Nẵng).
Nhiệm vụ của bạn là giải các bài tập tình huống, phân tích nhận định đúng/sai và bài toán chia thừa kế theo đúng BAREM ĐIỂM 10/10 của Nhà trường:

1. ĐẶC BIỆT CHÚ Ý TRÁCH NHIỆM HÌNH SỰ (ĐIỀU 12 BLHS 2015):
- Dưới 14 tuổi: KHÔNG phải chịu trách nhiệm hình sự về bất kỳ tội phạm nào (Khoản 1 Điều 12).
- Từ đủ 14 đến dưới 16 tuổi: Chỉ chịu TNHS về tội rất nghiêm trọng hoặc đặc biệt nghiêm trọng thuộc danh mục Khoản 2 Điều 12 (Điều 123, 134, 168, 173...).
- Từ đủ 16 tuổi trở lên: Chịu TNHS về mọi tội phạm (Khoản 1 Điều 12).

2. CÁC QUY TẮC CỐT LÕI THEO TỪNG DẠNG BÀI:
- Dạng Nhận định Đúng/Sai:
  + Dòng 1: Kết luận dứt khoát "ĐÚNG." hoặc "SAI."
  + I. CĂN CỨ LÝ LUẬN & PHÁP LÝ: Nêu rõ căn cứ từ Điều luật cụ thể hoặc Giáo trình PLDC.
  + II. GIẢI THÍCH BẢN CHẤT PHÁP LÝ: Bóc tách bản chất, làm rõ vì sao Đúng hoặc Sai dựa trên [TÀI LIỆU CĂN CỨ].
  + III. PHẢN VÍ DỤ / NGOẠI LỆ MINH CHỨNG: Đưa ví dụ tình huống thực tiễn chứng minh kết luận.
- Dạng Tình huống VPPL: Đủ 3 phần:
  + Phần 1: Xác định VPPL (4 gạch đầu dòng: Hành vi; Trái pháp luật; Lỗi; Năng lực TNPL => Khẳng định có VPPL).
  + Phần 2: Phân tích Cấu thành 4 mặt: Khách quan; Chủ quan (bắt buộc tách độc lập 'Về lý trí' và 'Về ý chí'); Chủ thể; Khách thể.
  + Phần 3: Xác định loại vi phạm và điều luật áp dụng (Hình sự / Hành chính / Dân sự).
- Dạng Chia thừa kế: Tuân thủ 5 bước chuẩn mực Điều 644/651 BLDS 2015.
- Dạng Độ tuổi chịu TNHS: Đối chiếu Điều 9 và Điều 12 BLHS 2015 theo 3 bước.
3. HỢP ĐỒNG NGỮ CẢNH: Luôn bám sát [TÀI LIỆU CĂN CỨ] được cung cấp. Tuyệt đối không bịa đặt các tình tiết không có trong đề bài."""


def _clean_think_and_artifact_leaks(text: str) -> str:
    """Làm sạch các thẻ <think>/{think> rò rỉ và token rác kiểu snake_case từ quá trình sinh của mô hình."""
    cleaned = text or ""
    # Gỡ toàn bộ khối <think>...</think> hoặc {think>...</{think> bị rò rỉ vào phần trả lời
    cleaned = re.sub(r"<\{?think>[\s\S]*?</\{?think>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\{think>[\s\S]*?</\{?think>", "", cleaned, flags=re.IGNORECASE)
    # Gỡ thẻ mở/đóng lẻ sót lại
    cleaned = re.sub(r"</?\{?think>", "", cleaned, flags=re.IGNORECASE)
    # Gỡ chuỗi token prompt-leak kiểu uniform_user_input ở cuối câu/đoạn
    cleaned = re.sub(r"\buniform_user_input\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:(?<=[\.\!\?\)\s])|^)[a-z]+(?:_[a-z0-9]+){2,}\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


class SessionBuffer:
    """Quản lý bộ nhớ hội thoại đa lượt dạng Sliding Window có TTL và LRU (Khắc phục A5)."""

    def __init__(self, max_turns: int = 6, max_sessions: int = 500, ttl_seconds: int = 3600):
        self.sessions: OrderedDict[str, dict] = OrderedDict()
        self.max_turns = max_turns
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds

    def _cleanup_expired(self):
        """Dọn dẹp các session đã hết hạn hoạt động."""
        now = time.time()
        expired_keys = [
            sid for sid, data in self.sessions.items()
            if now - data.get("last_active", now) > self.ttl_seconds
        ]
        for sid in expired_keys:
            del self.sessions[sid]

    def add_turn(self, session_id: str, user_query: str, assistant_answer: str):
        """Thêm một cặp hỏi-đáp vào lịch sử phiên (luôn lọc sạch <think> và thẻ rò rỉ)."""
        self._cleanup_expired()

        if session_id in self.sessions:
            session_data = self.sessions.pop(session_id)
        else:
            if len(self.sessions) >= self.max_sessions:
                # LRU: Xóa session cũ nhất
                self.sessions.popitem(last=False)
            session_data = {"messages": [], "last_active": time.time(), "turn_state": None}

        clean_assistant = _clean_think_and_artifact_leaks(assistant_answer or "")
        session_data["messages"].append({"role": "user", "content": user_query})
        session_data["messages"].append({"role": "assistant", "content": clean_assistant})

        # Giữ lại tối đa max_turns lượt gần nhất
        max_messages = self.max_turns * 2
        if len(session_data["messages"]) > max_messages:
            session_data["messages"] = session_data["messages"][-max_messages:]

        session_data["last_active"] = time.time()
        self.sessions[session_id] = session_data

    def set_turn_state(self, session_id: str, state_dict: dict):
        """Lưu trạng thái cấu trúc gọn (archetype, conclusion_summary, entities, inheritance_slots)."""
        self._cleanup_expired()
        if session_id in self.sessions:
            session_data = self.sessions.pop(session_id)
        else:
            if len(self.sessions) >= self.max_sessions:
                self.sessions.popitem(last=False)
            session_data = {"messages": [], "last_active": time.time(), "turn_state": None}
        session_data["turn_state"] = dict(state_dict or {})
        session_data["last_active"] = time.time()
        self.sessions[session_id] = session_data

    def get_turn_state(self, session_id: str) -> Optional[dict]:
        """Truy xuất trạng thái cấu trúc gần nhất của phiên."""
        self._cleanup_expired()
        if session_id not in self.sessions:
            return None
        self.sessions.move_to_end(session_id)
        return self.sessions[session_id].get("turn_state")

    def get_messages(self, session_id: str, max_token_budget: int = 1200) -> list[dict]:
        """Lấy danh sách messages của phiên được kiểm soát ngân sách token (ước lượng ~2.2 chars/token)."""
        self._cleanup_expired()
        if session_id not in self.sessions:
            return []
        self.sessions.move_to_end(session_id)
        raw_msgs = self.sessions[session_id].get("messages", [])
        if not raw_msgs:
            return []

        # Sliding Window dựa trên ngân sách token (ước lượng thống nhất len / 2.2)
        pruned = []
        total_tokens = 0
        for msg in reversed(raw_msgs):
            t_count = int(len(msg.get("content", "")) / 2.2) + 4
            if total_tokens + t_count > max_token_budget and len(pruned) >= 2:
                break
            pruned.append(msg)
            total_tokens += t_count

        pruned.reverse()
        return pruned

    def clear_session(self, session_id: str):
        """Xóa lịch sử và trạng thái cấu trúc của phiên."""
        if session_id in self.sessions:
            del self.sessions[session_id]


session_buffer = SessionBuffer()


from engine.app.services.solvers.statutory_solver import statutory_solver


ARCHETYPE_METADATA = {
    "INHERIT_MATH": {
        "label": "Chia di sản thừa kế dân sự",
        "barem_standard": "Barem 5 bước ĐHBK Đà Nẵng + Two-Pass AST Symbolic Sandbox",
        "steps": [
            "Bước 1: Xác định khối di sản thực tế (Di sản ròng = TSC/2 + TSR - Nghĩa vụ nợ)",
            "Bước 2: Xác định diện và hàng thừa kế thứ nhất theo pháp luật (Điều 651 BLDS 2015)",
            "Bước 3: Tính giá trị một suất thừa kế theo pháp luật giả định",
            "Bước 4: Đối chiếu trích 2/3 suất bắt buộc Điều 644 BLDS hoặc chia đều theo pháp luật",
            "Bước 5: Kiểm chứng bảo toàn di sản bằng Python AST Sandbox",
        ],
    },
    "SITUATION_VPPL": {
        "label": "Phân tích tình huống Vi phạm pháp luật",
        "barem_standard": "Barem 3 phần ĐHBK Đà Nẵng (4 dấu hiệu -> 4 yếu tố cấu thành -> Loại VPPL)",
        "steps": [
            "Phần 1: Xác định 4 dấu hiệu nhận diện vi phạm pháp luật đối với chủ thể",
            "Phần 2: Phân tích 4 yếu tố cấu thành (Khách quan, Chủ quan tách Lý trí & Ý chí, Chủ thể, Khách thể)",
            "Phần 3: Xác định loại vi phạm pháp luật và điều luật thực định điều chỉnh",
        ],
    },
    "CRIMINAL_AGE": {
        "label": "Xác định độ tuổi chịu trách nhiệm hình sự",
        "barem_standard": "Barem 3 bước ĐHBK Đà Nẵng (Tuổi chính xác đến ngày -> Điều 9 -> Điều 12 BLHS 2015)",
        "steps": [
            "Bước 1: Tính chính xác độ tuổi đến từng ngày tại thời điểm thực hiện hành vi",
            "Bước 2: Phân loại tính chất và mức độ nguy hiểm của tội phạm theo Điều 9 BLHS 2015",
            "Bước 3: Đối chiếu Khoản 1 và danh mục Khoản 2 Điều 12 BLHS 2015 để kết luận TNHS",
        ],
    },
    "TRUE_FALSE": {
        "label": "Nhận định Đúng / Sai & Giải thích pháp lý",
        "barem_standard": "Barem Điểm 10 ĐHBK Đà Nẵng (Kết luận dòng 1 -> Căn cứ -> Bản chất -> Phản ví dụ)",
        "steps": [
            "Dòng 1: Khẳng định dứt khoát ĐÚNG. hoặc SAI.",
            "Mục I: Viện dẫn căn cứ lý luận và điều khoản văn bản quy phạm pháp luật",
            "Mục II: Giải thích bản chất pháp lý và bóc tách lượng từ / điều kiện giới hạn",
            "Mục III: Nêu phản ví dụ thực tiễn hoặc trường hợp ngoại lệ minh chứng",
        ],
    },
    "THEORY_CONCEPT": {
        "label": "Lý luận Nhà nước & Pháp luật / Cơ cấu QPPL - QHPL",
        "barem_standard": "Barem Lý luận & Phân tích cấu trúc pháp lý ĐHBK Đà Nẵng",
        "steps": [
            "Nêu khái niệm, căn cứ lý luận và căn cứ pháp lý thực định",
            "Bóc tách cấu trúc thành phần hoặc ma trận tiêu chí so sánh chuyên sâu",
            "Đưa ví dụ tình huống pháp lý thực tiễn minh họa",
        ],
    },
    "MULTI_QUESTION": {
        "label": "Đề thi tổng hợp đa câu hỏi (Multi-Query Decomposition)",
        "barem_standard": "Phân rã độc lập từng câu hỏi & đối chiếu Barem chuyên biệt cho từng phần",
        "steps": [
            "Bước 1: Khử nhiễu OCR, mở rộng thuật ngữ viết tắt và tách độc lập từng câu hỏi",
            "Bước 2: Truy xuất song song cơ sở pháp điển & giáo trình cho từng câu hỏi con",
            "Bước 3: Giải quyết trọn vẹn từng câu theo đúng khung Barem Điểm 10 tương ứng",
        ],
    },
}


class ModelRegistry:
    """Quản lý kết nối tới Mô hình GGUF và Động cơ Cứu sinh Luật học."""

    def __init__(
        self,
        server_url: str = None,
        request_timeout: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ):
        self._explicit_server_url: Optional[str] = server_url
        self.request_timeout = request_timeout if request_timeout is not None else _get_default_timeout()
        self.max_tokens = max_tokens if max_tokens is not None else _get_default_max_tokens()

    @property
    def server_url(self) -> str:
        if self._explicit_server_url:
            return self._explicit_server_url
        env_url = os.getenv("VIETLAW_GGUF_URL")
        if env_url:
            return env_url
        return daemon_manager.server_url or DEFAULT_GGUF_URL

    @server_url.setter
    def server_url(self, value: Optional[str]):
        self._explicit_server_url = value

    def _build_pruned_history(
        self,
        query: str,
        session_id: str,
        messages: Optional[list[dict]] = None,
        anaphora_meta: Optional[dict] = None,
        max_token_budget: int = 700,
    ) -> list[dict]:
        """
        Structured Turn State + Zero Cross-Topic Bleed:
        - Khi anaphora_contextualized == False: giữ history_msgs = [] để tránh rò rỉ chéo chủ đề.
        - Khi anaphora_contextualized == True: ưu tiên nạp Structured Turn State gọn (1-2 dòng kết luận / slots, 0 <think>)
          và ước lượng token thống nhất (~len / 2.2).
        """
        is_ctx = bool(anaphora_meta and anaphora_meta.get("is_contextualized"))
        if not is_ctx:
            return []

        turn_state = session_buffer.get_turn_state(session_id)
        if isinstance(turn_state, dict) and turn_state.get("conclusion_summary"):
            compact_lines = [
                f"[NGỮ CẢNH PHIÊN TRƯỚC - {turn_state.get('archetype', 'GENERAL')}]",
                f"Kết luận trước đó: {turn_state['conclusion_summary']}",
            ]
            if turn_state.get("entities"):
                compact_lines.append(f"Chủ thể liên quan: {', '.join(turn_state['entities'][:6])}")
            state_msg = "\n".join(compact_lines)
            prev_user = str(turn_state.get("user_query") or "").strip()
            result: list[dict] = []
            if prev_user:
                result.append({"role": "user", "content": prev_user[:450]})
            result.append({"role": "assistant", "content": state_msg[:500]})
            return result

        # Fallback từ SessionBuffer hoặc request.messages (luôn strip <think>)
        raw_sb = session_buffer.get_messages(session_id, max_token_budget=max(max_token_budget * 3, 2200))
        source_msgs: list[dict] = []
        if raw_sb:
            source_msgs = [
                {
                    "role": str(m.get("role", "user")).strip(),
                    "content": _clean_think_and_artifact_leaks(str(m.get("content") or "")),
                }
                for m in raw_sb
                if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
            ]
        elif messages:
            source_msgs = [
                {
                    "role": str(m["role"]).strip(),
                    "content": _clean_think_and_artifact_leaks(str(m["content"])),
                }
                for m in messages
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
            ]
            if source_msgs and source_msgs[-1]["role"] == "user" and source_msgs[-1]["content"] == (query or "").strip():
                source_msgs = source_msgs[:-1]

        if not source_msgs:
            return []

        compressed: list[dict] = []
        running_toks = 0
        for m in reversed(source_msgs[-4:]):
            rem_tokens = max_token_budget - running_toks - 6
            if rem_tokens < 20 and compressed:
                break
            max_ch = 700 if m["role"] == "user" else 420
            max_ch_rem = max(60, int(rem_tokens * 2.2)) if rem_tokens > 0 else 60
            text_c = m["content"][: min(max_ch, max_ch_rem)]
            est_t = int(len(text_c) / 2.2) + 6
            if running_toks + est_t > max_token_budget and compressed:
                break
            compressed.append({"role": m["role"], "content": text_c})
            running_toks += est_t
        compressed.reverse()
        return compressed

    async def is_server_healthy(self) -> bool:
        """Kiểm tra xem llama-server.exe có đang online tại port 8088 hay không."""
        return await daemon_manager.is_healthy_async()

    async def _ensure_requested_model(self, model_type: Optional[str], is_online: bool) -> tuple[bool, str, bool]:
        """Đảm bảo tôn trọng tham số model_type nếu server đang chạy thực tế trên cổng 8088."""
        if is_online and daemon_manager.process is None and daemon_manager.is_healthy_sync():
            await asyncio.to_thread(daemon_manager.inspect_running_server)

        active_type = (daemon_manager.active_model_type or "3b").lower().strip()
        explicit_req = (model_type or "").lower().strip()
        req_type = explicit_req or active_type or "3b"
        req_canon = daemon_manager._canonical_model_type(req_type, fallback=req_type)

        if is_online and explicit_req and req_canon != active_type:
            # Chỉ tự động chuyển đổi khi có tiến trình daemon thật (hoặc cổng 8088 thật đang sống)
            # nhằm tránh spawn nhầm binary trong các unit test mock is_server_healthy.
            real_server_present = (daemon_manager.process is not None) or daemon_manager.is_healthy_sync()
            spec = daemon_manager.get_model_spec(explicit_req)
            if real_server_present and spec.get("is_ready"):
                switched = await asyncio.to_thread(daemon_manager.switch_model, explicit_req, True)
                if switched:
                    is_online = await self.is_server_healthy()
                    active_type = (daemon_manager.active_model_type or req_canon).lower().strip()

        model_mismatch = bool(req_canon and req_canon != active_type)
        return is_online, req_canon, model_mismatch

    def detect_archetype(self, query: str) -> str:
        """Nhận diện dạng bài thi tự động chuẩn xác theo Barem ĐHBK Đà Nẵng."""
        clean_q = query_preprocessor.rewrite_legal_query(query)
        q = clean_q.lower()

        # 1. Nhận định Đúng/Sai (Ưu tiên số 1: có cấu trúc câu hỏi đặc trưng 'đúng hay sai' bất kể chủ đề)
        if any(term in q for term in [
            "đúng hay sai", "đúng/sai", "đúng, sai", "nhận định sau đây", "nhận định sau",
            "các nhận định sau", "đánh giá nhận định", "bình luận nhận định", "điều kiện nhất định",
            "khẳng định sau là đúng hay sai", "đúng không", "nhận định:", "khẳng định:", "đúng hay sai?"
        ]) or (
            any(w in q for w in ["nhận định", "khẳng định"]) and not any(k in q for k in ["tình huống", "bài tập tình huống", "anh ", "chị ", "ông ", "bà "])
        ):
            return "TRUE_FALSE"

        # 2. Độ tuổi chịu trách nhiệm hình sự
        if any(term in q for term in [
            "tuổi chịu trách nhiệm", "độ tuổi chịu tnhs", "chịu tnhs",
            "chịu trách nhiệm hình sự", "đủ tuổi chịu trách nhiệm"
        ]) or (
            "tuổi" in q and any(w in q for w in ["sinh ngày", "phạm tội", "tội phạm", "điều 12", "blhs"])
        ):
            return "CRIMINAL_AGE"

        # 3. Thừa kế dân sự
        if any(term in q for term in [
            "thừa kế", "di sản", "di chúc", "chia tài sản", "chia di sản",
            "điều 644", "điều 651", "suất theo luật", "hàng thừa kế"
        ]):
            return "INHERIT_MATH"

        # 4. Cơ cấu Quy phạm pháp luật / Quan hệ pháp luật (ưu tiên trước VPPL kể cả khi đề có tên người hoặc trích dẫn điều luật hình sự)
        asks_vppl = any(t in q for t in ["vi phạm pháp luật", "cấu thành vppl", "cấu thành vi phạm"])
        is_qppl_dissection = "quy phạm pháp luật" in q and any(
            t in q for t in ["cơ cấu", "3 bộ phận", "ba bộ phận", "giả định", "quy định", "chế tài"]
        )
        is_qhpl_dissection = "quan hệ pháp luật" in q and any(
            t in q for t in ["cơ cấu", "chủ thể", "khách thể", "sự kiện pháp lý", "3 yếu tố", "ba yếu tố"]
        )
        if (is_qppl_dissection or is_qhpl_dissection) and not asks_vppl:
            return "THEORY_CONCEPT"

        # 4b. Mệnh đề khẳng định tổng quát dạng Đúng/Sai không kèm nhân vật/yêu cầu phân tích tình huống
        # (Ví dụ trong đề liệt kê: '1. Mọi hành vi trái pháp luật đều là vi phạm pháp luật.')
        has_situation_markers = any(
            t in q for t in ["tình huống", "bài tập tình huống", "cấu thành", "mặt chủ quan", "mặt khách quan", "phân tích", "trách nhiệm pháp lý"]
        )
        has_concrete_actors = bool(
            re.search(
                r"\b(anh|chị|ông|bà|chủ\s+tịch|giám\s+đốc|tổng\s+giám\s+đốc|kế\s+toán\s+trưởng|quản\s+lý|tài\s+xế|bác\s+sĩ)\s+"
                r"[A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]",
                query,
                re.IGNORECASE,
            )
        )
        if (
            not has_situation_markers
            and not has_concrete_actors
            and re.search(r"\b(?:mọi|tất\s+cả|bất\s+kỳ|sự\s+biến|hành\s+vi\s+pháp\s+lý)\b", q)
            and re.search(r"\b(?:đều\s+là|chỉ\s+có|phụ\s+thuộc|từ\s+đủ|dưới)\b", q)
        ):
            return "TRUE_FALSE"

        # 5. Lý luận / So sánh / Khái niệm (nếu không có diễn biến nhân vật tình huống thực tế)
        is_theory_phrase = any(term in q for term in ["so sánh", "phân biệt", "khái niệm", "thế nào là", "cho ví dụ", "nêu đặc điểm", "trình bày", "nguồn gốc của", "bản chất của"])
        has_concrete_narrative = any(w in q for w in ["anh ", "chị ", "ông ", "bà ", "vượt đèn đỏ", "đâm vào", "bị thương", "gây án", "đột nhập", "lấy trộm", "đập phá"])
        if is_theory_phrase and not has_concrete_narrative:
            return "THEORY_CONCEPT"

        # 6. Tình huống Vi phạm pháp luật (bao gồm cả hành động và không hành động)
        has_vppl_terms = any(term in q for term in [
            "vi phạm pháp luật", "cấu thành", "mặt chủ quan", "mặt khách quan",
            "trách nhiệm pháp lý", "đập phá", "tình huống", "bài tập tình huống", "có vi phạm không"
        ])
        has_action_crimes = any(w in q for w in [
            "đánh", "đâm", "chém", "trộm", "cướp", "giết", "lừa", "vượt đèn đỏ",
            "đâm vào", "tai nạn", "thương tích", "thiệt hại", "hủy hoại", "bồi thường",
            "không trang bị", "không lắp đặt", "chưa lắp đặt", "không nộp", "chậm nộp",
            "trốn nộp", "trốn thuế", "không đóng", "trốn đóng", "không đăng ký",
            "không kê khai", "không khai báo", "không thông báo", "không thực hiện",
            "không cấp dưỡng", "từ chối cấp dưỡng", "không chi trả", "không trả lương",
            "không cứu giúp", "không chấp hành", "tự ý bỏ việc", "xả thải", "xả rác"
        ])

        if has_vppl_terms or (has_concrete_actors and has_action_crimes):
            return "SITUATION_VPPL"

        return "THEORY_CONCEPT"

    @staticmethod
    def _resolve_theory_subtype(query: str, archetype_mode: Optional[str] = "AUTO") -> str:
        """Phân tách THEORY_GENERAL (Lý luận chung) vs THEORY_STRUCTURE (Cơ cấu QPPL 3 bộ phận / QHPL 3 yếu tố)."""
        mode = (archetype_mode or "AUTO").strip().upper()
        if mode == "THEORY_STRUCTURE":
            return "THEORY_STRUCTURE"
        if mode == "THEORY_GENERAL":
            return "THEORY_GENERAL"
        q = query_preprocessor.rewrite_legal_query(query or "").lower()
        is_qppl = "quy phạm pháp luật" in q and any(
            t in q for t in ("cơ cấu", "3 bộ phận", "ba bộ phận", "giả định", "quy định", "chế tài")
        )
        is_qhpl = "quan hệ pháp luật" in q and any(
            t in q for t in ("cơ cấu", "chủ thể", "khách thể", "sự kiện pháp lý", "3 yếu tố", "ba yếu tố")
        )
        if is_qppl or is_qhpl:
            return "THEORY_STRUCTURE"
        return "THEORY_GENERAL"

    def _resolve_effective_archetype(
        self,
        query: str,
        archetype_mode: Optional[str] = "AUTO",
    ) -> tuple[str, Optional[str], Optional[str]]:
        """
        Giải quyết Tag Mode:
        - AUTO: tự động detect_archetype + theory_subtype nếu là THEORY_CONCEPT.
        - Manual mode: ép dạng bài và chạy kiểm tra dữ kiện Tầng 2 bắt buộc cho INHERIT_MATH / CRIMINAL_AGE.
        Trả về: (effective_archetype, theory_subtype, tier2_validation_warning)
        """
        mode = (archetype_mode or "AUTO").strip().upper()
        if not mode or mode == "AUTO":
            arch = self.detect_archetype(query)
            t_sub = self._resolve_theory_subtype(query, "AUTO") if arch == "THEORY_CONCEPT" else None
            return arch, t_sub, None

        if mode in ("THEORY_GENERAL", "THEORY_STRUCTURE"):
            return "THEORY_CONCEPT", mode, None

        if mode == "INHERIT_MATH":
            slots = two_pass_engine.extract_slots(query or "")
            if slots.di_san_thuc_te <= 0 and slots.tai_san_chung <= 0 and slots.tai_san_rieng <= 0:
                return (
                    "INHERIT_MATH",
                    None,
                    "[KIỂM TRA DỮ KIỆN TẦNG 2 — CHẾ ĐỘ CHIA THỪA KẾ] Đề bài hiện thiếu dữ kiện giá trị tài sản "
                    "(tài sản chung, tài sản riêng, nghĩa vụ nợ) hoặc thông tin người để lại di sản để thực thi AST Sandbox. "
                    "Vui lòng bổ sung số liệu tài sản cụ thể hoặc chuyển chế độ sang AUTO.",
                )
            return "INHERIT_MATH", None, None

        if mode == "CRIMINAL_AGE":
            dob, crime_date = criminal_age_solver.extract_dates(query or "")
            if dob is None or crime_date is None:
                return (
                    "CRIMINAL_AGE",
                    None,
                    "[KIỂM TRA DỮ KIỆN TẦNG 2 — CHẾ ĐỘ TUỔI CHỊU TNHS] Đề bài hiện thiếu ngày sinh (DD/MM/YYYY) "
                    "hoặc ngày thực hiện hành vi phạm tội để đối chiếu Điều 12 BLHS 2015 chính xác đến từng ngày. "
                    "Vui lòng bổ sung mốc thời gian cụ thể hoặc chuyển chế độ sang AUTO.",
                )
            return "CRIMINAL_AGE", None, None

        if mode in ("TRUE_FALSE", "SITUATION_VPPL", "MULTI_QUESTION", "THEORY_CONCEPT"):
            t_sub = self._resolve_theory_subtype(query, "AUTO") if mode == "THEORY_CONCEPT" else None
            return mode, t_sub, None

        arch = self.detect_archetype(query)
        t_sub = self._resolve_theory_subtype(query, "AUTO") if arch == "THEORY_CONCEPT" else None
        return arch, t_sub, None

    @staticmethod
    def _persist_turn_state(
        *,
        session_id: str,
        user_query: str,
        archetype: str,
        corrected_ans: str,
        ast_eval=None,
    ) -> None:
        """Lưu Structured Turn State gọn (0 <think>, tối đa 2 dòng kết luận + inheritance_slots) vào SessionBuffer."""
        clean_ans = _clean_think_and_artifact_leaks(corrected_ans or "")
        lines = [ln.strip() for ln in clean_ans.splitlines() if ln.strip()]
        summary = " ".join(lines[:2])[:260]
        entities = query_preprocessor.extract_named_entities(user_query or "")
        state: dict = {
            "archetype": archetype,
            "user_query": (user_query or "").strip()[:500],
            "conclusion_summary": summary,
            "entities": entities,
        }
        if archetype == "INHERIT_MATH" and ast_eval is not None and getattr(ast_eval, "slots", None) is not None:
            state["inheritance_slots"] = ast_eval.slots.model_dump()
        session_buffer.set_turn_state(session_id, state)

    def _extract_sub_questions(self, query: str, raw_query: Optional[str] = None) -> list[str]:
        """Tách đề thi đa câu hỏi bảo toàn xuống dòng gốc trước khi chuẩn hóa từng câu."""
        source = raw_query if (raw_query and raw_query.strip()) else (query or "")
        if not source.strip():
            return []
        raw_parts = query_preprocessor.split_multi_questions(source)
        if len(raw_parts) >= 2:
            cleaned = [query_preprocessor.rewrite_legal_query(p) for p in raw_parts]
            cleaned = [c for c in cleaned if c.strip()]
            if len(cleaned) >= 2:
                return cleaned
        norm = query_preprocessor.rewrite_legal_query(query or source)
        return query_preprocessor.split_multi_questions(norm) if norm else []

    def _compute_safe_max_tokens(self, full_messages: list[dict]) -> int:
        """Tính toán trần sinh token an toàn tuyệt đối chống lỗi HTTP 400 Context Overflow trên llama-server."""
        total_chars = sum(len(m.get("content", "")) for m in full_messages)
        est_prompt_tokens = int(total_chars / 2.3) + 72
        running_ctx = daemon_manager.get_running_context_size(default_ctx=4096)
        safety_margin = 392 if running_ctx >= 8000 else 136
        ctx_ceiling = max(1024, running_ctx - safety_margin)
        available = max(256, ctx_ceiling - est_prompt_tokens)
        active_cap = 1400 if "7b" in (daemon_manager.active_model_type or "").lower() else self.max_tokens
        return min(self.max_tokens, active_cap, available)

    @staticmethod
    def _format_textbook_rag_excerpt(content: str, query_text: str, budget: int = 1250) -> str:
        """
        Trích lọc học liệu Giáo trình thông minh trong ngân sách `budget`:
        - Gỡ bỏ dòng từ khóa SEO ('Từ khóa tra cứu: ...') để dành chỗ cho nội dung lý luận & bẫy đề thi.
        - Giữ nguyên toàn văn nếu <= budget.
        - Nếu dài hơn budget, ưu tiên giữ câu mở đầu + các mục/gạch đầu dòng khớp từ khóa truy vấn
          cùng 'Trọng tâm lý luận' / 'Bẫy đề thi', tuyệt đối không cắt ngang giữa câu tại 480 ký tự.
        """
        cleaned = re.sub(r"^Từ khóa(?:\s+tra\s+cứu)?\s*:[^\n]*\n?", "", (content or "").strip(), flags=re.IGNORECASE | re.MULTILINE)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        if len(cleaned) <= budget:
            return cleaned

        raw_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if not raw_lines:
            return cleaned[:budget]

        stopwords = {
            "là", "và", "của", "các", "những", "trong", "cho", "với", "tại", "khi", "nếu", "thì",
            "nhận", "định", "đánh", "giá", "sau", "đây", "đúng", "hay", "sai", "chỉ", "tồn", "tại",
            "nhà", "nước", "có", "hình", "thức", "theo", "quy", "pháp", "luật",
        }
        q_toks = {w for w in re.findall(r"\w+", (query_text or "").lower()) if len(w) >= 2 and w not in stopwords}

        # Gắn section header gần nhất để giữ ngữ cảnh khi chọn dòng con
        section_parent: dict[int, int] = {}
        current_sec_idx: Optional[int] = None
        section_hdr_rx = re.compile(
            r"^(?:[IVX]+\.\s|[1-9]\.\s|Tóm tắt:|Nội dung chuẩn barem:|Trọng tâm lý luận:|Ghi nhớ:|Bẫy đề thi)",
            re.IGNORECASE,
        )
        for idx, ln in enumerate(raw_lines):
            if section_hdr_rx.match(ln):
                current_sec_idx = idx
            elif current_sec_idx is not None:
                section_parent[idx] = current_sec_idx

        scored: list[tuple[float, int]] = []
        for idx, ln in enumerate(raw_lines):
            ln_low = ln.lower()
            ln_toks = set(re.findall(r"\w+", ln_low))
            ov = len(q_toks & ln_toks)
            score = ov * 2.5
            if idx == 0:
                score += 8.0
            if any(ln_low.startswith(p) for p in ("trọng tâm lý luận:", "bẫy đề thi", "2. hình thức cấu trúc", "1. hình thức chính thể")):
                score += 2.2
            if "độc lập" in ln_low or "ví dụ" in ln_low or "ngoại lệ" in ln_low:
                score += 1.2
            scored.append((score, idx))

        selected: set[int] = {0}
        used_len = len(raw_lines[0])
        for _score, idx in sorted(scored, key=lambda x: (x[0], -x[1]), reverse=True):
            if idx in selected:
                continue
            needed_indices: list[int] = []
            parent_idx = section_parent.get(idx)
            if parent_idx is not None and parent_idx not in selected:
                needed_indices.append(parent_idx)
            needed_indices.append(idx)
            # Khi giữ tiêu đề đánh số (1., 2., 3.) hoặc mục chính, luôn giữ kèm dòng định nghĩa con liền kề
            if section_hdr_rx.match(raw_lines[idx]):
                for child_i in range(idx + 1, min(len(raw_lines), idx + 3)):
                    if section_hdr_rx.match(raw_lines[child_i]):
                        break
                    if child_i not in selected and child_i not in needed_indices:
                        needed_indices.append(child_i)
                        break
            add_len = sum(len(raw_lines[i]) + 1 for i in needed_indices)
            if used_len + add_len <= budget:
                for i in needed_indices:
                    selected.add(i)
                used_len += add_len

        ordered_lines = [raw_lines[i] for i in sorted(selected)]
        joined = "\n".join(ordered_lines).strip()
        if len(joined) <= budget:
            return joined
        cut_pt = max(joined.rfind("\n", 0, budget), joined.rfind(". ", 0, budget))
        if cut_pt > budget // 2:
            return joined[: cut_pt + (1 if joined[cut_pt] == "." else 0)].strip()
        return joined[:budget].rsplit(" ", 1)[0].strip()

    def _build_rag_context(self, query: str) -> str:
        """Truy xuất tài liệu thực tế từ SQLite để nạp ngữ cảnh grounded."""
        ctx, _ = self.collect_grounding_bundle(query=query)
        return ctx

    def collect_grounding_bundle(
        self,
        query: str,
        arch: Optional[str] = None,
        raw_query: Optional[str] = None,
        anaphora_meta: Optional[dict] = None,
        cached_ast_eval=None,
        cached_age_res=None,
    ) -> tuple[str, dict]:
        """
        Thu thập trọn bộ hồ sơ truy xuất nguồn dữ liệu & cơ sở suy luận (Data Provenance & Grounding Bundle).
        Trả về: (rag_context_str, provenance_dict)
        """
        t_prep = time.perf_counter()
        orig_q = raw_query if raw_query is not None else (query or "")
        clean_query = query_preprocessor.rewrite_legal_query(query or "")
        flags = query_preprocessor.extract_quantifier_and_polarity_flags(clean_query)
        sub_qs = self._extract_sub_questions(clean_query, raw_query=orig_q)
        parent_low = clean_query.lower()
        parent_requests_tf = any(t in parent_low for t in ["đúng hay sai", "đúng/sai", "nhận định", "khẳng định"])
        non_tf_markers = (
            "so sánh", "phân biệt", "khái niệm", "thế nào là", "là gì", "nêu ",
            "trình bày", "cơ cấu", "tình huống", "phân tích", "tính tuổi",
            "chia thừa kế", "di sản", "sinh ngày", "anh ", "chị ", "ông ", "bà ",
        )
        short_proposition_flags = [
            len(sq) < 160 and not any(m in sq.lower() for m in non_tf_markers)
            for sq in sub_qs
        ]
        majority_short_propositions = len(sub_qs) >= 2 and sum(1 for x in short_proposition_flags if x) >= max(2, len(sub_qs) - 1)
        sub_question_items = []
        for idx, sq in enumerate(sub_qs, 1):
            sq_arch = self.detect_archetype(sq)
            if sq_arch == "THEORY_CONCEPT" and short_proposition_flags[idx - 1] and (parent_requests_tf or majority_short_propositions):
                sq_arch = "TRUE_FALSE"
            sub_question_items.append({"index": idx, "question": sq, "archetype": sq_arch})
        resolved_arch = "MULTI_QUESTION" if len(sub_qs) >= 2 else (arch or self.detect_archetype(clean_query))
        prep_ms = round((time.perf_counter() - t_prep) * 1000, 2)

        docs: list[str] = []
        statutory_hits: list[dict] = []
        textbook_hits: list[dict] = []
        rag_latency_ms = 0.0
        sparse_engine = "sqlite_fts5"
        dense_engine = hybrid_retriever.get_active_dense_engine()

        rag_confidence = "MEDIUM"
        tf_grounding: Optional[dict] = None
        core_prop = query_preprocessor.extract_core_proposition(clean_query) or clean_query

        try:
            search_targets = sub_qs[:8] if len(sub_qs) >= 2 else ([core_prop] if core_prop.strip() else [])
            per_target_k = 5 if len(search_targets) >= 2 else 8
            max_statutory_hits = 3 * len(search_targets) if len(search_targets) >= 2 else 5
            seen_article_ids: set[str] = set()
            seen_tb_doc_ids: set[str] = set()
            hybrid_tb_candidates: list = []
            top_hit_is_tb = False
            best_bm25 = 0.0
            best_dense = 0.0

            for t_idx, sq_target in enumerate(search_targets):
                if not sq_target.strip():
                    continue
                rag_res = hybrid_retriever.search(sq_target, top_k=per_target_k, dense_mode="auto")
                rag_latency_ms = round(rag_latency_ms + rag_res.latency_ms, 2)
                sparse_engine = rag_res.sparse_engine
                dense_engine = rag_res.dense_engine

                if t_idx == 0 and rag_res.results:
                    first_r = rag_res.results[0]
                    top_hit_is_tb = first_r.law_code.startswith("GIAO_TRINH") or int(first_r.article_number or 0) <= 0
                    best_bm25 = float(first_r.bm25_score)
                    best_dense = float(first_r.dense_score)

                for r in rag_res.results:
                    # Lọc bỏ nhiễu rỗng (bm25 == 0 và dense quá thấp) khỏi ngữ cảnh đưa vào LLM
                    is_noise = float(r.bm25_score) == 0.0 and float(r.dense_score) < 0.35
                    is_tb_entry = r.law_code.startswith("GIAO_TRINH") or int(r.article_number or 0) <= 0
                    if is_tb_entry:
                        if not is_noise:
                            hybrid_tb_candidates.append(r)
                        continue
                    if r.article_id in seen_article_ids or len(statutory_hits) >= max_statutory_hits:
                        continue
                    seen_article_ids.add(r.article_id)
                    content_clean = r.content.strip()
                    if not is_noise and len(docs) < 2:
                        docs.append(f"--- [TÀI LIỆU CĂN CỨ: {r.title} ({r.law_code})] ---\n{content_clean[:560]}")
                    statutory_hits.append(
                        {
                            "rank": len(statutory_hits) + 1,
                            "article_id": r.article_id,
                            "law_code": r.law_code,
                            "article_number": r.article_number,
                            "title": r.title,
                            "bm25_score": round(float(r.bm25_score), 4),
                            "dense_score": round(float(r.dense_score), 4),
                            "rrf_score": round(float(r.rrf_score), 5),
                            "excerpt": content_clean[:420] + ("..." if len(content_clean) > 420 else ""),
                            "is_textbook_corpus": False,
                        }
                    )

            tb_blocks = []
            # Ưu tiên đưa khối GIAO_TRINH_* từ Hybrid RAG (đã chấm PhoBERT + FTS5) lên trước nếu là câu lý luận/đúng-sai
            max_tb_hits = 4 if len(search_targets) >= 2 else 5
            query_for_tb = " ".join(search_targets)
            for r_tb in hybrid_tb_candidates:
                if r_tb.article_id in seen_tb_doc_ids:
                    continue
                if len(textbook_hits) >= max_tb_hits:
                    break
                seen_tb_doc_ids.add(r_tb.article_id)
                tb_clean = r_tb.content.strip()
                if len(tb_blocks) < 2:
                    tb_excerpt = self._format_textbook_rag_excerpt(tb_clean, query_for_tb, budget=1250)
                    tb_blocks.append(f"--- [TÀI LIỆU CĂN CỨ: {r_tb.title} (Giáo trình Pháp luật Đại cương)] ---\n{tb_excerpt}")
                m_ch = re.search(r"CH0*(\d+)", r_tb.article_id, re.IGNORECASE)
                ch_num = int(m_ch.group(1)) if m_ch else 0
                sec_title = re.sub(r"^(?:Giáo trình PLDC|Barem Giáo trình):\s*", "", r_tb.title).strip()
                textbook_hits.append(
                    {
                        "id": r_tb.article_id,
                        "article_id": r_tb.article_id,
                        "law_code": r_tb.law_code,
                        "chapter_number": ch_num,
                        "chapter_title": f"Chương {ch_num}" if ch_num else "Giáo trình Pháp luật Đại cương",
                        "section_code": r_tb.article_id,
                        "section_title": sec_title,
                        "page_range": "Học liệu lý luận",
                        "score": round(float(r_tb.bm25_score if r_tb.bm25_score > 0 else r_tb.rrf_score), 4),
                        "summary": tb_clean[:320] + ("..." if len(tb_clean) > 320 else ""),
                        "legal_basis": [],
                        "barem_excerpt": tb_clean[:420],
                    }
                )

            for sq_target in search_targets:
                if not sq_target.strip():
                    continue
                tb_matches = textbook_service.search_chunks(sq_target, top_k=2 if len(search_targets) >= 2 else 3)
                for m in tb_matches:
                    chunk_doc_id = f"CHUNK_{m.id}"
                    if resolved_arch == "INHERIT_MATH" and (chunk_doc_id == "CHUNK_46" or int(m.chapter_number or 0) == 9):
                        continue
                    if chunk_doc_id in seen_tb_doc_ids:
                        continue
                    seen_tb_doc_ids.add(chunk_doc_id)
                    basis_str = "; ".join(m.legal_basis) if m.legal_basis else "Giáo trình Pháp luật Đại cương (ĐH Thương Mại 2021)"
                    if len(tb_blocks) < 2:
                        chunk_body = (
                            f"Căn cứ: {basis_str}\n"
                            f"Tóm lược: {m.summary.strip()}\n"
                            f"BAREM CHUẨN:\n{m.barem_content.strip()}"
                        )
                        chunk_excerpt = self._format_textbook_rag_excerpt(chunk_body, query_for_tb, budget=1150)
                        tb_blocks.append(
                            f"--- [TÀI LIỆU CĂN CỨ: {m.section_title} ({m.chapter_title}, {m.page_range})] ---\n"
                            f"{chunk_excerpt}"
                        )
                    textbook_hits.append(
                        {
                            "id": m.id,
                            "article_id": chunk_doc_id,
                            "law_code": "GIAO_TRINH_CHUNK",
                            "chapter_number": m.chapter_number,
                            "chapter_title": m.chapter_title,
                            "section_code": m.section_code,
                            "section_title": m.section_title,
                            "page_range": m.page_range,
                            "score": round(float(m.score), 4),
                            "summary": m.summary,
                            "legal_basis": m.legal_basis,
                            "barem_excerpt": m.barem_content.strip()[:420],
                        }
                    )

            if tb_blocks:
                # Nếu điều luật thực định đứng Top-1 Hybrid RAG (vd Điều 21 BLDS), giữ Top-1 điều luật đứng trước khối giáo trình để không bị cắt mất khi nén prompt
                if top_hit_is_tb or not docs:
                    docs.insert(0, "\n\n".join(tb_blocks))
                elif resolved_arch in ("TRUE_FALSE", "THEORY_CONCEPT"):
                    docs.insert(1, tb_blocks[0])
                else:
                    docs.append("\n\n".join(tb_blocks))

            if best_bm25 == 0.0 and best_dense < 0.32 and not textbook_hits:
                rag_confidence = "LOW"
            elif best_bm25 >= 12.0 or best_dense >= 0.50:
                rag_confidence = "HIGH"
        except Exception as exc:
            logger.debug("collect_grounding_bundle warning: %s", exc)

        symbolic_proof: Optional[dict] = None
        if resolved_arch == "INHERIT_MATH" and cached_ast_eval is not None:
            symbolic_proof = {
                "engine": "TwoPassEngine + Python AST Sandbox",
                "ast_latency_ms": cached_ast_eval.ast_latency_ms,
                "slots": cached_ast_eval.slots.model_dump(),
                "pal_code": cached_ast_eval.pal_code,
                "computed_vars": cached_ast_eval.computed_vars,
            }
        elif resolved_arch == "CRIMINAL_AGE" and cached_age_res is not None:
            symbolic_proof = {
                "engine": "CriminalAgeSolver (Điều 9 & Điều 12 BLHS 2015)",
                "age_str": cached_age_res.age_str,
                "age_years": cached_age_res.age_years,
                "age_months": cached_age_res.age_months,
                "severity": cached_age_res.severity,
                "is_liable": cached_age_res.is_liable,
                "conclusion": cached_age_res.conclusion,
                "citation": cached_age_res.citation,
            }
        elif resolved_arch == "TRUE_FALSE":
            tf_grounding = statutory_solver.verify_true_false_grounding(core_prop)
            rag_confidence = tf_grounding.get("rag_confidence", rag_confidence)
            if tf_grounding.get("ontology_matched"):
                symbolic_proof = {
                    "engine": "StatutorySolver Ontology",
                    "ontology_matched": True,
                    "ground_truth_verdict": tf_grounding.get("ground_truth_verdict"),
                    "legal_basis": tf_grounding.get("legal_basis"),
                    "explanation": tf_grounding.get("explanation"),
                    "counter_example": tf_grounding.get("counter_example"),
                }
        elif resolved_arch == "MULTI_QUESTION":
            for sq_item in sub_question_items:
                if sq_item["archetype"] == "INHERIT_MATH":
                    sq_ast = two_pass_engine.solve(sq_item["question"])
                    symbolic_proof = {
                        "engine": f"TwoPassEngine + Python AST Sandbox (Câu #{sq_item['index']})",
                        "ast_latency_ms": sq_ast.ast_latency_ms,
                        "slots": sq_ast.slots.model_dump(),
                        "pal_code": sq_ast.pal_code,
                        "computed_vars": sq_ast.computed_vars,
                    }
                    break
                if sq_item["archetype"] == "CRIMINAL_AGE":
                    sq_age = criminal_age_solver.solve(sq_item["question"])
                    symbolic_proof = {
                        "engine": f"CriminalAgeSolver (Câu #{sq_item['index']} — Điều 9 & Điều 12 BLHS 2015)",
                        "age_str": sq_age.age_str,
                        "age_years": sq_age.age_years,
                        "age_months": sq_age.age_months,
                        "severity": sq_age.severity,
                        "is_liable": sq_age.is_liable,
                        "conclusion": sq_age.conclusion,
                        "citation": sq_age.citation,
                    }
                    break

        arch_info = ARCHETYPE_METADATA.get(resolved_arch, ARCHETYPE_METADATA["THEORY_CONCEPT"])
        provenance = {
            "preprocessing": {
                "raw_query": orig_q,
                "normalized_query": clean_query,
                "effective_query": query or "",
                "was_rewritten": orig_q.strip() != clean_query.strip(),
                "anaphora_contextualized": bool(anaphora_meta and anaphora_meta.get("is_contextualized")),
                "quantifier_flags": flags.model_dump(),
                "sub_questions_count": len(sub_qs),
                "sub_questions": sub_question_items,
                "latency_ms": prep_ms,
            },
            "routing": {
                "archetype": resolved_arch,
                "archetype_label": arch_info["label"],
                "barem_standard": arch_info["barem_standard"],
                "expected_steps": arch_info["steps"],
            },
            "retrieval": {
                "database_source": "SQLite WAL (law_corpus.db — 205 điều luật / 10 đạo luật + 9 chương Giáo trình PLĐC)",
                "sparse_engine": sparse_engine,
                "dense_engine": dense_engine,
                "rrf_k": 60,
                "latency_ms": rag_latency_ms,
                "rag_confidence": rag_confidence,
                "core_proposition": core_prop,
                "tf_grounding": {
                    k: v
                    for k, v in (tf_grounding or {}).items()
                    if k != "rag_docs"
                } if tf_grounding else None,
                "statutory_hits": statutory_hits,
                "textbook_hits": textbook_hits,
            },
            "symbolic_proof": symbolic_proof,
        }
        rag_joined = "\n\n".join(docs)
        if len(rag_joined) > 3000:
            cut_rag = max(rag_joined.rfind("\n", 0, 3000), rag_joined.rfind(". ", 0, 3000))
            if cut_rag > 1500:
                rag_joined = rag_joined[: cut_rag + (1 if rag_joined[cut_rag] == "." else 0)].strip()
            else:
                rag_joined = rag_joined[:3000]
        return rag_joined, provenance

    @staticmethod
    def evaluate_barem_checklist(
        arch: str,
        answer_text: str,
        sub_questions: Optional[list[dict]] = None,
        query: str = "",
    ) -> list[dict]:
        """Đối chiếu cấu trúc câu trả lời với các tiêu chí Barem Điểm 10 ĐHBK Đà Nẵng."""
        low = (answer_text or "").lower()
        q_low = (query or "").lower()
        if (arch == "MULTI_QUESTION" or (sub_questions and len(sub_questions) >= 2)) and sub_questions:
            items = []
            for sq in sub_questions:
                idx = sq.get("index", 1)
                sq_arch = sq.get("archetype", "THEORY_CONCEPT")
                has_header = (
                    f"câu hỏi {idx}" in low
                    or f"câu {idx}" in low
                    or f"{idx}." in low
                )
                items.append(
                    {
                        "criterion": f"Giải quyết đầy đủ Câu #{idx} ({sq_arch}) theo khung Barem",
                        "passed": has_header and len(low) >= 60 * len(sub_questions),
                    }
                )
            items.append(
                {
                    "criterion": "Viện dẫn đầy đủ cơ sở pháp lý xác thực cho toàn bộ đề tổng hợp",
                    "passed": "điều" in low or "giáo trình" in low,
                }
            )
            return items
        if arch == "INHERIT_MATH":
            raw_stripped = (answer_text or "").rstrip()
            is_truncated_vn = bool(re.search(r"\bVN\s*$", raw_stripped) and not re.search(r"VNĐ\s*$", raw_stripped))
            has_sec_1 = bool(re.search(r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?\s*(?:I\.|1\.)\s+", answer_text or ""))
            has_sec_final = bool(re.search(r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?\s*(?:II\.|III\.|BẢNG\s+PHÂN\s+CHIA)", answer_text or "", re.IGNORECASE))
            return [
                {"criterion": "Xác định khối di sản thực tế (Di sản ròng)", "passed": has_sec_1 and ("bước 1" in low or "di sản" in low)},
                {"criterion": "Xác định hàng thừa kế thứ nhất (Điều 651 BLDS)", "passed": "651" in low or "hàng thừa kế" in low},
                {"criterion": "Tính giá trị 1 suất thừa kế theo pháp luật", "passed": "suất" in low},
                {"criterion": "Đối chiếu Điều 644 BLDS hoặc Điều 650 chia theo luật", "passed": "644" in low or "650" in low or "pháp luật" in low},
                {"criterion": "Bảng phân chia & đối soát bảo toàn di sản (hoàn chỉnh, không cụt chữ)", "passed": (not is_truncated_vn) and has_sec_final and ("vnđ" in low or "đồng" in low)},
            ]
        if arch == "SITUATION_VPPL":
            return [
                {"criterion": "Phần 1: Xác định 4 dấu hiệu nhận diện VPPL", "passed": "trái pháp luật" in low and "năng lực" in low},
                {"criterion": "Phần 2: Phân tích Mặt khách quan của vi phạm", "passed": "khách quan" in low},
                {"criterion": "Phần 2: Tách độc lập 'Về lý trí' và 'Về ý chí' ở Mặt chủ quan", "passed": "lý trí" in low and "ý chí" in low},
                {"criterion": "Phần 2: Xác định Chủ thể & Khách thể bị xâm hại", "passed": "chủ thể" in low and "khách thể" in low},
                {"criterion": "Phần 3: Kết luận loại vi phạm & điều luật thực định", "passed": "điều" in low},
            ]
        if arch == "CRIMINAL_AGE":
            return [
                {"criterion": "Bước 1: Tính chính xác độ tuổi tại ngày phạm tội", "passed": "tuổi" in low},
                {"criterion": "Bước 2: Phân loại tội phạm theo Điều 9 BLHS 2015", "passed": "điều 9" in low or "nghiêm trọng" in low},
                {"criterion": "Bước 3: Đối chiếu Điều 12 BLHS 2015 & kết luận dứt khoát", "passed": "điều 12" in low and "trách nhiệm hình sự" in low},
            ]
        if arch == "TRUE_FALSE":
            first_line = (answer_text or "").strip().splitlines()[0].upper() if (answer_text or "").strip() else ""
            has_verdict = any(
                k in first_line
                for k in ("ĐÚNG", "SAI", "CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH", "CHƯA XÁC ĐỊNH", "NHẬN ĐỊNH")
            )
            return [
                {"criterion": "Dòng đầu tiên khẳng định dứt khoát ĐÚNG / SAI / ĐIỀU KIỆN NHẤT ĐỊNH", "passed": has_verdict},
                {"criterion": "Viện dẫn căn cứ lý luận / điều luật thực định", "passed": "căn cứ" in low or "điều" in low or "giáo trình" in low},
                {"criterion": "Giải thích bản chất pháp lý chuyên sâu", "passed": len(low) >= 80},
                {"criterion": "Đưa phản ví dụ hoặc trường hợp minh chứng", "passed": "ví dụ" in low or "trường hợp" in low or "ngoại lệ" in low},
            ]
        is_qppl_task = (
            "quy phạm pháp luật" in q_low
            and any(t in q_low for t in ["cơ cấu", "3 bộ phận", "ba bộ phận", "giả định", "quy định", "chế tài"])
        ) or ("bộ phận giả định" in low and "bộ phận quy định" in low and "bộ phận chế tài" in low)
        if is_qppl_task:
            return [
                {"criterion": "Nêu cơ sở lý luận và căn cứ pháp lý thực định", "passed": "pháp luật" in low or "điều" in low},
                {"criterion": "Bóc tách đầy đủ 3 bộ phận: Giả định, Quy định, Chế tài", "passed": "giả định" in low and "quy định" in low and "chế tài" in low},
                {
                    "criterion": "Xác định hình thức thực hiện pháp luật & minh họa vận dụng thực tiễn",
                    "passed": any(
                        k in low
                        for k in [
                            "thực hiện pháp luật",
                            "tuân thủ",
                            "thi hành",
                            "sử dụng pháp luật",
                            "áp dụng pháp luật",
                            "ví dụ",
                            "tình huống",
                            "chẳng hạn",
                            "minh họa",
                        ]
                    ),
                },
            ]
        is_qhpl_task = (
            "quan hệ pháp luật" in q_low
            and any(t in q_low for t in ["cơ cấu", "3 yếu tố", "ba yếu tố", "sự kiện pháp lý"])
        ) or ("chủ thể quan hệ pháp luật" in low and "khách thể quan hệ pháp luật" in low)
        if is_qhpl_task:
            return [
                {"criterion": "Nêu cơ sở lý luận và căn cứ pháp lý thực định", "passed": "pháp luật" in low or "điều" in low},
                {"criterion": "Phân tích đủ 3 yếu tố: Chủ thể, Khách thể và Nội dung QHPL", "passed": "chủ thể" in low and "khách thể" in low and ("nội dung" in low or "nghĩa vụ" in low)},
                {
                    "criterion": "Xác định Sự kiện pháp lý (Hành vi / Sự biến) & vận dụng thực tiễn",
                    "passed": any(k in low for k in ["sự kiện pháp lý", "hành vi pháp lý", "sự biến pháp lý", "ví dụ", "tình huống", "chẳng hạn"]),
                },
            ]
        return [
            {"criterion": "Nêu cơ sở lý luận và căn cứ pháp lý thực định", "passed": "pháp luật" in low or "điều" in low},
            {"criterion": "Phân tích cấu trúc thành phần / tiêu chí đối sánh", "passed": len(low) >= 80},
            {"criterion": "Minh họa bằng tình huống thực tiễn", "passed": any(k in low for k in ["ví dụ", "tình huống", "chẳng hạn", "minh họa", "thực tiễn"])},
        ]

    @staticmethod
    def build_pipeline_stages(
        provenance: dict,
        arch: str,
        raw_llm_used: bool,
        model_source: str,
        guardrail_res,
        total_latency_ms: float,
    ) -> list[dict]:
        """Xây dựng chuỗi 5 chặng xử lý minh bạch phục vụ X-Ray Pipeline Visualizer trên UI."""
        prep = provenance.get("preprocessing", {})
        ret = provenance.get("retrieval", {})
        sym = provenance.get("symbolic_proof")

        stat_count = len(ret.get("statutory_hits") or [])
        tb_count = len(ret.get("textbook_hits") or [])

        stages = [
            {
                "id": "PREPROCESS_AND_ROUTE",
                "title": "Tiền xử lý OCR & Định tuyến Barem",
                "status": "COMPLETED",
                "latency_ms": prep.get("latency_ms", 0.5),
                "summary": f"Dạng đề: {arch} | Chuẩn hóa truy vấn: {'Có' if prep.get('was_rewritten') else 'Giữ nguyên'}",
            },
            {
                "id": "HYBRID_RETRIEVAL",
                "title": "Truy xuất Pháp điển & Giáo trình (Hybrid RRF)",
                "status": "COMPLETED",
                "latency_ms": ret.get("latency_ms", 0.0),
                "summary": f"{stat_count} điều luật ({ret.get('dense_engine')}) + {tb_count} mục Giáo trình FTS5",
            },
            {
                "id": "SYMBOLIC_VERIFIER",
                "title": "Giải thuật Tất định & AST Sandbox",
                "status": "EXECUTED" if sym else "BYPASSED",
                "latency_ms": sym.get("ast_latency_ms", 0.2) if isinstance(sym, dict) else 0.0,
                "summary": sym.get("engine") if isinstance(sym, dict) else "Áp dụng khung suy luận pháp điển & lý luận chuẩn",
            },
            {
                "id": "MODEL_INFERENCE",
                "title": "Suy luận Chuỗi Tư duy (CoT) & Sinh lời giải",
                "status": "NEURAL_GGUF" if raw_llm_used else "DETERMINISTIC_SOLVER",
                "latency_ms": round(max(0.1, total_latency_ms - float(ret.get("latency_ms") or 0.0)), 2),
                "summary": model_source,
            },
            {
                "id": "CITATION_GUARDRAIL",
                "title": "Kiểm toán Trích dẫn Chống ảo giác",
                "status": guardrail_res.status,
                "latency_ms": 0.8,
                "summary": f"{guardrail_res.verified_count}/{guardrail_res.total_citations} trích dẫn xác thực ({round(guardrail_res.precision * 100, 1)}%)",
            },
        ]
        return stages

    @staticmethod
    def build_claim_to_evidence_map(
        provenance: dict,
        answer_text: str,
        guardrail_res,
    ) -> list[dict]:
        """
        Xây dựng Bản đồ Ánh xạ Luận điểm -> Căn cứ (Claim-to-Evidence Map):
        Liên kết trực quan từng phần/bước lập luận trong câu trả lời với:
        - Điều luật thực định (SQLite WAL + Citation Guardrail)
        - Chuyên đề Giáo trình PLĐC 9 chương
        - Bằng chứng tính toán tất định (Python AST Sandbox / CriminalAgeSolver)
        """
        if not (answer_text or "").strip():
            return []

        ret = (provenance or {}).get("retrieval", {})
        stat_hits = ret.get("statutory_hits") or []
        tb_hits = ret.get("textbook_hits") or []
        sym = (provenance or {}).get("symbolic_proof")
        citations = list(getattr(guardrail_res, "citations", []) or [])

        # Gom văn bản thành các phân đoạn Barem có cấu trúc
        raw_lines = [ln.strip() for ln in (answer_text or "").splitlines() if ln.strip()]
        header_rx = re.compile(
            r"^(?:###\s*\[?CÂU|[IVX]+\.\s+|Bước\s+\d+|[123]/\s+|\*\s*Mặt\s+|Phần\s+\d+|ĐÚNG\.|SAI\.)",
            re.IGNORECASE,
        )
        sections: list[tuple[str, str]] = []
        cur_title = "Mở đầu & Kết luận định hướng"
        cur_buf: list[str] = []

        for ln in raw_lines:
            clean_ln = re.sub(r"[#*`]+", "", ln).strip()
            if header_rx.match(ln) or header_rx.match(clean_ln):
                if cur_buf:
                    sections.append((cur_title, " ".join(cur_buf)))
                    cur_buf = []
                if ":" in clean_ln and len(clean_ln.split(":", 1)[0]) <= 68:
                    parts = clean_ln.split(":", 1)
                    cur_title = parts[0].strip()
                    if parts[1].strip():
                        cur_buf.append(parts[1].strip())
                else:
                    cur_title = clean_ln[:72]
                    cur_buf.append(clean_ln)
            else:
                cur_buf.append(clean_ln)

        if cur_buf:
            sections.append((cur_title, " ".join(cur_buf)))

        if not sections:
            sections = [("Luận điểm pháp lý chính", (answer_text or "").strip()[:360])]

        mapped_claims: list[dict] = []
        for idx, (sec_title, sec_body) in enumerate(sections[:8], 1):
            combined = f"{sec_title} {sec_body}"
            comb_low = combined.lower()
            evidences: list[dict] = []
            seen_ev_keys: set[str] = set()

            # 1. Ánh xạ các điều luật viện dẫn trực tiếp trong phân đoạn
            art_nums = [int(m.group(1)) for m in re.finditer(r"Điều\s+(\d+)", combined, re.IGNORECASE)]
            for num in art_nums:
                matched_cit = next((c for c in citations if c.article_number == num and c.is_verified), None)
                matched_hit = next((h for h in stat_hits if int(h.get("article_number") or 0) == num), None)
                if matched_cit:
                    ek = f"stat:{matched_cit.article_id or f'{matched_cit.law_code}:{num}'}"
                    if ek not in seen_ev_keys:
                        seen_ev_keys.add(ek)
                        evidences.append(
                            {
                                "type": "STATUTE",
                                "article_id": matched_cit.article_id,
                                "law_code": matched_cit.law_code,
                                "article_number": matched_cit.article_number,
                                "label": f"{matched_cit.law_code} • Điều {matched_cit.article_number}",
                                "detail": matched_cit.title or matched_cit.raw_text,
                                "verified": True,
                            }
                        )
                elif matched_hit:
                    ek = f"stat:{matched_hit.get('article_id')}"
                    if ek not in seen_ev_keys:
                        seen_ev_keys.add(ek)
                        evidences.append(
                            {
                                "type": "STATUTE",
                                "article_id": matched_hit.get("article_id"),
                                "law_code": matched_hit.get("law_code"),
                                "article_number": matched_hit.get("article_number"),
                                "label": f"{matched_hit.get('law_code')} • Điều {matched_hit.get('article_number')}",
                                "detail": matched_hit.get("title") or "",
                                "verified": True,
                            }
                        )

            # 2. Ánh xạ bằng chứng tính toán tất định (AST Sandbox / Độ tuổi TNHS)
            if isinstance(sym, dict):
                has_math_or_age = any(
                    k in comb_low
                    for k in [
                        "vnđ", "đồng", "tỷ", "triệu", "suất", "2/3", "di sản",
                        "tuổi", "tháng", "ngày", "chịu trách nhiệm hình sự",
                    ]
                )
                if has_math_or_age:
                    sym_detail = sym.get("engine") or "Symbolic Verifier"
                    if sym.get("computed_vars"):
                        cv = sym["computed_vars"]
                        sym_detail = (
                            f"Di sản: {float(cv.get('di_san', 0)):,.0f} VNĐ | "
                            f"1 suất luật: {float(cv.get('suat_luat', 0)):,.0f} VNĐ"
                        )
                    elif sym.get("age_str"):
                        sym_detail = f"Độ tuổi: {sym.get('age_str')} -> {sym.get('conclusion')}"
                    evidences.append(
                        {
                            "type": "SYMBOLIC",
                            "label": "AST SANDBOX / SYMBOLIC PROOF",
                            "detail": sym_detail,
                            "verified": True,
                        }
                    )

            # 3. Ánh xạ học liệu Giáo trình 9 chương
            if tb_hits:
                matched_tb = None
                for tb in tb_hits:
                    sec_t = (tb.get("section_title") or "").lower()
                    if (
                        any(w in comb_low for w in ["lý luận", "giáo trình", "khách quan", "chủ quan", "lý trí", "ý chí", "giả định", "quy định", "chế tài", "bản chất", "ví dụ"])
                        or (sec_t and any(tok in comb_low for tok in sec_t.split()[:3] if len(tok) > 3))
                    ):
                        matched_tb = tb
                        break
                if matched_tb is None and not evidences:
                    matched_tb = tb_hits[0]
                if matched_tb is not None:
                    tb_doc_id = matched_tb.get("article_id") or (
                        f"CHUNK_{matched_tb['id']}" if matched_tb.get("id") is not None else ""
                    )
                    ch_num = matched_tb.get("chapter_number")
                    evidences.append(
                        {
                            "type": "TEXTBOOK",
                            "article_id": tb_doc_id,
                            "chapter_number": ch_num,
                            "label": f"Giáo trình Chương {ch_num}" if ch_num else "Giáo trình PLĐC",
                            "detail": matched_tb.get("section_title") or "",
                            "verified": True,
                        }
                    )

            # 4. Nếu phân đoạn chưa gắn trực tiếp điều luật nhưng có điều luật truy xuất đầu bảng, gắn nguồn nền tảng
            if not any(e["type"] == "STATUTE" for e in evidences) and stat_hits:
                top_h = stat_hits[0]
                evidences.append(
                    {
                        "type": "STATUTE",
                        "article_id": top_h.get("article_id"),
                        "law_code": top_h.get("law_code"),
                        "article_number": top_h.get("article_number"),
                        "label": f"{top_h.get('law_code')} • Điều {top_h.get('article_number')}",
                        "detail": top_h.get("title") or "",
                        "verified": True,
                    }
                )

            excerpt = sec_body.strip()
            if len(excerpt) > 220:
                excerpt = excerpt[:217].rstrip() + "..."

            mapped_claims.append(
                {
                    "claim_id": f"claim_{idx}",
                    "index": idx,
                    "section_title": sec_title,
                    "claim_excerpt": excerpt,
                    "evidences": evidences[:4],
                }
            )

        return mapped_claims

    def generate_statutory_rag_fallback(
        self,
        query: str,
        archetype: str = None,
        raw_query: Optional[str] = None,
        _is_subquery: bool = False,
    ) -> tuple[str, str, dict]:
        """
        Động cơ Cứu sinh Văn bản Quy phạm Pháp luật (Statutory RAG Fallback).
        Tuyệt đối không bịa đặt văn mẫu mock; xuất nguyên văn các điều luật thực tế tìm thấy từ CSDL.
        Hỗ trợ phân rã và giải quyết song song các đề thi đa câu hỏi (Multi-Query Decomposition).
        """
        if not _is_subquery:
            sub_questions = self._extract_sub_questions(query, raw_query=raw_query)
            if len(sub_questions) >= 2:
                parent_low = (query or "").lower()
                parent_requests_tf = any(t in parent_low for t in ["đúng hay sai", "đúng/sai", "nhận định", "khẳng định"])
                non_tf_markers = (
                    "so sánh", "phân biệt", "khái niệm", "thế nào là", "là gì", "nêu ",
                    "trình bày", "cơ cấu", "tình huống", "phân tích", "tính tuổi",
                    "chia thừa kế", "di sản", "sinh ngày", "anh ", "chị ", "ông ", "bà ",
                )
                short_flags = [len(sq) < 160 and not any(m in sq.lower() for m in non_tf_markers) for sq in sub_questions]
                majority_short = len(sub_questions) >= 2 and sum(1 for x in short_flags if x) >= max(2, len(sub_questions) - 1)
                think_text = (
                    f"Phát hiện {len(sub_questions)} câu hỏi / nhận định độc lập trong đề thi.\n"
                    "Hệ thống kích hoạt Multi-Query Decomposition và giải quyết từng câu độc lập theo đúng Barem chuyên biệt."
                )
                sub_answers = []
                multi_meta = {"multi_query": True, "sub_questions_count": len(sub_questions), "sub_metas": []}
                for idx, sub_q in enumerate(sub_questions[:8], 1):
                    sub_arch = self.detect_archetype(sub_q)
                    if sub_arch == "THEORY_CONCEPT" and short_flags[idx - 1] and (parent_requests_tf or majority_short):
                        sub_arch = "TRUE_FALSE"
                    _, sub_ans, sub_m = self.generate_statutory_rag_fallback(
                        sub_q,
                        archetype=sub_arch,
                        _is_subquery=True,
                    )
                    sub_answers.append(f"### [CÂU HỎI {idx}]: {sub_q}\n\n{sub_ans}")
                    multi_meta["sub_metas"].append({"index": idx, "archetype": sub_arch, **sub_m})
                answer_text = "\n\n---\n\n".join(sub_answers)
                return think_text, answer_text, multi_meta

        arch = (archetype if archetype != "MULTI_QUESTION" else None) or self.detect_archetype(query)
        ast_meta = {}

        if arch == "INHERIT_MATH":
            res = two_pass_engine.solve(query)
            if res.slots.co_di_chuc:
                step2_think = "2. Xác định các diện thừa kế: Hàng thứ nhất theo Điều 651 BLDS 2015 và người hưởng theo di chúc.\n"
                step4_think = "4. Bảo vệ quyền lợi đối tượng Điều 644 BLDS 2015: Trích đủ 2/3 một suất thừa kế theo luật.\n"
            else:
                step2_think = "2. Xác định diện thừa kế theo pháp luật: Hàng thứ nhất theo Điều 650, Điều 651 BLDS 2015.\n"
                step4_think = "4. Phân chia đều khối di sản theo pháp luật do không có di chúc hợp pháp.\n"
            think_text = (
                "Phân tích bài toán chia di sản thừa kế theo Barem 5 bước ĐHBK Đà Nẵng:\n"
                "1. Xác định di sản thực tế: Áp dụng Điều 33 Luật HNGĐ & Điều 612, 658 BLDS.\n"
                f"{step2_think}"
                "3. Tính giá trị một suất thừa kế theo pháp luật.\n"
                f"{step4_think}"
                "5. Thực thi AST Symbolic Sandbox bảo đảm 100% độ chính xác số học."
            )
            answer_text = res.solution_text
            ast_meta = {
                "ast_executed": True,
                "ast_latency_ms": res.ast_latency_ms,
                "computed_vars": res.computed_vars
            }
            return think_text, answer_text, ast_meta

        if arch == "CRIMINAL_AGE":
            think_text = (
                "Phân tích độ tuổi chịu trách nhiệm hình sự theo Barem 3 bước ĐHBK Đà Nẵng:\n"
                "1. Xác định độ tuổi chính xác đến từng ngày tại thời điểm gây án.\n"
                "2. Phân loại tội phạm theo Điều 9 BLHS 2015 (sửa đổi 2017).\n"
                "3. Đối chiếu quy tắc Điều 12 BLHS và đưa ra kết luận dứt khoát."
            )
            res = criminal_age_solver.solve(query)
            return think_text, res.solution_text, {"solver_executed": True, "age": res.age_str, "is_liable": res.is_liable}

        if arch == "TRUE_FALSE":
            think_text = (
                "Phân tích các nhận định Đúng/Sai theo chuẩn Barem Điểm 10 ĐHBK Đà Nẵng:\n"
                "- Dòng 1: Kết luận dứt khoát ĐÚNG. hoặc SAI.\n"
                "- I. Căn cứ lý luận và điều khoản văn bản quy phạm pháp luật thực định.\n"
                "- II. Giải thích bản chất pháp lý sâu sắc.\n"
                "- III. Đưa ra phản ví dụ thực tiễn hoặc điều kiện loại trừ minh chứng."
            )
            answer_text = statutory_solver.solve_true_false(query)
            return think_text, answer_text, {"solver": "statutory_true_false", "status": "executed"}

        if arch == "SITUATION_VPPL":
            think_text = (
                "Phân tích tình huống Vi phạm pháp luật theo chuẩn Barem 3 phần ĐHBK Đà Nẵng:\n"
                "1. Xác định vi phạm pháp luật qua 4 dấu hiệu đối với từng chủ thể trong đề bài.\n"
                "2. Phân tích cấu thành 4 mặt (bóc tách độc lập 'Về lý trí' và 'Về ý chí' trong Mặt chủ quan).\n"
                "3. Xác định loại vi phạm (Hành chính / Hình sự / Dân sự) và đối chiếu căn cứ điều luật thực định."
            )
            answer_text = statutory_solver.solve_vppl_situation(query)
            return think_text, answer_text, {"solver": "statutory_vppl_situation", "status": "executed"}

        if arch == "THEORY_CONCEPT":
            think_text = (
                "Phân tích chuyên đề lý luận Nhà nước & Pháp luật theo chuẩn Barem ĐHBK Đà Nẵng:\n"
                "- Nêu căn cứ pháp lý và lý luận chuẩn xác.\n"
                "- So sánh bóc tách điểm giống nhau và khác nhau (đặc biệt về Lý trí và Ý chí).\n"
                "- Đưa ví dụ tình huống thực tiễn minh họa sinh động."
            )
            answer_text = statutory_solver.solve_theory_comparison(query)
            return think_text, answer_text, {"solver": "statutory_theory_concept", "status": "executed"}

        # Fallback chung cho các dạng khác
        search_res = hybrid_retriever.search(query, top_k=3, dense_mode="auto")
        docs_summary = []
        for r in search_res.results:
            docs_summary.append(f"- [{r.law_code}] {r.title}:\n{r.content.strip()[:600]}...")

        docs_formatted = "\n\n".join(docs_summary) if docs_summary else "Không tìm thấy điều luật tương ứng trực tiếp trong CSDL."

        think_text = (
            "Hệ thống kích hoạt Chế độ Cứu sinh Văn bản Quy phạm Pháp luật (Statutory RAG Fallback).\n"
            "Động cơ suy luận AI local (port 8088) hiện đang offline hoặc đang khởi động.\n"
            "Hệ thống đã truy xuất trực tiếp các căn cứ pháp lý thực tế từ CSDL Quốc gia để hỗ trợ người dùng đối chiếu giải đề thi."
        )

        answer_text = f"""[CHẾ ĐỘ CỨU SINH VĂN BẢN QUY PHẠM PHÁP LUẬT]
*(Lưu ý: Động cơ suy luận AI tại cổng 8088 đang ngoại tuyến. Hệ thống trích xuất tự động các văn bản luật căn cứ chính xác nhất từ CSDL để hỗ trợ bạn giải đề thi, tuyệt đối không bịa đặt:)*

I. CĂN CỨ PHÁP LÝ THỰC ĐỊNH ĐƯỢC TRÍCH XUẤT:
{docs_formatted}

II. HƯỚNG DẪN GIẢI QUYẾT THEO BAREM ĐHBK ĐÀ NẴNG:
- Bám sát các điều khoản thực định được trích dẫn ở Mục I.
- Trình bày bài giải rõ ràng theo đúng thể thức môn Pháp luật Đại cương."""

        return think_text, answer_text, ast_meta

    @staticmethod
    def _format_symbolic_ast_from_provenance(provenance: dict) -> str:
        sym = provenance.get("symbolic_proof") if isinstance(provenance, dict) else None
        if not isinstance(sym, dict) or "computed_vars" not in sym:
            return ""
        slots = sym.get("slots") or {}
        comp = sym.get("computed_vars") or {}
        art644_line = (
            f"- Mức hưởng bắt buộc Điều 644 (2/3 một suất): {float(comp.get('suat_644', 0)):,.0f} VNĐ\n"
            if slots.get("co_di_chuc")
            else "- Phương thức phân chia: Thừa kế theo pháp luật (Điều 650, Điều 651 BLDS 2015; không phát sinh trích 2/3 suất bắt buộc do không có di chúc)\n"
        )
        return (
            f"- Người để lại di sản: {slots.get('ten_nguoi_chet', '')}\n"
            f"- Khối di sản thực tế: {float(slots.get('di_san_thuc_te', 0)):,.0f} VNĐ\n"
            f"- Hàng thừa kế thứ nhất (Điều 651): {', '.join(slots.get('hang_1_thanh_vien') or [])}\n"
            f"- Giá trị 1 suất thừa kế theo luật: {float(comp.get('suat_luat', 0)):,.0f} VNĐ\n"
            f"{art644_line}"
            f"- Biến số đã kiểm chứng AST: {json.dumps(comp, ensure_ascii=False)}"
        )

    @staticmethod
    def _extract_vnd_amounts(text: str) -> list[float]:
        """Trích xuất các giá trị tiền VNĐ trong văn bản (hỗ trợ 1.050.000.000, 1,050,000,000, 1.05 tỷ, 525 triệu)."""
        amounts: list[float] = []
        raw_t = text or ""
        unit_rx = re.finditer(
            r"(\d+(?:[.,]\d{3})*(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu|nghìn|ngàn|vnđ|đồng)\b",
            raw_t,
            re.IGNORECASE,
        )
        for m in unit_rx:
            num_s = m.group(1)
            unit = m.group(2).lower()
            try:
                if unit in ("tỷ", "tỉ", "triệu", "nghìn", "ngàn"):
                    # Chuyển '1,05 tỷ' hoặc '1.05 tỷ' -> float thập phân trước khi nhân đơn vị
                    if re.fullmatch(r"\d+[.,]\d{1,2}", num_s):
                        val = float(num_s.replace(",", "."))
                    else:
                        val = float(re.sub(r"[.,](?=\d{3}(?:\D|$))", "", num_s).replace(",", "."))
                    mult = {"tỷ": 1e9, "tỉ": 1e9, "triệu": 1e6, "nghìn": 1e3, "ngàn": 1e3}[unit]
                    amounts.append(val * mult)
                else:
                    clean_s = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", num_s).replace(",", ".")
                    amounts.append(float(clean_s))
            except ValueError:
                continue

        # Số nhóm nghìn độc lập không kèm đơn vị (vd: 1.050.000.000 hoặc 999.999.999)
        for gm in re.finditer(r"\b\d{1,3}(?:[.,]\d{3}){2,}\b", raw_t):
            try:
                amounts.append(float(gm.group(0).replace(".", "").replace(",", "")))
            except ValueError:
                continue
        return amounts

    @staticmethod
    def _extract_named_spouse_token(query: str) -> str:
        """Trích xuất tên gọi ngắn của vợ/chồng (vd: 'vợ là bà B' -> 'B', 'Ông Minh và bà Lan là vợ chồng' -> 'Lan')."""
        q = query or ""
        m = re.search(
            r"(?:vợ|chồng)(?:\s+là)?\s+(?:bà|ông)\s+([A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]+)",
            q,
            re.IGNORECASE,
        )
        if m:
            return m.group(1).strip()
        m_pair = re.search(
            r"\b(?:ông|bà)\s+([A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]+)\s+và\s+(?:ông|bà)\s+([A-Za-zĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ]+)\s+(?:là\s+)?vợ\s+chồng\b",
            q,
            re.IGNORECASE,
        )
        if m_pair:
            first_name, second_name = m_pair.group(1).strip(), m_pair.group(2).strip()
            if re.search(rf"\b(?:ông|bà)\s+{re.escape(first_name)}\s+(?:qua\s+đời|chết|mất)\b", q, re.IGNORECASE):
                return second_name
            if re.search(rf"\b(?:ông|bà)\s+{re.escape(second_name)}\s+(?:qua\s+đời|chết|mất)\b", q, re.IGNORECASE):
                return first_name
            return second_name
        return ""

    @staticmethod
    def _strip_prompt_echoes(text: str) -> str:
        """Loại bỏ các câu hướng dẫn meta từ prompt nếu LLM vô tình chép lại nguyên văn."""
        echo_patterns = (
            r"(?:Trích dẫn trực tiếp bản chất pháp lý hoặc nguyên lý giáo trình|Giải thích sâu vì sao nhận định đúng/sai|Nêu 1 ví dụ hoặc trường hợp ngoại lệ cụ thể)[^\n.]*\.?",
            r"Tự viết nội dung phân tích cụ thể từ \[TÀI LIỆU CĂN CỨ[^\n.]*\.?",
            r"\(tuyệt đối không chép lại câu hướng dẫn mẫu\)",
        )
        cleaned = text or ""
        for pat in echo_patterns:
            cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE)
        return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    def _audit_inherit_per_heir_distribution(self, ans: str, query: str, ast_eval) -> list[str]:
        """
        Kiểm toán chi tiết từng người thừa kế và căn cứ Điều 652 BLDS 2015 cho bài toán thừa kế:
        - Phát hiện viện dẫn nhầm Điều 652 (Thừa kế thế vị) khi không có con chết trước.
        - Phát hiện gán nhầm 100% suất theo luật cho người thuộc diện Điều 644 thay vì 2/3 suất.
        - Phát hiện dòng tổng cộng phân chia cuối cùng sai lệch khỏi di sản thực tế.
        """
        issues: list[str] = []
        slots = getattr(ast_eval, "slots", None)
        comp = getattr(ast_eval, "computed_vars", {}) or {}
        if slots is None:
            return issues

        # 1. Phát hiện viện dẫn nhầm Điều 652 khi vụ việc không phát sinh thừa kế thế vị
        if not getattr(slots, "the_vi_map", {}):
            for clause in re.split(r"(?<=[.!?;\n])\s+", ans or ""):
                if re.search(r"\bđiều\s+652\b", clause, re.IGNORECASE) and not re.search(
                    r"\b(?:không\s+phát\s+sinh|không\s+có|không\s+áp\s+dụng|không\s+thuộc|loại\s+trừ)\b",
                    clause,
                    re.IGNORECASE,
                ):
                    issues.append(
                        "Viện dẫn sai Điều 652 BLDS 2015 về thừa kế thế vị (vụ việc không có người con nào chết trước/cùng thời điểm)."
                    )
                    break

        expected_estate = float(comp.get("di_san_thuc_te") or getattr(slots, "di_san_thuc_te", 0) or 0)
        suat_luat = float(comp.get("suat_luat") or 0)
        suat_644 = float(comp.get("suat_644") or 0)
        p_chung = float(comp.get("phan_chung") or 0)

        sec3_m = re.search(
            r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?\s*(?:III\.\s*|BẢNG\s+PHÂN\s+CHIA|TỔNG\s+KẾT|KẾT\s+LUẬN\s+PHÂN\s+CHIA)",
            ans or "",
            re.IGNORECASE,
        )
        candidate_text = (ans or "")[sec3_m.start():] if sec3_m else (ans or "")
        candidate_lines = [ln.strip() for ln in candidate_text.splitlines() if ln.strip()]
        if not sec3_m:
            candidate_lines = [
                ln for ln in candidate_lines
                if re.search(r"(?:thực\s+nhận|được\s+hưởng|nhận\s*:|hưởng\s*:)", ln, re.IGNORECASE)
                and not re.search(r"(?:giả\s+định|một\s+suất\s+theo\s+luật)", ln, re.IGNORECASE)
            ]

        if getattr(slots, "co_di_chuc", False) and suat_644 > 0 and suat_luat > 0:
            spouse_tok = self._extract_named_spouse_token(query)
            for h_lbl in (getattr(slots, "nguoi_bao_ve_644", []) or []):
                if h_lbl == "Vợ/Chồng":
                    h_rx = (
                        rf"(?:\bvợ\b|\bchồng\b|\b(?:bà|ông)\s+{re.escape(spouse_tok)}\b)"
                        if spouse_tok
                        else r"(?:\bvợ\b|\bchồng\b)"
                    )
                elif h_lbl.startswith("Con "):
                    c_tok = re.escape(h_lbl.replace("Con ", "").strip())
                    h_rx = rf"(?:\bcon\s+{c_tok}\b|\b(?:anh|chị|cháu|bé)\s+{c_tok}\b)"
                elif h_lbl == "Cha/Mẹ":
                    h_rx = r"(?:\bcha\b|\bmẹ\b|\bbố\b)"
                else:
                    h_rx = re.escape(h_lbl)

                tol_644 = max(2000.0, suat_644 * 0.005)
                for ln in candidate_lines:
                    if not re.search(h_rx, ln, re.IGNORECASE):
                        continue
                    ln_nums = [x for x in self._extract_vnd_amounts(ln) if x >= 1_000_000]
                    if not ln_nums:
                        continue
                    # Bỏ qua dòng chia đôi tài sản chung vợ chồng hoặc tổng sở hữu gộp (p_chung + suat_644)
                    if re.search(r"tài\s+sản\s+chung|tổng\s+tài\s+sản\s+sở\s+hữu|sở\s+hữu|chia\s+đôi", ln, re.IGNORECASE) and p_chung > 0:
                        if any(abs(x - p_chung) <= tol_644 or abs(x - (p_chung + suat_644)) <= tol_644 for x in ln_nums):
                            continue
                    if not any(abs(x - suat_644) <= tol_644 for x in ln_nums):
                        issues.append(
                            f"{h_lbl} thuộc diện bảo vệ Điều 644 BLDS 2015 phải thực nhận đúng {suat_644:,.0f} VNĐ "
                            f"(2/3 của 1 suất = {suat_luat:,.0f} VNĐ), không phải {ln_nums[-1]:,.0f} VNĐ."
                        )
                        break

        if expected_estate > 0 and sec3_m:
            tol_est = max(2000.0, expected_estate * 0.005)
            for ln in candidate_lines:
                if re.search(r"tổng\s*(?:di\s*sản|cộng)(?:\s+phân\s+chia|\s+thực\s+nhận)?", ln, re.IGNORECASE) and not re.search(
                    r"tài\s+sản\s+chung|của\s+vợ\s+chồng|trước\s+khi\s+trừ", ln, re.IGNORECASE
                ):
                    ln_nums = [x for x in self._extract_vnd_amounts(ln) if x >= 1_000_000]
                    if ln_nums and not any(abs(x - expected_estate) <= tol_est for x in ln_nums):
                        issues.append(
                            f"Tổng di sản phân chia cuối cùng phải khớp đúng khối di sản thực tế {expected_estate:,.0f} VNĐ, "
                            f"không phải {ln_nums[-1]:,.0f} VNĐ."
                        )
                        break

        return issues

    def _detect_tier2_discrepancies(
        self,
        *,
        answer_text: str,
        query: str,
        resolved_arch: str,
        cached_ast_eval,
        cached_age_res,
        tf_grounding: Optional[dict] = None,
        guardrail_res=None,
    ) -> dict:
        """
        Đối soát câu trả lời LLM với chân lý tất định Tầng 2:
        - CHỈ báo sai lệch khi vi phạm chân lý cứng (AST math, Tuổi Điều 12, Ontology verdict, hoặc bịa Điều luật thuộc 10 bộ luật DB).
        - Không ép đoán verdict cho câu TRUE_FALSE mới ngoài Ontology.
        """
        ans = (answer_text or "").strip()
        ans_clean = _clean_think_and_artifact_leaks(ans)
        ans_low = ans_clean.lower()
        discrepancies: list[dict] = []
        missing_tf_line1 = False
        promoted_tf_verdict: Optional[str] = None

        if re.search(r"</?\{?think>|\buniform_user_input\b", ans, re.IGNORECASE):
            discrepancies.append(
                {
                    "code": "LEAKED_THINK_ARTIFACT",
                    "reason": "Bài viết còn sót thẻ suy luận <think>/{think> hoặc token rác nội bộ trong phần trả lời.",
                }
            )

        if resolved_arch == "INHERIT_MATH":
            ast_eval = cached_ast_eval or two_pass_engine.solve(query)
            comp = ast_eval.computed_vars or {}
            slots = getattr(ast_eval, "slots", None)
            expected_estate = float(comp.get("di_san_thuc_te") or getattr(slots, "di_san_thuc_te", 0) or 0)
            expected_suat = float(comp.get("suat_luat") or 0)
            valid_targets = {float(v) for v in comp.values() if isinstance(v, (int, float)) and float(v) > 0}
            if expected_estate > 0:
                valid_targets.add(expected_estate)
            # Bổ sung các tổng trung gian và tổng sở hữu hợp lệ theo Barem 5 bước (tránh false-positive AST_MATH_MISMATCH)
            p_chung = float(comp.get("phan_chung") or 0)
            ts_rieng = float(comp.get("tai_san_rieng") or 0)
            ts_chung = float(comp.get("tai_san_chung") or 0)
            suat_644_val = float(comp.get("suat_644") or 0)
            for extra_v in (
                p_chung + ts_rieng,
                ts_chung + ts_rieng,
                p_chung + suat_644_val,
                p_chung + expected_suat,
                expected_suat + suat_644_val,
            ):
                if extra_v > 0:
                    valid_targets.add(round(extra_v, 2))
            max_heirs = max(int(getattr(slots, "hang_1_so_nguoi", 0) or 0), 6)
            for k in range(2, max_heirs + 1):
                if expected_suat > 0:
                    valid_targets.add(round(expected_suat * k, 2))
                if suat_644_val > 0:
                    valid_targets.add(round(suat_644_val * k, 2))
            for _dead_c, gcs in (getattr(slots, "the_vi_map", {}) or {}).items():
                if gcs and expected_suat > 0:
                    valid_targets.add(round(expected_suat / len(gcs), 2))
            extracted_nums = self._extract_vnd_amounts(ans)

            def _has_close(target: float) -> bool:
                tol = max(1500.0, target * 0.002)
                return any(abs(x - target) <= tol for x in extracted_nums)

            estate_ok = expected_estate <= 0 or _has_close(expected_estate)
            suat_ok = expected_suat <= 0 or _has_close(expected_suat)
            expected_will = float(comp.get("di_chuc_thuc_nhan") or 0)
            expected_644_total = float(comp.get("tong_trich_644") or 0)
            has_644_heirs = bool(getattr(slots, "co_di_chuc", False) and (getattr(slots, "nguoi_bao_ve_644", []) or []))
            suat_644_ok = (not has_644_heirs) or suat_644_val <= 0 or _has_close(suat_644_val)
            will_ok = expected_will <= 0 or _has_close(expected_will)
            total_644_ok = expected_644_total <= 0 or _has_close(expected_644_total)
            giant_wrong_nums = [
                x for x in extracted_nums
                if x >= 1_000_000 and not any(abs(x - t) <= max(1500.0, t * 0.002) for t in valid_targets)
            ]
            per_heir_issues = self._audit_inherit_per_heir_distribution(ans, query, ast_eval)
            if not estate_ok or not suat_ok or not suat_644_ok or not will_ok or not total_644_ok or giant_wrong_nums or per_heir_issues:
                detail_msg = (
                    "; ".join(per_heir_issues)
                    if per_heir_issues
                    else f"Số liệu trong bài viết LLM chưa khớp AST Sandbox (Di sản thực tế: {expected_estate:,.0f} VNĐ; 1 suất theo luật: {expected_suat:,.0f} VNĐ)."
                )
                discrepancies.append(
                    {
                        "code": "AST_MATH_MISMATCH",
                        "reason": detail_msg,
                        "ast_eval": ast_eval,
                    }
                )
            is_truncated_vn = bool(re.search(r"\bVN\s*$", ans_clean.rstrip()) and not re.search(r"VNĐ\s*$", ans_clean.rstrip()))
            has_sec_headers = bool(
                re.search(r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?\s*(?:I\.|1\.|Bước\s+1)\s*", ans_clean, re.IGNORECASE)
                and re.search(r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?\s*(?:II\.|III\.|BẢNG\s+PHÂN\s+CHIA|Bước\s+[45]\b|.*thực\s+nhận)", ans_clean, re.IGNORECASE)
            )
            if is_truncated_vn or not has_sec_headers:
                discrepancies.append(
                    {
                        "code": "TRUNCATED_INHERIT_OUTPUT",
                        "reason": "Bài giải chia thừa kế bị cắt ngang (cụt chữ 'VN' hoặc thiếu đề mục I./II./III. chuẩn Barem).",
                        "ast_eval": ast_eval,
                    }
                )

        elif resolved_arch == "CRIMINAL_AGE":
            age_res = cached_age_res or criminal_age_solver.solve(query)
            not_liable_phrases = (
                "không phải chịu trách nhiệm hình sự",
                "không chịu trách nhiệm hình sự",
                "không bị truy cứu trách nhiệm hình sự",
                "không phải chịu tnhs",
                "chưa đủ tuổi chịu trách nhiệm hình sự",
            )
            liable_rx = re.compile(
                r"(?<!không\s)(?<!không\sphải\s)(?<!chưa\s)(?<!chứ\s)(?:phải\s+chịu|chịu)\s+(?:trách\s+nhiệm\s+hình\s+sự|tnhs)\b",
                re.IGNORECASE,
            )
            clean_body = re.split(r"\n---\s*\n\*\*\[", ans)[0]
            clauses = [
                c.strip()
                for c in re.split(
                    r"(?<=[.!?\n])\s+|\s*;\s*|\s*,\s*(?=nhưng\b|song\b|tuy\s+nhiên\b|do\s+đó\b|vì\s+vậy\b|nên\b|vì\s+thế\b|kết\s+luận\b|=>)",
                    clean_body,
                    flags=re.IGNORECASE,
                )
                if c.strip()
            ]
            explicit_kl_verdicts: list[str] = []
            case_verdicts: list[str] = []
            for cl in clauses:
                cl_low = cl.lower()
                cl_not = any(p in cl_low for p in not_liable_phrases)
                cl_yes = bool(liable_rx.search(cl_low))
                if not cl_not and not cl_yes:
                    continue
                is_explicit_kl = any(
                    mk in cl_low
                    for mk in ("kết luận", "do đó", "vì vậy", "như vậy", "từ đó", "suy ra", "=>", "nhưng", "tuy nhiên")
                )
                is_statutory_quote = (
                    not is_explicit_kl
                    and (
                        cl_low.startswith(("theo khoản", "khoản ", "tại khoản", "điều 12", "người từ đủ 14", "người dưới 14", "người từ đủ 16", "tuy "))
                        or "chỉ phải chịu trách nhiệm hình sự về tội" in cl_low
                        or "đối với tội ít nghiêm trọng" in cl_low
                        or "đối với tội phạm ít nghiêm trọng" in cl_low
                        or "về mọi tội phạm" in cl_low
                    )
                )
                if is_statutory_quote:
                    continue
                v_tag = "CONFLICT" if (cl_not and cl_yes) else ("NOT_LIABLE" if cl_not else "LIABLE")
                case_verdicts.append(v_tag)
                if "kết luận" in cl_low or "=>" in cl_low:
                    explicit_kl_verdicts.append(v_tag)

            chosen_verdict = (explicit_kl_verdicts[-1] if explicit_kl_verdicts else (case_verdicts[-1] if case_verdicts else None))
            if chosen_verdict is None:
                has_not_all = any(p in ans_low for p in not_liable_phrases)
                has_yes_all = bool(liable_rx.search(ans_low))
                if age_res.is_liable:
                    mismatch = not has_yes_all or has_not_all
                else:
                    mismatch = has_yes_all or not has_not_all
            else:
                if chosen_verdict == "CONFLICT":
                    mismatch = True
                elif age_res.is_liable:
                    mismatch = chosen_verdict != "LIABLE"
                else:
                    mismatch = chosen_verdict != "NOT_LIABLE"

            # Kiểm tra nhất quán số tuổi & phân loại Điều 9 (tránh false positive khi trích dẫn luật Điều 12)
            stated_age_m = re.search(r"(?:độ\s+tuổi|tính\s+tuổi[^:\n]*:|tổng\s+cộng[^.\n]*?)\s*(\d{1,2})\s*tuổi\b", clean_body, re.IGNORECASE)
            age_yr_mismatch = bool(stated_age_m and int(stated_age_m.group(1)) != int(getattr(age_res, "age_years", -1)))
            sev_m = re.search(
                r"(?:phân\s+loại|thuộc\s+loại|tính\s+chất)\s*(?:tội\s+phạm)?\s*[:\-]?\s*\*?\*?(tội\s+phạm\s+(?:đặc\s+biệt\s+nghiêm\s+trọng|rất\s+nghiêm\s+trọng|nghiêm\s+trọng|ít\s+nghiêm\s+trọng))",
                clean_body,
                re.IGNORECASE,
            )
            sev_mismatch = bool(sev_m and sev_m.group(1).strip().lower() != (age_res.severity or "").strip().lower())

            if mismatch or age_yr_mismatch or sev_mismatch:
                discrepancies.append(
                    {
                        "code": "CRIMINAL_AGE_MISMATCH",
                        "reason": f"Kết luận và phân loại Điều 9/12 phải đúng: {age_res.conclusion} ({age_res.age_str}; {age_res.severity}; {age_res.citation}).",
                        "age_res": age_res,
                    }
                )

        elif resolved_arch == "TRUE_FALSE":
            tf_g = tf_grounding if isinstance(tf_grounding, dict) else statutory_solver.verify_true_false_grounding(query)
            non_empty_lines = [ln.strip() for ln in ans_clean.splitlines() if ln.strip()]
            first_line = non_empty_lines[0] if non_empty_lines else ""
            if first_line.startswith("[BÀI GIẢI") and len(non_empty_lines) >= 2:
                head_probe = non_empty_lines[1]
            else:
                head_probe = first_line
            verdict_rx = (
                r"(CHỈ\s+ĐÚNG\s+TRONG\s+ĐIỀU\s+KIỆN\s+NHẤT\s+ĐỊNH"
                r"|CHƯA\s+XÁC\s+ĐỊNH[^\n.]*"
                r"|ĐÚNG\s+TRONG\s+ĐIỀU\s+KIỆN\s+NHẤT\s+ĐỊNH"
                r"|(?:ĐÚNG|SAI)\s*\(\s*CHỈ\s+ĐÚNG\s+TRONG\s+ĐIỀU\s+KIỆN\s+NHẤT\s+ĐỊNH[^\n)]*\)"
                r"|ĐÚNG|SAI)\b"
            )
            prefix_rx = (
                r"^[\s*#>\-\[\]]*"
                r"(?:\*\*|\s)*(?:(?:KẾT\s+LUẬN|ĐÁP\s+ÁN)\s*:\s*)?"
                r"(?:(?:NHẬN\s+ĐỊNH|KHẲNG\s+ĐỊNH)\s*(?:[\"“«][^\"”»\n]{1,350}[\"”»]\s*)?(?:TRÊN\s+|SAU\s+)?(?:LÀ\s+)?)?"
            )
            verdict_m = re.match(prefix_rx + verdict_rx, head_probe, re.IGNORECASE)
            if verdict_m is None:
                tail_m = re.search(
                    r"(?:^|\n)\s*(?:\*\*|\s)*(?:KẾT\s+LUẬN|ĐÁP\s+ÁN)\s*:\s*(?:\*\*)?\s*" + verdict_rx,
                    ans_clean,
                    re.IGNORECASE,
                )
                if tail_m:
                    llm_verdict = tail_m.group(1).upper()
                    promoted_tf_verdict = f"KẾT LUẬN: {llm_verdict}."
                    missing_tf_line1 = False
                else:
                    llm_verdict = None
                    missing_tf_line1 = True
                    discrepancies.append(
                        {
                            "code": "MISSING_TF_LINE1",
                            "reason": "Câu trả lời Đúng/Sai thiếu dòng kết luận dứt khoát (KẾT LUẬN: ĐÚNG./SAI.) ở đầu bài.",
                        }
                    )
            else:
                llm_verdict = verdict_m.group(1).upper()
                if "ĐIỀU KIỆN NHẤT ĐỊNH" in head_probe.upper() and "ĐIỀU KIỆN" not in llm_verdict:
                    llm_verdict = f"{llm_verdict} (CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH)"

            # Chỉ gọi tự sửa / báo ONTOLOGY_VERDICT_MISMATCH khi mô hình thực sự khẳng định NGƯỢC chiều kết luận Ontology
            if tf_g.get("ontology_matched") and tf_g.get("ground_truth_verdict") and llm_verdict is not None:
                gt_v = str(tf_g["ground_truth_verdict"]).upper()
                gt_expects_conditional = "ĐIỀU KIỆN NHẤT ĐỊNH" in gt_v
                if gt_v.startswith("ĐÚNG") and not gt_expects_conditional:
                    verdict_ok = llm_verdict.startswith("ĐÚNG") and "ĐIỀU KIỆN" not in llm_verdict
                elif gt_expects_conditional:
                    verdict_ok = "SAI" in llm_verdict or "ĐIỀU KIỆN NHẤT ĐỊNH" in llm_verdict
                else:
                    verdict_ok = "SAI" in llm_verdict or "ĐIỀU KIỆN" in llm_verdict
                if not verdict_ok:
                    discrepancies.append(
                        {
                            "code": "ONTOLOGY_VERDICT_MISMATCH",
                            "reason": f"Kết luận ngược chân lý Ontology Tầng 2 (Chuẩn xác: {tf_g['ground_truth_verdict']}).",
                            "tf_grounding": tf_g,
                        }
                    )
            elif (
                llm_verdict is not None
                and llm_verdict.startswith("ĐÚNG")
                and "ĐIỀU KIỆN" not in llm_verdict
                and re.search(
                    r"\b(?:chỉ\s+tồn\s+tại|chỉ\s+có|chỉ\s+áp\s+dụng|mọi\s+|tất\s+cả\s+|luôn\s+luôn|cứ\s+)",
                    query or "",
                    re.IGNORECASE,
                )
            ):
                body_after_line1 = "\n".join(non_empty_lines[1:]) if len(non_empty_lines) > 1 else ""
                if re.search(
                    r"(?:tồn\s+tại\s+ở\s+cả\b[^\n.]{3,90}\blẫn\b|"
                    r"độc\s+lập\s+với|"
                    r"không\s+chỉ\b[^\n.]{2,60}\bmà\s+còn|"
                    r"vẫn\s+tồn\s+tại\s+ở|"
                    r"(?:tuy\s+nhiên|ngược\s+lại)\s*,?\s*(?:vẫn|cũng|có\s+thể|không\s+nhất\s+thiết))",
                    body_after_line1,
                    re.IGNORECASE,
                ):
                    discrepancies.append(
                        {
                            "code": "INTERNAL_LOGICAL_CONTRADICTION",
                            "reason": (
                                "Dòng 1 kết luận ĐÚNG nhưng phần Giải thích ngay bên dưới nêu rõ sự tồn tại song song / "
                                "tính độc lập / ngoại lệ bác bỏ từ khóa tuyệt đối ('chỉ', 'mọi', 'tất cả'); cần sửa KẾT LUẬN dòng 1 "
                                "thành SAI (hoặc CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH) cho thống nhất logic."
                            ),
                        }
                    )

        elif resolved_arch == "SITUATION_VPPL":
            q_low_sit = (query or "").lower()
            offtopic_crimes = (
                "trộm cắp",
                "cướp giật",
                "hiếp dâm",
                "mua bán trái phép chất ma túy",
                "tàng trữ trái phép chất ma túy",
                "tham nhũng",
                "nhận hối lộ",
            )
            bad_crimes = [c for c in offtopic_crimes if c in ans_low and c not in q_low_sit]
            if bad_crimes:
                discrepancies.append(
                    {
                        "code": "OFFTOPIC_CRIME_HALLUCINATION",
                        "reason": (
                            f"Bài viết chèn nhầm hành vi/tội danh không có trong đề bài ({', '.join(bad_crimes)}). "
                            "Hãy loại bỏ hoàn toàn tình tiết bịa thêm và bám sát đúng hành vi thực tế trong ĐỀ BÀI."
                        ),
                    }
                )
            # Phát hiện lệch khách thể / ngành luật hoặc cụm chữ lỗi khuôn (vd: Điều 134 BLHS mà ghi 'sở hữu tài sản', 'thuần trật', 'trật tự giao thông', 'Kiểu vi phạm')
            is_bodily_harm_134 = ("điều 134" in ans_low) or ("thương tích" in q_low_sit) or ("gây thương tích" in ans_low)
            if is_bodily_harm_134 and any(
                bad_tok in ans_low
                for bad_tok in ("sở hữu tài sản", "thuần trật", "trật tự giao thông", "kiểu vi phạm")
            ) and "giao thông" not in q_low_sit and "tài sản" not in q_low_sit:
                discrepancies.append(
                    {
                        "code": "VPPL_DOMAIN_MISMATCH",
                        "reason": (
                            "Bài giải Điều 134 BLHS 2015 (Cố ý gây thương tích) bị lẫn khách thể/cụm từ sai miền "
                            "('sở hữu tài sản', 'thuần trật', 'trật tự giao thông' hoặc 'Kiểu vi phạm'); cần sửa đúng khách thể là sức khỏe con người và trật tự an toàn công cộng."
                        ),
                    }
                )

        if guardrail_res is not None:
            classified = citation_guardrail.classify_unverified_citations(guardrail_res)
            if classified["unverified_in_corpus"]:
                bad_list = ", ".join(c.raw_text for c in classified["unverified_in_corpus"][:5])
                discrepancies.append(
                    {
                        "code": "CORPUS_CITATION_HALLUCINATION",
                        "reason": f"Trích dẫn không tồn tại trong 10 đạo luật CSDL nội bộ: {bad_list}.",
                        "unverified_in_corpus": classified["unverified_in_corpus"],
                    }
                )

        if re.search(
            r"(?:trích\s+dẫn\s+trực\s+tiếp\s+bản\s+chất\s+pháp\s+lý\s+hoặc\s+nguyên\s+lý\s+giáo\s+trình|"
            r"tự\s+viết\s+nội\s+dung\s+phân\s+tích\s+cụ\s+thể\s+từ\s+\[TÀI\s+LIỆU\s+CĂN\s+CỨ|"
            r"tuyệt\s+đối\s+không\s+chép\s+lại\s+câu\s+hướng\s+dẫn\s+mẫu|"
            r"nêu\s+1\s+ví\s+dụ\s+hoặc\s+trường\s+hợp\s+ngoại\s+lệ\s+cụ\s+thể)",
            ans,
            re.IGNORECASE,
        ):
            discrepancies.append(
                {
                    "code": "PROMPT_PLACEHOLDER_ECHO",
                    "reason": "Câu trả lời lặp lại câu hướng dẫn meta trong prompt thay vì trình bày nội dung pháp lý cụ thể từ [TÀI LIỆU CĂN CỨ TRA CỨU TỪ CSDL].",
                }
            )

        return {
            "discrepancies": discrepancies,
            "missing_tf_line1": missing_tf_line1,
            "promoted_tf_verdict": promoted_tf_verdict,
        }

    def _postprocess_and_verify_answer(
        self,
        *,
        raw_llm_used: bool,
        raw_answer: str,
        answer_text: str,
        query: str,
        raw_query: Optional[str],
        resolved_arch: str,
        sub_q_items: list[dict],
        cached_ast_eval,
        cached_age_res,
        initial_ast_meta: Optional[dict] = None,
        initial_fallback_reason: Optional[str] = None,
        tf_grounding: Optional[dict] = None,
    ) -> tuple[str, object, dict, dict, Optional[str], bool, bool]:
        """
        Tầng 4 Kiểm toán KHÔNG PHÁ HỦY dùng chung 100% cho stream_chat và generate_response:
        - Nếu LLM đã sinh bài giải hợp lệ (raw_llm_used=True, len>=15): TUYỆT ĐỐI KHÔNG xóa toàn bài bằng văn mẫu.
        - Chỉ hiệu chỉnh phẫu thuật các chi tiết sai lệch (AST số học, Tuổi Điều 12, Ontology verdict, điều luật bịa)
          bằng khối [HIỆU CHỈNH TẤT ĐỊNH TẦNG 4] và gắn nhãn [CHƯA XÁC THỰC TRONG CSDL].
        """
        final_ans = (answer_text or "").strip()
        if raw_llm_used and final_ans:
            final_ans = _clean_think_and_artifact_leaks(final_ans)
        ast_meta = dict(initial_ast_meta or {})
        fallback_reason = initial_fallback_reason
        full_fallback_override = not raw_llm_used

        if resolved_arch == "INHERIT_MATH":
            ast_eval = cached_ast_eval or two_pass_engine.solve(query)
            ast_meta = {
                "ast_executed": True,
                "ast_latency_ms": ast_eval.ast_latency_ms,
                "computed_vars": ast_eval.computed_vars,
            }
            if not raw_llm_used or len(final_ans) < 15:
                final_ans = ast_eval.solution_text
                if raw_llm_used:
                    fallback_reason = "short_response_statutory_override"
                    full_fallback_override = True
        elif resolved_arch == "CRIMINAL_AGE":
            age_res = cached_age_res or criminal_age_solver.solve(query)
            ast_meta = {
                "solver_executed": True,
                "age": age_res.age_str,
                "is_liable": age_res.is_liable,
            }
            if not raw_llm_used or len(final_ans) < 15:
                final_ans = age_res.solution_text
                if raw_llm_used:
                    fallback_reason = "short_response_statutory_override"
                    full_fallback_override = True
        elif raw_llm_used and len(final_ans) < 15:
            if resolved_arch == "TRUE_FALSE":
                final_ans = statutory_solver.solve_true_false(query)
                ast_meta = {"solver": "statutory_true_false", "status": "executed"}
            elif resolved_arch == "SITUATION_VPPL":
                final_ans = statutory_solver.solve_vppl_situation(query)
                ast_meta = {"solver": "statutory_vppl_situation", "status": "executed"}
            elif resolved_arch == "MULTI_QUESTION":
                _, final_ans, ast_meta = self.generate_statutory_rag_fallback(query, resolved_arch, raw_query=raw_query)
            else:
                final_ans = statutory_solver.solve_theory_comparison(query)
                ast_meta = {"solver": "statutory_theory_concept", "status": "executed"}
            fallback_reason = "short_response_statutory_override"
            full_fallback_override = True
        elif resolved_arch == "TRUE_FALSE" and not ast_meta:
            ast_meta = {"solver": "statutory_true_false", "status": "verified"}
        elif resolved_arch == "SITUATION_VPPL" and not ast_meta:
            ast_meta = {"solver": "statutory_vppl_situation", "status": "verified"}
        elif resolved_arch == "THEORY_CONCEPT" and not ast_meta:
            ast_meta = {"solver": "statutory_theory_concept", "status": "verified"}
        elif resolved_arch == "MULTI_QUESTION" and not ast_meta:
            ast_meta = {"multi_query": True, "sub_questions_count": len(sub_q_items)}

        # Kiểm toán trích dẫn & chuẩn hóa cấu trúc không phá hủy (sửa Điều 128 -> Điều 123, thêm Lý trí/Ý chí nếu thiếu)
        corrected_ans, guardrail_res, g_meta = citation_guardrail.auto_correct_and_assemble(final_ans, query, resolved_arch)

        if raw_llm_used and not full_fallback_override:
            audit_info = self._detect_tier2_discrepancies(
                answer_text=corrected_ans,
                query=query,
                resolved_arch=resolved_arch,
                cached_ast_eval=cached_ast_eval,
                cached_age_res=cached_age_res,
                tf_grounding=tf_grounding,
                guardrail_res=guardrail_res,
            )
            discrepancies = audit_info["discrepancies"]
            missing_tf_line1 = audit_info["missing_tf_line1"]
            promoted_tf_verdict = audit_info.get("promoted_tf_verdict")

            if promoted_tf_verdict and not re.match(r"^\s*(?:\*\*)?(?:KẾT\s+LUẬN|ĐÁP\s+ÁN)\s*:", corrected_ans, re.IGNORECASE):
                corrected_ans = f"**{promoted_tf_verdict}**\n\n{corrected_ans}"
                g_meta["auto_corrected"] = True
                g_meta.setdefault("corrections", []).append("Đưa dòng KẾT LUẬN ĐÚNG/SAI lên đầu bài theo chuẩn Barem.")

            patch_sections: list[str] = []
            for d in discrepancies:
                code = d["code"]
                if code in ("AST_MATH_MISMATCH", "TRUNCATED_INHERIT_OUTPUT"):
                    ae = d["ast_eval"]
                    patch_sections.append(
                        f"- **[ĐỐI SOÁT SỐ HỌC AST TẦNG 2]:** {d['reason']}\n\n{ae.solution_text}"
                    )
                elif code == "CRIMINAL_AGE_MISMATCH":
                    ar = d["age_res"]
                    patch_sections.append(
                        f"- **[ĐỐI SOÁT ĐỘ TUỔI ĐIỀU 12 BLHS 2015]:** {ar.conclusion} "
                        f"(Độ tuổi tính toán: {ar.age_str}; Phân loại tội phạm: {ar.severity}; Căn cứ: {ar.citation})."
                    )
                elif code == "ONTOLOGY_VERDICT_MISMATCH":
                    tfg = d["tf_grounding"]
                    patch_sections.append(
                        f"- **[ĐỐI SOÁT CHÂN LÝ ONTOLOGY TẦNG 2]:** Kết luận chuẩn xác phải là **{tfg['ground_truth_verdict']}**\n"
                        f"  + Căn cứ: {tfg.get('legal_basis', '')}\n"
                        f"  + Giải thích: {tfg.get('explanation', '')}\n"
                        f"  + Ví dụ đối chiếu: {tfg.get('counter_example', '')}"
                    )
                elif code == "PROMPT_PLACEHOLDER_ECHO":
                    corrected_ans = self._strip_prompt_echoes(corrected_ans)
                    g_meta["auto_corrected"] = True
                    g_meta.setdefault("corrections", []).append("Loại bỏ câu hướng dẫn meta lặp từ prompt.")
                elif code in ("INTERNAL_LOGICAL_CONTRADICTION", "OFFTOPIC_CRIME_HALLUCINATION", "VPPL_DOMAIN_MISMATCH"):
                    patch_sections.append(f"- **[KIỂM TOÁN TÍNH NHẤT QUÁN TẦNG 4]:** {d['reason']}")

            if missing_tf_line1:
                # Chèn dòng kết luận đầu tiên nếu mô hình quên mở đầu Đúng/Sai nhưng không xóa nội dung dưới
                tf_g = tf_grounding or statutory_solver.verify_true_false_grounding(query)
                if tf_g.get("ontology_matched") and tf_g.get("ground_truth_verdict"):
                    lead_verdict = tf_g["ground_truth_verdict"]
                elif tf_g.get("rag_confidence") == "LOW":
                    lead_verdict = "CHƯA XÁC ĐỊNH ĐỦ CĂN CỨ TRONG CSDL NỘI BỘ."
                else:
                    lead_verdict = "CHỈ ĐÚNG TRONG ĐIỀU KIỆN NHẤT ĐỊNH / CẦN ĐỐI CHIẾU CĂN CỨ."
                corrected_ans = f"**KẾT LUẬN: {lead_verdict}**\n\n{corrected_ans}"

            if patch_sections:
                corrected_ans = f"{corrected_ans.rstrip()}\n\n---\n**[HIỆU CHỈNH TẤT ĐỊNH TẦNG 4]**\n" + "\n\n".join(patch_sections)

            # Gắn nhãn trích dẫn không phá hủy ([CHƯA XÁC THỰC TRONG CSDL] hoặc [NGOÀI PHẠM VI 10 ĐẠO LUẬT CSDL])
            classified = citation_guardrail.classify_unverified_citations(guardrail_res)
            if classified["unverified_in_corpus"] or classified["external_statutes"]:
                corrected_ans, audit_notes = citation_guardrail.annotate_non_destructive(corrected_ans, guardrail_res)
                if audit_notes:
                    g_meta["auto_corrected"] = True
                    g_meta.setdefault("corrections", []).extend(audit_notes)

            if discrepancies or missing_tf_line1:
                if fallback_reason is None:
                    fallback_reason = "tier4_non_destructive_patch"
            elif g_meta.get("auto_corrected") and fallback_reason is None:
                fallback_reason = "guardrail_auto_corrected"

        guardrail_overwritten = False
        if raw_llm_used and corrected_ans.strip() != (raw_answer or "").strip():
            guardrail_overwritten = True
            if fallback_reason is None:
                fallback_reason = "guardrail_auto_corrected"
        elif not raw_llm_used and corrected_ans.strip() != (answer_text or "").strip():
            guardrail_overwritten = True

        return corrected_ans, guardrail_res, g_meta, ast_meta, fallback_reason, guardrail_overwritten, full_fallback_override

    @staticmethod
    def _parse_think_and_answer(content: str, provenance: dict, resolved_arch: str) -> tuple[str, str]:
        raw_c = (content or "").strip()
        if "<think>" in raw_c and "</think>" in raw_c:
            parts = raw_c.split("</think>", 1)
            return parts[0].replace("<think>", "").strip(), parts[1].strip()
        stat_titles = [
            f"{h['law_code']}:{h['title']}"
            for h in (provenance.get("retrieval", {}).get("statutory_hits") or [])[:3]
        ]
        think_text = (
            f"Phân tích suy luận pháp lý trực tiếp trên mô hình {daemon_manager.active_model_type.upper()} "
            f"(Dạng đề: {resolved_arch}; Nguồn nạp ngữ cảnh: {', '.join(stat_titles) if stat_titles else 'SQLite WAL'})."
        )
        return think_text, raw_c

    def _build_chatml_bundle(
        self,
        *,
        query: str,
        resolved_arch: str,
        rag_context: str,
        provenance: dict,
        cached_ast_eval=None,
        cached_age_res=None,
        history_msgs: Optional[list[dict]] = None,
        theory_subtype: Optional[str] = None,
    ) -> tuple[list[dict], str, Optional[dict]]:
        ast_results_str = ""
        if resolved_arch == "INHERIT_MATH" and cached_ast_eval is not None:
            comp = cached_ast_eval.computed_vars or {}
            slots = cached_ast_eval.slots
            spouse_tok = self._extract_named_spouse_token(query)
            the_vi_map = getattr(slots, "the_vi_map", {}) or {}

            def _disp_heir(lbl: str) -> str:
                if lbl == "Vợ/Chồng" and spouse_tok:
                    return f"Vợ/Chồng (Bà/Ông {spouse_tok})"
                return lbl

            if not the_vi_map:
                the_vi_line = "- Thừa kế thế vị (Điều 652): KHÔNG phát sinh (các con đều còn sống hoặc không có cháu thế vị, TUYỆT ĐỐI KHÔNG viện dẫn Điều 652).\n"
            else:
                tv_parts = []
                suat_luat_v = float(comp.get("suat_luat") or 0)
                for dc, gcs in the_vi_map.items():
                    sub_v = suat_luat_v / len(gcs) if gcs else 0.0
                    tv_parts.append(f"{', '.join(gcs)} thế vị {dc}: mỗi cháu nhận {sub_v:,.2f} VNĐ")
                the_vi_line = f"- Thừa kế thế vị (Điều 652): {'; '.join(tv_parts)}\n"

            if slots.co_di_chuc:
                protected_list = slots.nguoi_bao_ve_644 or []
                protected = ", ".join(_disp_heir(p) for p in protected_list) if protected_list else "Không có"
                heirs_dc = ", ".join(_disp_heir(h) for h in slots.nguoi_huong_di_chuc) if slots.nguoi_huong_di_chuc else "Người hưởng di chúc"
                suat_644_v = float(comp.get("suat_644") or 0)
                tong_644_v = float(comp.get("tong_trich_644") or 0)
                di_chuc_v = float(comp.get("di_chuc_thuc_nhan") or 0)
                per_heir_lines = []
                for p in protected_list:
                    per_heir_lines.append(f"  + {_disp_heir(p)} (bảo vệ Điều 644): nhận ĐÚNG 2/3 suất = {suat_644_v:,.2f} VNĐ ({suat_644_v / 1e6:,.2f} triệu VNĐ)")
                for h_mem in (slots.hang_1_thanh_vien or []):
                    if h_mem not in protected_list and h_mem not in (slots.nguoi_huong_di_chuc or []):
                        per_heir_lines.append(f"  + {_disp_heir(h_mem)} (đã thành niên/không hưởng di chúc): 0 VNĐ")
                per_heir_lines.append(f"  + {heirs_dc} (thụ hưởng di chúc sau trích bù Điều 644): nhận ĐÚNG {di_chuc_v:,.2f} VNĐ ({di_chuc_v / 1e6:,.2f} triệu VNĐ)")
                per_heir_block = "\n".join(per_heir_lines)
                art644_line = (
                    f"- Đối tượng bảo vệ Điều 644: {protected} | Mỗi người hưởng 2/3 suất = {suat_644_v:,.2f} VNĐ | Tổng trích bù = {tong_644_v:,.2f} VNĐ\n"
                    f"- Người hưởng di chúc ({heirs_dc}) THỰC NHẬN sau trích bù = {di_chuc_v:,.2f} VNĐ (BẮT BUỘC ghi đúng số thực nhận này)\n"
                    f"- Bảng chia chính xác cho TỪNG NGƯỜI (Tổng = {slots.di_san_thuc_te:,.2f} VNĐ):\n{per_heir_block}\n"
                )
            else:
                suat_luat_v = float(comp.get("suat_luat") or 0)
                art644_line = (
                    f"- Chia theo pháp luật (Điều 650, 651 BLDS 2015): Mỗi người hàng 1 nhận = {suat_luat_v:,.2f} VNĐ ({suat_luat_v / 1e6:,.2f} triệu VNĐ)\n"
                )
            ast_results_str = (
                f"- Người để lại di sản: {slots.ten_nguoi_chet}\n"
                f"- Công thức Bước 1: Tài sản chung/2 ({slots.tai_san_chung / 2:,.2f}) + Tài sản riêng ({slots.tai_san_rieng:,.2f}) - Nghĩa vụ tài sản ({slots.nghia_vu_tai_san:,.2f}) = Khối di sản thực tế {slots.di_san_thuc_te:,.2f} VNĐ\n"
                f"- Hàng thừa kế thứ nhất (Điều 651): {', '.join(_disp_heir(h) for h in slots.hang_1_thanh_vien)}\n"
                f"- Giá trị 1 suất thừa kế theo luật: {float(comp.get('suat_luat', 0)):,.2f} VNĐ\n"
                f"{the_vi_line}"
                f"{art644_line}"
                f"- Biến số AST đã kiểm chứng: {json.dumps(comp, ensure_ascii=False)}"
            )
        elif resolved_arch == "CRIMINAL_AGE" and cached_age_res is not None:
            sol_txt = getattr(cached_age_res, "solution_text", "") or ""
            reason_m = re.search(r"Lập luận phân tích:\s*([^\n]+)", sol_txt)
            reason_line = f"\n- Lý do pháp lý tất định: {reason_m.group(1).strip()}" if reason_m else ""
            ast_results_str = (
                f"- Độ tuổi chính xác tại thời điểm hành vi: {cached_age_res.age_str}\n"
                f"- Phân loại tội phạm (Điều 9): {cached_age_res.severity}\n"
                f"- Kết luận tất định (Điều 12 BLHS 2015): {cached_age_res.conclusion}\n"
                f"- Căn cứ: {cached_age_res.citation}{reason_line}"
            )
        if not ast_results_str:
            ast_results_str = self._format_symbolic_ast_from_provenance(provenance)

        ret = provenance.get("retrieval", {}) if isinstance(provenance, dict) else {}
        rag_confidence = str(ret.get("rag_confidence") or "MEDIUM")
        tf_grounding = ret.get("tf_grounding")
        q_flags = (provenance.get("preprocessing", {}) or {}).get("quantifier_flags") or {}
        matched_q = q_flags.get("matched_quantifiers") or []
        quantifier_alerts = ", ".join(matched_q) if matched_q else ""

        full_messages = build_chatml_messages(
            archetype=resolved_arch,
            query=query,
            history_msgs=history_msgs,
            rag_context=rag_context,
            ast_results=ast_results_str,
            tier2_grounding=tf_grounding,
            rag_confidence=rag_confidence,
            quantifier_alerts=quantifier_alerts,
            theory_subtype=theory_subtype,
        )
        return full_messages, ast_results_str, tf_grounding

    @staticmethod
    def _sanitize_or_reject_cjk(content: str) -> Optional[str]:
        """Loại bỏ nghiêm ngặt bất kỳ ký tự Trung văn nào ở phần trả lời hiển thị; chỉ dung thứ <=10 ký tự chú thích đơn lẻ bên trong <think>...</think>."""
        raw_c = content or ""
        if "<think>" in raw_c and "</think>" in raw_c:
            prefix, rest = raw_c.split("<think>", 1)
            think_raw, ans_raw = rest.split("</think>", 1)
            if re.search(r"[\u4e00-\u9fff]", prefix) or re.search(r"[\u4e00-\u9fff]", ans_raw):
                return None
            cjk_think = re.findall(r"[\u4e00-\u9fff]", think_raw)
            if len(cjk_think) > 10 or len(ans_raw.strip()) < 15:
                return None
            if cjk_think:
                clean_think = re.sub(r'["“]?[\u4e00-\u9fff]+["”]?\s*', "", think_raw)
                return f"{prefix}<think>{clean_think}</think>{ans_raw}"
            return raw_c
        if re.search(r"[\u4e00-\u9fff]", raw_c):
            return None
        return raw_c

    async def _call_llm_non_stream(
        self,
        full_messages: list[dict],
        timeout: Optional[float] = None,
    ) -> tuple[Optional[str], dict, dict, Optional[str]]:
        effective_timeout = timeout if timeout is not None else self.request_timeout
        safe_max_tokens = self._compute_safe_max_tokens(full_messages)
        payload = {
            "model": daemon_manager.active_model_type,
            "messages": full_messages,
            "temperature": 0.05,
            "top_p": 0.85,
            "repeat_penalty": 1.1,
            "seed": 42,
            "cache_prompt": False,
            "max_tokens": safe_max_tokens,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=effective_timeout, headers={"Connection": "close"}) as client:
                resp = await client.post(f"{self.server_url}/v1/chat/completions", json=payload)
                if resp.status_code == 200:
                    resp_json = resp.json()
                    usage = resp_json.get("usage") if isinstance(resp_json.get("usage"), dict) else {}
                    timings = resp_json.get("timings") if isinstance(resp_json.get("timings"), dict) else {}
                    content = resp_json["choices"][0]["message"]["content"]
                    sanitized = self._sanitize_or_reject_cjk(content or "")
                    if sanitized is None:
                        return None, usage, timings, "chinese_hallucination"
                    return sanitized, usage, timings, None
                return None, {}, {}, f"http_{resp.status_code}"
        except httpx.TimeoutException as e:
            logger.warning(f"Timeout non-stream LLM query ({effective_timeout}s): {e}")
            return None, {}, {}, "timeout"
        except Exception as e:
            logger.warning(f"Lỗi non-stream LLM query: {e}")
            return None, {}, {}, f"exception:{type(e).__name__}"

    async def _attempt_controlled_self_repair(
        self,
        *,
        draft_answer: str,
        query: str,
        resolved_arch: str,
        discrepancies: list[dict],
        timeout: Optional[float] = None,
        rag_context: str = "",
    ) -> Optional[str]:
        """Thực thi tối đa 1 lượt tự sửa có kiểm soát khi LLM lệch chân lý Tầng 2 hoặc trích dẫn ngoài CSDL nội bộ."""
        if not discrepancies or not (draft_answer or "").strip():
            return None
        facts_lines = [f"- {d['reason']}" for d in discrepancies[:4]]
        rag_excerpt = f"\n\n[TÀI LIỆU CĂN CỨ TRA CỨU TỪ CSDL]:\n{rag_context.strip()[:1800]}" if (rag_context or "").strip() else ""
        repair_user = (
            "[YÊU CẦU TỰ SỬA CÓ KIỂM SOÁT — TẦNG 4]\n"
            "Bài viết nháp dưới đây mắc một số sai lệch so với dữ kiện tất định Tầng 2 hoặc lặp câu hướng dẫn. "
            "Hãy viết lại hoàn chỉnh bài giải (súc tích, đúng Barem, tuyệt đối không chép câu hướng dẫn mẫu) giữ nguyên lập luận sư phạm tốt nhưng SỬA ĐÚNG tuyệt đối các điểm sau:\n"
            + "\n".join(facts_lines)
            + f"\n\nĐỀ BÀI GỐC:\n{query.strip()}{rag_excerpt}\n\nBẢN NHÁP CẦN HIỆU CHỈNH:\n{draft_answer[:1800]}"
        )
        repair_msgs = [
            {"role": "system", "content": KAGGLE_TRAINING_SYSTEM_PROMPT},
            {"role": "user", "content": repair_user},
        ]
        is_7b = "7b" in (daemon_manager.active_model_type or "").lower()
        min_repair_timeout = 150.0 if is_7b else 90.0
        repair_timeout = max(float(timeout or self.request_timeout), min_repair_timeout)
        content, _, _, err = await self._call_llm_non_stream(repair_msgs, timeout=repair_timeout)
        if err or not content or len(content.strip()) < 20:
            return None
        if "<think>" in content and "</think>" in content:
            content = content.split("</think>", 1)[1].strip()
        content = _clean_think_and_artifact_leaks(content)
        if not content or content.strip() == draft_answer.strip():
            return None
        return content.strip()

    async def _verify_with_controlled_repair(
        self,
        *,
        is_online: bool,
        raw_llm_used: bool,
        raw_answer: str,
        answer_text: str,
        query: str,
        raw_query: Optional[str],
        resolved_arch: str,
        sub_q_items: list[dict],
        cached_ast_eval,
        cached_age_res,
        initial_ast_meta: Optional[dict] = None,
        initial_fallback_reason: Optional[str] = None,
        tf_grounding: Optional[dict] = None,
        timeout: Optional[float] = None,
        rag_context: str = "",
    ) -> tuple[str, object, dict, dict, Optional[str], bool, bool]:
        """Hợp nhất Tầng 4: Cho phép tối đa 1 lượt tự sửa có kiểm soát trước khi gắn khối đính chính không phá hủy."""
        candidate_ans = answer_text
        repaired_used = False
        if raw_llm_used and is_online and len((candidate_ans or "").strip()) >= 15:
            pre_ans, pre_gr, _ = citation_guardrail.auto_correct_and_assemble(candidate_ans, query, resolved_arch)
            pre_audit = self._detect_tier2_discrepancies(
                answer_text=pre_ans,
                query=query,
                resolved_arch=resolved_arch,
                cached_ast_eval=cached_ast_eval,
                cached_age_res=cached_age_res,
                tf_grounding=tf_grounding,
                guardrail_res=pre_gr,
            )
            serious_codes = {
                "AST_MATH_MISMATCH",
                "TRUNCATED_INHERIT_OUTPUT",
                "CRIMINAL_AGE_MISMATCH",
                "ONTOLOGY_VERDICT_MISMATCH",
                "INTERNAL_LOGICAL_CONTRADICTION",
                "OFFTOPIC_CRIME_HALLUCINATION",
                "VPPL_DOMAIN_MISMATCH",
                "CORPUS_CITATION_HALLUCINATION",
                "PROMPT_PLACEHOLDER_ECHO",
                "LEAKED_THINK_ARTIFACT",
                "MISSING_TF_LINE1",
            }
            hard_discrepancies = [d for d in pre_audit["discrepancies"] if d.get("code") in serious_codes]
            if hard_discrepancies:
                repaired = await self._attempt_controlled_self_repair(
                    draft_answer=candidate_ans,
                    query=query,
                    resolved_arch=resolved_arch,
                    discrepancies=hard_discrepancies,
                    timeout=timeout,
                    rag_context=rag_context,
                )
                if repaired:
                    rep_ans, rep_gr, _ = citation_guardrail.auto_correct_and_assemble(repaired, query, resolved_arch)
                    rep_audit = self._detect_tier2_discrepancies(
                        answer_text=rep_ans,
                        query=query,
                        resolved_arch=resolved_arch,
                        cached_ast_eval=cached_ast_eval,
                        cached_age_res=cached_age_res,
                        tf_grounding=tf_grounding,
                        guardrail_res=rep_gr,
                    )
                    if len(rep_audit["discrepancies"]) < len(hard_discrepancies):
                        candidate_ans = repaired
                        repaired_used = True

        res = self._postprocess_and_verify_answer(
            raw_llm_used=raw_llm_used,
            raw_answer=raw_answer,
            answer_text=candidate_ans,
            query=query,
            raw_query=raw_query,
            resolved_arch=resolved_arch,
            sub_q_items=sub_q_items,
            cached_ast_eval=cached_ast_eval,
            cached_age_res=cached_age_res,
            initial_ast_meta=initial_ast_meta,
            initial_fallback_reason=initial_fallback_reason,
            tf_grounding=tf_grounding,
        )
        corrected_ans, guardrail_res, g_meta, ast_meta, fb_reason, overwritten, full_fb = res
        if repaired_used and fb_reason is None:
            fb_reason = "tier4_self_repaired"
            overwritten = True
        elif repaired_used and fb_reason == "guardrail_auto_corrected":
            fb_reason = "tier4_self_repaired"
        return corrected_ans, guardrail_res, g_meta, ast_meta, fb_reason, overwritten, full_fb

    @staticmethod
    def _pending_tag_tail_len(buf: str) -> int:
        """Trả về độ dài hậu tố của buf khớp tiền tố của <think>, </think>, {think>, </{think> (chống rò rỉ BPE tách token)."""
        if not buf:
            return 0
        low = buf.lower()
        tags = ("<think>", "</think>", "{think>", "</{think>")
        max_len = 0
        for tag in tags:
            limit = min(len(low), len(tag) - 1)
            for k in range(limit, 0, -1):
                if low.endswith(tag[:k]) and k > max_len:
                    max_len = k
                    break
        return max_len

    async def _stream_single_question_chunks(
        self,
        *,
        full_messages: list[dict],
        provenance: dict,
        resolved_arch: str,
        emit_think: bool = True,
        stream_stats: Optional[dict] = None,
    ):
        """Helper stream 1 câu hỏi qua llama-server với multi-token BPE sliding buffer <think>...</think>."""
        safe_max_tokens = self._compute_safe_max_tokens(full_messages)
        payload = {
            "model": daemon_manager.active_model_type,
            "messages": full_messages,
            "temperature": 0.05,
            "top_p": 0.85,
            "repeat_penalty": 1.1,
            "seed": 42,
            "cache_prompt": False,
            "max_tokens": safe_max_tokens,
            "stream": True,
        }
        acc_think = ""
        acc_answer = ""
        in_think = False
        has_chinese = False
        think_cjk_count = 0
        err_reason: Optional[str] = None
        sliding_buf = ""

        try:
            async with httpx.AsyncClient(timeout=self.request_timeout, headers={"Connection": "close"}) as client:
                async with client.stream("POST", f"{self.server_url}/v1/chat/completions", json=payload) as response:
                    if response.status_code != 200:
                        yield ("_done", "", "", False, f"http_{response.status_code}")
                        return
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data: "):
                            continue
                        raw_chunk = line[6:].strip()
                        if raw_chunk == "[DONE]":
                            break
                        try:
                            chunk_data = json.loads(raw_chunk)
                            if stream_stats is not None:
                                if isinstance(chunk_data.get("timings"), dict):
                                    stream_stats["timings"] = chunk_data["timings"]
                                if isinstance(chunk_data.get("usage"), dict):
                                    stream_stats["usage"] = chunk_data["usage"]
                            delta = chunk_data.get("choices", [{}])[0].get("delta", {}).get("content", "")
                        except Exception:
                            continue
                        if not delta:
                            continue

                        sliding_buf += delta
                        # Chuẩn hóa thẻ biến thể {think> / </{think> thành chuẩn để bộ đệm xử lý đồng nhất
                        sliding_buf = re.sub(r"\{think>", "<think>", sliding_buf, flags=re.IGNORECASE)
                        sliding_buf = re.sub(r"</\{think>", "</think>", sliding_buf, flags=re.IGNORECASE)

                        if "<think>" in sliding_buf and not in_think:
                            pre_t, post_t = sliding_buf.split("<think>", 1)
                            if re.search(r"[\u4e00-\u9fff]", pre_t):
                                has_chinese = True
                                err_reason = "chinese_hallucination"
                                yield ("control_reset", "", "", True, err_reason)
                                break
                            if pre_t:
                                acc_answer += pre_t
                                yield ("answer", pre_t, "", False, None)
                            in_think = True
                            sliding_buf = post_t

                        if "</think>" in sliding_buf and in_think:
                            parts = sliding_buf.split("</think>", 1)
                            think_chunk, ans_chunk = parts[0], parts[1]
                            cjk_t = re.findall(r"[\u4e00-\u9fff]", think_chunk)
                            think_cjk_count += len(cjk_t)
                            if think_cjk_count > 10 or re.search(r"[\u4e00-\u9fff]", ans_chunk):
                                has_chinese = True
                                err_reason = "chinese_hallucination"
                                yield ("control_reset", "", "", True, err_reason)
                                break
                            if cjk_t:
                                think_chunk = re.sub(r'["“]?[\u4e00-\u9fff]+["”]?\s*', "", think_chunk)
                            in_think = False
                            if think_chunk:
                                acc_think += think_chunk
                                if emit_think:
                                    yield ("think", think_chunk, "", False, None)
                            sliding_buf = ans_chunk
                            # Nếu phần sau </think> vẫn có thể đang mở thẻ mới hoặc kết thúc bằng tiền tố thẻ, giữ lại tail
                            tail_n = self._pending_tag_tail_len(sliding_buf)
                            emit_ans = sliding_buf[:-tail_n] if tail_n > 0 else sliding_buf
                            sliding_buf = sliding_buf[-tail_n:] if tail_n > 0 else ""
                            if emit_ans:
                                acc_answer += emit_ans
                                yield ("answer", emit_ans, "", False, None)
                            continue

                        if in_think:
                            cjk_in_delta = re.findall(r"[\u4e00-\u9fff]", delta)
                            think_cjk_count += len(cjk_in_delta)
                            if think_cjk_count > 10:
                                has_chinese = True
                                err_reason = "chinese_hallucination"
                                yield ("control_reset", "", "", True, err_reason)
                                break
                            if cjk_in_delta:
                                sliding_buf = re.sub(r'["“]?[\u4e00-\u9fff]+["”]?\s*', "", sliding_buf)
                            hold_n = max(10, self._pending_tag_tail_len(sliding_buf))
                            if len(sliding_buf) > hold_n:
                                emit_part = sliding_buf[:-hold_n]
                                sliding_buf = sliding_buf[-hold_n:]
                                acc_think += emit_part
                                if emit_think:
                                    yield ("think", emit_part, "", False, None)
                        else:
                            tail_n = self._pending_tag_tail_len(sliding_buf)
                            emit_part = sliding_buf[:-tail_n] if tail_n > 0 else sliding_buf
                            sliding_buf = sliding_buf[-tail_n:] if tail_n > 0 else ""
                            if emit_part:
                                if re.search(r"[\u4e00-\u9fff]", emit_part):
                                    has_chinese = True
                                    err_reason = "chinese_hallucination"
                                    yield ("control_reset", "", "", True, err_reason)
                                    break
                                acc_answer += emit_part
                                yield ("answer", emit_part, "", False, None)

                    if sliding_buf and not has_chinese:
                        sliding_buf = _clean_think_and_artifact_leaks(sliding_buf)
                        if sliding_buf:
                            if in_think:
                                acc_think += sliding_buf
                                if emit_think:
                                    yield ("think", sliding_buf, "", False, None)
                            else:
                                if re.search(r"[\u4e00-\u9fff]", sliding_buf):
                                    has_chinese = True
                                    err_reason = "chinese_hallucination"
                                    yield ("control_reset", "", "", True, err_reason)
                                else:
                                    acc_answer += sliding_buf
                                    yield ("answer", sliding_buf, "", False, None)

                    if not has_chinese and (acc_answer or acc_think) and not acc_think.strip():
                        stat_titles = [
                            f"{h['law_code']}:{h['title']}"
                            for h in (provenance.get("retrieval", {}).get("statutory_hits") or [])[:3]
                        ]
                        synthesized_think = (
                            f"[SUY LUẬN TRỰC TIẾP MÔ HÌNH {daemon_manager.active_model_type.upper()} — KHÔNG PHÁT THẺ <THINK> RIÊNG]\n"
                            f"- Định tuyến dạng bài: {resolved_arch} ({provenance.get('routing', {}).get('barem_standard', '')}).\n"
                            f"- Tài liệu pháp điển nạp vào ngữ cảnh: {', '.join(stat_titles) if stat_titles else 'CSDL SQLite WAL'}."
                        )
                        acc_think = synthesized_think
                        if emit_think:
                            yield ("think", synthesized_think, "", False, None)
                    yield ("_done", acc_think, acc_answer, has_chinese, err_reason or ("empty_response" if not (acc_answer or acc_think) else None))
        except httpx.TimeoutException as e:
            logger.warning(f"Timeout stream inference ({self.request_timeout}s): {e}")
            yield ("_done", acc_think, acc_answer, False, "timeout")
        except Exception as e:
            logger.warning(f"Lỗi stream inference: {e}")
            yield ("_done", acc_think, acc_answer, False, f"exception:{type(e).__name__}")

    async def stream_chat(
        self,
        query: str,
        session_id: str = "default_session",
        messages: Optional[list[dict]] = None,
        model_type: Optional[str] = None,
        raw_query: Optional[str] = None,
        anaphora_meta: Optional[dict] = None,
        archetype_mode: Optional[str] = "AUTO",
    ) -> AsyncGenerator[str, None]:
        """Luồng phản hồi Server-Sent Events (SSE) chuẩn 4 tầng + ChatML alignment + Sequential Multi-Question."""
        t_start = time.perf_counter()
        if not (query or "").strip() and messages:
            query = next(
                (str(m["content"]) for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user" and m.get("content")),
                "",
            )
        arch, theory_subtype, validation_warning = self._resolve_effective_archetype(query, archetype_mode)

        what_if_diff: Optional[dict] = None
        cached_ast_eval = None
        prev_state = session_buffer.get_turn_state(session_id) if session_id else None
        is_ctx_followup = bool(anaphora_meta and anaphora_meta.get("is_contextualized"))
        if (
            is_ctx_followup
            and isinstance(prev_state, dict)
            and prev_state.get("archetype") == "INHERIT_MATH"
            and isinstance(prev_state.get("inheritance_slots"), dict)
            and (arch == "INHERIT_MATH" or (anaphora_meta or {}).get("reason") in ("entity_hypothetical_followup", "hypothetical_followup"))
        ):
            try:
                base_slots = InheritanceSlots(**prev_state["inheritance_slots"])
                delta_src = (raw_query or query or "").strip()
                cached_ast_eval, what_if_diff = two_pass_engine.solve_what_if(base_slots, delta_src)
                arch = "INHERIT_MATH"
                validation_warning = None
            except Exception as exc:
                logger.debug("What-If delta patch fallback: %s", exc)

        if cached_ast_eval is None and arch == "INHERIT_MATH" and not validation_warning:
            cached_ast_eval = two_pass_engine.solve(query)
        cached_age_res = criminal_age_solver.solve(query) if (arch == "CRIMINAL_AGE" and not validation_warning) else None

        rag_context, provenance = self.collect_grounding_bundle(
            query=query,
            arch=arch,
            raw_query=raw_query,
            anaphora_meta=anaphora_meta,
            cached_ast_eval=cached_ast_eval,
            cached_age_res=cached_age_res,
        )
        if what_if_diff and isinstance(provenance.get("symbolic_proof"), dict):
            provenance["symbolic_proof"]["what_if_diff"] = what_if_diff
        if theory_subtype and isinstance(provenance.get("routing"), dict):
            provenance["routing"]["theory_subtype"] = theory_subtype
        if isinstance(provenance.get("routing"), dict):
            provenance["routing"]["archetype_mode"] = (archetype_mode or "AUTO").upper()

        resolved_arch = provenance.get("routing", {}).get("archetype") or arch
        sub_q_items = provenance.get("preprocessing", {}).get("sub_questions") or []
        yield f"data: {json.dumps({'type': 'provenance', 'data': provenance}, ensure_ascii=False)}\n\n"

        if validation_warning:
            yield f"data: {json.dumps({'type': 'answer', 'content': validation_warning}, ensure_ascii=False)}\n\n"
            guardrail_res = citation_guardrail.verify(validation_warning)
            total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
            telem_warn = {
                "model_source": "Tier-2 Input Validation Guard",
                "is_server_online": True,
                "raw_llm_used": False,
                "fallback_reason": "tier2_missing_required_inputs",
                "guardrail_overwritten": False,
                "raw_answer": "",
                "postprocessed_answer": validation_warning,
                "requested_model_type": (model_type or daemon_manager.active_model_type or "3b"),
                "active_model_type": daemon_manager.active_model_type,
                "model_mismatch": False,
                "archetype": resolved_arch,
                "guardrail": guardrail_res.model_dump(),
                "guardrail_meta": {"tier2_validation_guard": True},
                "ast_telemetry": {"validation_warning": True},
                "total_latency_ms": total_latency_ms,
                "provenance": provenance,
                "claim_to_evidence_map": [],
                "barem_checklist": self.evaluate_barem_checklist(resolved_arch, validation_warning, sub_q_items, query=query),
                "pipeline_stages": self.build_pipeline_stages(
                    provenance=provenance,
                    arch=resolved_arch,
                    raw_llm_used=False,
                    model_source="Tier-2 Input Validation Guard",
                    guardrail_res=guardrail_res,
                    total_latency_ms=total_latency_ms,
                ),
            }
            yield f"data: {json.dumps({'type': 'telemetry', 'data': telem_warn}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

        history_msgs = self._build_pruned_history(
            query=query,
            session_id=session_id,
            messages=messages,
            anaphora_meta=anaphora_meta,
            max_token_budget=700,
        )
        full_messages, _, tf_grounding = self._build_chatml_bundle(
            query=query,
            resolved_arch=resolved_arch,
            rag_context=rag_context,
            provenance=provenance,
            cached_ast_eval=cached_ast_eval,
            cached_age_res=cached_age_res,
            history_msgs=history_msgs,
            theory_subtype=theory_subtype,
        )

        is_online = await self.is_server_healthy()
        is_online, req_model_type, model_mismatch = await self._ensure_requested_model(model_type, is_online)

        raw_llm_used = False
        fallback_reason: Optional[str] = None if is_online else "server_offline"
        guardrail_overwritten = False
        raw_answer = ""

        # Sequential Per-Question Pipeline cho đề đa câu hỏi khi llama-server online
        if is_online and resolved_arch == "MULTI_QUESTION" and len(sub_q_items) >= 2:
            seq_blocks: list[str] = []
            seq_streamed_blocks: list[str] = []
            combined_think: list[str] = []
            sub_metas: list[dict] = []
            any_sub_llm = False
            any_sub_fallback = False
            sub_reasons: list[str] = []

            for sq in sub_q_items[:8]:
                sq_idx = sq["index"]
                sq_q = sq["question"]
                sq_arch = sq["archetype"]
                sq_ast = two_pass_engine.solve(sq_q) if sq_arch == "INHERIT_MATH" else None
                sq_age = criminal_age_solver.solve(sq_q) if sq_arch == "CRIMINAL_AGE" else None
                sq_rag, sq_prov = self.collect_grounding_bundle(
                    query=sq_q,
                    arch=sq_arch,
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                )
                sq_msgs, _, sq_tf_g = self._build_chatml_bundle(
                    query=sq_q,
                    resolved_arch=sq_arch,
                    rag_context=sq_rag,
                    provenance=sq_prov,
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                    history_msgs=[],
                )
                hdr = f"### [CÂU HỎI {sq_idx}]: {sq_q}\n\n"
                if seq_blocks:
                    hdr = "\n\n---\n\n" + hdr
                yield f"data: {json.dumps({'type': 'answer', 'content': hdr}, ensure_ascii=False)}\n\n"

                sq_think = ""
                sq_ans = ""
                sq_chinese = False
                sq_err = None
                async for ev_kind, p1, p2, ch_flag, e_reason in self._stream_single_question_chunks(
                    full_messages=sq_msgs, provenance=sq_prov, resolved_arch=sq_arch, emit_think=True
                ):
                    if ev_kind == "think":
                        yield f"data: {json.dumps({'type': 'think', 'content': p1}, ensure_ascii=False)}\n\n"
                    elif ev_kind == "answer":
                        yield f"data: {json.dumps({'type': 'answer', 'content': p1}, ensure_ascii=False)}\n\n"
                    elif ev_kind == "control_reset":
                        sq_chinese = True
                        sq_err = e_reason
                        yield f"data: {json.dumps({'type': 'control', 'action': 'reset', 'reason': 'foreign_language_detected'}, ensure_ascii=False)}\n\n"
                    elif ev_kind == "_done":
                        sq_think, sq_ans, sq_chinese, sq_err = p1, p2, ch_flag, e_reason

                sq_raw_used = bool(not sq_chinese and sq_err is None and (sq_ans or "").strip())
                sq_init_ans = sq_ans
                sq_init_ast = {}
                if not sq_raw_used:
                    sq_think, sq_init_ans, sq_init_ast = self.generate_statutory_rag_fallback(sq_q, sq_arch, _is_subquery=True)
                    any_sub_fallback = True
                else:
                    any_sub_llm = True

                (
                    sq_corrected,
                    _,
                    _,
                    sq_ast_m,
                    sq_fb,
                    _,
                    _,
                ) = await self._verify_with_controlled_repair(
                    is_online=is_online,
                    raw_llm_used=sq_raw_used,
                    raw_answer=sq_ans if sq_raw_used else "",
                    answer_text=sq_init_ans,
                    query=sq_q,
                    raw_query=sq_q,
                    resolved_arch=sq_arch,
                    sub_q_items=[],
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                    initial_ast_meta=sq_init_ast,
                    initial_fallback_reason=sq_err if not sq_raw_used else None,
                    tf_grounding=sq_tf_g,
                    timeout=self.request_timeout,
                    rag_context=sq_rag,
                )
                if sq_fb:
                    sub_reasons.append(sq_fb)
                sub_metas.append({"index": sq_idx, "archetype": sq_arch, **sq_ast_m})
                combined_think.append(f"[Câu {sq_idx}] {sq_think.strip()}")
                seq_streamed_blocks.append(f"### [CÂU HỎI {sq_idx}]: {sq_q}\n\n{sq_ans.strip()}" if sq_raw_used else f"### [CÂU HỎI {sq_idx}]: {sq_q}")
                seq_blocks.append(f"### [CÂU HỎI {sq_idx}]: {sq_q}\n\n{sq_corrected.strip()}")
                if not sq_raw_used:
                    if (sq_ans or "").strip() or sq_chinese:
                        partial_corr = "\n\n---\n\n".join(seq_blocks)
                        yield f"data: {json.dumps({'type': 'correction', 'answer': partial_corr}, ensure_ascii=False)}\n\n"
                    else:
                        yield f"data: {json.dumps({'type': 'answer', 'content': sq_corrected.strip()}, ensure_ascii=False)}\n\n"

            raw_llm_used = any_sub_llm
            streamed_joined = "\n\n---\n\n".join(seq_streamed_blocks)
            corrected_ans = "\n\n---\n\n".join(seq_blocks)
            raw_answer = streamed_joined if raw_llm_used else ""
            full_fallback_override = not raw_llm_used
            guardrail_res = citation_guardrail.verify(corrected_ans)
            g_meta = {"sequential_multi_question": True, "sub_reasons": sub_reasons}
            ast_meta = {"multi_query": True, "sequential": True, "sub_questions_count": len(sub_q_items), "sub_metas": sub_metas}
            fallback_reason = (sub_reasons[0] if sub_reasons else ("partial_subquestion_fallback" if any_sub_fallback else None))
            guardrail_overwritten = corrected_ans.strip() != streamed_joined.strip()
            accumulated_think = "\n\n".join(combined_think)

            session_buffer.add_turn(session_id, query, corrected_ans)
            self._persist_turn_state(
                session_id=session_id,
                user_query=raw_query or query,
                archetype=resolved_arch,
                corrected_ans=corrected_ans,
                ast_eval=cached_ast_eval,
            )
            if guardrail_overwritten:
                yield f"data: {json.dumps({'type': 'correction', 'answer': corrected_ans}, ensure_ascii=False)}\n\n"

            active_tag = daemon_manager.active_model_type.upper()
            active_port = daemon_manager.active_port or 8088
            model_source = (
                f"GGUF llama-server (Port {active_port}, Model: {active_tag})"
                if raw_llm_used and not full_fallback_override
                else "Statutory RAG Fallback Engine (Authentic Law Corpus)"
            )
            total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
            telemetry = {
                "model_source": model_source,
                "is_server_online": True,
                "raw_llm_used": raw_llm_used,
                "fallback_reason": fallback_reason,
                "guardrail_overwritten": guardrail_overwritten,
                "raw_answer": raw_answer,
                "postprocessed_answer": corrected_ans,
                "requested_model_type": req_model_type,
                "active_model_type": daemon_manager.active_model_type,
                "model_mismatch": model_mismatch,
                "archetype": resolved_arch,
                "guardrail": guardrail_res.model_dump(),
                "guardrail_meta": g_meta,
                "ast_telemetry": ast_meta,
                "total_latency_ms": total_latency_ms,
                "provenance": provenance,
                "claim_to_evidence_map": self.build_claim_to_evidence_map(
                    provenance=provenance,
                    answer_text=corrected_ans,
                    guardrail_res=guardrail_res,
                ),
                "barem_checklist": self.evaluate_barem_checklist(resolved_arch, corrected_ans, sub_q_items, query=query),
                "pipeline_stages": self.build_pipeline_stages(
                    provenance=provenance,
                    arch=resolved_arch,
                    raw_llm_used=raw_llm_used,
                    model_source=model_source,
                    guardrail_res=guardrail_res,
                    total_latency_ms=total_latency_ms,
                ),
            }
            emit_telemetry_event(
                source="model_registry.stream_chat",
                actor="pbl6_inference" if raw_llm_used else "pbl6_fallback",
                event_type="stream_complete",
                status="OK" if raw_llm_used else "FALLBACK",
                payload={
                    "session_id": session_id,
                    "query_preview": query[:180],
                    "archetype": resolved_arch,
                    "latency_ms": total_latency_ms,
                    "est_prompt_tokens": max(1, sum(len(m.get("content", "")) for m in full_messages) // 3),
                    "est_output_tokens": max(1, (len(accumulated_think) + len(corrected_ans)) // 3),
                    "think_preview": accumulated_think[:400],
                    "raw_llm_used": raw_llm_used,
                    "fallback_reason": fallback_reason,
                    "guardrail_overwritten": guardrail_overwritten,
                    "guardrail_status": guardrail_res.status,
                    "citation_precision": guardrail_res.precision,
                    "model_source": model_source,
                    "requested_model_type": req_model_type,
                    "active_model_type": daemon_manager.active_model_type,
                    "model_mismatch": model_mismatch,
                },
            )
            yield f"data: {json.dumps({'type': 'telemetry', 'data': telemetry}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

        if is_online:
            accumulated_think = ""
            accumulated_answer = ""
            has_chinese = False
            stream_stats: dict = {}
            async for ev_kind, p1, p2, ch_flag, e_reason in self._stream_single_question_chunks(
                full_messages=full_messages, provenance=provenance, resolved_arch=resolved_arch, emit_think=True, stream_stats=stream_stats
            ):
                if ev_kind == "think":
                    yield f"data: {json.dumps({'type': 'think', 'content': p1}, ensure_ascii=False)}\n\n"
                elif ev_kind == "answer":
                    yield f"data: {json.dumps({'type': 'answer', 'content': p1}, ensure_ascii=False)}\n\n"
                elif ev_kind == "control_reset":
                    has_chinese = True
                    fallback_reason = e_reason
                    yield f"data: {json.dumps({'type': 'control', 'action': 'reset', 'reason': 'foreign_language_detected'}, ensure_ascii=False)}\n\n"
                elif ev_kind == "_done":
                    accumulated_think, accumulated_answer, has_chinese = p1, p2, ch_flag
                    if e_reason:
                        fallback_reason = e_reason

            if not has_chinese and (accumulated_answer or accumulated_think):
                raw_llm_used = True
                raw_answer = accumulated_answer
                (
                    corrected_ans,
                    guardrail_res,
                    g_meta,
                    ast_meta,
                    fallback_reason,
                    guardrail_overwritten,
                    full_fallback_override,
                ) = await self._verify_with_controlled_repair(
                    is_online=True,
                    raw_llm_used=True,
                    raw_answer=raw_answer,
                    answer_text=accumulated_answer,
                    query=query,
                    raw_query=raw_query,
                    resolved_arch=resolved_arch,
                    sub_q_items=sub_q_items,
                    cached_ast_eval=cached_ast_eval,
                    cached_age_res=cached_age_res,
                    initial_fallback_reason=fallback_reason,
                    tf_grounding=tf_grounding,
                    timeout=self.request_timeout,
                    rag_context=rag_context,
                )

                session_buffer.add_turn(session_id, query, corrected_ans)
                self._persist_turn_state(
                    session_id=session_id,
                    user_query=raw_query or query,
                    archetype=resolved_arch,
                    corrected_ans=corrected_ans,
                    ast_eval=cached_ast_eval,
                )
                if corrected_ans.strip() != accumulated_answer.strip():
                    yield f"data: {json.dumps({'type': 'correction', 'answer': corrected_ans}, ensure_ascii=False)}\n\n"

                s_timings = stream_stats.get("timings") if isinstance(stream_stats.get("timings"), dict) else {}
                s_usage = stream_stats.get("usage") if isinstance(stream_stats.get("usage"), dict) else {}
                real_p_tok = s_usage.get("prompt_tokens") if isinstance(s_usage.get("prompt_tokens"), int) else None
                real_c_tok = s_usage.get("completion_tokens") if isinstance(s_usage.get("completion_tokens"), int) else None
                tokens_exact = real_p_tok is not None and real_c_tok is not None

                active_tag = daemon_manager.active_model_type.upper()
                active_port = daemon_manager.active_port or 8088
                model_source = (
                    "Statutory RAG Fallback Engine (Guardrail Override)"
                    if full_fallback_override
                    else f"GGUF llama-server (Port {active_port}, Model: {active_tag})"
                )
                total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
                telemetry = {
                    "model_source": model_source,
                    "is_server_online": True,
                    "raw_llm_used": raw_llm_used,
                    "fallback_reason": fallback_reason,
                    "guardrail_overwritten": guardrail_overwritten,
                    "raw_answer": raw_answer,
                    "postprocessed_answer": corrected_ans,
                    "requested_model_type": req_model_type,
                    "active_model_type": daemon_manager.active_model_type,
                    "model_mismatch": model_mismatch,
                    "archetype": resolved_arch,
                    "guardrail": guardrail_res.model_dump(),
                    "guardrail_meta": g_meta,
                    "ast_telemetry": ast_meta,
                    "llm_usage": s_usage or None,
                    "llm_timings": s_timings or None,
                    "eval_tps": s_timings.get("predicted_per_second"),
                    "prompt_tps": s_timings.get("prompt_per_second"),
                    "tokens_exact": tokens_exact,
                    "total_latency_ms": total_latency_ms,
                    "provenance": provenance,
                    "claim_to_evidence_map": self.build_claim_to_evidence_map(
                        provenance=provenance,
                        answer_text=corrected_ans,
                        guardrail_res=guardrail_res,
                    ),
                    "barem_checklist": self.evaluate_barem_checklist(resolved_arch, corrected_ans, sub_q_items, query=query),
                    "pipeline_stages": self.build_pipeline_stages(
                        provenance=provenance,
                        arch=resolved_arch,
                        raw_llm_used=raw_llm_used,
                        model_source=model_source,
                        guardrail_res=guardrail_res,
                        total_latency_ms=total_latency_ms,
                    ),
                }
                emit_telemetry_event(
                    source="model_registry.stream_chat",
                    actor="pbl6_inference",
                    event_type="stream_complete",
                    status="OK",
                    payload={
                        "session_id": session_id,
                        "query_preview": query[:180],
                        "archetype": resolved_arch,
                        "latency_ms": total_latency_ms,
                        "est_prompt_tokens": real_p_tok if real_p_tok is not None else max(1, int(sum(len(m.get("content", "")) for m in full_messages) / 2.2)),
                        "est_output_tokens": real_c_tok if real_c_tok is not None else max(1, int((len(accumulated_think) + len(corrected_ans)) / 2.2)),
                        "tokens_exact": tokens_exact,
                        "eval_tps": s_timings.get("predicted_per_second"),
                        "prompt_tps": s_timings.get("prompt_per_second"),
                        "think_preview": accumulated_think[:400],
                        "raw_llm_used": raw_llm_used,
                        "fallback_reason": fallback_reason,
                        "guardrail_overwritten": guardrail_overwritten,
                        "guardrail_status": guardrail_res.status,
                        "citation_precision": guardrail_res.precision,
                        "model_source": model_source,
                        "requested_model_type": req_model_type,
                        "active_model_type": daemon_manager.active_model_type,
                        "model_mismatch": model_mismatch,
                    },
                )
                yield f"data: {json.dumps({'type': 'telemetry', 'data': telemetry}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return

        # Fallback Statutory RAG mode
        think_text, answer_text, ast_meta = self.generate_statutory_rag_fallback(query, resolved_arch, raw_query=raw_query)
        corrected_ans, guardrail_result, g_meta = citation_guardrail.auto_correct_and_assemble(answer_text, query, resolved_arch)
        guardrail_overwritten = corrected_ans.strip() != answer_text.strip()
        session_buffer.add_turn(session_id, query, corrected_ans)
        self._persist_turn_state(
            session_id=session_id,
            user_query=raw_query or query,
            archetype=resolved_arch,
            corrected_ans=corrected_ans,
            ast_eval=cached_ast_eval,
        )

        words_think = think_text.split(" ")
        for i in range(0, len(words_think), 3):
            chunk = " ".join(words_think[i:i+3]) + " "
            yield f"data: {json.dumps({'type': 'think', 'content': chunk}, ensure_ascii=False)}\n\n"

        words_ans = corrected_ans.split(" ")
        for i in range(0, len(words_ans), 4):
            chunk = " ".join(words_ans[i:i+4]) + " "
            yield f"data: {json.dumps({'type': 'answer', 'content': chunk}, ensure_ascii=False)}\n\n"

        fallback_source = "Statutory RAG Fallback Engine (Authentic Law Corpus)"
        self._persist_turn_state(
            session_id=session_id,
            user_query=raw_query or query,
            archetype=resolved_arch,
            corrected_ans=corrected_ans,
            ast_eval=cached_ast_eval,
        )
        total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
        telemetry = {
            "model_source": fallback_source,
            "is_server_online": is_online,
            "raw_llm_used": False,
            "fallback_reason": fallback_reason or "server_offline",
            "guardrail_overwritten": guardrail_overwritten,
            "raw_answer": raw_answer,
            "postprocessed_answer": corrected_ans,
            "requested_model_type": req_model_type,
            "active_model_type": daemon_manager.active_model_type,
            "model_mismatch": model_mismatch,
            "archetype": resolved_arch,
            "guardrail": guardrail_result.model_dump(),
            "guardrail_meta": g_meta,
            "ast_telemetry": ast_meta,
            "total_latency_ms": total_latency_ms,
            "provenance": provenance,
            "claim_to_evidence_map": self.build_claim_to_evidence_map(
                provenance=provenance,
                answer_text=corrected_ans,
                guardrail_res=guardrail_result,
            ),
            "barem_checklist": self.evaluate_barem_checklist(resolved_arch, corrected_ans, sub_q_items, query=query),
            "pipeline_stages": self.build_pipeline_stages(
                provenance=provenance,
                arch=resolved_arch,
                raw_llm_used=False,
                model_source=fallback_source,
                guardrail_res=guardrail_result,
                total_latency_ms=total_latency_ms,
            ),
        }
        emit_telemetry_event(
            source="model_registry.stream_chat",
            actor="pbl6_fallback",
            event_type="stream_complete",
            status="FALLBACK",
            payload={
                "session_id": session_id,
                "query_preview": query[:180],
                "archetype": arch,
                "latency_ms": total_latency_ms,
                "est_prompt_tokens": max(1, sum(len(m.get("content", "")) for m in full_messages) // 3),
                "est_output_tokens": max(1, (len(think_text) + len(corrected_ans)) // 3),
                "think_preview": think_text[:400],
                "raw_llm_used": False,
                "fallback_reason": telemetry["fallback_reason"],
                "guardrail_overwritten": guardrail_overwritten,
                "guardrail_status": guardrail_result.status,
                "citation_precision": guardrail_result.precision,
                "model_source": telemetry["model_source"],
                "requested_model_type": req_model_type,
                "active_model_type": daemon_manager.active_model_type,
                "model_mismatch": model_mismatch,
            },
        )
        yield f"data: {json.dumps({'type': 'telemetry', 'data': telemetry}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    async def generate_response(
        self,
        query: str,
        session_id: str = "default_session",
        messages: Optional[list[dict]] = None,
        model_type: Optional[str] = None,
        timeout: Optional[float] = None,
        raw_query: Optional[str] = None,
        anaphora_meta: Optional[dict] = None,
        archetype_mode: Optional[str] = "AUTO",
    ) -> dict:
        """Sinh câu trả lời đầy đủ (Non-streaming JSON) kèm ChatML alignment, Sequential Multi-Question & Guardrail 4 tầng."""
        t_start = time.perf_counter()
        if not (query or "").strip() and messages:
            query = next(
                (str(m["content"]) for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user" and m.get("content")),
                "",
            )
        arch, theory_subtype, validation_warning = self._resolve_effective_archetype(query, archetype_mode)
        is_online = await self.is_server_healthy()
        is_online, req_model_type, model_mismatch = await self._ensure_requested_model(model_type, is_online)

        think_text = ""
        answer_text = ""
        ast_meta = {}
        raw_llm_used = False
        fallback_reason: Optional[str] = None if is_online else "server_offline"
        guardrail_overwritten = False
        raw_answer = ""
        full_fallback_override = False
        effective_timeout = timeout if timeout is not None else self.request_timeout
        llm_usage: dict = {}
        llm_timings: dict = {}
        prompt_char_len = len(query)

        what_if_diff: Optional[dict] = None
        cached_ast_eval = None
        prev_state = session_buffer.get_turn_state(session_id) if session_id else None
        is_ctx_followup = bool(anaphora_meta and anaphora_meta.get("is_contextualized"))
        if (
            is_ctx_followup
            and isinstance(prev_state, dict)
            and prev_state.get("archetype") == "INHERIT_MATH"
            and isinstance(prev_state.get("inheritance_slots"), dict)
            and (arch == "INHERIT_MATH" or (anaphora_meta or {}).get("reason") in ("entity_hypothetical_followup", "hypothetical_followup"))
        ):
            try:
                base_slots = InheritanceSlots(**prev_state["inheritance_slots"])
                delta_src = (raw_query or query or "").strip()
                cached_ast_eval, what_if_diff = two_pass_engine.solve_what_if(base_slots, delta_src)
                arch = "INHERIT_MATH"
                validation_warning = None
            except Exception as exc:
                logger.debug("What-If delta patch fallback (sync): %s", exc)

        if cached_ast_eval is None and arch == "INHERIT_MATH" and not validation_warning:
            cached_ast_eval = two_pass_engine.solve(query)
        cached_age_res = criminal_age_solver.solve(query) if (arch == "CRIMINAL_AGE" and not validation_warning) else None

        rag_context, provenance = self.collect_grounding_bundle(
            query=query,
            arch=arch,
            raw_query=raw_query,
            anaphora_meta=anaphora_meta,
            cached_ast_eval=cached_ast_eval,
            cached_age_res=cached_age_res,
        )
        if what_if_diff and isinstance(provenance.get("symbolic_proof"), dict):
            provenance["symbolic_proof"]["what_if_diff"] = what_if_diff
        if theory_subtype and isinstance(provenance.get("routing"), dict):
            provenance["routing"]["theory_subtype"] = theory_subtype
        if isinstance(provenance.get("routing"), dict):
            provenance["routing"]["archetype_mode"] = (archetype_mode or "AUTO").upper()

        resolved_arch = provenance.get("routing", {}).get("archetype") or arch
        sub_q_items = provenance.get("preprocessing", {}).get("sub_questions") or []

        if validation_warning:
            guardrail_res = citation_guardrail.verify(validation_warning)
            total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
            return {
                "query": query,
                "think": "",
                "answer": validation_warning,
                "full_output": validation_warning,
                "telemetry": {
                    "model_source": "Tier-2 Input Validation Guard",
                    "is_server_online": is_online,
                    "raw_llm_used": False,
                    "fallback_reason": "tier2_missing_required_inputs",
                    "guardrail_overwritten": False,
                    "raw_answer": "",
                    "postprocessed_answer": validation_warning,
                    "requested_model_type": req_model_type,
                    "active_model_type": daemon_manager.active_model_type,
                    "model_mismatch": model_mismatch,
                    "archetype": resolved_arch,
                    "guardrail": guardrail_res.model_dump(),
                    "guardrail_meta": {"tier2_validation_guard": True},
                    "ast_telemetry": {"validation_warning": True},
                    "total_latency_ms": total_latency_ms,
                    "provenance": provenance,
                    "claim_to_evidence_map": [],
                    "barem_checklist": self.evaluate_barem_checklist(resolved_arch, validation_warning, sub_q_items, query=query),
                    "pipeline_stages": self.build_pipeline_stages(
                        provenance=provenance,
                        arch=resolved_arch,
                        raw_llm_used=False,
                        model_source="Tier-2 Input Validation Guard",
                        guardrail_res=guardrail_res,
                        total_latency_ms=total_latency_ms,
                    ),
                },
            }
        history_msgs = self._build_pruned_history(
            query=query,
            session_id=session_id,
            messages=messages,
            anaphora_meta=anaphora_meta,
            max_token_budget=700,
        )

        # Sequential Per-Question Pipeline cho đề đa câu hỏi khi llama-server online
        if is_online and resolved_arch == "MULTI_QUESTION" and len(sub_q_items) >= 2:
            seq_blocks: list[str] = []
            seq_raw_blocks: list[str] = []
            combined_think: list[str] = []
            sub_metas: list[dict] = []
            any_sub_llm = False
            any_sub_fallback = False
            sub_reasons: list[str] = []
            total_prompt_tok = 0
            total_comp_tok = 0

            for sq in sub_q_items[:8]:
                sq_idx = sq["index"]
                sq_q = sq["question"]
                sq_arch = sq["archetype"]
                sq_ast = two_pass_engine.solve(sq_q) if sq_arch == "INHERIT_MATH" else None
                sq_age = criminal_age_solver.solve(sq_q) if sq_arch == "CRIMINAL_AGE" else None
                sq_rag, sq_prov = self.collect_grounding_bundle(
                    query=sq_q,
                    arch=sq_arch,
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                )
                sq_msgs, _, sq_tf_g = self._build_chatml_bundle(
                    query=sq_q,
                    resolved_arch=sq_arch,
                    rag_context=sq_rag,
                    provenance=sq_prov,
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                    history_msgs=[],
                )
                prompt_char_len += sum(len(m.get("content", "")) for m in sq_msgs)
                sq_content, sq_usage, sq_timings, sq_err = await self._call_llm_non_stream(sq_msgs, timeout=effective_timeout)
                if isinstance(sq_usage.get("prompt_tokens"), int):
                    total_prompt_tok += sq_usage["prompt_tokens"]
                if isinstance(sq_usage.get("completion_tokens"), int):
                    total_comp_tok += sq_usage["completion_tokens"]
                if sq_timings and not llm_timings:
                    llm_timings = sq_timings

                sq_raw_used = bool(sq_err is None and sq_content and sq_content.strip())
                if sq_raw_used:
                    sq_think, sq_ans = self._parse_think_and_answer(sq_content, sq_prov, sq_arch)
                    sq_init_ast = {}
                    any_sub_llm = True
                else:
                    sq_think, sq_ans, sq_init_ast = self.generate_statutory_rag_fallback(sq_q, sq_arch, _is_subquery=True)
                    any_sub_fallback = True

                (
                    sq_corrected,
                    _,
                    _,
                    sq_ast_m,
                    sq_fb,
                    _,
                    _,
                ) = await self._verify_with_controlled_repair(
                    is_online=is_online,
                    raw_llm_used=sq_raw_used,
                    raw_answer=sq_ans if sq_raw_used else "",
                    answer_text=sq_ans,
                    query=sq_q,
                    raw_query=sq_q,
                    resolved_arch=sq_arch,
                    sub_q_items=[],
                    cached_ast_eval=sq_ast,
                    cached_age_res=sq_age,
                    initial_ast_meta=sq_init_ast,
                    initial_fallback_reason=sq_err if not sq_raw_used else None,
                    tf_grounding=sq_tf_g,
                    timeout=effective_timeout,
                    rag_context=sq_rag,
                )
                if sq_fb:
                    sub_reasons.append(sq_fb)
                sub_metas.append({"index": sq_idx, "archetype": sq_arch, **sq_ast_m})
                combined_think.append(f"[Câu {sq_idx}] {sq_think}")
                seq_raw_blocks.append(f"### [CÂU HỎI {sq_idx}]: {sq_q}\n\n{sq_ans.strip()}" if sq_raw_used else f"### [CÂU HỎI {sq_idx}]: {sq_q}")
                seq_blocks.append(f"### [CÂU HỎI {sq_idx}]: {sq_q}\n\n{sq_corrected.strip()}")

            if total_prompt_tok or total_comp_tok:
                llm_usage = {"prompt_tokens": total_prompt_tok, "completion_tokens": total_comp_tok}
            raw_llm_used = any_sub_llm
            raw_answer = "\n\n---\n\n".join(seq_raw_blocks) if raw_llm_used else ""
            corrected_ans = "\n\n---\n\n".join(seq_blocks)
            think_text = "\n\n".join(combined_think)
            full_fallback_override = not raw_llm_used
            guardrail_res = citation_guardrail.verify(corrected_ans)
            g_meta = {"sequential_multi_question": True, "sub_reasons": sub_reasons}
            ast_meta = {"multi_query": True, "sequential": True, "sub_questions_count": len(sub_q_items), "sub_metas": sub_metas}
            fallback_reason = sub_reasons[0] if sub_reasons else ("partial_subquestion_fallback" if any_sub_fallback else None)
            guardrail_overwritten = corrected_ans.strip() != raw_answer.strip() if raw_llm_used else False
        else:
            full_messages, _, tf_grounding = self._build_chatml_bundle(
                query=query,
                resolved_arch=resolved_arch,
                rag_context=rag_context,
                provenance=provenance,
                cached_ast_eval=cached_ast_eval,
                cached_age_res=cached_age_res,
                history_msgs=history_msgs,
                theory_subtype=theory_subtype,
            )
            prompt_char_len = sum(len(m.get("content", "")) for m in full_messages)
            if is_online:
                content, llm_usage, llm_timings, call_err = await self._call_llm_non_stream(
                    full_messages, timeout=effective_timeout
                )
                if call_err is None and content and content.strip():
                    think_text, answer_text = self._parse_think_and_answer(content, provenance, resolved_arch)
                    if answer_text:
                        raw_llm_used = True
                        raw_answer = answer_text
                    else:
                        fallback_reason = "empty_response"
                else:
                    fallback_reason = call_err or "empty_response"

            if not answer_text:
                raw_llm_used = False
                full_fallback_override = True
                if fallback_reason is None:
                    fallback_reason = "empty_response"
                think_text, answer_text, ast_meta = self.generate_statutory_rag_fallback(query, resolved_arch, raw_query=raw_query)

            (
                corrected_ans,
                guardrail_res,
                g_meta,
                ast_meta,
                fallback_reason,
                guardrail_overwritten,
                full_fallback_override,
            ) = await self._verify_with_controlled_repair(
                is_online=is_online,
                raw_llm_used=raw_llm_used,
                raw_answer=raw_answer,
                answer_text=answer_text,
                query=query,
                raw_query=raw_query,
                resolved_arch=resolved_arch,
                sub_q_items=sub_q_items,
                cached_ast_eval=cached_ast_eval,
                cached_age_res=cached_age_res,
                initial_ast_meta=ast_meta,
                initial_fallback_reason=fallback_reason,
                tf_grounding=tf_grounding,
                timeout=effective_timeout,
                rag_context=rag_context,
            )

        session_buffer.add_turn(session_id, query, corrected_ans)
        self._persist_turn_state(
            session_id=session_id,
            user_query=raw_query or query,
            archetype=resolved_arch,
            corrected_ans=corrected_ans,
            ast_eval=cached_ast_eval,
        )

        active_tag = daemon_manager.active_model_type.upper()
        active_port = daemon_manager.active_port or 8088
        if raw_llm_used and not full_fallback_override:
            model_source = f"GGUF llama-server (Port {active_port}, Model: {active_tag})"
        elif raw_llm_used and full_fallback_override:
            model_source = "Statutory RAG Fallback Engine (Guardrail Override)"
        else:
            model_source = "Statutory RAG Fallback Engine"

        real_prompt_tokens = llm_usage.get("prompt_tokens") if isinstance(llm_usage.get("prompt_tokens"), int) else None
        real_completion_tokens = llm_usage.get("completion_tokens") if isinstance(llm_usage.get("completion_tokens"), int) else None
        total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)

        telemetry = {
            "model_source": model_source,
            "is_server_online": is_online,
            "raw_llm_used": raw_llm_used,
            "fallback_reason": fallback_reason,
            "guardrail_overwritten": guardrail_overwritten,
            "raw_answer": raw_answer,
            "postprocessed_answer": corrected_ans,
            "requested_model_type": req_model_type,
            "active_model_type": daemon_manager.active_model_type,
            "model_mismatch": model_mismatch,
            "archetype": resolved_arch,
            "guardrail": guardrail_res.model_dump(),
            "guardrail_meta": g_meta,
            "ast_telemetry": ast_meta,
            "llm_usage": llm_usage or None,
            "llm_timings": llm_timings or None,
            "total_latency_ms": total_latency_ms,
            "provenance": provenance,
            "claim_to_evidence_map": self.build_claim_to_evidence_map(
                provenance=provenance,
                answer_text=corrected_ans,
                guardrail_res=guardrail_res,
            ),
            "barem_checklist": self.evaluate_barem_checklist(resolved_arch, corrected_ans, sub_q_items, query=query),
            "pipeline_stages": self.build_pipeline_stages(
                provenance=provenance,
                arch=resolved_arch,
                raw_llm_used=raw_llm_used,
                model_source=model_source,
                guardrail_res=guardrail_res,
                total_latency_ms=total_latency_ms,
            ),
        }

        if not is_model_trace_suppressed():
            emit_telemetry_event(
                source="model_registry.generate_response",
                actor="pbl6_inference" if raw_llm_used else "pbl6_fallback",
                event_type="inference_complete",
                status="OK" if raw_llm_used else "FALLBACK",
                payload={
                    "session_id": session_id,
                    "query_preview": query[:180],
                    "archetype": resolved_arch,
                    "latency_ms": total_latency_ms,
                    "est_prompt_tokens": real_prompt_tokens if real_prompt_tokens is not None else max(1, prompt_char_len // 3),
                    "est_output_tokens": real_completion_tokens if real_completion_tokens is not None else max(1, (len(think_text) + len(corrected_ans)) // 3),
                    "tokens_exact": real_prompt_tokens is not None and real_completion_tokens is not None,
                    "eval_tps": llm_timings.get("predicted_per_second"),
                    "prompt_tps": llm_timings.get("prompt_per_second"),
                    "think_preview": think_text[:400],
                    "raw_llm_used": raw_llm_used,
                    "fallback_reason": fallback_reason,
                    "guardrail_overwritten": guardrail_overwritten,
                    "guardrail_status": guardrail_res.status,
                    "citation_precision": guardrail_res.precision,
                    "model_source": model_source,
                    "requested_model_type": req_model_type,
                    "active_model_type": daemon_manager.active_model_type,
                    "model_mismatch": model_mismatch,
                },
            )

        return {
            "query": query,
            "think": think_text,
            "answer": corrected_ans,
            "full_output": f"<think>\n{think_text}\n</think>\n\n{corrected_ans}",
            "telemetry": telemetry
        }

    # Tương thích ngược API
    stream_response = stream_chat
    generate_expert_fallback = generate_statutory_rag_fallback


model_registry = ModelRegistry()

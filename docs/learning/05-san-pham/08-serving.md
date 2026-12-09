# Bài 8 · Serving SSE, Telemetry & Diễn tập Offline 503

**Thời lượng:** 10–15 phút · **Mục tiêu:** Hiểu luồng Streaming SSE trong Cloud V2, cách đọc `ttft_ms` / `p50` / `p95` trên phần cứng thực tế và cơ chế tách liveness vs readiness khi model mất kết nối.

## 1. Bản chất kỹ thuật & Sơ đồ trực quan

```mermaid
sequenceDiagram
    participant UI as React Frontend
    participant API as FastAPI (:18371)
    participant LLM as llama-server Qwen 7B (:18372)
    UI->>API: POST /api/v1/chat (stream=true)
    API-->>UI: event: provenance (top-5 evidence + corpus_sha256)
    opt Tuyến Symbolic
        API-->>UI: event: symbolic_anchor (bảng chia / tuổi)
    end
    API->>LLM: POST /v1/chat/completions (stream)
    LLM-->>API: token deltas
    Note over API: Kiểm tra Guardrail + tối đa 1 lượt Self-Repair
    API-->>UI: event: answer (nội dung đã kiểm chứng)
    API-->>UI: event: telemetry (ttft_ms, eval_tps, answer_source)
    API-->>UI: data: [DONE]
```

- **Liveness vs Readiness:** `/health/live` luôn trả `200` khi tiến trình FastAPI sống; `/health/ready` trả **`503`** nếu `vietlaw_v2.db`, `sessions.db` hoặc upstream LLM mất kết nối.
- **Graceful Degradation (D5):** Ngay cả khi LLM offline (`503`), các tuyến không cần LLM (`/api/v1/corpus/lookup`, `/api/v1/search`, và tuyến `symbolic` đủ dữ kiện) vẫn hoạt động bình thường.

## 2. Bằng chứng thật từ M4 (RTX 3050 · Qwen 7B Q4_K_M)

- **Cấu hình phục vụ ổn định:** `llama-server.exe -ngl 17 -c 4096` (3.085 MiB VRAM), kết hợp BGE-M3 + Reranker chạy trên CPU để không tranh VRAM.
- **Độ trễ thực tế (`mini24`, 24 ca):** `first_visible_p50_ms` = **31,02 giây**, `total_ms_p95` = **95,16 giây**, đạt **23/24 (95,83%)** operational pass.
- **Diễn tập mất kết nối (D5):** Đã kiểm chứng thật khi tắt `llama-server`: `/health/live` = `200`, `/health/ready` = `503 (ready: false)`, ca thừa kế D1 vẫn trả `200 (symbolic)`, còn câu hỏi cần LLM trả SSE `error` + `[DONE]` (và JSON `503` khi `stream=false`).

## 3. Thực hành 1 lệnh

```powershell
.\.venv\Scripts\python.exe docs/learning/scripts/run_lab.py --lab 8
```

## 4. Câu hỏi tự vấn (Phỏng vấn & Bảo vệ PBL6)

1. Tại sao ở M4 phải đặt `VIETLAW_EMBED_DEVICE=cpu` và `VIETLAW_RERANK_DEVICE=cpu` khi chạy cùng Qwen 7B trên RTX 3050 4GB?
2. Khác biệt giữa `/health/live` và `/health/ready` là gì? Vì sao không để cả hai cùng trả `200` khi LLM chết?
3. Ở luồng SSE (`stream=true`), nếu upstream LLM sập giữa chừng, tại sao HTTP status vẫn là `200` và client dựa vào đâu để biết lỗi?

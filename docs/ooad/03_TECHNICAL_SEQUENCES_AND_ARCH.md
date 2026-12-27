# Tầng 4–5 — Sơ đồ Tuần tự Kỹ thuật, Kiến trúc Triển khai & Bản đồ Tốc độ Thực tế

---

## 1. Các Sơ đồ Tuần tự Kỹ thuật (Technical Sequence Diagrams)

### 1.1. Luồng `POST /api/v1/chat` (Giải đề đơn Streaming + Hậu kiểm)

```mermaid
sequenceDiagram
    actor U as Trình duyệt (WorkspaceSessionContext)
    participant MW as OpsGateMiddleware (Pure ASGI)
    participant RAG as RAGPipelineV2
    participant SYM as Symbolic Engine (CPU)
    participant GPU as VietLaw7B / 14B Worker
    participant KV as OpsStore (modal.Dict)

    U->>MW: POST /api/v1/chat (stream=true, Cookie)
    MW->>KV: Verify CSRF + Token v2 + Plan + RateLimit + consume_credit
    MW->>RAG: retrieve(solving_query, mode, top_k=6)
    RAG-->>MW: EvidenceBundle (FTS5 + BGE-M3 + Reranker + Abstain)
    alt CIVIL_INHERIT hoặc CRIMINAL_AGE
        MW->>SYM: resolve_symbolic_reply / run_hybrid_symbolic_analysis
        SYM-->>MW: Kết quả tính toán tất định 0% sai số
    end
    MW->>GPU: stream_chat.remote_gen.aio(messages)
    loop Streaming từng token
        GPU-->>U: SSE delta (lọc think_fsm)
    end
    MW->>MW: Citation Guardrail + Guided Self-Repair (nếu lỗi barem/trích dẫn)
    alt Lỗi >=500
        MW->>KV: refund_credit(username, cost)
    else Thành công
        MW->>KV: record_query(username, ip, bucket)
        U->>U: Lưu gọn vào localStorage::u:<username>
    end
```

### 1.2. Luồng `POST /api/v1/chat/compare` (So sánh 2–4 Mô hình SSE Realtime)

```mermaid
sequenceDiagram
    actor U as Trình duyệt (CompareStageModal)
    participant API as chat_compare (FastAPI)
    participant R as primary_rag (14B RAG)
    participant W as Workers (7B / 14B / 3B-beta / 7B-beta)
    participant KV as OpsStore

    U->>API: POST /api/v1/chat/compare (model_keys[2..4], stream=true)
    API-->>U: SSE event: compare_init
    par Pre-warm song song
        API->>W: check_ready()
    and Truy xuất dùng chung 1 lần
        API->>R: retrieve(query, mode, top_k=6)
    end
    R-->>API: shared_bundle
    API-->>U: SSE event: retrieval_done
    par Chạy song song các nhánh (timeout 90s/nhánh)
        API->>W: slice_evidence_bundle + build_profiled_messages + chat_sync + Guided Repair
        W-->>API: branch result
        API-->>U: SSE event: branch_done (sáng từng thẻ TFT)
    end
    alt Tất cả nhánh lỗi
        API->>KV: request.state.ops_refund_reason -> Hoàn lượt ví
        API-->>U: SSE event: compare_error
    else Có >=1 nhánh thành công
        API-->>U: SSE event: compare_complete
    end
```

### 1.3. Luồng Đăng nhập & Thu hồi Phiên Token v2 (`BC-01`)

```mermaid
sequenceDiagram
    actor U as Người dùng / Admin
    participant R as ops_routes.py
    participant SEC as ops/security.py
    participant KV as OpsStore (modal.Dict)

    U->>R: POST /api/v1/auth/login (username, password)
    R->>SEC: verify_user_csrf() + check_user_login_lockout(username, ip)
    R->>KV: verify_password(PBKDF2-SHA256)
    KV-->>R: UserRecord (token_version = tv)
    R->>SEC: sign_token_v2("user", username, token_version=tv)
    R-->>U: Set-Cookie vietlaw_user_session (HttpOnly, SameSite=Lax)

    Note over U,KV: Khi đổi MK / Đăng xuất mọi thiết bị / Admin thu hồi phiên
    U->>R: POST /api/v1/auth/logout-all (hoặc /admin/users/{u}/revoke-sessions)
    R->>KV: token_version += 1
    Note over R,KV: Mọi Cookie cũ có tv < current_tv bị verify_user_token() từ chối ngay
```

### 1.4. Luồng Quản trị Model SSRF & Cấu hình Nóng (`BC-07`)

```mermaid
sequenceDiagram
    actor A as Quản trị viên / Team Member
    participant R as ops_routes.py
    participant MR as model_registry.py
    participant LLM as CloudLLMClient
    participant M as Modal Autoscaler

    A->>R: POST /api/v1/admin/models (spec)
    R->>MR: RegisteredModelSpec(extra="forbid") + validate_safe_model_url(check_dns=False)
    Note over MR: Chặn localhost, IP nội bộ, 169.254/16, IP số/hex, CRLF, user:pass@
    R-->>A: Lưu vào custom_models (ẩn api_key)

    A->>R: POST /api/v1/admin/models/{id}/probe
    R->>MR: validate_safe_model_url(check_dns=True)
    R->>LLM: check_ready(follow_redirects=False)
    LLM-->>A: latency_ms & served_models

    A->>R: PATCH /api/v1/admin/config (AdminConfigPatch)
    R->>M: on_config_updated -> update_autoscaler(scaledown_window)
```

---

## 2. Kiến trúc Triển khai Hạ tầng Cloud (Modal Serverless Topology)

```mermaid
flowchart LR
    U["Trình duyệt Người dùng\n(React 18 + Vite SPA)"] --> WEB["Modal web (CPU 0.5-2.0, RAM 768-2048MB)\nmin=0, max=1, scaledown=180s, timeout=240s\n@modal.concurrent(max_inputs=32) · ThreadPool=12"]

    WEB -->|"RPC / Remote Gen"| W14["VietLaw14BWorker (GPU L4)\nmin=0, max=1, scaledown=360s, timeout=300s\n@modal.concurrent(max_inputs=6)\nvLLM AWQ + BGE-M3 + Reranker"]
    WEB -->|"RPC / Remote Gen"| W7["VietLaw7BWorker (GPU L4)\nmin=0, max=1, scaledown=120s, timeout=300s\n@modal.concurrent(max_inputs=10)\nvLLM AWQ + BGE-M3 + Reranker"]
    WEB -->|"OpenAI HTTP (Bearer)"| T3["Team3BLoRAWorker (GPU T4 · pre-train)\nmin=0, max=1, scaledown=90s\nQwen2.5-3B + LoRA Adapters"]
    WEB -->|"OpenAI HTTP (Bearer)"| T7["Team7BLoRAWorker (GPU L4/A10G · pre-train)\nmin=0, max=1, scaledown=90s\nQwen2.5-7B + LoRA Adapters"]

    CRON["check_demo_mode_expiry\nCron 5 phút"] -.->|"Reset min_containers=0"| W14
    CRON -.->|"Reset min_containers=0"| W7

    WEB <-->|"Parallel RPC"| DICTS["4 Modal Dicts\nadmin-config · users · stats · sessions-meta"]
    WEB -->|"RO SQLite + Dense"| VOL["Image /app/runtime_data\nvietlaw_v2.db (913 điều, 77 mục)"]
    WEB -->|"RW Tạm (mất khi ngủ 180s)"| TMP["/tmp/vietlaw_sessions.db"]
```

---

## 3. Bản đồ Tốc độ Thực tế & Các Nút cổ chai Đã Xác minh

| Hạng mục | Số đo thực tế (Code & Live `/browser`) | Nguyên nhân gốc rễ & Tác động |
| :--- | :--- | :--- |
| **Tải lạnh trang chủ (`/`)** | **~7.1s** (`web` cold-start + tải SPA) | Chunk `index.js` lớn (**538,6 kB**), `pdf.js` (`501 kB`), `LegalMarkdownBody` (`448,9 kB`); `OpsAuthContext` gọi lại `/api/v1/auth/me` mỗi lần `window focus` không throttle. |
| **Tra cứu luật (`/corpus`)** | FTS/List **~460ms**; mở Drawer lần đầu **~5.3s** | Không có HTTP `Cache-Control` / ETag / client cache cho `/corpus/codes`, `/curriculum/chapters`, `/corpus/articles/{id}`; Drawer chưa có nút sao chép nhanh hoặc Điều trước/sau. |
| **Tìm nguồn liên quan (`/corpus`)** | **Nguy cơ treo 35–50s + tốn GPU** | Checkbox `"Tìm nguồn liên quan"` gọi `POST /api/v1/search` → dùng `rag_14b` gọi `VietLaw14BWorker` để encode/rerank dù khách chưa đăng nhập và GPU 14B đang ngủ! |
| **Compare 2–4 mô hình** | Chờ đánh thức 14B nếu không chọn 14B | `chat_compare` luôn dùng `primary_rag` (`rag_14b`) kể cả khi người dùng chỉ so sánh `VietLaw 7B - Tiêu chuẩn` với `VietLaw 3B - beta` / `7B - beta`. |
| **Giáo trình (`/curriculum`)** | Tải đầu **~801ms**, đổi chương **27–39ms** | Dữ liệu `textbook_chunks` trong `vietlaw_v2.db` bị trộn lẫn nhiều `chapter_title` khác nhau trong cùng `chapter_number` (ví dụ `chapter_number=3` có tiêu đề `"Chương 3: Pháp luật Dân sự - Thừa kế"` nhưng chứa cả `PR_GT_PLDC_VPPL_ELEMENTS` và 4 mục `TH_CH03_*` Nguồn gốc/Bản chất Pháp luật). |
| **Giao diện Responsive (~1004px)** | Bị rớt dòng trên Topbar & Composer | Topbar nhiều nút bị xuống 2–3 dòng; nút `Gửi đề · 1 lượt` bị rớt xuống dưới 2 dropdown ở màn hình ~1000px; `/corpus` & `/curriculum` còn `<select>` vuông mặc định; `/corpus` chớp 2 dòng `Đang tải...`. |
| **Luồng Hỏi tiếp & Trạng thái** | Hiện cảnh báo chưa bật ghép dữ kiện | `inheritance_follow_up` mặc định `False` trong `modal_v32_prod.py`; `/telemetry` mới hiện 3 dòng nhị phân chung chung, chưa tách trạng thái `7B` & `14B`. |

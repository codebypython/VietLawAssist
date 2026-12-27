# Tầng 2–3 — Luồng Hoạt động Nghiệp vụ, Máy Trạng thái & Mô hình Miền (OOAD)

---

## 1. Các Sơ đồ Hoạt động Nghiệp vụ (Business Activity Diagrams)

### 1.1. Luồng Giải đề Chuẩn Barem & Đọc Toàn trang (`BC-02`)

```mermaid
flowchart TD
    A["Người dùng nhập đề & chọn Dạng bài + Mô hình"] --> B{"Đã đăng nhập?"}
    B -- "Chưa" --> C["Mở AuthWalletModal (Đăng nhập / Đăng ký +5 lượt)"]
    B -- "Rồi" --> D{"Ví đủ lượt & đúng gói?"}
    D -- "Thiếu lượt / sai gói" --> E["Mở PlanUpgradeModal (Gợi ý PLUS/PRO)"]
    D -- "Hợp lệ" --> F["Trừ lượt ví & Chạy Hybrid RAG V2"]
    F --> G{"Dạng Thừa kế hoặc Tuổi TNHS?"}
    G -- "Có" --> H["Bộ giải Tất định (CPU) chốt công thức & mức chia"]
    G -- "Không" --> I["Gọi GPU Worker (7B / 14B / Beta) stream SSE"]
    H --> I
    I --> J["Guardrail đối soát điều luật + Guided Self-Repair"]
    J --> K{"Thành công?"}
    K -- "Lỗi >=500" --> L["Tự động hoàn lượt ví (refund_credit)"]
    K -- "OK" --> M["Hiện tóm tắt + dẫn chứng + thanh Lời giải hoàn chỉnh"]
    M --> N["Mở Reading Modal (Chép tay / Nền giấy / Word / PDF)"]
    M --> O["Lưu gọn vào localStorage::u:username"]
```

### 1.2. Luồng So sánh Song song 2–4 Mô hình kiểu Thẻ TFT (`BC-03`)

```mermaid
flowchart TD
    A["Chọn mục 'So sánh nhiều mô hình (2-4)' trong Dropdown"] --> B{"Gói PRO hoặc Admin?"}
    B -- "Không" --> C["Mở PlanUpgradeModal (PRO)"]
    B -- "Có" --> D["Tích chọn 2-4 mô hình trong Checklist & Gửi đề"]
    D --> E["Mở tự động CompareStageModal (~95% màn hình)"]
    E --> F["Pre-warm song song các GPU Worker + Chạy RAG 1 lần dùng chung"]
    F --> G["Chạy song song 2-4 nhánh (timeout 90s/nhánh)"]
    G --> H["Nhận SSE branch_done -> Sáng từng thẻ kết quả"]
    H --> I{"Tất cả nhánh đều lỗi?"}
    I -- "Có" --> J["Phát compare_error & Tự động hoàn lượt ví"]
    I -- "Không" --> K["Hoàn tất bảng so sánh · Cho phép Chọn & Mở đọc toàn trang"]
```

### 1.3. Luồng Tra cứu Luật & Học Giáo trình (`BC-05`)

```mermaid
flowchart TD
    A["Người dùng vào Tra cứu luật (/corpus) hoặc Giáo trình (/curriculum)"] --> B{"Chọn thao tác"}
    B -- "Lọc bộ luật / Tìm từ khóa" --> C["GET /api/v1/corpus/articles (SQLite FTS/LIKE)"]
    B -- "Nhập Điều X Bộ luật Y" --> D["GET /api/v1/corpus/lookup (Tra cứu chính xác)"]
    B -- "Tích 'Tìm nguồn liên quan'" --> E["POST /api/v1/search (Hiện đang gọi rag_14b!)"]
    B -- "Chọn Chương / Tìm giáo trình" --> F["GET /api/v1/curriculum/chapters hoặc /search"]
    C --> G["Bấm vào kết quả -> Mở StatuteDrawer (Hiệu lực + Highlight + vbpl.vn)"]
    D --> G
    G --> H["Bấm 'Hỏi về điều này / mục này' -> Chuyển sang Giải đề"]
```

### 1.4. Luồng Đăng ký, Đăng nhập & Bảo mật Phiên (`BC-01`)

```mermaid
flowchart TD
    A["Người dùng mở Đăng nhập / Đăng ký"] --> B{"Chọn tab"}
    B -- "Đăng ký" --> C["Kiểm tra username 3-32 ký tự + pass >=6 + rate limit IP/giờ"]
    C --> D["Tạo UserRecord (PBKDF2-SHA256) + Tặng 5 lượt + Ký Cookie v2"]
    B -- "Đăng nhập" --> E["Kiểm tra Brute-force Lockout (5 lần/user+IP, 20 lần/IP)"]
    E --> F{"Đúng mật khẩu & chưa bị khóa?"}
    F -- "Sai" --> G["Ghi nhận lần sai vào stats_dict -> Trả 401/429"]
    F -- "Đúng" --> H["Ký Token v2 (token_version) + Chuyển scope lịch sử máy sang ::u:username"]
```

### 1.5. Luồng Mua gói SaaS, Thanh toán VietQR & Quản lý Gói (`BC-06`)

```mermaid
flowchart TD
    A["Xem thông tin gói ở Popover trên Topbar"] --> B["Bấm 'Gói & Nâng cấp' -> Mở PlanUpgradeModal"]
    B --> C{"Đang ở gói nào?"}
    C -- "PRO" --> D["Khóa nút PLUS ('Đã bao gồm trong PRO') · PRO hiện 'Gói hiện tại' + Gia hạn"]
    C -- "FREE / PLUS" --> E["Chọn Nâng cấp PLUS hoặc PRO"]
    E --> F["POST /api/v1/billing/orders -> Tạo đơn PENDING + Mã VietQR mô phỏng"]
    F --> G["Admin kiểm tra đối chiếu & Duyệt/Từ chối trên /quan-tri-vl"]
    G -- "Duyệt" --> H["Cộng lượt chu kỳ + Đặt hạn 30 ngày + Ghi Invoice & Transaction"]
    G -- "Từ chối" --> I["Cập nhật trạng thái REJECTED + Ghi chú admin"]
```

### 1.6. Luồng Quản trị Vận hành, CRUD Tài khoản & Model Registry (`BC-07`)

```mermaid
flowchart TD
    A["Truy cập /quan-tri-vl & Đăng nhập Portal (RBAC)"] --> B["Tải Dashboard (Parallel RPC modal.Dict)"]
    B --> C{"Chọn tác vụ"}
    C -- "GPU & Config" --> D["Warmup / Demo Mode / Lưu cấu hình nóng (AdminConfigPatch -> update_autoscaler)"]
    C -- "CRUD Tài khoản" --> E["Tạo / Nạp lượt / Đổi gói / Đổi vai trò / Khóa / Đổi MK / Thu hồi phiên / Xóa TK"]
    C -- "Duyệt đơn" --> F["Duyệt hoặc Từ chối đơn nâng cấp PENDING"]
    C -- "Model Registry" --> G["Thêm/Sửa/Xóa/Probe mô hình ngoài (Chặn SSRF IP nội bộ, DNS & Redirect)"]
```

---

## 2. Sơ đồ Máy Trạng thái (State Machines)

### 2.1. Vòng đời Đơn nâng cấp (`UpgradeOrderRecord`)

```mermaid
stateDiagram-v2
    [*] --> PENDING : "create_upgrade_order()"
    PENDING --> APPROVED : "admin review(approve) -> Cộng lượt + Cấp gói + Invoice"
    PENDING --> REJECTED : "admin review(reject) hoặc delete_user()"
    PENDING --> CANCELLED : "(Đề xuất Pha 2) user cancel_order()"
    APPROVED --> [*]
    REJECTED --> [*]
    CANCELLED --> [*]
```

### 2.2. Vòng đời GPU Worker (`VietLaw14BWorker` / `VietLaw7BWorker`)

```mermaid
stateDiagram-v2
    [*] --> sleeping : "min_containers=0 (Chi phí $0)"
    sleeping --> warming : "ping.spawn() / user_warmup / demo_mode(true)"
    warming --> ready : "vLLM /health == 200 -> ghi gpu_last_ready_ts"
    ready --> ready : "Có request mới -> gia hạn scaledown_window"
    ready --> sleeping : "Hết scaledown_window (7B: 120s, 14B: 360s) & không Demo"
```

### 2.3. Vòng đời Lượt hỏi trên Trình duyệt (`Turn`)

```mermaid
stateDiagram-v2
    [*] --> draft : "Soạn trong Composer"
    draft --> waiting : "Submit POST /chat hoặc /compare"
    waiting --> done : "Nhận SSE done / compare_complete"
    waiting --> failed : "Lỗi mạng / Timeout / User bấm Ngắt nhận"
    failed --> waiting : "Bấm Gửi lại / Request Replay"
    done --> [*]
```

---

## 3. Mô hình Thực thể Miền (Domain ER Diagram)

```mermaid
erDiagram
    USER_RECORD ||--o{ UPGRADE_ORDER : "tạo đơn"
    USER_RECORD ||--o{ INVOICE_RECORD : "nhận hóa đơn"
    USER_RECORD ||--o{ TRANSACTION_RECORD : "biến động ví"
    USER_RECORD ||--o{ SESSION_META : "sở hữu phiên"
    USER_RECORD ||--o{ REGISTERED_MODEL : "sở hữu (team_member)"
    SESSION_META ||--o{ TURN_EPHEMERAL : "lưu tạm /tmp SQLite"
    LOCAL_NOTEBOOK ||--o{ LOCAL_SESSION : "cô lập theo ::u:username"
    LOCAL_SESSION ||--o{ LOCAL_TURN : "chứa lời giải & compareResult"
    CORPUS_ARTICLE }o--|| LAW_CODE : "thuộc 19 văn bản (913 điều)"
    TEXTBOOK_CHUNK }o--|| CHAPTER : "thuộc 10 chương (77 mục)"
    TURN_EPHEMERAL ||--o{ FEEDBACK_FLYWHEEL : "đánh giá +/-1"
```

---

## 4. Sơ đồ Lớp Cốt lõi (Core Class Diagram — Backend & Frontend)

```mermaid
classDiagram
    class OpsStore {
        -AtomicKVStore _kv
        -bytes _signing_secret
        +get_config(bypass_cache) Dict
        +update_config(patch, allow_internal) Dict
        +register_user(username, password, ip) Dict
        +authenticate_user(username, password, ip) Dict
        +consume_credit(username, cost, note) Dict
        +refund_credit(username, cost, note) void
        +delete_user(username, actor) Dict
        +upsert_custom_model(raw_spec) Dict
    }

    class AtomicKVStore {
        +ThreadPoolExecutor executor
        +get(store, key, default) Any
        +set(store, key, val) void
        +parallel_get(store, keys) Dict
        +atomic_update(store, ns, key, mutator) Any
    }

    class RAGPipelineV2 {
        -CorpusStore store
        -DenseIndex dense_index
        +retrieve(query, mode, top_k) EvidenceBundle
    }

    class CloudLLMClient {
        +str base_url
        +str model
        +check_ready(timeout) Dict
        +stream_chat(messages, temperature, max_tokens) AsyncIterator
        +chat_sync(messages, temperature, max_tokens) str
    }

    class RegisteredModelSpec {
        +str id
        +str label
        +str base_url
        +str visibility
        +int credit_cost
        +ModelProfile profile
        +to_public_dict() Dict
    }

    class WorkspaceSessionContext {
        +Session[] sessions
        +Session active
        +submit(retry, override) Promise
        +exportAllHistory() void
        +importHistory(rawJson) number
        +clearLocalHistory() void
    }

    OpsStore --> AtomicKVStore : "uses"
    OpsStore --> RegisteredModelSpec : "manages"
    RAGPipelineV2 --> CloudLLMClient : "paired with"
    WorkspaceSessionContext ..> OpsStore : "REST / SSE via apiClient"
```
